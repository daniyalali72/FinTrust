"""
Stage 3C-3: LIVE end-to-end demo runner against the running FinTrust FastAPI server
and the deployed InvoiceRegistry contract on Avalanche Fuji.

WARNING: With --confirm-live, this script sends REAL transactions that spend test
AVAX and create permanent on-chain state. It refuses to run without --confirm-live.
It NEVER reads, prints, or logs private keys.

Usage:
  backend\.venv\Scripts\python.exe backend\scripts\run_live_demo.py --confirm-live [--base-url http://127.0.0.1:8000]
"""
import argparse
import datetime as dt
import json
import os
import random
import string
import sys
from pathlib import Path
from typing import Any, Optional

import httpx
from web3 import Web3

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.scripts.generate_synthetic_invoices import generate_all

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_FUJI_RPC = os.getenv("FUJI_RPC_URL", "https://api.avax-test.network/ext/bc/C/rpc")
MIN_BANK_AVAX = 0.05
WRITE_TIMEOUT_SECONDS = 90.0
READ_TIMEOUT_SECONDS = 20.0

REQUEST_STATUS_NAMES = {
    0: "PENDING",
    1: "APPROVED",
    2: "REJECTED_BY_CONTRACT",
    3: "REJECTED_BY_BANK",
}


# ---------------------------------------------------------------------------
# Pure helper functions (unit-tested without network or blockchain)
# ---------------------------------------------------------------------------

def similarity_to_bps(similarity: Optional[float]) -> int:
    """Convert a 0.0..1.0 similarity float into integer basis points (0..10000)."""
    if similarity is None:
        raise ValueError("Cannot convert None similarity to bps")
    bps = round(float(similarity) * 10000)
    return max(0, min(10000, bps))


def verify_final_state(
    invoice_data: dict[str, Any],
    capacity_data: dict[str, Any],
    history_data: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Evaluate final on-chain assertions. Returns list of {name, passed, expected, actual}."""
    total_financed = int(invoice_data.get("totalFinanced", -1))
    remaining_cap = int(capacity_data.get("remainingCapacity", -1))
    dup_attempts = int(capacity_data.get("duplicateAttempts", -1))

    raw_statuses = [item.get("status") for item in history_data]
    norm_statuses = [
        REQUEST_STATUS_NAMES.get(s, str(s)) if isinstance(s, int) else str(s)
        for s in raw_statuses
    ]
    expected_statuses = ["APPROVED", "REJECTED_BY_CONTRACT", "APPROVED"]

    return [
        {
            "name": "totalFinanced == 7000000 cents",
            "passed": total_financed == 7_000_000,
            "expected": 7_000_000,
            "actual": total_financed,
        },
        {
            "name": "remainingCapacity == 1000000 cents",
            "passed": remaining_cap == 1_000_000,
            "expected": 1_000_000,
            "actual": remaining_cap,
        },
        {
            "name": "duplicateAttempts == 2",
            "passed": dup_attempts == 2,
            "expected": 2,
            "actual": dup_attempts,
        },
        {
            "name": "history statuses == [APPROVED, REJECTED_BY_CONTRACT, APPROVED]",
            "passed": norm_statuses == expected_statuses,
            "expected": expected_statuses,
            "actual": norm_statuses,
        },
    ]


def build_markdown_report(
    run_id: str,
    invoice_key: str,
    actions: list[dict[str, Any]],
    analyses: list[dict[str, Any]],
    assertions: list[dict[str, Any]],
) -> str:
    """Render a concise Markdown report for the live demo run."""
    lines = [
        f"# FinTrust Live Demo Report — `{run_id}`",
        "",
        f"- **Canonical Invoice Key:** `{invoice_key}`",
        "- **Note:** All data is **SYNTHETIC DEMO DATA**. Similarity values and risk scores are computed by the **heuristic rule-based engine**, not a validated fraud model.",
        "",
        "## On-Chain Actions",
        "",
        "| Step | Action | Bank | Status | Block | Tx Hash | Explorer |",
        "|---|---|---|---|---:|---|---|",
    ]
    for a in actions:
        tx_hash = a.get("tx_hash", "")
        url = a.get("explorer_url", "")
        link = f"[View]({url})" if url else ""
        lines.append(
            f"| {a.get('step', '')} | {a.get('action', '')} | {a.get('bank', '')} | "
            f"{a.get('status', '')} | {a.get('block_number', '')} | `{tx_hash}` | {link} |"
        )

    lines.extend([
        "",
        "## Off-Chain Document Analysis",
        "",
        "| File | Risk Score | Risk Level | Duplicate Type | Similarity |",
        "|---|---:|---|---|---:|",
    ])
    for an in analyses:
        sim = an.get("duplicate_similarity")
        sim_str = f"{sim:.6f}" if sim is not None else "N/A"
        lines.append(
            f"| {an.get('filename', '')} | {an.get('risk_score', '')} | "
            f"{an.get('risk_level', '')} | {an.get('duplicate_type', '')} | {sim_str} |"
        )

    lines.extend([
        "",
        "## Final On-Chain Assertions",
        "",
        "| Assertion | Result | Expected | Actual |",
        "|---|---|---|---|",
    ])
    for chk in assertions:
        badge = "PASS" if chk["passed"] else "FAIL"
        lines.append(
            f"| {chk['name']} | **{badge}** | `{chk['expected']}` | `{chk['actual']}` |"
        )
    lines.append("")
    return "\n".join(lines)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "FinTrust Stage 3C-3 LIVE Fuji end-to-end demo runner. "
            "Sends REAL transactions spending test AVAX and creating permanent on-chain state."
        )
    )
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="Required safety flag confirming you intend to send real Fuji transactions.",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"Running FinTrust backend base URL (default: {DEFAULT_BASE_URL})",
    )
    args = parser.parse_args(argv)
    if not args.confirm_live:
        parser.error(
            "REFUSED: --confirm-live is required because this script sends REAL "
            "Avalanche Fuji transactions that spend test AVAX and create permanent on-chain state."
        )
    return args


# ---------------------------------------------------------------------------
# Live execution helpers
# ---------------------------------------------------------------------------

class DemoAbort(RuntimeError):
    """Raised when a live step fails cleanly."""


def _print_header(step_num: int, title: str) -> None:
    print(f"\n=== STEP {step_num}: {title} ===")


def _print_tx(action: str, bank: str, res: dict[str, Any]) -> None:
    print(
        f"  [{action}] bank={bank} tx_hash={res.get('tx_hash')} "
        f"status={res.get('status')} block_number={res.get('block_number')} "
        f"explorer_url={res.get('explorer_url')}"
    )


def _check_write_response(resp: httpx.Response, step_label: str) -> dict[str, Any]:
    if resp.status_code == 202:
        raise DemoAbort(f"{step_label} returned HTTP 202 (PENDING_UNKNOWN): {resp.text}")
    if resp.status_code < 200 or resp.status_code >= 300:
        raise DemoAbort(f"{step_label} failed with HTTP {resp.status_code}: {resp.text}")
    data = resp.json()
    if data.get("status") != "CONFIRMED":
        raise DemoAbort(f"{step_label} did not confirm (status={data.get('status')}): {json.dumps(data)}")
    return data


def _upload_and_analyze(
    client: httpx.Client,
    pdf_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    with pdf_path.open("rb") as fh:
        up_resp = client.post(
            "/api/documents/upload",
            files={"file": (pdf_path.name, fh, "application/pdf")},
            data={"uploaded_by": "SUPPLIER"},
            timeout=READ_TIMEOUT_SECONDS,
        )
    if up_resp.status_code != 200:
        raise DemoAbort(f"Upload failed for {pdf_path.name} ({up_resp.status_code}): {up_resp.text}")
    up_data = up_resp.json()

    doc_id = up_data["document_id"]
    an_resp = client.post(
        f"/api/documents/{doc_id}/analyze",
        params={"check_chain": "false"},
        timeout=READ_TIMEOUT_SECONDS,
    )
    if an_resp.status_code != 200:
        raise DemoAbort(f"Analyze failed for doc {doc_id} ({an_resp.status_code}): {an_resp.text}")
    return up_data, an_resp.json()


def run_demo(base_url: str) -> int:
    run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = PROJECT_ROOT / "demo_runs" / run_id
    invoices_dir = run_dir / "invoices"

    completed_steps: list[str] = []
    actions_log: list[dict[str, Any]] = []
    analyses_log: list[dict[str, Any]] = []

    print(
        "WARNING: Running LIVE against Avalanche Fuji. Real transactions will spend test AVAX "
        "and create permanent on-chain state."
    )

    try:
        with httpx.Client(base_url=base_url.rstrip("/")) as client:
            # --- STEP 0: Preflight ---
            _print_header(0, "Preflight Checks")
            h_resp = client.get("/health", timeout=READ_TIMEOUT_SECONDS)
            if h_resp.status_code != 200:
                raise DemoAbort(f"/health failed ({h_resp.status_code}): {h_resp.text}")
            print(f"  /health -> {h_resp.json()}")

            s_resp = client.get("/api/blockchain/status", timeout=READ_TIMEOUT_SECONDS)
            if s_resp.status_code != 200:
                raise DemoAbort(f"/api/blockchain/status failed ({s_resp.status_code}): {s_resp.text}")
            status_data = s_resp.json()
            if not status_data.get("connected"):
                raise DemoAbort(f"Blockchain is not connected: {status_data}")
            print(f"  /api/blockchain/status -> {status_data}")

            fuji_manifest = PROJECT_ROOT / "deployments" / "fuji.json"
            if not fuji_manifest.is_file():
                raise DemoAbort(f"Missing deployment manifest at {fuji_manifest}")
            manifest = json.loads(fuji_manifest.read_text(encoding="utf-8"))

            w3 = Web3(Web3.HTTPProvider(DEFAULT_FUJI_RPC))
            if not w3.is_connected():
                raise DemoAbort(f"Unable to connect to Fuji RPC at {DEFAULT_FUJI_RPC}")

            for role_key in ("deployer", "bankA", "bankB"):
                addr = manifest.get(role_key)
                if not addr:
                    raise DemoAbort(f"Missing {role_key} address in deployments/fuji.json")
                bal_avax = float(w3.from_wei(w3.eth.get_balance(Web3.to_checksum_address(addr)), "ether"))
                print(f"  {role_key} ({addr}): {bal_avax:.4f} AVAX")
                if role_key in ("bankA", "bankB") and bal_avax < MIN_BANK_AVAX:
                    raise DemoAbort(
                        f"{role_key} balance ({bal_avax:.4f} AVAX) is below minimum {MIN_BANK_AVAX} AVAX."
                    )
            completed_steps.append("Step 0: Preflight")

            # --- STEP 1: Generate fresh synthetic invoices ---
            _print_header(1, "Generate Fresh Synthetic Invoices")
            suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
            pdf_paths = generate_all(output_dir=invoices_dir, supplier_id_suffix=suffix)
            print(f"  Generated {len(pdf_paths)} PDFs in {invoices_dir} with suffix '{suffix}'")
            completed_steps.append("Step 1: Generate invoices")

            # --- STEP 2: Upload & analyze file 01 ---
            _print_header(2, "Upload & Analyze File 01 (Original)")
            up1, an1 = _upload_and_analyze(client, pdf_paths[0])
            analyses_log.append({"filename": pdf_paths[0].name, **an1})
            invoice_key = up1["invoice_key"]
            doc_hash_1 = "0x" + up1["file_sha256"]
            invoice_value_cents = int(up1["fields"]["total_amount_cents"])
            print(
                f"  doc_id={up1['document_id']} invoice_key={invoice_key} "
                f"risk_score={an1['risk_score']} risk_level={an1['risk_level']} "
                f"duplicate_type={an1['duplicate_type']}"
            )
            completed_steps.append("Step 2: Upload & analyze 01")

            # --- STEP 3: Register invoice on-chain as BANK_A ---
            _print_header(3, "Register Invoice On-Chain (BANK_A)")
            reg_resp = client.post(
                f"/api/invoices/{invoice_key}/register",
                json={
                    "invoice_key": invoice_key,
                    "doc_hash": doc_hash_1,
                    "invoice_value": invoice_value_cents,
                    "advance_rate_bps": 8000,
                    "bank": "BANK_A",
                },
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            reg_data = _check_write_response(reg_resp, "Step 3 register")
            _print_tx("REGISTER", "BANK_A", reg_data)
            actions_log.append({"step": 3, "action": "REGISTER", "bank": "BANK_A", **reg_data})
            completed_steps.append(f"Step 3: Register ({reg_data['tx_hash']})")

            # --- STEP 4: BANK_A requests $40,000 and approves ---
            _print_header(4, "BANK_A Requests $40,000 & Approves")
            req4_resp = client.post(
                f"/api/invoices/{invoice_key}/request",
                json={"invoice_key": invoice_key, "amount": 4_000_000, "bank": "BANK_A"},
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            req4_data = _check_write_response(req4_resp, "Step 4 request")
            _print_tx("REQUEST_40K", "BANK_A", req4_data)
            actions_log.append({"step": "4a", "action": "REQUEST_40K", "bank": "BANK_A", **req4_data})
            req_id_1 = req4_data.get("request_id")
            if not req_id_1:
                raise DemoAbort(f"Step 4 request did not return request_id: {req4_data}")

            app4_resp = client.post(
                f"/api/invoices/{invoice_key}/approve",
                json={"invoice_key": invoice_key, "request_id": req_id_1, "bank": "BANK_A"},
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            app4_data = _check_write_response(app4_resp, "Step 4 approve")
            _print_tx("APPROVE_40K", "BANK_A", app4_data)
            actions_log.append({"step": "4b", "action": "APPROVE_40K", "bank": "BANK_A", **app4_data})
            completed_steps.append(f"Step 4: Request+Approve $40k ({app4_data['tx_hash']})")

            # --- STEP 5: Upload & analyze file 03 (SAME_FINGERPRINT) + flag duplicate ---
            _print_header(5, "Upload & Analyze File 03 (Modified Number) & Flag Duplicate (BANK_B)")
            up3, an3 = _upload_and_analyze(client, pdf_paths[2])
            analyses_log.append({"filename": pdf_paths[2].name, **an3})
            print(
                f"  risk_score={an3['risk_score']} duplicate_type={an3['duplicate_type']} "
                f"similarity={an3['duplicate_similarity']} differences={an3['differences']}"
            )
            matched_key_3 = an3.get("matched_invoice_key") or invoice_key
            bps_3 = similarity_to_bps(an3.get("duplicate_similarity"))
            dup3_resp = client.post(
                f"/api/invoices/{matched_key_3}/duplicate",
                json={
                    "invoice_key": matched_key_3,
                    "new_doc_hash": "0x" + up3["file_sha256"],
                    "similarity_bps": bps_3,
                    "bank": "BANK_B",
                },
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            dup3_data = _check_write_response(dup3_resp, "Step 5 flag duplicate")
            _print_tx("FLAG_DUPLICATE_03", "BANK_B", dup3_data)
            actions_log.append({"step": 5, "action": "FLAG_DUPLICATE_03", "bank": "BANK_B", **dup3_data})
            completed_steps.append(f"Step 5: Flag file 03 ({dup3_data['tx_hash']})")

            # --- STEP 6: Upload & analyze file 04 (SIMILAR) + flag duplicate ---
            _print_header(6, "Upload & Analyze File 04 (Modified Amount/Date) & Flag Duplicate (BANK_B)")
            up4, an4 = _upload_and_analyze(client, pdf_paths[3])
            analyses_log.append({"filename": pdf_paths[3].name, **an4})
            print(
                f"  risk_score={an4['risk_score']} duplicate_type={an4['duplicate_type']} "
                f"similarity={an4['duplicate_similarity']} matched_invoice_key={an4.get('matched_invoice_key')}"
            )
            matched_key_4 = an4.get("matched_invoice_key") or invoice_key
            bps_4 = similarity_to_bps(an4.get("duplicate_similarity"))
            dup4_resp = client.post(
                f"/api/invoices/{matched_key_4}/duplicate",
                json={
                    "invoice_key": matched_key_4,
                    "new_doc_hash": "0x" + up4["file_sha256"],
                    "similarity_bps": bps_4,
                    "bank": "BANK_B",
                },
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            dup4_data = _check_write_response(dup4_resp, "Step 6 flag duplicate")
            _print_tx("FLAG_DUPLICATE_04", "BANK_B", dup4_data)
            actions_log.append({"step": 6, "action": "FLAG_DUPLICATE_04", "bank": "BANK_B", **dup4_data})
            completed_steps.append(f"Step 6: Flag file 04 ({dup4_data['tx_hash']})")

            # --- STEP 7: BANK_B requests $50,000 -> REJECTED_BY_CONTRACT (LIMIT_EXCEEDED) ---
            _print_header(7, "BANK_B Requests $50,000 (Expect Contract Rejection: LIMIT_EXCEEDED)")
            req7_resp = client.post(
                f"/api/invoices/{invoice_key}/request",
                json={"invoice_key": invoice_key, "amount": 5_000_000, "bank": "BANK_B"},
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            req7_data = _check_write_response(req7_resp, "Step 7 request $50k")
            _print_tx("REQUEST_50K", "BANK_B", req7_data)
            print(
                f"  *** ON-CHAIN OUTCOME: request_status={req7_data.get('request_status')} "
                f"reject_reason={req7_data.get('reject_reason')} ***"
            )
            actions_log.append({"step": 7, "action": "REQUEST_50K", "bank": "BANK_B", **req7_data})
            completed_steps.append(f"Step 7: Request $50k rejected ({req7_data['tx_hash']})")

            # --- STEP 8: BANK_B requests $30,000 and approves ---
            _print_header(8, "BANK_B Requests $30,000 & Approves")
            req8_resp = client.post(
                f"/api/invoices/{invoice_key}/request",
                json={"invoice_key": invoice_key, "amount": 3_000_000, "bank": "BANK_B"},
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            req8_data = _check_write_response(req8_resp, "Step 8 request $30k")
            _print_tx("REQUEST_30K", "BANK_B", req8_data)
            actions_log.append({"step": "8a", "action": "REQUEST_30K", "bank": "BANK_B", **req8_data})
            req_id_3 = req8_data.get("request_id")
            if not req_id_3:
                raise DemoAbort(f"Step 8 request did not return request_id: {req8_data}")

            app8_resp = client.post(
                f"/api/invoices/{invoice_key}/approve",
                json={"invoice_key": invoice_key, "request_id": req_id_3, "bank": "BANK_B"},
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            app8_data = _check_write_response(app8_resp, "Step 8 approve $30k")
            _print_tx("APPROVE_30K", "BANK_B", app8_data)
            actions_log.append({"step": "8b", "action": "APPROVE_30K", "bank": "BANK_B", **app8_data})
            completed_steps.append(f"Step 8: Request+Approve $30k ({app8_data['tx_hash']})")

            # --- STEP 9: Final verification via GET endpoints ---
            _print_header(9, "Final On-Chain Verification")
            inv_get = client.get(f"/api/invoices/{invoice_key}", timeout=READ_TIMEOUT_SECONDS)
            cap_get = client.get(f"/api/invoices/{invoice_key}/capacity", timeout=READ_TIMEOUT_SECONDS)
            hist_get = client.get(f"/api/invoices/{invoice_key}/history", timeout=READ_TIMEOUT_SECONDS)
            for label, r in (("invoice", inv_get), ("capacity", cap_get), ("history", hist_get)):
                if r.status_code != 200:
                    raise DemoAbort(f"GET {label} failed ({r.status_code}): {r.text}")

            assertions = verify_final_state(inv_get.json(), cap_get.json(), hist_get.json())
            all_passed = True
            for chk in assertions:
                badge = "PASS" if chk["passed"] else "FAIL"
                print(f"  [{badge}] {chk['name']} (expected={chk['expected']}, actual={chk['actual']})")
                if not chk["passed"]:
                    all_passed = False

            # --- STEP 10: Write report.md and report.json ---
            _print_header(10, "Write Demo Reports")
            run_dir.mkdir(parents=True, exist_ok=True)
            md_text = build_markdown_report(run_id, invoice_key, actions_log, analyses_log, assertions)
            md_path = run_dir / "report.md"
            json_path = run_dir / "report.json"
            md_path.write_text(md_text, encoding="utf-8")
            json_path.write_text(
                json.dumps(
                    {
                        "run_id": run_id,
                        "synthetic_data": True,
                        "note": "All data is synthetic and similarity values are computed by the heuristic engine, not a validated fraud model.",
                        "invoice_key": invoice_key,
                        "actions": actions_log,
                        "analyses": analyses_log,
                        "assertions": assertions,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            print(f"  Wrote {md_path}")
            print(f"  Wrote {json_path}")
            return 0 if all_passed else 1

    except DemoAbort as exc:
        print(f"\n[ABORTED] {exc}")
        print("Completed steps and transactions so far:")
        for s in completed_steps:
            print(f"  - {s}")
        print("NOTE: Any on-chain actions already sent cannot be undone.")
        return 1


def main() -> None:
    args = parse_args()
    sys.exit(run_demo(args.base_url))


if __name__ == "__main__":
    main()
