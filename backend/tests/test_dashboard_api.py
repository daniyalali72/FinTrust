"""
Stage 3C-2 tests: read-only dashboard, transactions, registry endpoints,
and synthetic invoice generator suffix support.
Uses a temporary SQLite database; no blockchain calls.
"""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import models
from backend.app.database import Base
from backend.app.main import app
from backend.app.routers.dashboard import get_db as dashboard_get_db
from backend.app.services.extraction import compute_key, extract_text, parse_invoice_fields
from backend.scripts.generate_synthetic_invoices import generate_all

TEST_DB_URL = "sqlite:///./test_dashboard_api.db"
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


@pytest.fixture(autouse=True)
def clean_db():
    prev = app.dependency_overrides.get(dashboard_get_db)
    app.dependency_overrides[dashboard_get_db] = override_get_db
    with test_engine.connect() as conn:
        for tbl in (
            "invoice_analyses",
            "invoice_documents",
            "transactions",
            "financing_requests",
            "invoices",
        ):
            conn.execute(text(f"DELETE FROM {tbl}"))
        conn.commit()
    try:
        yield
    finally:
        if prev is not None:
            app.dependency_overrides[dashboard_get_db] = prev
        else:
            app.dependency_overrides.pop(dashboard_get_db, None)


def test_empty_dashboard_stats_and_lists():
    stats = client.get("/api/dashboard/stats")
    assert stats.status_code == 200
    data = stats.json()
    assert data["documents_total"] == 0
    assert data["analyses_total"] == 0
    assert data["duplicate_attempts_detected"] == 0
    assert data["risk_counts"] == {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    assert data["invoices_registered"] == 0
    assert data["financing_requests_total"] == 0
    assert data["financing_by_status"] == {
        "PENDING": 0,
        "APPROVED": 0,
        "REJECTED_BY_CONTRACT": 0,
        "REJECTED_BY_BANK": 0,
    }
    assert data["total_approved_cents"] == 0
    assert data["transactions_by_status"] == {
        "PENDING": 0,
        "CONFIRMED": 0,
        "FAILED": 0,
        "PENDING_UNKNOWN": 0,
    }
    assert data["institutions"] == 2

    txs = client.get("/api/transactions")
    assert txs.status_code == 200
    assert txs.json() == []

    reg = client.get("/api/registry/invoices")
    assert reg.status_code == 200
    assert reg.json() == []


def test_seeded_dashboard_latest_analysis_and_lists():
    now = dt.datetime.now(dt.timezone.utc)
    with TestSessionLocal() as db:
        doc1 = models.InvoiceDocument(
            original_filename="inv1.pdf",
            file_sha256="sha1",
            file_size=100,
            uploaded_by="SUPPLIER",
            invoice_key="0x" + "11" * 32,
            status="ANALYZED",
            created_at=now,
            updated_at=now,
        )
        doc2 = models.InvoiceDocument(
            original_filename="inv2.pdf",
            file_sha256="sha2",
            file_size=120,
            uploaded_by="SUPPLIER",
            invoice_key="0x" + "22" * 32,
            status="ANALYZED",
            created_at=now,
            updated_at=now,
        )
        db.add_all([doc1, doc2])
        db.commit()
        db.refresh(doc1)
        db.refresh(doc2)

        # doc1 has TWO analyses: older LOW/NONE, newer HIGH/SAME_FINGERPRINT
        a1_old = models.InvoiceAnalysis(
            document_id=doc1.id,
            risk_score=0,
            risk_level="LOW",
            result_json=json.dumps({"duplicate_type": "NONE"}),
            created_at=now,
        )
        a1_new = models.InvoiceAnalysis(
            document_id=doc1.id,
            risk_score=65,
            risk_level="HIGH",
            result_json=json.dumps({"duplicate_type": "SAME_FINGERPRINT"}),
            created_at=now,
        )
        a2 = models.InvoiceAnalysis(
            document_id=doc2.id,
            risk_score=10,
            risk_level="LOW",
            result_json=json.dumps({"duplicate_type": "NONE"}),
            created_at=now,
        )
        db.add_all([a1_old, a1_new, a2])

        inv1 = models.Invoice(
            invoice_key="0x" + "11" * 32,
            doc_hash="0x" + "aa" * 32,
            invoice_value=10_000_000,
            max_financeable=8_000_000,
            registered_at=1700000000,
            registered_by="BANK_A",
            status=models.InvoiceStatus.REGISTERED,
        )
        db.add(inv1)

        fr1 = models.FinancingRequest(
            request_id=1,
            invoice_key="0x" + "11" * 32,
            institution="BANK_A",
            amount=4_000_000,
            status=models.RequestStatus.APPROVED,
            reason=models.RejectReason.NONE,
        )
        fr2 = models.FinancingRequest(
            request_id=2,
            invoice_key="0x" + "11" * 32,
            institution="BANK_B",
            amount=5_000_000,
            status=models.RequestStatus.REJECTED_BY_CONTRACT,
            reason=models.RejectReason.LIMIT_EXCEEDED,
        )
        db.add_all([fr1, fr2])

        tx1 = models.Transaction(
            tx_hash="0xtx1",
            action="REGISTER",
            invoice_key="0x" + "11" * 32,
            institution="BANK_A",
            amount=10_000_000,
            timestamp=1700000001,
            status="CONFIRMED",
            block_number=101,
        )
        tx2 = models.Transaction(
            tx_hash="0xtx2",
            action="REQUEST",
            invoice_key="0x" + "11" * 32,
            institution="BANK_B",
            amount=4_000_000,
            timestamp=1700000002,
            status="FAILED",
            block_number=102,
        )
        tx3 = models.Transaction(
            tx_hash="0xtx3",
            action="APPROVE",
            invoice_key="0x" + "11" * 32,
            institution="BANK_A",
            amount=0,
            timestamp=1700000003,
            status="CONFIRMED",
            block_number=103,
        )
        db.add_all([tx1, tx2, tx3])
        db.commit()

    stats = client.get("/api/dashboard/stats")
    assert stats.status_code == 200
    s = stats.json()
    assert s["documents_total"] == 2
    assert s["analyses_total"] == 3
    # Only latest analysis per doc: doc1=HIGH/SAME_FINGERPRINT, doc2=LOW/NONE
    assert s["duplicate_attempts_detected"] == 1
    assert s["risk_counts"] == {"LOW": 1, "MEDIUM": 0, "HIGH": 1, "CRITICAL": 0}
    assert s["invoices_registered"] == 1
    assert s["financing_requests_total"] == 2
    assert s["financing_by_status"]["APPROVED"] == 1
    assert s["financing_by_status"]["REJECTED_BY_CONTRACT"] == 1
    assert s["total_approved_cents"] == 4_000_000
    assert s["transactions_by_status"]["CONFIRMED"] == 2
    assert s["transactions_by_status"]["FAILED"] == 1
    assert s["institutions"] == 2

    # Transactions newest first and respects limit
    tx_resp = client.get("/api/transactions", params={"limit": 2})
    assert tx_resp.status_code == 200
    tx_list = tx_resp.json()
    assert len(tx_list) == 2
    assert tx_list[0]["tx_hash"] == "0xtx3"
    assert tx_list[1]["tx_hash"] == "0xtx2"
    assert tx_list[0]["explorer_url"].endswith("/tx/0xtx3")

    # Registry invoices
    reg_resp = client.get("/api/registry/invoices")
    assert reg_resp.status_code == 200
    reg_list = reg_resp.json()
    assert len(reg_list) == 1
    assert reg_list[0]["invoice_key"] == "0x" + "11" * 32
    assert reg_list[0]["invoice_value_cents"] == 10_000_000
    assert reg_list[0]["max_financeable_cents"] == 8_000_000
    assert reg_list[0]["registered_by"] == "BANK_A"
    assert reg_list[0]["tx_hash"] == "0xtx1"
    assert reg_list[0]["explorer_url"].endswith("/tx/0xtx1")


def test_generator_supplier_id_suffix(tmp_path):
    plain_dir = tmp_path / "plain"
    suffixed_dir = tmp_path / "suffixed"

    plain_files = generate_all(output_dir=plain_dir)
    suffixed_files = generate_all(output_dir=suffixed_dir, supplier_id_suffix="AB12")

    assert len(plain_files) == 6
    assert len(suffixed_files) == 6

    plain_fields = parse_invoice_fields(extract_text(plain_files[0].read_bytes()))
    suffixed_fields = parse_invoice_fields(extract_text(suffixed_files[0].read_bytes()))

    assert plain_fields["supplier_id"] == "SUP-001"
    assert suffixed_fields["supplier_id"] == "SUP-001-AB12"

    plain_key = compute_key(plain_fields)
    suffixed_key = compute_key(suffixed_fields)
    assert plain_key is not None
    assert suffixed_key is not None
    assert plain_key != suffixed_key
