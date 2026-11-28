"""
Stage 3B: Integration tests for the analysis API.
Uploads all 6 synthetic invoices and asserts the expected risk outcomes.
Uses a temporary SQLite database (dependency override); no live Fuji calls.
"""
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.main import app
from backend.app.database import Base
from backend.app.routers.documents import get_db as doc_get_db
from backend.app.routers.analysis import get_db as analysis_get_db
from backend.scripts.generate_synthetic_invoices import (
    _build_pdf, _build_pdf_alt,
    INV_001_FIELDS, INV_999_FIELDS, INV_002_FIELDS,
    INV_005_FIELDS, INV_006_FIELDS,
)

# ---------------------------------------------------------------------------
# Temporary test database
# ---------------------------------------------------------------------------

TEST_DB_URL = "sqlite:///./test_analysis_api.db"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)
Base.metadata.create_all(bind=test_engine)


def override_get_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


# ---------------------------------------------------------------------------
# Cleanup & dependency override per test
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True, scope="function")
def clean_db():
    prev_doc_override = app.dependency_overrides.get(doc_get_db)
    prev_analysis_override = app.dependency_overrides.get(analysis_get_db)
    app.dependency_overrides[doc_get_db] = override_get_db
    app.dependency_overrides[analysis_get_db] = override_get_db
    with test_engine.connect() as conn:
        conn.execute(text("DELETE FROM invoice_analyses"))
        conn.execute(text("DELETE FROM invoice_documents"))
        conn.commit()
    try:
        yield
    finally:
        if prev_doc_override is not None:
            app.dependency_overrides[doc_get_db] = prev_doc_override
        else:
            app.dependency_overrides.pop(doc_get_db, None)
        if prev_analysis_override is not None:
            app.dependency_overrides[analysis_get_db] = prev_analysis_override
        else:
            app.dependency_overrides.pop(analysis_get_db, None)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _upload(pdf_bytes: bytes, name: str) -> dict:
    resp = client.post(
        "/api/documents/upload",
        files=[("file", (name, io.BytesIO(pdf_bytes), "application/pdf"))],
    )
    assert resp.status_code == 200, f"Upload failed: {resp.text}"
    return resp.json()


def _analyze(doc_id: int, check_chain: bool = False) -> dict:
    resp = client.post(
        f"/api/documents/{doc_id}/analyze",
        params={"check_chain": "true" if check_chain else "false"},
    )
    assert resp.status_code == 200, f"Analyze failed: {resp.text}"
    return resp.json()


# ---------------------------------------------------------------------------
# Shared PDF bytes
# ---------------------------------------------------------------------------

PDF_01 = _build_pdf(INV_001_FIELDS)
PDF_03 = _build_pdf_alt(INV_999_FIELDS)
PDF_04 = _build_pdf(INV_002_FIELDS)
PDF_05 = _build_pdf(INV_005_FIELDS)
PDF_06 = _build_pdf(INV_006_FIELDS)


# ---------------------------------------------------------------------------
# Test 01: first upload → LOW, NONE
# ---------------------------------------------------------------------------

def test_01_first_invoice_low_none():
    d1 = _upload(PDF_01, "01_original.pdf")
    r1 = _analyze(d1["document_id"])
    assert r1["duplicate_type"] == "NONE"
    assert r1["risk_level"] == "LOW"


# ---------------------------------------------------------------------------
# Test 02: exact duplicate → EXACT_FILE, HIGH or CRITICAL
# ---------------------------------------------------------------------------

def test_02_exact_duplicate():
    d1 = _upload(PDF_01, "01.pdf")
    d2 = _upload(PDF_01, "02_exact_dup.pdf")  # same bytes
    _analyze(d1["document_id"])  # analyze 01 first
    r2 = _analyze(d2["document_id"])
    assert r2["duplicate_type"] == "EXACT_FILE"
    assert r2["risk_level"] in ("HIGH", "CRITICAL")
    assert r2["matched_document_id"] == d1["document_id"]


# ---------------------------------------------------------------------------
# Test 03: same fingerprint, different file
# ---------------------------------------------------------------------------

def test_03_same_fingerprint():
    d1 = _upload(PDF_01, "01.pdf")
    d3 = _upload(PDF_03, "03_inv999.pdf")
    r1 = _analyze(d1["document_id"])
    r3 = _analyze(d3["document_id"])

    assert r3["duplicate_type"] == "SAME_FINGERPRINT", (
        f"Expected SAME_FINGERPRINT, got {r3['duplicate_type']}"
    )
    assert r3["matched_document_id"] == d1["document_id"]
    # matched_invoice_key must equal document 01's invoice_key
    assert r3["matched_invoice_key"] == d1["invoice_key"]
    # similarity should be very high (all fingerprint fields match)
    assert r3["duplicate_similarity"] is not None
    assert r3["duplicate_similarity"] >= 0.99, (
        f"Expected similarity >= 0.99, got {r3['duplicate_similarity']}"
    )
    # invoice_number must appear in differences
    diff_fields = {d["field"] for d in r3["differences"]}
    assert "invoice_number" in diff_fields, f"differences: {r3['differences']}"


# ---------------------------------------------------------------------------
# Test 04: similar invoice (different amount/date)
# ---------------------------------------------------------------------------

def test_04_similar_invoice():
    d1 = _upload(PDF_01, "01.pdf")
    d4 = _upload(PDF_04, "04_modified.pdf")
    r1 = _analyze(d1["document_id"])
    r4 = _analyze(d4["document_id"])

    assert r4["duplicate_type"] == "SIMILAR", (
        f"Expected SIMILAR, got {r4['duplicate_type']}"
    )
    # Its OWN invoice_key (computed from different amount/date) differs from 01's
    assert d4["invoice_key"] != d1["invoice_key"], "File 04 should have a different key than 01"
    # But the MATCHED key points to document 01
    assert r4["matched_invoice_key"] == d1["invoice_key"]
    # Similarity in [0.85, 1.0)
    sim = r4["duplicate_similarity"]
    assert sim is not None
    assert 0.85 <= sim < 1.0, f"Expected 0.85 <= similarity < 1.0, got {sim}"


# ---------------------------------------------------------------------------
# Test 05: unrelated legitimate invoice → NONE, LOW
# ---------------------------------------------------------------------------

def test_05_unrelated_legit():
    d1 = _upload(PDF_01, "01.pdf")
    d5 = _upload(PDF_05, "05_legit.pdf")
    _analyze(d1["document_id"])
    r5 = _analyze(d5["document_id"])

    assert r5["duplicate_type"] == "NONE"
    assert r5["risk_level"] == "LOW"


# ---------------------------------------------------------------------------
# Test 06: anomalous invoice
# ---------------------------------------------------------------------------

def test_06_anomalous():
    # Upload 01 first to give document 06 some prior context
    d1 = _upload(PDF_01, "01.pdf")
    d6 = _upload(PDF_06, "06_anomalous.pdf")
    _analyze(d1["document_id"])
    r6 = _analyze(d6["document_id"])

    anomaly_codes = {a["code"] for a in r6["detected_anomalies"]}
    assert "DUE_BEFORE_INVOICE_DATE" in anomaly_codes, f"anomaly codes: {anomaly_codes}"
    assert "TAX_INCONSISTENT" in anomaly_codes, f"anomaly codes: {anomaly_codes}"
    assert "AMOUNT_ANOMALY" in anomaly_codes, f"anomaly codes: {anomaly_codes}"
    # Score must be >= 60 from anomalies alone (25+15+25=65)
    assert r6["risk_score"] >= 60, f"Expected score >= 60, got {r6['risk_score']}"


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

def test_analyze_404_unknown_document():
    resp = client.post("/api/documents/99999/analyze")
    assert resp.status_code == 404


def test_analyze_422_no_invoice_key():
    """Document with no invoice_key (missing fields) should return 422."""
    # Upload a file that will parse but we'll corrupt its key by uploading a fake PDF
    # We need a valid PDF with no parseable fields → blank text isn't possible with PyMuPDF
    # Instead, patch compute_key to return None after upload, then try to analyze
    # The simplest approach: use a document ID whose invoice_key column is null
    # We'll insert one directly via DB
    with TestSessionLocal() as db:
        from backend.app import models
        import datetime as dt
        no_key_doc = models.InvoiceDocument(
            original_filename="no_key.pdf",
            file_sha256="aabbcc",
            file_size=100,
            uploaded_by="TEST",
            extracted_text="some text",
            fields_json="{}",
            missing_fields_json='["supplier_id"]',
            warnings_json="[]",
            invoice_key=None,   # explicitly null
            status="UPLOADED",
            created_at=dt.datetime.now(dt.timezone.utc),
            updated_at=dt.datetime.now(dt.timezone.utc),
        )
        db.add(no_key_doc)
        db.commit()
        db.refresh(no_key_doc)
        doc_id = no_key_doc.id

    resp = client.post(f"/api/documents/{doc_id}/analyze")
    assert resp.status_code == 422


def test_blockchain_failure_returns_200_with_available_false():
    """check_chain=true with a broken blockchain still returns HTTP 200."""
    d1 = _upload(PDF_01, "01.pdf")
    # Mock the blockchain singleton to raise an exception
    with patch(
        "backend.app.routers.analysis._check_chain",
        return_value=__import__("backend.app.schemas", fromlist=["BlockchainVerification"])
            .BlockchainVerification(available=False, error="Connection refused"),
    ):
        resp = client.post(
            f"/api/documents/{d1['document_id']}/analyze",
            params={"check_chain": "true"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["blockchain_verification"]["available"] is False


# ---------------------------------------------------------------------------
# GET /analysis endpoint
# ---------------------------------------------------------------------------

def test_get_analysis_after_analyze():
    d1 = _upload(PDF_01, "01.pdf")
    _analyze(d1["document_id"])
    resp = client.get(f"/api/documents/{d1['document_id']}/analysis")
    assert resp.status_code == 200
    data = resp.json()
    assert data["document_id"] == d1["document_id"]
    assert "risk_score" in data


def test_get_analysis_404_no_analysis():
    d1 = _upload(PDF_01, "01.pdf")
    resp = client.get(f"/api/documents/{d1['document_id']}/analysis")
    assert resp.status_code == 404
