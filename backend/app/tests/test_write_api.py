import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
from pathlib import Path

# Import the FastAPI app
from backend.app.main import app
import backend.app.models as models
from backend.app.database import engine, Base, SessionLocal


# Ensure tables are created for tests
Base.metadata.create_all(bind=engine)

client = TestClient(app)

# Helper to get a fresh DB session for each test
@pytest.fixture(autouse=True)
def clear_db():
    # Clean up tables before each test
    db = SessionLocal()
    db.query(models.Transaction).delete()
    db.commit()
    db.close()
    yield
    # Cleanup after test
    db = SessionLocal()
    db.query(models.Transaction).delete()
    db.commit()
    db.close()

# Mock blockchain methods
@patch("backend.app.services.blockchain.blockchain.register_invoice")
def test_register_invoice_success(mock_register):
    mock_register.return_value = "0xabc123"
    payload = {
        "invoice_key": "0x1111",
        "doc_hash": "0x2222",
        "invoice_value": 1000,
        "advance_rate_bps": 5000,
        "bank_id": "A"
    }
    response = client.post("/api/invoices/0x1111/register", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["tx_hash"] == "0xabc123"
    assert data["status"] == "CONFIRMED"
    # Verify a Transaction record was created
    db = SessionLocal()
    tx = db.query(models.Transaction).filter_by(tx_hash="0xabc123").first()
    assert tx is not None
    assert tx.invoice_key == "0x1111"
    db.close()

@patch("backend.app.services.blockchain.blockchain.request_financing")
def test_request_financing_success(mock_req):
    mock_req.return_value = "0xdef456"
    payload = {
        "invoice_key": "0x3333",
        "amount": 500,
        "bank_id": "B"
    }
    response = client.post("/api/invoices/0x3333/request", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["tx_hash"] == "0xdef456"
    assert data["status"] == "CONFIRMED"

@patch("backend.app.services.blockchain.blockchain.approve_financing")
def test_approve_financing_success(mock_approve):
    mock_approve.return_value = "0xapprove"
    payload = {
        "invoice_key": "0x4444",
        "request_id": 1,
        "bank_id": "A"
    }
    response = client.post("/api/invoices/0x4444/approve", json=payload)
    assert response.status_code == 200
    assert response.json()["tx_hash"] == "0xapprove"

@patch("backend.app.services.blockchain.blockchain.reject_financing")
def test_reject_financing_success(mock_reject):
    mock_reject.return_value = "0xreject"
    payload = {
        "invoice_key": "0x5555",
        "request_id": 2,
        "bank_id": "B"
    }
    response = client.post("/api/invoices/0x5555/reject", json=payload)
    assert response.status_code == 200
    assert response.json()["tx_hash"] == "0xreject"

@patch("backend.app.services.blockchain.blockchain.flag_duplicate")
def test_flag_duplicate_success(mock_flag):
    mock_flag.return_value = "0xdup"
    payload = {
        "invoice_key": "0x6666",
        "new_doc_hash": "0xnewdoc",
        "similarity_bps": 8000,
        "bank_id": "A"
    }
    response = client.post("/api/invoices/0x6666/duplicate", json=payload)
    assert response.status_code == 200
    assert response.json()["tx_hash"] == "0xdup"
