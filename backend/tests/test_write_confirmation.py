"""
Stage 3C-1 tests: write endpoint confirmation, receipt decoding, revert handling,
timeout (202 PENDING_UNKNOWN), and bank selection validation.
Uses a temporary SQLite database and mocked web3/receipts (no live Fuji calls).
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from web3.exceptions import ContractLogicError, TimeExhausted

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import models
from backend.app.database import Base
from backend.app.main import app
from backend.app.routers.write import get_db as write_get_db
from backend.app.services.blockchain import blockchain

TEST_DB_URL = "sqlite:///./test_write_confirmation.db"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)
Base.metadata.create_all(bind=test_engine)

DUMMY_KEY_A = "0x" + "11" * 32
DUMMY_KEY_B = "0x" + "22" * 32
INV_KEY = "0x" + "aa" * 32
DOC_HASH = "0x" + "bb" * 32


def override_get_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_db_and_keys(monkeypatch):
    prev = app.dependency_overrides.get(write_get_db)
    app.dependency_overrides[write_get_db] = override_get_db
    with test_engine.connect() as conn:
        conn.execute(text("DELETE FROM transactions"))
        conn.execute(text("DELETE FROM financing_requests"))
        conn.commit()

    monkeypatch.setattr("backend.app.config.settings.bank_a_private_key", DUMMY_KEY_A)
    monkeypatch.setattr("backend.app.config.settings.bank_b_private_key", DUMMY_KEY_B)
    try:
        yield
    finally:
        if prev is not None:
            app.dependency_overrides[write_get_db] = prev
        else:
            app.dependency_overrides.pop(write_get_db, None)


def _mock_web3_send(monkeypatch, receipt=None, estimate_error=None, wait_error=None):
    """Patch blockchain.web3 methods for deterministic tx send/receipt tests."""
    mock_eth = MagicMock()
    mock_eth.chain_id = 43113
    mock_eth.get_transaction_count.return_value = 7
    mock_eth.account.from_key.side_effect = Account.from_key
    mock_eth.send_raw_transaction.return_value = bytes.fromhex("ab" * 32)
    if wait_error is not None:
        mock_eth.wait_for_transaction_receipt.side_effect = wait_error
    else:
        mock_eth.wait_for_transaction_receipt.return_value = receipt

    mock_call = MagicMock()
    if estimate_error is not None:
        mock_call.estimate_gas.side_effect = estimate_error
    else:
        mock_call.estimate_gas.return_value = 100_000
    mock_call.build_transaction.return_value = {
        "to": "0x0000000000000000000000000000000000000001",
        "value": 0,
        "gas": 120_000,
        "gasPrice": 25_000_000_000,
        "nonce": 7,
        "chainId": 43113,
        "data": "0x",
    }

    monkeypatch.setattr(blockchain, "web3", MagicMock(eth=mock_eth))
    return mock_eth, mock_call


def test_confirmed_receipt_register(monkeypatch):
    receipt = {"status": 1, "blockNumber": 12345, "gasUsed": 95000, "logs": []}
    mock_eth, mock_call = _mock_web3_send(monkeypatch, receipt=receipt)

    with patch.object(blockchain.contract.functions, "registerInvoice", return_value=mock_call), \
         patch.object(
             blockchain,
             "_decode_event",
             return_value=[{"invoiceKey": bytes.fromhex("aa" * 32), "maxFinanceable": 8000000}],
         ):
        resp = client.post(
            f"/api/invoices/{INV_KEY}/register",
            json={
                "invoice_key": INV_KEY,
                "doc_hash": DOC_HASH,
                "invoice_value": 10000000,
                "advance_rate_bps": 8000,
                "bank": "BANK_A",
            },
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "CONFIRMED"
    assert data["block_number"] == 12345
    assert data["tx_hash"] == "0x" + "ab" * 32
    assert data["explorer_url"].endswith("/tx/0x" + "ab" * 32)
    assert data["max_financeable_cents"] == 8000000
    mock_eth.get_transaction_count.assert_called_once()
    assert mock_eth.get_transaction_count.call_args[0][1] == "pending"

    with TestSessionLocal() as db:
        tx = db.query(models.Transaction).filter_by(tx_hash=data["tx_hash"]).first()
        assert tx is not None
        assert tx.status == "CONFIRMED"
        assert tx.block_number == 12345
        assert tx.gas_used == 95000


def test_failed_receipt_status_0(monkeypatch):
    receipt = {"status": 0, "blockNumber": 22222, "gasUsed": 50000, "logs": []}
    _, mock_call = _mock_web3_send(monkeypatch, receipt=receipt)

    with patch.object(blockchain.contract.functions, "registerInvoice", return_value=mock_call):
        resp = client.post(
            f"/api/invoices/{INV_KEY}/register",
            json={
                "invoice_key": INV_KEY,
                "doc_hash": DOC_HASH,
                "invoice_value": 10000000,
                "advance_rate_bps": 8000,
                "bank": "BANK_A",
            },
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "FAILED"
    assert data["block_number"] == 22222

    with TestSessionLocal() as db:
        tx = db.query(models.Transaction).filter_by(tx_hash=data["tx_hash"]).first()
        assert tx is not None
        assert tx.status == "FAILED"


def test_timeout_returns_202_pending_unknown(monkeypatch):
    _, mock_call = _mock_web3_send(monkeypatch, wait_error=TimeExhausted("timeout"))

    with patch.object(blockchain.contract.functions, "registerInvoice", return_value=mock_call):
        resp = client.post(
            f"/api/invoices/{INV_KEY}/register",
            json={
                "invoice_key": INV_KEY,
                "doc_hash": DOC_HASH,
                "invoice_value": 10000000,
                "advance_rate_bps": 8000,
                "bank": "BANK_B",
            },
        )

    assert resp.status_code == 202
    data = resp.json()
    assert data["status"] == "PENDING_UNKNOWN"
    assert data["tx_hash"] == "0x" + "ab" * 32

    with TestSessionLocal() as db:
        tx = db.query(models.Transaction).filter_by(tx_hash=data["tx_hash"]).first()
        assert tx is not None
        assert tx.status != "FAILED"


def test_gas_estimation_revert_returns_400_no_broadcast(monkeypatch):
    mock_eth, mock_call = _mock_web3_send(
        monkeypatch,
        estimate_error=ContractLogicError("execution reverted: InvoiceAlreadyRegistered"),
    )

    with patch.object(blockchain.contract.functions, "registerInvoice", return_value=mock_call):
        resp = client.post(
            f"/api/invoices/{INV_KEY}/register",
            json={
                "invoice_key": INV_KEY,
                "doc_hash": DOC_HASH,
                "invoice_value": 10000000,
                "advance_rate_bps": 8000,
                "bank": "BANK_A",
            },
        )

    assert resp.status_code == 400
    assert "InvoiceAlreadyRegistered" in resp.json()["detail"]
    mock_eth.send_raw_transaction.assert_not_called()

    with TestSessionLocal() as db:
        assert db.query(models.Transaction).count() == 0


def test_financing_rejected_event_decoded(monkeypatch):
    receipt = {"status": 1, "blockNumber": 33333, "gasUsed": 88000, "logs": []}
    _, mock_call = _mock_web3_send(monkeypatch, receipt=receipt)

    def fake_decode(event_name, _rc):
        if event_name == "FinancingRejected":
            return [{"requestId": 2, "invoiceKey": bytes.fromhex("aa" * 32), "amount": 5000000, "reason": 1}]
        return []

    with patch.object(blockchain.contract.functions, "requestFinancing", return_value=mock_call), \
         patch.object(blockchain, "_decode_event", side_effect=fake_decode):
        resp = client.post(
            f"/api/invoices/{INV_KEY}/request",
            json={
                "invoice_key": INV_KEY,
                "amount": 5000000,
                "bank": "BANK_B",
            },
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "CONFIRMED"
    assert data["request_id"] == 2
    assert data["request_status"] == "REJECTED_BY_CONTRACT"
    assert data["reject_reason"] == "LIMIT_EXCEEDED"

    with TestSessionLocal() as db:
        fr = db.query(models.FinancingRequest).filter_by(request_id=2).first()
        assert fr is not None
        assert fr.status == models.RequestStatus.REJECTED_BY_CONTRACT
        assert fr.reason == models.RejectReason.LIMIT_EXCEEDED


def test_unknown_bank_returns_422():
    resp = client.post(
        f"/api/invoices/{INV_KEY}/request",
        json={
            "invoice_key": INV_KEY,
            "amount": 100000,
            "bank": "BANK_C",
        },
    )
    assert resp.status_code == 422
