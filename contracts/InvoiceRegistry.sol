// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "@openzeppelin/contracts/access/Ownable.sol";

/**
 * @title InvoiceRegistry
 * @notice Shared invoice-financing registry smart contract for FinTrust on Avalanche Fuji.
 * Enforces cross-bank financing limits and capacity reservation without storing private invoice data.
 *
 * All monetary amounts are represented in CENTS (e.g. $100,000.00 = 10_000_000).
 * All basis points are represented out of 10,000 (e.g. 80.00% = 8000 bps).
 */
contract InvoiceRegistry is Ownable {
    // =============================================================
    //                           ENUMS
    // =============================================================

    enum InvoiceStatus {
        NONE,
        REGISTERED,
        PARTIALLY_FINANCED,
        FULLY_FINANCED
    }

    enum RequestStatus {
        PENDING,
        APPROVED,
        REJECTED_BY_CONTRACT,
        REJECTED_BY_BANK
    }

    enum RejectReason {
        NONE,
        LIMIT_EXCEEDED,
        INVOICE_FULLY_FINANCED
    }

    // =============================================================
    //                          STRUCTS
    // =============================================================

    struct Invoice {
        bytes32 docHash;
        uint256 invoiceValue;
        uint256 maxFinanceable;
        uint256 totalFinanced;
        uint256 totalReserved;
        uint64 registeredAt;
        address registeredBy;
        uint32 duplicateAttempts;
        InvoiceStatus status;
    }

    struct FinancingRequest {
        uint256 id;
        bytes32 invoiceKey;
        address institution;
        uint256 amount;
        RequestStatus status;
        RejectReason reason;
        uint64 createdAt;
        uint64 resolvedAt;
    }

    // =============================================================
    //                       CUSTOM ERRORS
    // =============================================================

    error UnauthorizedInstitution(address caller);
    error InstitutionAlreadyAuthorized(address wallet);
    error InstitutionNotAuthorized(address wallet);
    error InvalidAddress();
    error EmptyBankId();
    error InvoiceAlreadyRegistered(bytes32 invoiceKey);
    error InvoiceNotRegistered(bytes32 invoiceKey);
    error InvalidInvoiceValue();
    error InvalidAdvanceRate(uint16 advanceRateBps);
    error InvalidAmount();
    error RequestNotFound(uint256 requestId);
    error NotRequestInstitution(uint256 requestId, address caller);
    error RequestNotPending(uint256 requestId);
    error LimitExceeded(uint256 requested, uint256 available);

    // =============================================================
    //                           EVENTS
    // =============================================================

    event InstitutionAuthorized(address indexed wallet, string bankId);
    event InstitutionRevoked(address indexed wallet);
    event InvoiceRegistered(
        bytes32 indexed invoiceKey,
        bytes32 docHash,
        uint256 invoiceValue,
        uint256 maxFinanceable,
        address indexed registeredBy
    );
    event FinancingRequested(
        uint256 indexed requestId,
        bytes32 indexed invoiceKey,
        address indexed institution,
        uint256 amount
    );
    event FinancingApproved(
        uint256 indexed requestId,
        bytes32 indexed invoiceKey,
        address indexed institution,
        uint256 amount
    );
    event FinancingRejected(
        uint256 indexed requestId,
        bytes32 indexed invoiceKey,
        address indexed institution,
        uint256 amount,
        RejectReason reason
    );
    event FinancingRejectedByBank(
        uint256 indexed requestId,
        bytes32 indexed invoiceKey,
        address indexed institution,
        uint256 amount
    );
    event DuplicateAttemptFlagged(
        bytes32 indexed invoiceKey,
        address indexed flaggedBy,
        bytes32 newDocHash,
        uint16 similarityBps
    );

    // =============================================================
    //                       STATE VARIABLES
    // =============================================================

    mapping(address => bool) private _authorizedInstitutions;
    mapping(address => string) private _bankIds;

    mapping(bytes32 => Invoice) private _invoices;
    mapping(uint256 => FinancingRequest) private _requests;
    mapping(bytes32 => uint256[]) private _invoiceRequestIds;

    uint256 private _nextRequestId = 1;

    // =============================================================
    //                         MODIFIERS
    // =============================================================

    modifier onlyAuthorizedInstitution() {
        if (!_authorizedInstitutions[msg.sender]) {
            revert UnauthorizedInstitution(msg.sender);
        }
        _;
    }

    // =============================================================
    //                        CONSTRUCTOR
    // =============================================================

    /**
     * @notice Initializes the registry contract.
     * @param initialOwner Address of the contract owner (deployer). Note: deployer is NOT automatically an authorized institution.
     */
    constructor(address initialOwner) Ownable(initialOwner) {
        if (initialOwner == address(0)) {
            revert InvalidAddress();
        }
    }

    // =============================================================
    //                    ACCESS CONTROL FUNCTIONS
    // =============================================================

    /**
     * @notice Authorizes a financial institution wallet to participate in invoice registry operations.
     * @param wallet Address of the institution's wallet.
     * @param bankId Human-readable identifier for the institution (e.g. "BANK-A").
     */
    function authorizeInstitution(address wallet, string calldata bankId) external onlyOwner {
        if (wallet == address(0)) {
            revert InvalidAddress();
        }
        if (bytes(bankId).length == 0) {
            revert EmptyBankId();
        }
        if (_authorizedInstitutions[wallet]) {
            revert InstitutionAlreadyAuthorized(wallet);
        }

        _authorizedInstitutions[wallet] = true;
        _bankIds[wallet] = bankId;

        emit InstitutionAuthorized(wallet, bankId);
    }

    /**
     * @notice Revokes an institution's authorization.
     * @param wallet Address of the institution's wallet.
     */
    function revokeInstitution(address wallet) external onlyOwner {
        if (!_authorizedInstitutions[wallet]) {
            revert InstitutionNotAuthorized(wallet);
        }

        _authorizedInstitutions[wallet] = false;
        delete _bankIds[wallet];

        emit InstitutionRevoked(wallet);
    }

    /**
     * @notice Returns true if the address is an authorized institution.
     */
    function isAuthorizedInstitution(address wallet) external view returns (bool) {
        return _authorizedInstitutions[wallet];
    }

    /**
     * @notice Returns the bank identifier for a given institution wallet.
     */
    function getBankId(address wallet) external view returns (string memory) {
        return _bankIds[wallet];
    }

    // =============================================================
    //                    CORE REGISTRY FUNCTIONS
    // =============================================================

    /**
     * @notice Registers a new invoice fingerprint in the shared registry.
     * @param invoiceKey Keccak-256 canonical hash of the invoice fingerprint.
     * @param docHash Keccak-256 or SHA-256 hash of the invoice document payload.
     * @param invoiceValue Total invoice amount in CENTS.
     * @param advanceRateBps Maximum advance rate in basis points (1 - 10000 bps, where 10000 = 100%).
     */
    function registerInvoice(
        bytes32 invoiceKey,
        bytes32 docHash,
        uint256 invoiceValue,
        uint16 advanceRateBps
    ) external onlyAuthorizedInstitution {
        if (_invoices[invoiceKey].status != InvoiceStatus.NONE) {
            revert InvoiceAlreadyRegistered(invoiceKey);
        }
        if (invoiceValue == 0) {
            revert InvalidInvoiceValue();
        }
        if (advanceRateBps == 0 || advanceRateBps > 10000) {
            revert InvalidAdvanceRate(advanceRateBps);
        }

        uint256 maxFinanceable = (invoiceValue * uint256(advanceRateBps)) / 10000;

        _invoices[invoiceKey] = Invoice({
            docHash: docHash,
            invoiceValue: invoiceValue,
            maxFinanceable: maxFinanceable,
            totalFinanced: 0,
            totalReserved: 0,
            registeredAt: uint64(block.timestamp),
            registeredBy: msg.sender,
            duplicateAttempts: 0,
            status: InvoiceStatus.REGISTERED
        });

        emit InvoiceRegistered(
            invoiceKey,
            docHash,
            invoiceValue,
            maxFinanceable,
            msg.sender
        );
    }

    /**
     * @notice Checks if an invoice exists and returns its current status.
     * @param invoiceKey Keccak-256 canonical hash of the invoice.
     */
    function checkInvoice(bytes32 invoiceKey)
        external
        view
        returns (bool exists, InvoiceStatus status)
    {
        InvoiceStatus s = _invoices[invoiceKey].status;
        return (s != InvoiceStatus.NONE, s);
    }

    /**
     * @notice Returns full invoice details and remaining financeable capacity.
     * @param invoiceKey Keccak-256 canonical hash of the invoice.
     */
    function getInvoiceStatus(bytes32 invoiceKey)
        external
        view
        returns (Invoice memory invoice, uint256 remainingCapacity)
    {
        invoice = _invoices[invoiceKey];
        if (invoice.status == InvoiceStatus.NONE) {
            revert InvoiceNotRegistered(invoiceKey);
        }

        // Remaining capacity takes into account both committed financing and active reservations
        remainingCapacity = invoice.maxFinanceable - invoice.totalFinanced - invoice.totalReserved;
        return (invoice, remainingCapacity);
    }

    /**
     * @notice Submits a financing request against an invoice.
     *
     * RESERVATION MECHANISM & LIMIT LOGIC:
     * To prevent race conditions where multiple banks attempt to finance the same invoice simultaneously,
     * an approved request moves through a 2-step process:
     * 1. Requesting bank calls `requestFinancing`:
     *    - The contract verifies: totalFinanced + totalReserved + amount <= maxFinanceable.
     *    - If valid, `amount` is added to `totalReserved`, locking capacity while pending bank approval.
     *    - If the limit would be exceeded, the transaction does NOT revert. Instead, it records an on-chain
     *      rejection with status `REJECTED_BY_CONTRACT` and emits `FinancingRejected`. This provides an auditable,
     *      tamper-proof record of attempted over-financing.
     * 2. The requesting bank subsequently calls `approveFinancing` (commits to totalFinanced) or `rejectFinancing`
     *    (releases totalReserved).
     *
     * @param invoiceKey Keccak-256 canonical hash of the invoice.
     * @param amount Financing amount in CENTS.
     * @return requestId Unique identifier for the created request.
     */
    function requestFinancing(bytes32 invoiceKey, uint256 amount)
        external
        onlyAuthorizedInstitution
        returns (uint256 requestId)
    {
        Invoice storage inv = _invoices[invoiceKey];
        if (inv.status == InvoiceStatus.NONE) {
            revert InvoiceNotRegistered(invoiceKey);
        }
        if (amount == 0) {
            revert InvalidAmount();
        }

        requestId = _nextRequestId++;

        // Enforce maximum financing limit across all institutions:
        // totalFinanced + totalReserved + amount <= maxFinanceable
        if (inv.totalFinanced + inv.totalReserved + amount > inv.maxFinanceable) {
            RejectReason reason = (inv.status == InvoiceStatus.FULLY_FINANCED)
                ? RejectReason.INVOICE_FULLY_FINANCED
                : RejectReason.LIMIT_EXCEEDED;

            _requests[requestId] = FinancingRequest({
                id: requestId,
                invoiceKey: invoiceKey,
                institution: msg.sender,
                amount: amount,
                status: RequestStatus.REJECTED_BY_CONTRACT,
                reason: reason,
                createdAt: uint64(block.timestamp),
                resolvedAt: uint64(block.timestamp)
            });

            _invoiceRequestIds[invoiceKey].push(requestId);

            emit FinancingRejected(requestId, invoiceKey, msg.sender, amount, reason);
            return requestId;
        }

        // Limit rule passed: record PENDING request and place reservation
        _requests[requestId] = FinancingRequest({
            id: requestId,
            invoiceKey: invoiceKey,
            institution: msg.sender,
            amount: amount,
            status: RequestStatus.PENDING,
            reason: RejectReason.NONE,
            createdAt: uint64(block.timestamp),
            resolvedAt: 0
        });

        inv.totalReserved += amount;
        _invoiceRequestIds[invoiceKey].push(requestId);

        emit FinancingRequested(requestId, invoiceKey, msg.sender, amount);
        return requestId;
    }

    /**
     * @notice Finalizes and approves a pending financing request.
     * Moves the requested amount from totalReserved to totalFinanced.
     * Only the institution that initiated the request can approve it.
     * @param requestId Identifier of the pending request.
     */
    function approveFinancing(uint256 requestId) external {
        FinancingRequest storage req = _requests[requestId];
        if (req.id == 0) {
            revert RequestNotFound(requestId);
        }
        if (req.institution != msg.sender) {
            revert NotRequestInstitution(requestId, msg.sender);
        }
        if (req.status != RequestStatus.PENDING) {
            revert RequestNotPending(requestId);
        }

        Invoice storage inv = _invoices[req.invoiceKey];

        // Defense-in-depth verification that totalFinanced + amount does not exceed maxFinanceable
        if (inv.totalFinanced + req.amount > inv.maxFinanceable) {
            revert LimitExceeded(req.amount, inv.maxFinanceable - inv.totalFinanced);
        }

        // Transfer reservation to finalized financing
        inv.totalReserved -= req.amount;
        inv.totalFinanced += req.amount;

        req.status = RequestStatus.APPROVED;
        req.resolvedAt = uint64(block.timestamp);

        // Update invoice lifecycle status
        if (inv.totalFinanced == inv.maxFinanceable) {
            inv.status = InvoiceStatus.FULLY_FINANCED;
        } else {
            inv.status = InvoiceStatus.PARTIALLY_FINANCED;
        }

        emit FinancingApproved(requestId, req.invoiceKey, msg.sender, req.amount);
    }

    /**
     * @notice Rejects a pending financing request at the bank level, releasing reserved capacity.
     * Only the institution that initiated the request can reject it.
     * @param requestId Identifier of the pending request.
     */
    function rejectFinancing(uint256 requestId) external {
        FinancingRequest storage req = _requests[requestId];
        if (req.id == 0) {
            revert RequestNotFound(requestId);
        }
        if (req.institution != msg.sender) {
            revert NotRequestInstitution(requestId, msg.sender);
        }
        if (req.status != RequestStatus.PENDING) {
            revert RequestNotPending(requestId);
        }

        Invoice storage inv = _invoices[req.invoiceKey];

        // Release reservation
        inv.totalReserved -= req.amount;

        req.status = RequestStatus.REJECTED_BY_BANK;
        req.resolvedAt = uint64(block.timestamp);

        emit FinancingRejectedByBank(requestId, req.invoiceKey, msg.sender, req.amount);
    }

    /**
     * @notice Flags a suspicious or near-duplicate invoice submission detected by off-chain AI analysis.
     * Records a hash-only alert on-chain without storing any invoice text or personal data.
     * @param invoiceKey Existing registered invoice key.
     * @param newDocHash Document hash of the newly uploaded suspected duplicate.
     * @param similarityBps Off-chain AI similarity score in basis points (e.g. 9600 = 96.00%).
     */
    function flagDuplicateAttempt(
        bytes32 invoiceKey,
        bytes32 newDocHash,
        uint16 similarityBps
    ) external onlyAuthorizedInstitution {
        Invoice storage inv = _invoices[invoiceKey];
        if (inv.status == InvoiceStatus.NONE) {
            revert InvoiceNotRegistered(invoiceKey);
        }

        inv.duplicateAttempts += 1;

        emit DuplicateAttemptFlagged(
            invoiceKey,
            msg.sender,
            newDocHash,
            similarityBps
        );
    }

    /**
     * @notice Retrieves all financing requests associated with an invoice in chronological order.
     * @param invoiceKey Keccak-256 canonical hash of the invoice.
     */
    function getFinancingHistory(bytes32 invoiceKey)
        external
        view
        returns (FinancingRequest[] memory)
    {
        uint256[] memory ids = _invoiceRequestIds[invoiceKey];
        FinancingRequest[] memory history = new FinancingRequest[](ids.length);

        for (uint256 i = 0; i < ids.length; i++) {
            history[i] = _requests[ids[i]];
        }

        return history;
    }
}
