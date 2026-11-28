"""
Stage 3A: Documents router — PDF upload, field correction, and listing.
No blockchain interaction. No live Fuji transactions.
"""
import json
import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import SessionLocal
from ..services.extraction import (
    compute_key,
    extract_text,
    parse_invoice_fields,
    sha256_hex,
)

router = APIRouter(prefix="/api/documents", tags=["documents"])

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


# ---------------------------------------------------------------------------
# DB dependency
# ---------------------------------------------------------------------------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _doc_to_response(doc: models.InvoiceDocument) -> schemas.DocumentResponse:
    fields_dict = json.loads(doc.fields_json) if doc.fields_json else None
    missing = json.loads(doc.missing_fields_json) if doc.missing_fields_json else None
    warnings = json.loads(doc.warnings_json) if doc.warnings_json else None
    return schemas.DocumentResponse(
        document_id=doc.id,
        filename=doc.original_filename,
        file_sha256=doc.file_sha256,
        file_size=doc.file_size,
        uploaded_by=doc.uploaded_by,
        fields=fields_dict,
        missing_fields=missing,
        warnings=warnings,
        invoice_key=doc.invoice_key,
        status=doc.status,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


# ---------------------------------------------------------------------------
# POST /api/documents/upload
# ---------------------------------------------------------------------------

@router.post("/upload", response_model=schemas.DocumentUploadResponse, status_code=200)
async def upload_document(
    file: UploadFile = File(...),
    uploaded_by: str = Form(default="SUPPLIER"),
    db: Session = Depends(get_db),
):
    # --- Extension check ---
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are accepted (.pdf extension required).",
        )

    # --- Read and size-check ---
    pdf_bytes = await file.read()
    if len(pdf_bytes) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Maximum allowed size is 5 MB; got {len(pdf_bytes)} bytes.",
        )

    # --- Magic-byte check ---
    if not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content is not a valid PDF (missing %PDF header).",
        )

    # --- Extract text ---
    try:
        text = extract_text(pdf_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # --- Parse fields ---
    parsed = parse_invoice_fields(text)
    missing_fields = parsed.pop("missing_fields", [])
    warnings = parsed.pop("warnings", [])

    # --- Canonical key ---
    invoice_key = compute_key(parsed)

    # --- SHA-256 ---
    sha = sha256_hex(pdf_bytes)

    # --- Persist ---
    doc = models.InvoiceDocument(
        original_filename=filename,
        file_sha256=sha,
        file_size=len(pdf_bytes),
        uploaded_by=uploaded_by,
        extracted_text=text,
        fields_json=json.dumps(parsed),
        missing_fields_json=json.dumps(missing_fields),
        warnings_json=json.dumps(warnings),
        invoice_key=invoice_key,
        status="UPLOADED",
        created_at=datetime.datetime.utcnow(),
        updated_at=datetime.datetime.utcnow(),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    return schemas.DocumentUploadResponse(
        document_id=doc.id,
        filename=doc.original_filename,
        file_sha256=sha,
        fields=parsed,
        missing_fields=missing_fields,
        warnings=warnings,
        invoice_key=invoice_key,
    )


# ---------------------------------------------------------------------------
# PUT /api/documents/{document_id}/fields
# ---------------------------------------------------------------------------

@router.put("/{document_id}/fields", response_model=schemas.DocumentResponse)
def update_fields(
    document_id: int,
    body: schemas.FieldCorrectionRequest,
    db: Session = Depends(get_db),
):
    doc = db.get(models.InvoiceDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found.")

    # Merge corrections into existing fields
    existing = json.loads(doc.fields_json) if doc.fields_json else {}
    corrections = body.model_dump(exclude_none=True)

    # Type validation for numeric fields
    int_fields = {"quantity", "unit_price_cents", "tax_amount_cents", "total_amount_cents"}
    for k, v in corrections.items():
        if k in int_fields and not isinstance(v, int):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Field '{k}' must be an integer.",
            )

    existing.update(corrections)

    # Recompute missing fields and warnings
    missing_fields = [
        f for f in sorted(
            {"invoice_number", "supplier_id", "buyer_id", "invoice_date", "total_amount_cents", "currency"}
        )
        if not existing.get(f)
    ]

    warnings: list[str] = []
    inv_date = existing.get("invoice_date")
    due_date = existing.get("due_date")
    if inv_date and due_date and due_date < inv_date:
        warnings.append(f"Due date ({due_date}) is earlier than invoice date ({inv_date}).")
    tax = existing.get("tax_amount_cents")
    total = existing.get("total_amount_cents")
    if tax is not None and total is not None and tax > total:
        warnings.append(f"Tax amount ({tax} cents) exceeds total amount ({total} cents).")

    # Recompute key
    invoice_key = compute_key(existing)

    doc.fields_json = json.dumps(existing)
    doc.missing_fields_json = json.dumps(missing_fields)
    doc.warnings_json = json.dumps(warnings)
    doc.invoice_key = invoice_key
    doc.status = "REVIEWED"
    doc.updated_at = datetime.datetime.utcnow()
    db.commit()
    db.refresh(doc)

    return _doc_to_response(doc)


# ---------------------------------------------------------------------------
# GET /api/documents/{document_id}
# ---------------------------------------------------------------------------

@router.get("/{document_id}", response_model=schemas.DocumentResponse)
def get_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.get(models.InvoiceDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found.")
    return _doc_to_response(doc)


# ---------------------------------------------------------------------------
# GET /api/documents  (list, newest first)
# ---------------------------------------------------------------------------

@router.get("", response_model=list[schemas.DocumentResponse])
def list_documents(db: Session = Depends(get_db)):
    docs = (
        db.query(models.InvoiceDocument)
        .order_by(models.InvoiceDocument.id.desc())
        .all()
    )
    return [_doc_to_response(d) for d in docs]
