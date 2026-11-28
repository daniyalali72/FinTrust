"""
Stage 3A tests: PDF extraction and field parsing.
Generates synthetic PDFs in a temp directory (no filesystem side effects).
"""
import hashlib
import sys
import os
import tempfile
from pathlib import Path
import pytest

# Ensure project root is on path
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.scripts.generate_synthetic_invoices import (
    _build_pdf,
    _build_pdf_alt,
    INV_001_FIELDS,
    INV_999_FIELDS,
    INV_002_FIELDS,
    INV_005_FIELDS,
    INV_006_FIELDS,
)
from backend.app.services.extraction import (
    extract_text,
    parse_invoice_fields,
    compute_key,
    sha256_hex,
)


# ---------------------------------------------------------------------------
# Fixtures: generate all 6 PDFs as bytes
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def pdf_bytes():
    """Return dict: name -> bytes for each synthetic invoice."""
    b1 = _build_pdf(INV_001_FIELDS)
    b3 = _build_pdf_alt(INV_999_FIELDS)   # alt layout
    b4 = _build_pdf(INV_002_FIELDS)
    b5 = _build_pdf(INV_005_FIELDS)
    b6 = _build_pdf(INV_006_FIELDS)
    return {
        "01_original": b1,
        "02_exact_duplicate": b1,       # byte-identical to file 1
        "03_modified_number": b3,
        "04_modified_amount_date": b4,
        "05_unrelated_legit": b5,
        "06_anomalous": b6,
    }


@pytest.fixture(scope="module")
def parsed(pdf_bytes):
    """Return dict: name -> parsed fields dict."""
    out = {}
    for name, data in pdf_bytes.items():
        text = extract_text(data)
        out[name] = parse_invoice_fields(text)
    return out


# ---------------------------------------------------------------------------
# Field parsing: file 01
# ---------------------------------------------------------------------------

def test_file01_total_amount_cents(parsed):
    # $100,000.00 == 10_000_000 cents
    assert parsed["01_original"]["total_amount_cents"] == 10_000_000


def test_file01_invoice_date(parsed):
    assert parsed["01_original"]["invoice_date"] == "2026-11-20"


def test_file01_supplier_id(parsed):
    assert parsed["01_original"]["supplier_id"] == "SUP-001"


def test_file01_invoice_number(parsed):
    assert parsed["01_original"]["invoice_number"] == "INV-001"


# ---------------------------------------------------------------------------
# Invoice key: files 1, 2, 3 share the same key (invoice_number excluded)
# ---------------------------------------------------------------------------

def test_files_1_2_same_sha256(pdf_bytes):
    assert sha256_hex(pdf_bytes["01_original"]) == sha256_hex(pdf_bytes["02_exact_duplicate"])


def test_file3_different_sha256(pdf_bytes):
    assert sha256_hex(pdf_bytes["01_original"]) != sha256_hex(pdf_bytes["03_modified_number"])


def test_files_1_2_3_same_key(parsed):
    """Files 1, 2, 3 have same supplier_id/buyer_id/amount/currency/date -> same key."""
    k1 = compute_key(parsed["01_original"])
    k2 = compute_key(parsed["02_exact_duplicate"])
    k3 = compute_key(parsed["03_modified_number"])
    assert k1 is not None
    assert k1 == k2
    assert k1 == k3


def test_file4_different_key(parsed):
    """File 4 has different total_amount_cents and invoice_date -> different key."""
    k1 = compute_key(parsed["01_original"])
    k4 = compute_key(parsed["04_modified_amount_date"])
    assert k4 is not None
    assert k1 != k4


# ---------------------------------------------------------------------------
# File 6: anomalous warnings
# ---------------------------------------------------------------------------

def test_file6_due_before_invoice_warning(parsed):
    warnings = parsed["06_anomalous"]["warnings"]
    assert any("earlier" in w.lower() or "due date" in w.lower() for w in warnings), (
        f"Expected due-before-invoice warning, got: {warnings}"
    )


# ---------------------------------------------------------------------------
# Money parsing
# ---------------------------------------------------------------------------

def test_money_parsing_99500(parsed):
    # file 04: $99,500.00 -> 9_950_000 cents
    assert parsed["04_modified_amount_date"]["total_amount_cents"] == 9_950_000


# ---------------------------------------------------------------------------
# Invalid / non-PDF input raises clear error
# ---------------------------------------------------------------------------

def test_invalid_pdf_raises():
    with pytest.raises(ValueError, match=r"(?i)(not a valid pdf|%PDF)"):
        extract_text(b"this is not a pdf at all")


def test_empty_bytes_raises():
    with pytest.raises(ValueError):
        extract_text(b"")


def test_non_pdf_bytes_raises():
    with pytest.raises(ValueError):
        extract_text(b"\x89PNG\r\n\x1a\n")  # PNG magic bytes
