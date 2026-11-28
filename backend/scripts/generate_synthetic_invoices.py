"""
Generate synthetic invoice PDFs for FinTrust Stage 3A demo.
All generated files are labeled: SYNTHETIC DEMO DATA - NOT A REAL INVOICE
Run from project root: python backend/scripts/generate_synthetic_invoices.py
"""
import shutil
from pathlib import Path

try:
    import fitz  # PyMuPDF
except ImportError:
    raise ImportError("PyMuPDF is required: pip install PyMuPDF")

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "sample_invoices"
FOOTER_TEXT = "SYNTHETIC DEMO DATA - NOT A REAL INVOICE"

FIELD_ORDER = [
    "Invoice Number",
    "Supplier",
    "Supplier ID",
    "Supplier Tax ID",
    "Buyer",
    "Buyer ID",
    "Buyer Tax ID",
    "Invoice Date",
    "Due Date",
    "Currency",
    "Description",
    "Quantity",
    "Unit Price",
    "Tax Amount",
    "Total Amount",
    "Payment Terms",
]


def _build_pdf(fields: dict, font_size: float = 11.0, line_spacing: float = 18.0) -> bytes:
    """Build a PDF with labeled lines and a synthetic-data footer. Returns bytes."""
    doc = fitz.open()
    page = doc.new_page()
    # Title
    page.insert_text((50, 50), "INVOICE", fontsize=16, fontname="Helvetica-Bold")
    y = 90
    for label in FIELD_ORDER:
        value = fields.get(label, "")
        line = f"{label}: {value}"
        page.insert_text((50, y), line, fontsize=font_size, fontname="Helvetica")
        y += line_spacing
    # Footer
    footer_y = page.rect.height - 30
    page.insert_text((50, footer_y), FOOTER_TEXT, fontsize=8, fontname="Helvetica-Oblique")
    buf = doc.tobytes()
    doc.close()
    return buf


def _build_pdf_alt(fields: dict) -> bytes:
    """Alternate layout: different font and spacing (for file 03)."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), "INVOICE DOCUMENT", fontsize=14, fontname="Helvetica-Bold")
    y = 110
    for label in FIELD_ORDER:
        value = fields.get(label, "")
        line = f"{label}: {value}"
        page.insert_text((60, y), line, fontsize=10.0, fontname="Courier")
        y += 22.0
    footer_y = page.rect.height - 30
    page.insert_text((60, footer_y), FOOTER_TEXT, fontsize=8, fontname="Helvetica-Oblique")
    buf = doc.tobytes()
    doc.close()
    return buf


# --- Invoice data definitions ---
INV_001_FIELDS = {
    "Invoice Number": "INV-001",
    "Supplier": "ABC Traders",
    "Supplier ID": "SUP-001",
    "Supplier Tax ID": "TAX-ABC-001",
    "Buyer": "XYZ Industries",
    "Buyer ID": "BUY-001",
    "Buyer Tax ID": "TAX-XYZ-001",
    "Invoice Date": "2026-11-20",
    "Due Date": "2026-12-20",
    "Currency": "USD",
    "Description": "Industrial machinery",
    "Quantity": "10",
    "Unit Price": "9,500.00",
    "Tax Amount": "$5,000.00",
    "Total Amount": "$100,000.00",
    "Payment Terms": "Net 30",
}

INV_999_FIELDS = {**INV_001_FIELDS, "Invoice Number": "INV-999"}

INV_002_FIELDS = {
    **INV_001_FIELDS,
    "Invoice Number": "INV-002",
    "Invoice Date": "2026-11-21",
    "Total Amount": "$99,500.00",
}

INV_005_FIELDS = {
    "Invoice Number": "INV-003",
    "Supplier": "Global Supplies Co",
    "Supplier ID": "SUP-002",
    "Supplier Tax ID": "TAX-GS-002",
    "Buyer": "Metro Corp",
    "Buyer ID": "BUY-002",
    "Buyer Tax ID": "TAX-MC-002",
    "Invoice Date": "2026-10-15",
    "Due Date": "2026-11-15",
    "Currency": "USD",
    "Description": "Office furniture and equipment",
    "Quantity": "5",
    "Unit Price": "3,650.00",
    "Tax Amount": "$0.00",
    "Total Amount": "$18,250.00",
    "Payment Terms": "Net 45",
}

INV_006_FIELDS = {
    "Invoice Number": "INV-004",
    "Supplier": "BigCo International",
    "Supplier ID": "SUP-003",
    "Supplier Tax ID": "TAX-BI-003",
    "Buyer": "MegaBuy Ltd",
    "Buyer ID": "BUY-003",
    "Buyer Tax ID": "TAX-MB-003",
    "Invoice Date": "2026-11-25",
    "Due Date": "2026-11-01",   # EARLIER than invoice date (anomalous)
    "Currency": "USD",
    "Description": "Heavy industrial equipment bulk order",
    "Quantity": "100",
    "Unit Price": "9,000.00",
    "Tax Amount": "$1,600,000.00",
    "Total Amount": "$2,500,000.00",
    "Payment Terms": "Net 7",
}


def _with_supplier_suffix(fields: dict, supplier_id_suffix: str) -> dict:
    """Return a copy of fields with SUP-001 suffixed as SUP-001-<suffix> when suffix is non-empty."""
    if not supplier_id_suffix:
        return fields
    out = dict(fields)
    if out.get("Supplier ID") == "SUP-001":
        out["Supplier ID"] = f"SUP-001-{supplier_id_suffix}"
    return out


def generate_all(output_dir: Path = OUTPUT_DIR, supplier_id_suffix: str = "") -> list[Path]:
    """Generate all 6 synthetic PDFs. Returns list of created paths."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    created = []

    # 01: original
    p1 = output_dir / "01_original_INV-001.pdf"
    data1 = _build_pdf(_with_supplier_suffix(INV_001_FIELDS, supplier_id_suffix))
    p1.write_bytes(data1)
    created.append(p1)

    # 02: exact byte-identical copy of file 1
    p2 = output_dir / "02_exact_duplicate.pdf"
    p2.write_bytes(data1)
    created.append(p2)

    # 03: modified invoice number, alt layout
    p3 = output_dir / "03_modified_number_INV-999.pdf"
    p3.write_bytes(_build_pdf_alt(_with_supplier_suffix(INV_999_FIELDS, supplier_id_suffix)))
    created.append(p3)

    # 04: modified amount and date
    p4 = output_dir / "04_modified_amount_date.pdf"
    p4.write_bytes(_build_pdf(_with_supplier_suffix(INV_002_FIELDS, supplier_id_suffix)))
    created.append(p4)

    # 05: unrelated legitimate invoice
    p5 = output_dir / "05_unrelated_legit.pdf"
    p5.write_bytes(_build_pdf(_with_supplier_suffix(INV_005_FIELDS, supplier_id_suffix)))
    created.append(p5)

    # 06: anomalous invoice
    p6 = output_dir / "06_anomalous.pdf"
    p6.write_bytes(_build_pdf(_with_supplier_suffix(INV_006_FIELDS, supplier_id_suffix)))
    created.append(p6)

    return created


if __name__ == "__main__":
    files = generate_all()
    print(f"Generated {len(files)} synthetic invoice PDFs in {OUTPUT_DIR}:")
    for f in files:
        print(f"  {f.name}")
