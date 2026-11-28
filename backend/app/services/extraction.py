"""
Stage 3A PDF extraction service.
Extracts text from PDFs with a text layer and parses invoice fields.
No OCR — only PDFs with embedded text are supported.
"""
import re
import hashlib
from decimal import Decimal, InvalidOperation
from typing import Optional
from datetime import datetime

try:
    import fitz  # PyMuPDF
except ImportError:
    raise ImportError("PyMuPDF is required: pip install PyMuPDF")

from .fingerprint import compute_invoice_key

# Fields required to compute a canonical key
_KEY_FIELDS = {"invoice_number", "supplier_id", "buyer_id", "invoice_date", "total_amount_cents", "currency"}

# Required for validation warnings
_REQUIRED_FIELDS = {"invoice_number", "supplier_id", "buyer_id", "invoice_date", "total_amount_cents", "currency"}

SYNTHETIC_FOOTER = "SYNTHETIC DEMO DATA - NOT A REAL INVOICE"


# ---------------------------------------------------------------------------
# Step 1: raw text extraction
# ---------------------------------------------------------------------------

def extract_text(pdf_bytes: bytes) -> str:
    """Extract all text from a PDF binary blob.

    Raises ValueError if the bytes are not a valid PDF, the document is empty,
    or no text layer is found.
    """
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("Not a valid PDF: file does not start with %PDF header.")
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"Failed to open PDF: {exc}") from exc

    if doc.page_count == 0:
        doc.close()
        raise ValueError("PDF has no pages.")

    texts = []
    for page in doc:
        t = page.get_text("text")
        if t:
            texts.append(t)
    doc.close()

    if not texts:
        raise ValueError(
            "PDF contains no text layer. Only PDFs with embedded text are supported; "
            "scanned images require OCR which is not implemented."
        )
    return "\n".join(texts)


# ---------------------------------------------------------------------------
# Step 2: money parsing
# ---------------------------------------------------------------------------

def _parse_money_cents(raw: str) -> Optional[int]:
    """Parse a money string like '$100,000.00' or '99,500.00' into integer cents.

    Never uses float arithmetic. Returns None if the value cannot be parsed.
    """
    if raw is None:
        return None
    cleaned = raw.strip().lstrip("$").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        d = Decimal(cleaned)
        return int(d * 100)
    except InvalidOperation:
        return None


def _parse_number(raw: str) -> Optional[int]:
    """Parse a plain integer quantity. Returns None on failure."""
    if raw is None:
        return None
    try:
        return int(raw.strip().replace(",", ""))
    except (ValueError, AttributeError):
        return None


# ---------------------------------------------------------------------------
# Step 3: date normalisation
# ---------------------------------------------------------------------------

_DATE_FORMATS = [
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d %b %Y",    # e.g. "20 Nov 2026"
    "%d %B %Y",    # e.g. "20 November 2026"
]


def _normalise_date(raw: str) -> Optional[str]:
    """Return ISO YYYY-MM-DD or None."""
    if not raw:
        return None
    raw = raw.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Step 4: field parsing
# ---------------------------------------------------------------------------

# Mapping from label (lower) -> (field_name, parser)
_LABEL_MAP = {
    "invoice number":   ("invoice_number", str),
    "supplier":         ("supplier_name", str),
    "supplier id":      ("supplier_id", str),
    "supplier tax id":  ("supplier_tax_id", str),
    "buyer":            ("buyer_name", str),
    "buyer id":         ("buyer_id", str),
    "buyer tax id":     ("buyer_tax_id", str),
    "invoice date":     ("invoice_date", _normalise_date),
    "due date":         ("due_date", _normalise_date),
    "currency":         ("currency", lambda x: x.strip().upper()),
    "description":      ("description", str),
    "quantity":         ("quantity", _parse_number),
    "unit price":       ("unit_price_cents", _parse_money_cents),
    "tax amount":       ("tax_amount_cents", _parse_money_cents),
    "total amount":     ("total_amount_cents", _parse_money_cents),
    "payment terms":    ("payment_terms", str),
}

# Sorted by label length descending so "supplier tax id" is matched before "supplier id"
_SORTED_LABELS = sorted(_LABEL_MAP.keys(), key=len, reverse=True)

_LINE_PATTERN = re.compile(
    r"^\s*(?P<label>[A-Za-z][A-Za-z\s]+?)\s*:\s*(?P<value>.+?)\s*$"
)


def parse_invoice_fields(text: str) -> dict:
    """Parse labeled invoice fields from extracted PDF text.

    Returns a dict with:
      - all parsed field values (None for missing/unparseable)
      - missing_fields: list of required field names that are absent
      - warnings: list of data-quality warning strings
    """
    fields: dict = {
        "invoice_number": None,
        "supplier_name": None,
        "supplier_id": None,
        "supplier_tax_id": None,
        "buyer_name": None,
        "buyer_id": None,
        "buyer_tax_id": None,
        "invoice_date": None,
        "due_date": None,
        "currency": None,
        "description": None,
        "quantity": None,
        "unit_price_cents": None,
        "tax_amount_cents": None,
        "total_amount_cents": None,
        "payment_terms": None,
    }

    for raw_line in text.splitlines():
        line = raw_line.strip()
        # Skip the synthetic footer line
        if SYNTHETIC_FOOTER.lower() in line.lower():
            continue
        m = _LINE_PATTERN.match(line)
        if not m:
            continue
        label_raw = m.group("label").strip()
        value_raw = m.group("value").strip()
        label_lower = label_raw.lower()

        for label_key in _SORTED_LABELS:
            if label_lower == label_key:
                field_name, parser = _LABEL_MAP[label_key]
                try:
                    parsed = parser(value_raw)
                except Exception:
                    parsed = None
                fields[field_name] = parsed
                break

    # Compute missing required fields
    missing_fields = [f for f in sorted(_REQUIRED_FIELDS) if not fields.get(f)]

    # Collect warnings
    warnings: list[str] = []

    inv_date = fields.get("invoice_date")
    due_date = fields.get("due_date")
    if inv_date and due_date:
        try:
            if due_date < inv_date:
                warnings.append(
                    f"Due date ({due_date}) is earlier than invoice date ({inv_date})."
                )
        except TypeError:
            pass

    tax = fields.get("tax_amount_cents")
    total = fields.get("total_amount_cents")
    if tax is not None and total is not None and tax > total:
        warnings.append(
            f"Tax amount ({tax} cents) exceeds total amount ({total} cents)."
        )

    fields["missing_fields"] = missing_fields
    fields["warnings"] = warnings
    return fields


# ---------------------------------------------------------------------------
# Step 5: canonical key computation
# ---------------------------------------------------------------------------

def compute_key(fields: dict) -> Optional[str]:
    """Compute the canonical invoice key using the fingerprint function.

    Uses: supplier_id, buyer_id, total_amount_cents, currency, invoice_date.
    Returns None if any required field is missing.
    """
    required = ["supplier_id", "buyer_id", "total_amount_cents", "currency", "invoice_date"]
    for f in required:
        if not fields.get(f):
            return None
    try:
        return compute_invoice_key(
            supplierId=fields["supplier_id"],
            buyerId=fields["buyer_id"],
            amountCents=fields["total_amount_cents"],
            currency=fields["currency"],
            invoiceDate=fields["invoice_date"],
        )
    except (ValueError, Exception):
        return None


# ---------------------------------------------------------------------------
# Convenience: SHA-256 of raw bytes
# ---------------------------------------------------------------------------

def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
