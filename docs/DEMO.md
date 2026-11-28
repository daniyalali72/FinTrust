# FinTrust — 3-Minute Live Demo Script & Judge Q&A

> **SYNTHETIC DEMO DATA — Avalanche Fuji Testnet Prototype**
> All invoices shown in this demo are synthetic PDFs labeled `SYNTHETIC DEMO DATA - NOT A REAL INVOICE`. Risk scores and similarity values come from configurable rule-based heuristics, not a validated fraud model.

---

## Pre-Demo Setup (Before Walking on Stage)

1. Start the FastAPI backend from the project root:
   ```cmd
   backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
   ```
2. Start the React frontend from `frontend\`:
   ```cmd
   cd frontend
   npm run dev
   ```
3. Open **http://localhost:5173** and confirm the header shows **Backend: Online** (green dot) and the deployed Fuji contract link (`0xB2f43AA68c9933bBA80d2132d3db5bb0e7994F85`).
4. Have a fresh set of synthetic PDFs ready (generated with `backend\scripts\generate_synthetic_invoices.py`, optionally with a `supplier_id_suffix` if reusing the same Fuji contract).

---

## 3-Minute Demo Script (Timed Beats)

### 0:00 – 0:25 | The Problem & Role Setup
- **Say:** *"Trade-finance banks often finance the same supplier invoice twice—either from an identical PDF or a slightly edited copy—because banks don't share private invoice databases. FinTrust coordinates financing limits on Avalanche Fuji without putting private invoice details on-chain."*
- **Click:** Point to the **Role Selector** (`Demo role selector - not authentication`) and select **Bank A**.

### 0:25 – 0:55 | Beat 1: Upload & Register Original Invoice ($100,000)
- **Click:** Choose `01_original_INV-001.pdf` → click **Upload PDF** → click **Analyze (with Fuji Check)**.
- **Show:** Extracted fields (`SUP-001`, `BUY-001`, `$100,000.00`, `2026-11-20`), canonical `invoice_key`, and risk assessment.
- **Click:** Click **Register (80% adv)** (as Bank A). Wait for confirmation on Fuji.
- **Show:** Result card (`CONFIRMED`, Snowscan explorer link, `Max Financeable: $80,000.00`).

### 0:55 – 1:25 | Beat 2: Bank A Requests & Approves $40,000
- **Click:** Enter `40000` in **Amount ($)** → click **Request Financing** → wait for `CONFIRMED` (`Request ID` auto-fills).
- **Click:** Click **Approve** → wait for `CONFIRMED`.
- **Show:** On-Chain Status panel now displays **Total Financed: `$40,000.00`** and **Remaining Capacity: `$40,000.00`**.

### 1:25 – 1:55 | Beat 3: Bank B Catches Changed Invoice Number (`INV-999`)
- **Click:** Switch role to **Bank B**. Upload `03_modified_number_INV-999.pdf` → click **Analyze (with Fuji Check)**.
- **Show:** Risk badge **HIGH**, duplicate type **`SAME_FINGERPRINT`** (`100.0%` similarity), and **Differences** showing `invoice_number: INV-999 vs INV-001` (because invoice number is excluded from the canonical `keccak256` key). Notice the UI displays **"Using original invoice key (matched duplicate)"**.
- **Click:** Click **Flag Duplicate** → wait for `CONFIRMED` (`Duplicate Attempts: 1`).

### 1:55 – 2:20 | Beat 4: Bank B Catches Modified Amount & Date (`$99,500`, `+1 day`)
- **Click:** Upload `04_modified_amount_date.pdf` → click **Analyze (with Fuji Check)**.
- **Show:** Duplicate type **`SIMILAR`** (`95.5%` similarity), matching fields, and differences (`total_amount`, `invoice_date`, `invoice_number`). Again, the UI selects the original `matched_invoice_key`.
- **Click:** Click **Flag Duplicate** → wait for `CONFIRMED` (`Duplicate Attempts: 2`).

### 2:20 – 2:50 | Beat 5: Contract Enforces Limit on $50,000, Allows $30,000
- **Click:** Enter `50000` in **Amount ($)** → click **Request Financing** (as Bank B).
- **Show:** Prominent red result card: **`CONFIRMED`** transaction with **`REJECTED_BY_CONTRACT`** and **`LIMIT_EXCEEDED`** (plus clickable Snowscan link). The contract refused to reserve $50,000 because only $40,000 remained.
- **Click:** Enter `30000` → click **Request Financing** → wait for `CONFIRMED` → click **Approve** → wait for `CONFIRMED`.

### 2:50 – 3:00 | Final State & Audit Trail
- **Show:** On-Chain Status panel:
  - **Total Financed:** `$70,000.00`
  - **Remaining Capacity:** `$10,000.00`
  - **Duplicate Attempts:** `2`
  - **Financing History:** `APPROVED`, `REJECTED_BY_CONTRACT (LIMIT_EXCEEDED)`, `APPROVED` in order.
- **Show:** Recent Transactions table with Snowscan links.

---

## 5 Hard Judge Questions & Honest Answers

### 1. Why use a blockchain instead of a central database?
A central database requires all competing banks to trust a single operator with write control, uptime, and audit integrity. With a smart contract, no single bank can silently overwrite a financing limit, delete a rejected over-financing attempt, or alter historical reservations. Even if one bank's off-chain system is compromised or misconfigured, the contract enforces `totalFinanced + totalReserved + amount <= maxFinanceable` uniformly for every participant.

### 2. How would banks actually adopt this?
Adoption is the hardest part of any consortium system—not the code. In production, banks would not join a public testnet; a trade-finance consortium or central clearinghouse would need to govern onboarding, KYC/KYB, and key custody (for example on a permissioned Avalanche L1). Our prototype proves the technical coordination mechanism (shared capacity reservation + off-chain document matching), while leaving consortium governance and legal agreements as the real-world adoption step.

### 3. What about invoice privacy? Are you putting sensitive commercial data on-chain?
No sensitive PDF text, buyer/supplier names, line items, or tax IDs go on-chain. Only the `keccak256` canonical `invoiceKey`, the document's `bytes32` hash, integer-cent amounts, and institution wallet addresses are stored in `InvoiceRegistry.sol`. However, on a public EVM chain, transaction graphs and amounts are still visible to observers—which is why a production deployment should run on a **permissioned Avalanche L1** restricted to authorized institutions.

### 4. How accurate is the AI duplicate detection?
To be completely transparent: there is **no trained ML model** and **no validated accuracy/precision/recall metric** yet. The engine uses deterministic, configurable heuristics in `backend/app/services/risk_config.py` (exact SHA-256, `keccak256` canonical fingerprinting, RapidFuzz `token_set_ratio`, weighted field differences, and rule-based anomaly checks) tested only on synthetic PDFs. It is designed to surface explainable evidence (`matching_fields`, `differences`, `explanation`) so a **human bank officer** makes the final approval decision—AI never moves funds.

### 5. Why Avalanche?
Avalanche gives us fast finality (our live Fuji transactions confirmed within seconds), EVM/Solidity compatibility (`InvoiceRegistry.sol` with standard Hardhat + `web3.py` tooling), and a clear production path: moving from the public **Avalanche Fuji C-Chain** prototype to a **permissioned Avalanche L1** where only authorized financial institutions can validate or read transactions.
