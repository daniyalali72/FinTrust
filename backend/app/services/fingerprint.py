"""
Fingerprint utility mirroring lib/fingerprint.js.
"""

from eth_utils import keccak
from typing import Union

def compute_invoice_key(supplierId: Union[str, int], buyerId: Union[str, int], amountCents: Union[int, str, int], currency: str, invoiceDate: str) -> str:
    """Compute keccak256 hash of the canonical invoice string.
    Mirrors the JavaScript implementation in lib/fingerprint.js.
    Returns a hex string with 0x prefix.
    """
    if not (supplierId and buyerId and currency and invoiceDate):
        raise ValueError("Missing required fields for invoice fingerprinting")

    clean_supplier = str(supplierId).strip().upper()
    clean_buyer = str(buyerId).strip().upper()
    clean_currency = str(currency).strip().upper()
    clean_date = str(invoiceDate).strip()

    if not __import__('re').match(r"\d{4}-\d{2}-\d{2}$", clean_date):
        raise ValueError(f"Invalid invoiceDate format: {clean_date}. Expected ISO YYYY-MM-DD.")

    try:
        amount_int = int(amountCents)
    except Exception as e:
        raise ValueError(f"Invalid amountCents: {amountCents}. Must be an integer.") from e
    if amount_int < 0:
        raise ValueError("amountCents cannot be negative")

    canonical = f"{clean_supplier}|{clean_buyer}|{amount_int}|{clean_currency}|{clean_date}"
    hash_bytes = keccak(text=canonical)
    return "0x" + hash_bytes.hex()
