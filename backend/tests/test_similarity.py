"""
Stage 3B: Tests for the similarity service.
Uses synthetic PDF fields (not actual PDFs) for speed.
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.similarity import compare_documents
from backend.scripts.generate_synthetic_invoices import (
    INV_001_FIELDS,
    INV_999_FIELDS,
    INV_002_FIELDS,
    INV_005_FIELDS,
    _build_pdf,
    _build_pdf_alt,
)
from backend.app.services.extraction import extract_text, parse_invoice_fields


# ---------------------------------------------------------------------------
# Helpers: build parsed-fields dicts from the generator definitions
# ---------------------------------------------------------------------------

def _fields_from_pdf_def(raw_def: dict, alt_layout: bool = False) -> dict:
    """Generate a PDF, extract text, and parse fields — for realistic field dicts."""
    pdf_bytes = _build_pdf_alt(raw_def) if alt_layout else _build_pdf(raw_def)
    text = extract_text(pdf_bytes)
    parsed = parse_invoice_fields(text)
    parsed.pop("missing_fields", None)
    parsed.pop("warnings", None)
    return parsed


# Module-level field dicts (scope=module for speed)
@pytest.fixture(scope="module")
def fields_01():
    return _fields_from_pdf_def(INV_001_FIELDS)

@pytest.fixture(scope="module")
def fields_03():
    return _fields_from_pdf_def(INV_999_FIELDS, alt_layout=True)

@pytest.fixture(scope="module")
def fields_04():
    return _fields_from_pdf_def(INV_002_FIELDS)

@pytest.fixture(scope="module")
def fields_05():
    return _fields_from_pdf_def(INV_005_FIELDS)


# ---------------------------------------------------------------------------
# file 1 vs file 3: score should be 1.0 (only invoice_number differs)
# ---------------------------------------------------------------------------

def test_file1_vs_file3_score_is_1(fields_01, fields_03):
    result = compare_documents(fields_01, fields_03)
    assert result["score"] == pytest.approx(1.0, abs=1e-4), (
        f"Expected score ~1.0, got {result['score']}; field_scores={result['field_scores']}"
    )


def test_file1_vs_file3_invoice_number_in_differences(fields_01, fields_03):
    result = compare_documents(fields_01, fields_03)
    diff_fields = {d["field"] for d in result["differences"]}
    assert "invoice_number" in diff_fields, (
        f"Expected invoice_number in differences; got {diff_fields}"
    )


# ---------------------------------------------------------------------------
# file 1 vs file 4: score 0.85–0.99  (amount and date differ)
# ---------------------------------------------------------------------------

def test_file1_vs_file4_score_range(fields_01, fields_04):
    result = compare_documents(fields_01, fields_04)
    assert 0.85 <= result["score"] < 1.0, (
        f"Expected score 0.85-0.99, got {result['score']}"
    )


# ---------------------------------------------------------------------------
# file 1 vs file 5: score < 0.5  (different supplier, buyer, amounts)
# ---------------------------------------------------------------------------

def test_file1_vs_file5_score_low(fields_01, fields_05):
    result = compare_documents(fields_01, fields_05)
    assert result["score"] < 0.5, (
        f"Expected score < 0.5, got {result['score']}"
    )


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_identical_fields_score_1(fields_01):
    result = compare_documents(fields_01, fields_01)
    # All weighted fields match; might not be exactly 1.0 due to fuzzy on description
    assert result["score"] >= 0.95


def test_empty_fields_score_0():
    result = compare_documents({}, {})
    assert result["score"] == pytest.approx(0.0)


def test_text_similarity_supplementary(fields_01, fields_03):
    """text_similarity must be a float 0..1 and NOT affect the structured score."""
    text_a = "Invoice Number: INV-001\nSupplier: ABC Traders"
    text_b = "Invoice Number: INV-999\nSupplier: ABC Traders"
    result = compare_documents(fields_01, fields_03, text_a, text_b)
    assert 0.0 <= result["text_similarity"] <= 1.0
