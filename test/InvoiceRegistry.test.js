const { expect } = require("chai");
const { ethers } = require("hardhat");
const fs = require("fs");
const path = require("path");
const { computeInvoiceKey } = require("../lib/fingerprint");

describe("InvoiceRegistry Smart Contract & Fingerprint Suite", function () {
  let invoiceRegistry;
  let owner;
  let bankA;
  let bankB;
  let bankC;
  let nonInstitution;

  // Enum constants matching InvoiceRegistry.sol
  const InvoiceStatus = {
    NONE: 0n,
    REGISTERED: 1n,
    PARTIALLY_FINANCED: 2n,
    FULLY_FINANCED: 3n,
  };

  const RequestStatus = {
    PENDING: 0n,
    APPROVED: 1n,
    REJECTED_BY_CONTRACT: 2n,
    REJECTED_BY_BANK: 3n,
  };

  const RejectReason = {
    NONE: 0n,
    LIMIT_EXCEEDED: 1n,
    INVOICE_FULLY_FINANCED: 2n,
  };

  const sampleDocHash = ethers.keccak256(ethers.toUtf8Bytes("Sample Invoice PDF Document Hash 12345"));

  beforeEach(async function () {
    [owner, bankA, bankB, bankC, nonInstitution] = await ethers.getSigners();

    const InvoiceRegistryFactory = await ethers.getContractFactory("InvoiceRegistry");
    invoiceRegistry = await InvoiceRegistryFactory.deploy(owner.address);
    await invoiceRegistry.waitForDeployment();

    // Authorize Bank A and Bank B by default for standard tests
    await invoiceRegistry.connect(owner).authorizeInstitution(bankA.address, "BANK-A");
    await invoiceRegistry.connect(owner).authorizeInstitution(bankB.address, "BANK-B");
  });

  describe("1. Access Control & Institutional Management", function () {
    it("owner can authorize and revoke institutions with correct events", async function () {
      expect(await invoiceRegistry.isAuthorizedInstitution(bankC.address)).to.equal(false);

      await expect(invoiceRegistry.connect(owner).authorizeInstitution(bankC.address, "BANK-C"))
        .to.emit(invoiceRegistry, "InstitutionAuthorized")
        .withArgs(bankC.address, "BANK-C");

      expect(await invoiceRegistry.isAuthorizedInstitution(bankC.address)).to.equal(true);
      expect(await invoiceRegistry.getBankId(bankC.address)).to.equal("BANK-C");

      // Revoke institution
      await expect(invoiceRegistry.connect(owner).revokeInstitution(bankC.address))
        .to.emit(invoiceRegistry, "InstitutionRevoked")
        .withArgs(bankC.address);

      expect(await invoiceRegistry.isAuthorizedInstitution(bankC.address)).to.equal(false);
      expect(await invoiceRegistry.getBankId(bankC.address)).to.equal("");
    });

    it("owner is NOT automatically an authorized institution", async function () {
      expect(await invoiceRegistry.isAuthorizedInstitution(owner.address)).to.equal(false);

      const dummyKey = ethers.keccak256(ethers.toUtf8Bytes("dummyKey"));
      await expect(
        invoiceRegistry.connect(owner).registerInvoice(dummyKey, sampleDocHash, 10_000_000, 8000)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "UnauthorizedInstitution")
        .withArgs(owner.address);
    });

    it("non-owner cannot authorize or revoke institutions", async function () {
      await expect(
        invoiceRegistry.connect(nonInstitution).authorizeInstitution(bankC.address, "BANK-C")
      ).to.be.revertedWithCustomError(invoiceRegistry, "OwnableUnauthorizedAccount");

      await expect(
        invoiceRegistry.connect(nonInstitution).revokeInstitution(bankA.address)
      ).to.be.revertedWithCustomError(invoiceRegistry, "OwnableUnauthorizedAccount");
    });

    it("non-institution cannot register invoices or request financing", async function () {
      const dummyKey = ethers.keccak256(ethers.toUtf8Bytes("dummyKey2"));
      await expect(
        invoiceRegistry.connect(nonInstitution).registerInvoice(dummyKey, sampleDocHash, 10_000_000, 8000)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "UnauthorizedInstitution")
        .withArgs(nonInstitution.address);

      await expect(
        invoiceRegistry.connect(nonInstitution).requestFinancing(dummyKey, 1_000_000)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "UnauthorizedInstitution")
        .withArgs(nonInstitution.address);
    });

    it("revoked bank loses access to business functions", async function () {
      await invoiceRegistry.connect(owner).revokeInstitution(bankA.address);

      const dummyKey = ethers.keccak256(ethers.toUtf8Bytes("dummyKey3"));
      await expect(
        invoiceRegistry.connect(bankA).registerInvoice(dummyKey, sampleDocHash, 10_000_000, 8000)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "UnauthorizedInstitution")
        .withArgs(bankA.address);
    });

    it("reverts on invalid authorization parameters", async function () {
      await expect(
        invoiceRegistry.connect(owner).authorizeInstitution(ethers.ZeroAddress, "ZERO")
      ).to.be.revertedWithCustomError(invoiceRegistry, "InvalidAddress");

      await expect(
        invoiceRegistry.connect(owner).authorizeInstitution(bankC.address, "")
      ).to.be.revertedWithCustomError(invoiceRegistry, "EmptyBankId");

      await expect(
        invoiceRegistry.connect(owner).authorizeInstitution(bankA.address, "BANK-A-DUPLICATE")
      ).to.be.revertedWithCustomError(invoiceRegistry, "InstitutionAlreadyAuthorized");

      await expect(
        invoiceRegistry.connect(owner).revokeInstitution(nonInstitution.address)
      ).to.be.revertedWithCustomError(invoiceRegistry, "InstitutionNotAuthorized");
    });
  });

  describe("2. Invoice Registration", function () {
    const key = computeInvoiceKey({
      supplierId: "SUPPLIER-1",
      buyerId: "BUYER-1",
      amountCents: 10_000_000,
      currency: "USD",
      invoiceDate: "2026-11-26",
    });

    it("successfully registers an invoice and calculates correct maxFinanceable", async function () {
      // 80.00% advance rate on 10,000,000 cents ($100,000) -> maxFinanceable = 8,000,000 cents ($80,000)
      await expect(invoiceRegistry.connect(bankA).registerInvoice(key, sampleDocHash, 10_000_000, 8000))
        .to.emit(invoiceRegistry, "InvoiceRegistered")
        .withArgs(key, sampleDocHash, 10_000_000, 8_000_000, bankA.address);

      const [exists, status] = await invoiceRegistry.checkInvoice(key);
      expect(exists).to.equal(true);
      expect(status).to.equal(InvoiceStatus.REGISTERED);

      const [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.docHash).to.equal(sampleDocHash);
      expect(inv.invoiceValue).to.equal(10_000_000n);
      expect(inv.maxFinanceable).to.equal(8_000_000n);
      expect(inv.totalFinanced).to.equal(0n);
      expect(inv.totalReserved).to.equal(0n);
      expect(inv.registeredBy).to.equal(bankA.address);
      expect(inv.duplicateAttempts).to.equal(0n);
      expect(inv.status).to.equal(InvoiceStatus.REGISTERED);
      expect(remainingCapacity).to.equal(8_000_000n);
    });

    it("reverts on duplicate registration key", async function () {
      await invoiceRegistry.connect(bankA).registerInvoice(key, sampleDocHash, 10_000_000, 8000);

      await expect(
        invoiceRegistry.connect(bankB).registerInvoice(key, sampleDocHash, 10_000_000, 8000)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "InvoiceAlreadyRegistered")
        .withArgs(key);
    });

    it("reverts when invoiceValue is zero", async function () {
      const dummyKey = ethers.keccak256(ethers.toUtf8Bytes("zeroValKey"));
      await expect(
        invoiceRegistry.connect(bankA).registerInvoice(dummyKey, sampleDocHash, 0, 8000)
      ).to.be.revertedWithCustomError(invoiceRegistry, "InvalidInvoiceValue");
    });

    it("reverts when advanceRateBps is 0 or > 10000", async function () {
      const key0 = ethers.keccak256(ethers.toUtf8Bytes("key0"));
      const keyOver = ethers.keccak256(ethers.toUtf8Bytes("keyOver"));

      await expect(
        invoiceRegistry.connect(bankA).registerInvoice(key0, sampleDocHash, 10_000_000, 0)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "InvalidAdvanceRate")
        .withArgs(0);

      await expect(
        invoiceRegistry.connect(bankA).registerInvoice(keyOver, sampleDocHash, 10_000_000, 10001)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "InvalidAdvanceRate")
        .withArgs(10001);
    });

    it("getInvoiceStatus reverts if invoice is not registered", async function () {
      const unregisteredKey = ethers.keccak256(ethers.toUtf8Bytes("unregistered"));
      await expect(invoiceRegistry.getInvoiceStatus(unregisteredKey))
        .to.be.revertedWithCustomError(invoiceRegistry, "InvoiceNotRegistered")
        .withArgs(unregisteredKey);
    });
  });

  describe("3. MAIN SCENARIO: Multi-Bank Cross-Financing Lifecycle", function () {
    const key = computeInvoiceKey({
      supplierId: "GLOBAL-LOGISTICS-LLC",
      buyerId: "WALMART-SUPPLY",
      amountCents: 10_000_000, // $100,000.00
      currency: "USD",
      invoiceDate: "2026-11-26",
    });

    it("executes the full multi-bank scenario with capacity enforcement, on-chain rejection, and events", async function () {
      // 1. Register: Value $100,000 (10,000,000 cents), Advance Rate 8000 bps (Max $80,000 = 8,000,000 cents)
      await invoiceRegistry.connect(bankA).registerInvoice(key, sampleDocHash, 10_000_000, 8000);

      let [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(remainingCapacity).to.equal(8_000_000n);
      expect(inv.status).to.equal(InvoiceStatus.REGISTERED);

      // 2. Bank A requests $40,000 (4,000,000 cents)
      await expect(invoiceRegistry.connect(bankA).requestFinancing(key, 4_000_000))
        .to.emit(invoiceRegistry, "FinancingRequested")
        .withArgs(1n, key, bankA.address, 4_000_000n);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalReserved).to.equal(4_000_000n);
      expect(inv.totalFinanced).to.equal(0n);
      expect(remainingCapacity).to.equal(4_000_000n);

      // 3. Bank A approves request #1
      await expect(invoiceRegistry.connect(bankA).approveFinancing(1n))
        .to.emit(invoiceRegistry, "FinancingApproved")
        .withArgs(1n, key, bankA.address, 4_000_000n);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalReserved).to.equal(0n);
      expect(inv.totalFinanced).to.equal(4_000_000n);
      expect(inv.status).to.equal(InvoiceStatus.PARTIALLY_FINANCED);
      expect(remainingCapacity).to.equal(4_000_000n);

      // 4. Bank B requests $50,000 (5,000,000 cents) -> Exceeds remaining $40,000
      // Transaction MUST succeed (not revert), store REJECTED_BY_CONTRACT with LIMIT_EXCEEDED, totals unchanged
      await expect(invoiceRegistry.connect(bankB).requestFinancing(key, 5_000_000))
        .to.emit(invoiceRegistry, "FinancingRejected")
        .withArgs(2n, key, bankB.address, 5_000_000n, RejectReason.LIMIT_EXCEEDED);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalReserved).to.equal(0n);
      expect(inv.totalFinanced).to.equal(4_000_000n);
      expect(remainingCapacity).to.equal(4_000_000n);

      // 5. Bank B requests $30,000 (3,000,000 cents) -> PENDING
      await expect(invoiceRegistry.connect(bankB).requestFinancing(key, 3_000_000))
        .to.emit(invoiceRegistry, "FinancingRequested")
        .withArgs(3n, key, bankB.address, 3_000_000n);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalReserved).to.equal(3_000_000n);
      expect(remainingCapacity).to.equal(1_000_000n);

      // Bank B approves request #3
      await expect(invoiceRegistry.connect(bankB).approveFinancing(3n))
        .to.emit(invoiceRegistry, "FinancingApproved")
        .withArgs(3n, key, bankB.address, 3_000_000n);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalFinanced).to.equal(7_000_000n);
      expect(inv.totalReserved).to.equal(0n);
      expect(inv.status).to.equal(InvoiceStatus.PARTIALLY_FINANCED);
      expect(remainingCapacity).to.equal(1_000_000n); // exactly $10,000 remaining

      // 6. Bank A requests remaining $10,000 (1,000,000 cents) -> fills invoice to FULLY_FINANCED
      await expect(invoiceRegistry.connect(bankA).requestFinancing(key, 1_000_000))
        .to.emit(invoiceRegistry, "FinancingRequested")
        .withArgs(4n, key, bankA.address, 1_000_000n);

      await expect(invoiceRegistry.connect(bankA).approveFinancing(4n))
        .to.emit(invoiceRegistry, "FinancingApproved")
        .withArgs(4n, key, bankA.address, 1_000_000n);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalFinanced).to.equal(8_000_000n);
      expect(inv.totalReserved).to.equal(0n);
      expect(inv.status).to.equal(InvoiceStatus.FULLY_FINANCED);
      expect(remainingCapacity).to.equal(0n);

      // 7. Any new request on FULLY_FINANCED invoice is rejected with INVOICE_FULLY_FINANCED
      await expect(invoiceRegistry.connect(bankB).requestFinancing(key, 500_000))
        .to.emit(invoiceRegistry, "FinancingRejected")
        .withArgs(5n, key, bankB.address, 500_000n, RejectReason.INVOICE_FULLY_FINANCED);

      // Verify full history
      const history = await invoiceRegistry.getFinancingHistory(key);
      expect(history.length).to.equal(5);
      expect(history[0].status).to.equal(RequestStatus.APPROVED);
      expect(history[0].amount).to.equal(4_000_000n);
      expect(history[1].status).to.equal(RequestStatus.REJECTED_BY_CONTRACT);
      expect(history[1].reason).to.equal(RejectReason.LIMIT_EXCEEDED);
      expect(history[2].status).to.equal(RequestStatus.APPROVED);
      expect(history[2].amount).to.equal(3_000_000n);
      expect(history[3].status).to.equal(RequestStatus.APPROVED);
      expect(history[3].amount).to.equal(1_000_000n);
      expect(history[4].status).to.equal(RequestStatus.REJECTED_BY_CONTRACT);
      expect(history[4].reason).to.equal(RejectReason.INVOICE_FULLY_FINANCED);
    });
  });

  describe("4. Reservation & Concurrency Race Condition Safety", function () {
    const key = computeInvoiceKey({
      supplierId: "CONCURRENCY-SUPPLIER",
      buyerId: "CONCURRENCY-BUYER",
      amountCents: 10_000_000,
      currency: "USD",
      invoiceDate: "2026-11-26",
    });

    beforeEach(async function () {
      // 80% of $100,000 = $80,000 max capacity
      await invoiceRegistry.connect(bankA).registerInvoice(key, sampleDocHash, 10_000_000, 8000);
    });

    it("two pending requests whose sum exceeds limit cannot both be accepted; second is rejected", async function () {
      // Bank A requests $50,000 -> PENDING (reserves $50,000)
      await invoiceRegistry.connect(bankA).requestFinancing(key, 5_000_000);

      // Bank B requests $40,000 -> Sum would be $90,000 > $80,000 max.
      // Must be rejected at request time!
      await expect(invoiceRegistry.connect(bankB).requestFinancing(key, 4_000_000))
        .to.emit(invoiceRegistry, "FinancingRejected")
        .withArgs(2n, key, bankB.address, 4_000_000n, RejectReason.LIMIT_EXCEEDED);

      const [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalReserved).to.equal(5_000_000n);
      expect(remainingCapacity).to.equal(3_000_000n);
    });

    it("bank rejection releases capacity so a new request can succeed", async function () {
      // Bank A requests $50,000 -> PENDING (reserves $50,000)
      await invoiceRegistry.connect(bankA).requestFinancing(key, 5_000_000);

      // Bank A decides not to proceed and rejects its request
      await expect(invoiceRegistry.connect(bankA).rejectFinancing(1n))
        .to.emit(invoiceRegistry, "FinancingRejectedByBank")
        .withArgs(1n, key, bankA.address, 5_000_000n);

      let [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalReserved).to.equal(0n);
      expect(remainingCapacity).to.equal(8_000_000n);

      // Bank B can now successfully request and be approved for $60,000
      await invoiceRegistry.connect(bankB).requestFinancing(key, 6_000_000);
      await invoiceRegistry.connect(bankB).approveFinancing(2n);

      [inv, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.totalFinanced).to.equal(6_000_000n);
      expect(remainingCapacity).to.equal(2_000_000n);
    });
  });

  describe("5. approveFinancing & rejectFinancing Access and Validation", function () {
    const key = computeInvoiceKey({
      supplierId: "SECURITY-SUPPLIER",
      buyerId: "SECURITY-BUYER",
      amountCents: 5_000_000,
      currency: "USD",
      invoiceDate: "2026-11-26",
    });

    beforeEach(async function () {
      await invoiceRegistry.connect(bankA).registerInvoice(key, sampleDocHash, 5_000_000, 8000);
      await invoiceRegistry.connect(bankA).requestFinancing(key, 2_000_000); // Request ID #1
    });

    it("only requesting institution can approve", async function () {
      await expect(invoiceRegistry.connect(bankB).approveFinancing(1n))
        .to.be.revertedWithCustomError(invoiceRegistry, "NotRequestInstitution")
        .withArgs(1n, bankB.address);
    });

    it("only requesting institution can reject", async function () {
      await expect(invoiceRegistry.connect(bankB).rejectFinancing(1n))
        .to.be.revertedWithCustomError(invoiceRegistry, "NotRequestInstitution")
        .withArgs(1n, bankB.address);
    });

    it("cannot approve twice", async function () {
      await invoiceRegistry.connect(bankA).approveFinancing(1n);

      await expect(invoiceRegistry.connect(bankA).approveFinancing(1n))
        .to.be.revertedWithCustomError(invoiceRegistry, "RequestNotPending")
        .withArgs(1n);
    });

    it("cannot approve a bank-rejected request", async function () {
      await invoiceRegistry.connect(bankA).rejectFinancing(1n);

      await expect(invoiceRegistry.connect(bankA).approveFinancing(1n))
        .to.be.revertedWithCustomError(invoiceRegistry, "RequestNotPending")
        .withArgs(1n);
    });

    it("reverts if request does not exist", async function () {
      await expect(invoiceRegistry.connect(bankA).approveFinancing(999n))
        .to.be.revertedWithCustomError(invoiceRegistry, "RequestNotFound")
        .withArgs(999n);

      await expect(invoiceRegistry.connect(bankA).rejectFinancing(999n))
        .to.be.revertedWithCustomError(invoiceRegistry, "RequestNotFound")
        .withArgs(999n);
    });

    it("requestFinancing reverts if amount is zero or invoice does not exist", async function () {
      const nonExistentKey = ethers.keccak256(ethers.toUtf8Bytes("ghost"));
      await expect(
        invoiceRegistry.connect(bankA).requestFinancing(nonExistentKey, 1_000_000)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "InvoiceNotRegistered")
        .withArgs(nonExistentKey);

      await expect(
        invoiceRegistry.connect(bankA).requestFinancing(key, 0)
      ).to.be.revertedWithCustomError(invoiceRegistry, "InvalidAmount");
    });
  });

  describe("6. AI Duplicate Attempt Flagging", function () {
    const key = computeInvoiceKey({
      supplierId: "AI-ALERT-SUPPLIER",
      buyerId: "AI-ALERT-BUYER",
      amountCents: 5_000_000,
      currency: "USD",
      invoiceDate: "2026-11-26",
    });

    const duplicateDocHash = ethers.keccak256(ethers.toUtf8Bytes("Altered PDF Scan"));

    it("increments duplicateAttempts and emits DuplicateAttemptFlagged", async function () {
      await invoiceRegistry.connect(bankA).registerInvoice(key, sampleDocHash, 5_000_000, 8000);

      await expect(
        invoiceRegistry.connect(bankB).flagDuplicateAttempt(key, duplicateDocHash, 9600)
      )
        .to.emit(invoiceRegistry, "DuplicateAttemptFlagged")
        .withArgs(key, bankB.address, duplicateDocHash, 9600);

      const [inv] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv.duplicateAttempts).to.equal(1n);

      // Flag a second attempt
      await invoiceRegistry.connect(bankA).flagDuplicateAttempt(key, duplicateDocHash, 9850);
      const [inv2] = await invoiceRegistry.getInvoiceStatus(key);
      expect(inv2.duplicateAttempts).to.equal(2n);
    });

    it("reverts if invoice does not exist or caller is unauthorized", async function () {
      const ghostKey = ethers.keccak256(ethers.toUtf8Bytes("ghostKey"));
      await expect(
        invoiceRegistry.connect(bankA).flagDuplicateAttempt(ghostKey, duplicateDocHash, 9600)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "InvoiceNotRegistered")
        .withArgs(ghostKey);

      await expect(
        invoiceRegistry.connect(nonInstitution).flagDuplicateAttempt(key, duplicateDocHash, 9600)
      )
        .to.be.revertedWithCustomError(invoiceRegistry, "UnauthorizedInstitution")
        .withArgs(nonInstitution.address);
    });
  });

  describe("7. Fingerprint Helper & Test Vectors Verification", function () {
    it("verifies all vectors in shared/fingerprint-vectors.json", function () {
      const vectorsPath = path.join(__dirname, "../shared/fingerprint-vectors.json");
      expect(fs.existsSync(vectorsPath)).to.equal(true);

      const vectors = JSON.parse(fs.readFileSync(vectorsPath, "utf8"));
      expect(vectors.length).to.be.at.least(5);

      for (let i = 0; i < vectors.length; i++) {
        const { input, expectedKey } = vectors[i];
        const actualKey = computeInvoiceKey(input);
        expect(actualKey).to.equal(
          expectedKey,
          `Vector #${i + 1} failed: expected ${expectedKey}, got ${actualKey}`
        );
      }
    });

    it("proves two inputs differing only in whitespace and case produce identical keys", function () {
      const inputA = {
        supplierId: "  acme-corp  ",
        buyerId: "  globaL-retaiL  ",
        amountCents: 10000000,
        currency: "  usd  ",
        invoiceDate: "2026-11-26",
      };

      const inputB = {
        supplierId: "ACME-CORP",
        buyerId: "GLOBAL-RETAIL",
        amountCents: "10000000",
        currency: "USD",
        invoiceDate: "2026-11-26",
      };

      const keyA = computeInvoiceKey(inputA);
      const keyB = computeInvoiceKey(inputB);

      expect(keyA).to.equal(keyB);
    });

    it("proves invoice number does not affect fingerprint key", function () {
      const baseInput = {
        supplierId: "SUPPLIER-X",
        buyerId: "BUYER-Y",
        amountCents: 500000,
        currency: "USD",
        invoiceDate: "2026-05-15",
      };

      const keyOriginal = computeInvoiceKey(baseInput);

      // Re-uploaded invoice with different invoice number passed in object (ignored)
      const keyReupload = computeInvoiceKey({
        ...baseInput,
        invoiceNumber: "INV-99999",
      });

      expect(keyOriginal).to.equal(keyReupload);
    });

    it("throws error on missing or invalid fields", function () {
      expect(() =>
        computeInvoiceKey({
          supplierId: "",
          buyerId: "BUYER",
          amountCents: 100,
          currency: "USD",
          invoiceDate: "2026-01-01",
        })
      ).to.throw("Missing required fields");

      expect(() =>
        computeInvoiceKey({
          supplierId: "SUPPLIER",
          buyerId: "BUYER",
          amountCents: 100,
          currency: "USD",
          invoiceDate: "26-11-2026",
        })
      ).to.throw("Invalid invoiceDate format");

      expect(() =>
        computeInvoiceKey({
          supplierId: "SUPPLIER",
          buyerId: "BUYER",
          amountCents: -500,
          currency: "USD",
          invoiceDate: "2026-11-26",
        })
      ).to.throw("amountCents cannot be negative");
    });
  });
});
