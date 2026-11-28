"""
Stage 3B: Analysis router.
POST /api/documents/{document_id}/analyze  — run full analysis and store result.
GET  /api/documents/{document_id}/analysis — return latest stored analysis.

Blockchain check is OPTIONAL, READ-ONLY, fails soft (always returns HTTP 200).
No blockchain writes.
"""
import json
import datetime
from datetime import timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import SessionLocal
from ..services.similarity import compare_documents
from ..services.anomaly import detect_anomalies
from ..services.risk import compute_risk
from ..services import risk_config as _cfg

router = APIRouter(prefix="/api/documents", tags=["analysis"])

MAX_BLOCKCHAIN_TIMEOUT = 5  # seconds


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
# Internal: find best duplicate match among earlier documents
# ---------------------------------------------------------------------------

def _find_best_match(
    document: models.InvoiceDocument,
    fields: dict,
    db: Session,
) -> Optional[dict]:
    """
    Compare against all documents with smaller id.
    Priority: EXACT_FILE > SAME_FINGERPRINT > highest SIMILAR score.
    Ties: earliest document (smallest id).
    Returns a best-match dict or None if no match.
    """
    earlier = (
        db.query(models.InvoiceDocument)
        .filter(models.InvoiceDocument.id < document.id)
        .order_by(models.InvoiceDocument.id.asc())
        .all()
    )
    if not earlier:
        return None

    best_exact = None
    best_fingerprint = None
    best_similar: Optional[tuple[float, dict]] = None  # (score, match_dict)

    text_a = document.extracted_text or ""

    for other in earlier:
        other_fields = json.loads(other.fields_json) if other.fields_json else {}
        text_b = other.extracted_text or ""

        # --- EXACT_FILE: same SHA-256 ---
        if document.file_sha256 == other.file_sha256:
            if best_exact is None:  # earliest wins
                best_exact = {
                    "duplicate_type": "EXACT_FILE",
                    "similarity": 1.0,
                    "matched_document_id": other.id,
                    "matched_invoice_key": other.invoice_key,
                    "matching_fields": [],
                    "differences": [],
                }
            continue  # no need for field comparison

        # --- SAME_FINGERPRINT: same non-null invoice_key, different file ---
        if (document.invoice_key and other.invoice_key
                and document.invoice_key == other.invoice_key):
            cmp = compare_documents(fields, other_fields, text_a, text_b)
            if best_fingerprint is None:
                best_fingerprint = {
                    "duplicate_type": "SAME_FINGERPRINT",
                    "similarity": cmp["score"],
                    "matched_document_id": other.id,
                    "matched_invoice_key": other.invoice_key,
                    "matching_fields": cmp["matching_fields"],
                    "differences": cmp["differences"],
                }
            continue

        # --- SIMILAR: structural similarity >= threshold ---
        cmp = compare_documents(fields, other_fields, text_a, text_b)
        threshold = _cfg.SIMILAR_THRESHOLD
        if cmp["score"] >= threshold:
            if best_similar is None or cmp["score"] > best_similar[0]:
                best_similar = (cmp["score"], {
                    "duplicate_type": "SIMILAR",
                    "similarity": cmp["score"],
                    "matched_document_id": other.id,
                    "matched_invoice_key": other.invoice_key,
                    "matching_fields": cmp["matching_fields"],
                    "differences": cmp["differences"],
                })

    # Priority order
    if best_exact:
        return best_exact
    if best_fingerprint:
        return best_fingerprint
    if best_similar:
        return best_similar[1]
    return None


# ---------------------------------------------------------------------------
# Internal: soft blockchain check
# ---------------------------------------------------------------------------

def _check_chain(invoice_key: str) -> schemas.BlockchainVerification:
    try:
        import signal  # noqa – not available on all platforms
        # Import the lazy-init singleton pattern used elsewhere
        from ..services.blockchain import blockchain
        inv = blockchain.get_invoice(invoice_key)
        return schemas.BlockchainVerification(
            available=True,
            exists=True,
            status=inv.get("status"),
            remaining_capacity_cents=inv.get("remainingCapacity"),
            error=None,
        )
    except Exception as exc:
        return schemas.BlockchainVerification(
            available=False,
            exists=None,
            status=None,
            remaining_capacity_cents=None,
            error=str(exc),
        )


# ---------------------------------------------------------------------------
# POST /api/documents/{document_id}/analyze
# ---------------------------------------------------------------------------

@router.post("/{document_id}/analyze", response_model=schemas.AnalysisResponse)
def analyze_document(
    document_id: int,
    check_chain: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    # --- Fetch document ---
    doc = db.get(models.InvoiceDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found.")

    fields = json.loads(doc.fields_json) if doc.fields_json else {}

    if not doc.invoice_key:
        raise HTTPException(
            status_code=422,
            detail=(
                "This document has no canonical invoice key. "
                "Please correct the required fields (supplier_id, buyer_id, total_amount_cents, "
                "currency, invoice_date) via PUT /api/documents/{id}/fields before analyzing."
            ),
        )

    # --- Find best match ---
    best_match = _find_best_match(doc, fields, db)

    # --- Detect anomalies ---
    anomalies = detect_anomalies(db, doc, fields)

    # --- Compute risk ---
    risk = compute_risk(best_match, anomalies)

    # --- Blockchain verification (optional, fails soft) ---
    bc_verification: Optional[schemas.BlockchainVerification] = None
    if check_chain:
        # Use matched key if available, else document's own key
        key_to_check = (best_match.get("matched_invoice_key") if best_match else None) or doc.invoice_key
        bc_verification = _check_chain(key_to_check)

    # --- Persist analysis ---
    analysis = models.InvoiceAnalysis(
        document_id=document_id,
        risk_score=risk["risk_score"],
        risk_level=risk["risk_level"],
        result_json=json.dumps(risk),
        created_at=datetime.datetime.now(timezone.utc),
    )
    db.add(analysis)

    # Update document status
    doc.status = "ANALYZED"
    doc.updated_at = datetime.datetime.now(timezone.utc)
    db.commit()
    db.refresh(analysis)

    return schemas.AnalysisResponse(
        document_id=document_id,
        risk_score=risk["risk_score"],
        risk_level=risk["risk_level"],
        duplicate_type=risk["duplicate_type"],
        duplicate_similarity=risk["duplicate_similarity"],
        matched_document_id=risk["matched_document_id"],
        matched_invoice_key=risk["matched_invoice_key"],
        matching_fields=risk["matching_fields"],
        differences=risk["differences"],
        detected_anomalies=[schemas.AnomalyResult(**a) for a in risk["detected_anomalies"]],
        explanation=risk["explanation"],
        recommendation=risk["recommendation"],
        disclaimer=risk["disclaimer"],
        blockchain_verification=bc_verification,
    )


# ---------------------------------------------------------------------------
# GET /api/documents/{document_id}/analysis
# ---------------------------------------------------------------------------

@router.get("/{document_id}/analysis", response_model=schemas.AnalysisRecord)
def get_analysis(document_id: int, db: Session = Depends(get_db)):
    doc = db.get(models.InvoiceDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found.")

    analysis = (
        db.query(models.InvoiceAnalysis)
        .filter(models.InvoiceAnalysis.document_id == document_id)
        .order_by(models.InvoiceAnalysis.id.desc())
        .first()
    )
    if analysis is None:
        raise HTTPException(
            status_code=404,
            detail=f"No analysis found for document {document_id}. Run POST /analyze first.",
        )

    return schemas.AnalysisRecord(
        id=analysis.id,
        document_id=analysis.document_id,
        risk_score=analysis.risk_score,
        risk_level=analysis.risk_level,
        result_json=analysis.result_json,
        created_at=analysis.created_at,
    )
