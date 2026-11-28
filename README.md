# FinTrust — Stage 1: Shared Invoice-Financing Registry

A tamper-proof, multi-bank invoice financing registry deployed on **Avalanche Fuji (C-Chain, Chain ID 43113)**. FinTrust enables financial institutions to prevent double-financing fraud across institutions while preserving document privacy through Keccak-256 canonical hashing and real-time on-chain reservation enforcement.

---

## 1. How the Contract Enforces the Limit

In invoice financing (factoring), a major fraud vector occurs when a supplier pledges the same invoice to multiple banks simultaneously before any single bank can register the lien. FinTrust solves this using a shared smart contract registry with an atomic **two-phase capacity reservation mechanism**:

1. **Canonical Document Fingerprinting**:
   - The invoice number is intentionally omitted from the canonical fingerprint. Off-chain, the helper hashes `SUPPLIER_ID | BUYER_ID | AMOUNT_CENTS | CURRENCY | INVOICE_DATE`. If a supplier alters the invoice number and re-submits to Bank B, the hash maps to the exact same on-chain record.
2. **Authorized Institution Access**:
   - Only institutions vetted and authorized by the registry owner can submit invoices or request financing.
3. **Advance Rate & Maximum Financeable Amount**:
   - When an invoice is registered (e.g., $100,000.00 with an 80.00% advance rate), the contract calculates and locks `maxFinanceable` ($80,000.00).
4. **Capacity Enforcement Rule**:
   - Total committed financing (`totalFinanced`) plus active reservations (`totalReserved`) plus the incoming request amount cannot exceed `maxFinanceable`:
     $$\text{totalFinanced} + \text{totalReserved} + \text{requestedAmount} \le \text{maxFinanceable}$$
5. **Auditable On-Chain Rejection**:
   - If a bank requests an amount that would breach the maximum limit (or if the invoice is already `FULLY_FINANCED`), **the transaction does NOT revert**. Instead, the contract records the request with status `REJECTED_BY_CONTRACT` and logs a `FinancingRejected` event with the reason (`LIMIT_EXCEEDED` or `INVOICE_FULLY_FINANCED`). This provides a legally auditable on-chain proof of attempted double-financing.
6. **Two-Phase Reservation & Release**:
   - When a valid request is submitted, it enters `PENDING` status, and `amount` is added to `totalReserved`. This locks that capacity against race conditions from other institutions.
   - When the requesting bank calls `approveFinancing`, `amount` moves from `totalReserved` to `totalFinanced`.
   - If the bank rejects or cancels via `rejectFinancing`, `amount` is subtracted from `totalReserved`, instantly freeing capacity for other institutions.

---

## 2. Project Architecture & Directory Structure

```
fin_trust/
├── .env.example                     # Template for environment variables (RPC, keys, explorer)
├── .gitignore                        # Standard exclusions (.env, node_modules, cache, artifacts)
├── package.json                     # Scripts & dependencies (Hardhat, Toolbox, OpenZeppelin)
├── hardhat.config.js                # Hardhat configuration (Fuji chainId 43113, evmVersion: paris)
├── contracts/
│   └── InvoiceRegistry.sol          # Core smart contract
├── lib/
│   └── fingerprint.js               # Canonical fingerprint computation module
├── shared/
│   ├── fingerprint-vectors.json     # Test vectors for cross-language validation (e.g. Python backend)
│   └── InvoiceRegistry.abi.json     # Contract ABI copied during deployment
├── test/
│   └── InvoiceRegistry.test.js      # Comprehensive automated test suite
├── scripts/
│   ├── deploy.js                    # Deployment script (deploys contract & authorizes Bank A & Bank B)
│   ├── demo-scenario.js             # Live multi-bank demo script on Fuji / local
│   └── generate-vectors.js          # Generator script for test vectors
└── deployments/
    └── fuji.json                    # Generated deployment metadata (addresses, tx hashes, timestamps)
```

---

## 3. Installation & Setup

### Prerequisites
- **Node.js**: v18.x or later (tested on v24)
- **npm**: v9.x or later

### Step 1: Install Dependencies
```bash
npm install
```

### Step 2: Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Open `.env` and fill in the values:
```env
# Network RPC
FUJI_RPC_URL=https://api.avax-test.network/ext/bc/C/rpc

# Snowscan Testnet Explorer URL
EXPLORER_BASE_URL=https://testnet.snowscan.xyz

# Private Keys (64 hex characters, with or without 0x prefix)
DEPLOYER_PRIVATE_KEY=your_deployer_private_key_here
BANK_A_PRIVATE_KEY=your_bank_a_private_key_here
BANK_B_PRIVATE_KEY=your_bank_b_private_key_here
```
> [!CAUTION]
> Never commit `.env` or reveal real private keys. Keep keys private and only use testnet accounts.

---

## 4. Getting Test AVAX from Avalanche Faucet

To deploy to Avalanche Fuji and run the live demo, you need testnet AVAX on three wallets:
1. **Deployer Wallet**: deploys the registry and authorizes institutions.
2. **Bank A Wallet**: registers invoices, requests financing, and approves loans.
3. **Bank B Wallet**: flags suspicious duplicates, submits requests (triggers contract rejection & valid approval).

### Faucet Instructions:
1. Visit the official Avalanche Faucet: **[https://core.app/tools/testnet-faucet/](https://core.app/tools/testnet-faucet/)**
2. Select **Avalanche (C-Chain Fuji)**.
3. Paste each wallet address and request testnet AVAX (~2 AVAX per wallet is more than enough for contract deployment and dozens of transactions).

---

## 5. Compiling and Testing

### Compile Smart Contracts
```bash
npm run compile
```

### Run Full Test Suite
```bash
npm test
```
The test suite validates:
- Institutional authorization, revocation, and role security.
- Invoice registration and accurate basis-point limit calculations.
- The **Main Multi-Bank Scenario**: Bank A gets approved for $40k; Bank B requests $50k (rejected on-chain with `LIMIT_EXCEEDED`); Bank B requests $30k (approved); Bank A fills the remaining $10k to `FULLY_FINANCED`; subsequent requests are rejected on-chain with `INVOICE_FULLY_FINANCED`.
- Concurrency and race condition safety via reservations.
- Approval/rejection access rules and defense-in-depth checks.
- Off-chain AI duplicate attempt flagging.
- Fingerprint canonicalization rules and verification against `shared/fingerprint-vectors.json`.

---

## 6. Deploying to Avalanche Fuji

Deploy `InvoiceRegistry` and automatically authorize Bank A (`BANK-A`) and Bank B (`BANK-B`):
```bash
npm run deploy:fuji
```

### What this script does:
1. Connects with `DEPLOYER_PRIVATE_KEY` on Avalanche Fuji (chainId `43113`).
2. Deploys `InvoiceRegistry.sol`.
3. Calls `authorizeInstitution` for Bank A (`BANK-A`) and Bank B (`BANK-B`).
4. Generates `deployments/fuji.json` containing:
   ```json
   {
     "network": "fuji",
     "chainId": 43113,
     "contractAddress": "0x...",
     "deployer": "0x...",
     "bankA": "0x...",
     "bankB": "0x...",
     "deployedAt": "2026-11-26T..."
   }
   ```
5. Copies contract ABI to `shared/InvoiceRegistry.abi.json`.
6. Prints the Snowscan Explorer link for the deployed contract.

---

## 7. Running the Live Demo Scenario

Once deployed, run the live multi-bank transaction demo:
```bash
npm run demo:fuji
```

### Script Execution Flow:
1. **Registers an Invoice** with a collision-free key as Bank A ($100,000 value, 80% advance rate = $80,000 max capacity).
2. **Bank A requests $40,000** and approves it.
3. **Bank B flags duplicate attempt** simulating off-chain AI document analysis (similarity: 96.00%).
4. **Bank B requests $50,000**: Exceeds remaining $40,000 capacity. The contract registers an on-chain rejection with `REJECTED_BY_CONTRACT` and `LIMIT_EXCEEDED` without reverting.
5. **Bank B requests $30,000**: Fits within remaining capacity. Status is `PENDING`.
6. **Bank B approves request**: Total financed reaches $70,000.
7. **Final Audit State**: Prints complete on-chain financing history and remaining capacity.

Every step prints the transaction hash and a clickable Snowscan testnet explorer link.

---

## 8. Local Development & Testing

To test deployment and scripts locally without using Fuji testnet AVAX:

```bash
# Terminal 1: Start local Hardhat node
npm run node:local

# Terminal 2: Deploy locally
npm run deploy:local

# Terminal 2: Run demo scenario locally
npx hardhat run scripts/demo-scenario.js --network localhost
```

---

## 9. Output Files and Artifacts

| Path | Purpose |
| :--- | :--- |
| `contracts/InvoiceRegistry.sol` | Core Solidity smart contract. |
| `lib/fingerprint.js` | Shared canonical invoice fingerprint generator. |
| `shared/fingerprint-vectors.json` | 5+ test vectors for cross-language validation with Python backend. |
| `shared/InvoiceRegistry.abi.json` | Contract ABI for frontends and Python backend integration. |
| `deployments/fuji.json` | Deployment manifest with address and network details. |
| `test/InvoiceRegistry.test.js` | Comprehensive Hardhat Chai test suite. |
