# FinTrust

**Shared invoice-financing registry and explainable duplicate-detection prototype on Avalanche Fuji.**

> **SYNTHETIC DEMO DATA, TESTNET PROTOTYPE**
> All invoices, suppliers, buyers, and financing scenarios in this repository are synthetic demo data. Risk scores and similarity values are computed by configurable rule-based heuristics—not a trained or validated fraud model. Deployed on **Avalanche Fuji Testnet** only; do not use with real funds or real customer documents.

**Track:** Payments & Fintech

---

## 1. The Problem

In trade finance, a supplier can submit the same invoice—or a slightly altered copy—to multiple banks to obtain excess financing. For example, suppose a **$100,000.00** invoice has an **80%** maximum advance rate (**$80,000.00** financeable limit):
1. Bank A finances **$40,000.00** against the invoice.
2. The supplier edits the invoice number (or slightly changes the amount/date) and asks Bank B for **$50,000.00**.
3. Without a shared registry, Bank B has no visibility into Bank A's financing, allowing **$90,000.00** total against an **$80,000.00** limit.

---

## 2. The Solution (Three-Layer Detection + On-Chain Limit Enforcement)

FinTrust combines off-chain document analysis with an on-chain capacity registry:

1. **Layer 1 — Exact File Hash (`SHA-256`):** Catches byte-identical PDF resubmissions (`EXACT_FILE`).
2. **Layer 2 — Canonical Invoice Fingerprint (`keccak256`):** Hashes `supplierId | buyerId | amountCents | currency | invoiceDate`—deliberately **excluding the invoice number**—so changing `INV-001` to `INV-999` still maps to the exact same canonical `invoiceKey` (`SAME_FINGERPRINT`).
3. **Layer 3 — Explainable Heuristic Similarity & Anomaly Engine:** Uses **RapidFuzz** (`token_set_ratio`) and weighted field comparisons (`supplier_id`, `supplier_name`, `buyer_id`, `buyer_name`, `total_amount`, `invoice_date`, `description`) plus rule-based anomaly checks (`DUE_BEFORE_INVOICE_DATE`, `TAX_INCONSISTENT`, `AMOUNT_ANOMALY`, `RAPID_SUBMISSIONS`, `REPEATED_SUPPLIER_BUYER_PAIR`, `INVOICE_NUMBER_SEQUENCE`) to flag modified copies (`SIMILAR`) and surface plain-English evidence.

**Human-in-the-loop boundary:** The heuristic engine **never moves funds**. A human bank officer makes the financing decision, and the smart contract enforces the shared financing limit.

---

## 3. Architecture & Demo Flow

### Architecture

```mermaid
flowchart TD
    UI["React + Vite + Tailwind UI (localhost:5173)"] -->|REST / JSON| API["FastAPI Backend (localhost:8000)"]
    API -->|"PyMuPDF + RapidFuzz + Heuristics"| DB[("SQLite (backend/app/database.db)")]
    API -->|"web3.py 8 (Signed Bank Tx & View Calls)"| RPC["Avalanche Fuji C-Chain (Chain ID 43113)"]
    RPC --> SC["InvoiceRegistry.sol (0xB2f4...9F85)"]
```

### Demo Flow Sequence

```mermaid
sequenceDiagram
    participant Officer as "Bank Officer (Demo UI)"
    participant API as "FastAPI Backend"
    participant Chain as "InvoiceRegistry (Fuji)"

    Officer->>API: "1. Upload 01_original_INV-001.pdf + Analyze"
    API-->>Officer: "Canonical invoiceKey + Risk Assessment"
    Officer->>API: "2. Register ($100,000, 80% adv) as BANK_A"
    API->>Chain: "registerInvoice(...) -> maxFinanceable = $80,000"
    Officer->>API: "3. Request & Approve $40,000 as BANK_A"
    API->>Chain: "requestFinancing + approveFinancing -> financed $40,000"
    Officer->>API: "4. Upload 03 (INV-999) + 04 ($99,500) + Analyze"
    API-->>Officer: "SAME_FINGERPRINT (1.0) & SIMILAR (0.955) -> matched_invoice_key"
    Officer->>API: "5. Flag duplicates as BANK_B"
    API->>Chain: "flagDuplicateAttempt(...) x2 -> duplicateAttempts = 2"
    Officer->>API: "6. Request $50,000 as BANK_B"
    API->>Chain: "requestFinancing($50,000) -> REJECTED_BY_CONTRACT (LIMIT_EXCEEDED)"
    Officer->>API: "7. Request & Approve $30,000 as BANK_B"
    API->>Chain: "requestFinancing + approveFinancing -> financed $70,000, remaining $10,000"
```

---

## 4. Deployed Smart Contract (Avalanche Fuji)

- **Network:** Avalanche Fuji C-Chain (`chainId: 43113`)
- **Contract Address:** `0xB2f43AA68c9933bBA80d2132d3db5bb0e7994F85`
- **Explorer:** https://testnet.snowscan.xyz/address/0xB2f43AA68c9933bBA80d2132d3db5bb0e7994F85
- **Source:** [`contracts/InvoiceRegistry.sol`](contracts/InvoiceRegistry.sol) | **Manifest:** [`deployments/fuji.json`](deployments/fuji.json)

### Contract Rules
- **Authorized Institutions Only:** Only wallets authorized by the contract owner (`onlyAuthorizedInstitution`) can register invoices, request/approve/reject financing, or flag duplicates.
- **Reservation & Capacity Check:** `requestFinancing` checks `totalFinanced + totalReserved + amount <= maxFinanceable`. If valid, `amount` is added to `totalReserved` while `PENDING` so concurrent requests cannot race past the limit.
- **On-Chain Audit of Rejections:** If `totalFinanced + totalReserved + amount > maxFinanceable`, the transaction **does not revert**—it succeeds and records a `FinancingRequest` with `status = REJECTED_BY_CONTRACT` and `reason = LIMIT_EXCEEDED` (or `INVOICE_FULLY_FINANCED`), emitting `FinancingRejected`.
- **Approval / Rejection:** Only the requesting institution can call `approveFinancing` (moves `amount` from `totalReserved` to `totalFinanced`) or `rejectFinancing` (releases `totalReserved`).

---

## 5. Live Fuji Run Transactions (`demo_runs/20261128_040525`)

All transactions below were executed on Avalanche Fuji against canonical invoice key `0x656c0c40942a981500f6420c8f4ef56886728b5ed30674ea30268263df32ec09` (recorded in [`demo_runs/20261128_040525/report.json`](demo_runs/20261128_040525/report.json)):

| Step | Action | Bank | Outcome | Block | Transaction Hash | Explorer |
|---|---|---|---|---:|---|---|
| 3 | `REGISTER` | `BANK_A` | `CONFIRMED` | 61747271 | `0x36ab638679583bbf44ffa282b08bcaafe0550364194bf72c1031757c57f54d04` | [Snowscan](https://testnet.snowscan.xyz/tx/0x36ab638679583bbf44ffa282b08bcaafe0550364194bf72c1031757c57f54d04) |
| 4a | `REQUEST_40K` | `BANK_A` | `CONFIRMED` (`PENDING`, req #4) | 61747276 | `0x814672e86d2df96f5028aad5c5770f652db47e584ed3fe392440fef708dc2d8b` | [Snowscan](https://testnet.snowscan.xyz/tx/0x814672e86d2df96f5028aad5c5770f652db47e584ed3fe392440fef708dc2d8b) |
| 4b | `APPROVE_40K` | `BANK_A` | `CONFIRMED` (req #4) | 61747278 | `0xff7b592dfb99bbc8e8ddea9c6e54d8f4eabe2d8772bce4075ab0edcbc9b50849` | [Snowscan](https://testnet.snowscan.xyz/tx/0xff7b592dfb99bbc8e8ddea9c6e54d8f4eabe2d8772bce4075ab0edcbc9b50849) |
| 5 | `FLAG_DUPLICATE_03` | `BANK_B` | `CONFIRMED` (dup #1) | 61747281 | `0x53fd0105215b6a802266779521788594f22dddb4ab6efe67c14152d91ac7ef4e` | [Snowscan](https://testnet.snowscan.xyz/tx/0x53fd0105215b6a802266779521788594f22dddb4ab6efe67c14152d91ac7ef4e) |
| 6 | `FLAG_DUPLICATE_04` | `BANK_B` | `CONFIRMED` (dup #2) | 61747284 | `0x2826b6377ccd212447c5ad88692cf1f8b3194dc341ea76dd33b4a6e5aff07736` | [Snowscan](https://testnet.snowscan.xyz/tx/0x2826b6377ccd212447c5ad88692cf1f8b3194dc341ea76dd33b4a6e5aff07736) |
| 7 | `REQUEST_50K` | `BANK_B` | `CONFIRMED` (`REJECTED_BY_CONTRACT` / `LIMIT_EXCEEDED`, req #5) | 61747285 | `0x6a0b3f335ebbe52986c5ae90c24a4358feca66395f41b06599306ae9ad7db229` | [Snowscan](https://testnet.snowscan.xyz/tx/0x6a0b3f335ebbe52986c5ae90c24a4358feca66395f41b06599306ae9ad7db229) |
| 8a | `REQUEST_30K` | `BANK_B` | `CONFIRMED` (`PENDING`, req #6) | 61747288 | `0xc32f3a3190b12d84f00b47d7fdcd29389676244a09668999e9fdc7ee05994f4a` | [Snowscan](https://testnet.snowscan.xyz/tx/0xc32f3a3190b12d84f00b47d7fdcd29389676244a09668999e9fdc7ee05994f4a) |
| 8b | `APPROVE_30K` | `BANK_B` | `CONFIRMED` (req #6) | 61747293 | `0x5ab79fcabc35295e36ff59c9197f0a5aea88bd8914035a9208c0506fa576f263` | [Snowscan](https://testnet.snowscan.xyz/tx/0x5ab79fcabc35295e36ff59c9197f0a5aea88bd8914035a9208c0506fa576f263) |

**Verified Final On-Chain State:**
- **Total Financed:** `$70,000.00` (`7000000` cents)
- **Remaining Capacity:** `$10,000.00` (`1000000` cents)
- **Duplicate Attempts:** `2`
- **History Statuses:** `["APPROVED", "REJECTED_BY_CONTRACT", "APPROVED"]`

---

## 6. Honest Analysis Results (from `demo_runs/20261128_040525/report.json`)

| Uploaded Synthetic File | Risk Score | Risk Level | Duplicate Type | Similarity | Notes from Run |
|---|---:|---|---|---:|---|
| `01_original_INV-001.pdf` | 40 | `MEDIUM` | `SIMILAR` | `0.85` | Matched earlier DB doc #1 (`SUP-001` vs `SUP-001-ZAT6` because `supplier_id` differed) |
| `03_modified_number_INV-999.pdf` | 65 | `HIGH` | `SAME_FINGERPRINT` | `1.0` | Matched doc #6; `invoice_number` (`INV-999` vs `INV-001`) + `INVOICE_NUMBER_SEQUENCE` (+5 pts) |
| `04_modified_amount_date.pdf` | 59 | `MEDIUM` | `SIMILAR` | `0.955` | Matched doc #6; `total_amount` (`9950000` vs `10000000`), `invoice_date`, `invoice_number` + `INVOICE_NUMBER_SEQUENCE` (+5 pts) |

> **Important:** All risk scores and similarity values are computed by configurable heuristics in [`backend/app/services/risk_config.py`](backend/app/services/risk_config.py) on synthetic data—they are **not** calibrated or validated fraud probabilities.

---

## 7. Honest Limitations

- **Not a new concept:** Shared trade-finance registries already exist in industry; this is a hackathon prototype, not a claim of being the "first" or "novel".
- **Heuristic rules only:** No trained ML model and no validated accuracy/precision/recall metrics.
- **Text-layer PDFs only:** Uses PyMuPDF text extraction; no OCR for scanned images.
- **Demo-only role selector:** The UI role dropdown (`Supplier`, `Bank A`, `Bank B`, `Admin`) is a demo selector, **not** authentication or authorization.
- **Two demo banks on testnet:** Configured for `BANK_A` and `BANK_B` on Avalanche Fuji C-Chain; only hashes and integer-cent amounts go on-chain.
- **Production path:** A real deployment would run on a **permissioned Avalanche L1** with proper institution authentication, KMS/HSM key custody, and OCR/ERP ingestion.

---

## 8. Tech Stack & Windows Setup

- **Smart Contracts:** Hardhat `2.22.2`, Solidity `^0.8.24`, `@openzeppelin/contracts` `5.0.2`, `ethers` `6.13.0`, `@nomicfoundation/hardhat-toolbox` `5.0.0`
- **Backend:** FastAPI, Uvicorn, SQLAlchemy, SQLite, `web3` (v8), `PyMuPDF`, `RapidFuzz`, `python-multipart`, `pydantic-settings`, `httpx`, `pytest`
- **Frontend:** React `19`, Vite `6`, Tailwind CSS `4` (`@tailwindcss/vite`)

### Environment Setup (`.env`)
Copy `.env.example` to `.env` in the project root:
```cmd
copy .env.example .env
```
Variables in `.env.example`: `FUJI_RPC_URL`, `EXPLORER_BASE_URL`, `DEPLOYER_PRIVATE_KEY`, `BANK_A_PRIVATE_KEY`, `BANK_B_PRIVATE_KEY`.
> **Security warning:** **Never** commit `.env` or share private keys. Use dedicated testnet keys only.

### Run & Test Commands (Windows `cmd`)

**1. Smart Contract Tests (Hardhat):**
```cmd
npm install
npx hardhat test
```
Verified result: **26 passing**.

**2. Backend Setup, Tests & Server:**
```cmd
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m pytest backend\tests backend\app\tests -v
backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```
Verified result: **67 passed**.

**3. Frontend Setup & Dev Server:**
```cmd
cd frontend
copy .env.example .env
npm install
npm run dev
```
Open **http://localhost:5173**.

---

## 9. Roadmap

| Built (Hackathon Prototype) | Next (Production Path) |
|---|---|
| `InvoiceRegistry.sol` deployed on Avalanche Fuji (`chainId 43113`) | Deploy on a permissioned **Avalanche L1** for bank consortium privacy |
| PyMuPDF text-layer extraction + canonical `keccak256` fingerprinting | Add OCR pipeline and ERP/e-invoicing integrations |
| Configurable RapidFuzz + rule-based anomaly engine (`risk_config.py`) | Calibrate thresholds and evaluate on real labeled trade-finance data |
| FastAPI confirmed-write + read-only dashboard/registry APIs | Replace demo role selector with OAuth2/mTLS + HSM/KMS signing |
| Single-page React + Tailwind demo UI & automated live Fuji runner | Multi-tenant bank portals and automated settlement webhooks |
