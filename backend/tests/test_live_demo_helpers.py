"""
Stage 3C-3 unit tests for pure helper functions in backend/scripts/run_live_demo.py.
No network calls, no blockchain calls.
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.scripts.run_live_demo import (
    build_markdown_report,
    parse_args,
    similarity_to_bps,
    verify_final_state,
)


def test_similarity_to_bps():
    assert similarity_to_bps(0.955) == 9550
    assert similarity_to_bps(1.0) == 10000
    assert similarity_to_bps(0.0) == 0
    with pytest.raises(ValueError):
        similarity_to_bps(None)


def test_verify_final_state_pass_and_fail():
    inv = {"totalFinanced": 7_000_000}
    cap = {"remainingCapacity": 1_000_000, "duplicateAttempts": 2}
    hist = [{"status": 1}, {"status": 2}, {"status": 1}]
    checks = verify_final_state(inv, cap, hist)
    assert all(c["passed"] for c in checks)

    bad_cap = {"remainingCapacity": 500_000, "duplicateAttempts": 1}
    bad_checks = verify_final_state(inv, bad_cap, hist)
    assert not all(c["passed"] for c in bad_checks)


def test_build_markdown_report():
    md = build_markdown_report(
        run_id="20261128_000000",
        invoice_key="0x" + "aa" * 32,
        actions=[
            {
                "step": 3,
                "action": "REGISTER",
                "bank": "BANK_A",
                "status": "CONFIRMED",
                "block_number": 100,
                "tx_hash": "0x123",
                "explorer_url": "https://testnet.snowscan.xyz/tx/0x123",
            }
        ],
        analyses=[
            {
                "filename": "01_original_INV-001.pdf",
                "risk_score": 0,
                "risk_level": "LOW",
                "duplicate_type": "NONE",
                "duplicate_similarity": None,
            }
        ],
        assertions=[
            {"name": "totalFinanced == 7000000 cents", "passed": True, "expected": 7000000, "actual": 7000000}
        ],
    )
    assert "SYNTHETIC DEMO DATA" in md
    assert "heuristic" in md.lower()
    assert "0x123" in md
    assert "**PASS**" in md


def test_refuses_without_confirm_live():
    with pytest.raises(SystemExit) as exc_info:
        parse_args([])
    assert exc_info.value.code != 0

    args = parse_args(["--confirm-live", "--base-url", "http://127.0.0.1:9000"])
    assert args.confirm_live is True
    assert args.base_url == "http://127.0.0.1:9000"
