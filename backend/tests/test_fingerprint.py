import json
import pathlib

import pytest
from backend.app.services.fingerprint import compute_invoice_key

vectors_path = pathlib.Path(__file__).resolve().parents[2] / "shared" / "fingerprint-vectors.json"
with vectors_path.open() as f:
    vectors = json.load(f)

@pytest.mark.parametrize("case", vectors)
def test_fingerprint_parity(case):
    inp = case["input"]
    expected = case["expectedKey"].lower()
    result = compute_invoice_key(
        supplierId=inp["supplierId"],
        buyerId=inp["buyerId"],
        amountCents=inp["amountCents"],
        currency=inp["currency"],
        invoiceDate=inp["invoiceDate"],
    ).lower()
    assert result == expected
