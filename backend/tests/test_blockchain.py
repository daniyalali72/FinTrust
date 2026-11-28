import os
from pathlib import Path
import pytest

# Activate the backend virtual environment's site-packages for import
# Assuming pytest runs with the virtualenv already active.

from backend.app.services.blockchain import blockchain

DEMO_INVOICE_KEY = "0x17d3fb20d30b0de70135604960bd07f0124a5e96018e2b3f05413e38ed5b35c1"

def test_connection_status():
    status = blockchain.get_status()
    assert status["connected"] is True
    assert status["chainId"] == 43113
    assert status["network"] == "Avalanche Fuji"
    assert isinstance(status["contractAddress"], str)

def test_get_invoice():
    data = blockchain.get_invoice(DEMO_INVOICE_KEY)
    # Basic sanity checks – values are integers and reasonable
    assert isinstance(data["invoiceValue"], int)
    assert isinstance(data["maxFinanceable"], int)
    assert isinstance(data["totalFinanced"], int)
    assert isinstance(data["totalReserved"], int)
    # Expected remaining capacity: max - financed - reserved
    expected_remaining = data["maxFinanceable"] - data["totalFinanced"] - data["totalReserved"]
    assert data["remainingCapacity"] == expected_remaining
    # Duplicate attempts should be a non‑negative integer
    assert isinstance(data["duplicateAttempts"], int)
    assert data["duplicateAttempts"] >= 0

def test_invoice_history_and_capacity():
    history = blockchain.get_invoice_history(DEMO_INVOICE_KEY)
    assert isinstance(history, list)
    # Expect at least one request (the demo has three)
    assert len(history) >= 1
    # Verify structure of first entry
    first = history[0]
    for key in ["requestId", "invoiceKey", "institution", "amount", "status", "reason", "createdAt", "resolvedAt"]:
        assert key in first
    capacity = blockchain.get_invoice_capacity(DEMO_INVOICE_KEY)
    assert capacity["remainingCapacity"] == blockchain.get_invoice(DEMO_INVOICE_KEY)["remainingCapacity"]
    assert capacity["duplicateAttempts"] == blockchain.get_invoice(DEMO_INVOICE_KEY)["duplicateAttempts"]
