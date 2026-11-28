"""
Stage 3A tests: documents upload API.
Uses a temporary SQLite database (never touches the real database.db).
"""
import hashlib
import io
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.main import app
from backend.app.database import Base
from backend.app.routers.documents import get_db
from backend.scripts.generate_synthetic_invoices import _build_pdf, INV_001_FIELDS, INV_005_FIELDS


# ---------------------------------------------------------------------------
# Temporary test database
# ---------------------------------------------------------------------------

TEST_DB_URL = "sqlite:///./test_documents_api.db"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)

Base.metadata.create_all(bind=test_engine)


def override_get_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

client = TestClient(app)


# ---------------------------------------------------------------------------
# Cleanup between tests
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean_db():
    # Wipe invoice_documents table before each test
    with test_engine.connect() as conn:
        conn.execute(
            __import__("sqlalchemy").text("DELETE FROM invoice_documents")
        )
        conn.commit()
    yield


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pdf_file(fields=None, name="invoice.pdf"):
    data = _build_pdf(fields or INV_001_FIELDS)
    return ("file", (name, io.BytesIO(data), "application/pdf"))


# ---------------------------------------------------------------------------
# Upload success
# ---------------------------------------------------------------------------

def test_upload_success():
    files = [_make_pdf_file()]
    resp = client.post("/api/documents/upload", files=files)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["document_id"] > 0
    assert data["filename"] == "invoice.pdf"
    assert len(data["file_sha256"]) == 64
    assert data["fields"]["supplier_id"] == "SUP-001"
    assert data["fields"]["total_amount_cents"] == 10_000_000
    assert data["invoice_key"] is not None


def test_upload_with_uploaded_by():
    files = [_make_pdf_file()]
    resp = client.post(
        "/api/documents/upload",
        files=files,
        data={"uploaded_by": "BANK_A"},
    )
    assert resp.status_code == 200
    assert resp.json()["document_id"] > 0


# ---------------------------------------------------------------------------
# Non-PDF rejection
# ---------------------------------------------------------------------------

def test_reject_non_pdf_extension():
    resp = client.post(
        "/api/documents/upload",
        files=[("file", ("invoice.txt", io.BytesIO(b"hello"), "text/plain"))],
    )
    assert resp.status_code == 400
    assert "pdf" in resp.json()["detail"].lower()


def test_reject_fake_pdf_extension():
    """File named .pdf but content is not PDF."""
    resp = client.post(
        "/api/documents/upload",
        files=[("file", ("invoice.pdf", io.BytesIO(b"not a pdf content"), "application/pdf"))],
    )
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Oversized file rejection
# ---------------------------------------------------------------------------

def test_reject_oversized_file():
    big = b"%PDF-1.4" + b"X" * (5 * 1024 * 1024 + 1)
    resp = client.post(
        "/api/documents/upload",
        files=[("file", ("big.pdf", io.BytesIO(big), "application/pdf"))],
    )
    assert resp.status_code == 413


# ---------------------------------------------------------------------------
# Field correction (PUT)
# ---------------------------------------------------------------------------

def test_field_correction():
    # Upload first
    files = [_make_pdf_file()]
    upload_resp = client.post("/api/documents/upload", files=files)
    assert upload_resp.status_code == 200
    doc_id = upload_resp.json()["document_id"]

    # Correct supplier_id
    fix_resp = client.put(
        f"/api/documents/{doc_id}/fields",
        json={"supplier_id": "SUP-CORRECTED"},
    )
    assert fix_resp.status_code == 200
    data = fix_resp.json()
    assert data["fields"]["supplier_id"] == "SUP-CORRECTED"
    assert data["status"] == "REVIEWED"
    # Key should be recomputed with the corrected supplier_id
    assert data["invoice_key"] is not None


def test_field_correction_404():
    resp = client.put("/api/documents/99999/fields", json={"supplier_id": "X"})
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET single document
# ---------------------------------------------------------------------------

def test_get_document():
    files = [_make_pdf_file()]
    upload_resp = client.post("/api/documents/upload", files=files)
    doc_id = upload_resp.json()["document_id"]

    get_resp = client.get(f"/api/documents/{doc_id}")
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["document_id"] == doc_id
    assert data["status"] == "UPLOADED"


def test_get_document_404():
    resp = client.get("/api/documents/99999")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET list (newest first)
# ---------------------------------------------------------------------------

def test_list_documents():
    # Upload two documents
    client.post("/api/documents/upload", files=[_make_pdf_file(name="a.pdf")])
    client.post("/api/documents/upload", files=[_make_pdf_file(INV_005_FIELDS, name="b.pdf")])

    list_resp = client.get("/api/documents")
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert len(items) >= 2
    # Newest first: highest id first
    ids = [i["document_id"] for i in items]
    assert ids == sorted(ids, reverse=True)
