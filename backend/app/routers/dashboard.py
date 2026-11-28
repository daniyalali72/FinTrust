"""
Stage 3C-2: Read-only dashboard, transactions, and registry endpoints for the frontend.
All queries read from the local SQLite database only — no blockchain calls.
"""
import json
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import SessionLocal

router = APIRouter(prefix="/api", tags=["dashboard"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _explorer_url(tx_hash: str) -> str:
    base = (settings.explorer_base_url or "https://testnet.snowscan.xyz").rstrip("/")
    return f"{base}/tx/{tx_hash}"


@router.get("/dashboard/stats", response_model=schemas.DashboardStatsResponse)
def get_dashboard_stats(db: Session = Depends(get_db)):
    documents_total = db.query(models.InvoiceDocument).count()
    all_analyses = (
        db.query(models.InvoiceAnalysis)
        .order_by(models.InvoiceAnalysis.id.asc())
        .all()
    )
    analyses_total = len(all_analyses)

    # Latest analysis per document_id (ordered asc, so later overwrites earlier)
    latest_by_doc: dict[int, models.InvoiceAnalysis] = {}
    for a in all_analyses:
        latest_by_doc[a.document_id] = a

    risk_counts = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    duplicate_attempts_detected = 0
    for a in latest_by_doc.values():
        if a.risk_level in risk_counts:
            risk_counts[a.risk_level] += 1
        try:
            res = json.loads(a.result_json) if a.result_json else {}
        except Exception:
            res = {}
        dup_type = res.get("duplicate_type", "NONE")
        if dup_type and dup_type != "NONE":
            duplicate_attempts_detected += 1

    invoices_registered = db.query(models.Invoice).count()

    requests = db.query(models.FinancingRequest).all()
    financing_requests_total = len(requests)
    financing_by_status = {
        "PENDING": 0,
        "APPROVED": 0,
        "REJECTED_BY_CONTRACT": 0,
        "REJECTED_BY_BANK": 0,
    }
    total_approved_cents = 0
    for fr in requests:
        st = fr.status.value if hasattr(fr.status, "value") else str(fr.status)
        if st in financing_by_status:
            financing_by_status[st] += 1
        if st == "APPROVED":
            total_approved_cents += int(fr.amount or 0)

    txs = db.query(models.Transaction).all()
    transactions_by_status = {
        "PENDING": 0,
        "CONFIRMED": 0,
        "FAILED": 0,
        "PENDING_UNKNOWN": 0,
    }
    for tx in txs:
        st = (tx.status or "PENDING").upper()
        if st in transactions_by_status:
            transactions_by_status[st] += 1

    return schemas.DashboardStatsResponse(
        documents_total=documents_total,
        analyses_total=analyses_total,
        duplicate_attempts_detected=duplicate_attempts_detected,
        risk_counts=risk_counts,
        invoices_registered=invoices_registered,
        financing_requests_total=financing_requests_total,
        financing_by_status=financing_by_status,
        total_approved_cents=total_approved_cents,
        transactions_by_status=transactions_by_status,
        institutions=2,
    )


@router.get("/transactions", response_model=list[schemas.TransactionItem])
def list_transactions(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(models.Transaction)
        .order_by(models.Transaction.id.desc())
        .limit(limit)
        .all()
    )
    return [
        schemas.TransactionItem(
            id=r.id,
            action=r.action,
            bank=r.institution,
            invoice_key=r.invoice_key,
            tx_hash=r.tx_hash,
            status=r.status,
            block_number=r.block_number,
            explorer_url=_explorer_url(r.tx_hash),
            created_at=r.timestamp,
        )
        for r in rows
    ]


@router.get("/registry/invoices", response_model=list[schemas.RegistryInvoiceItem])
def list_registry_invoices(db: Session = Depends(get_db)):
    invoices = (
        db.query(models.Invoice)
        .order_by(models.Invoice.id.desc())
        .all()
    )
    # Index latest registration transaction per invoice_key
    txs = (
        db.query(models.Transaction)
        .order_by(models.Transaction.id.desc())
        .all()
    )
    latest_reg_tx: dict[str, models.Transaction] = {}
    for tx in txs:
        if tx.invoice_key not in latest_reg_tx and (tx.action == "REGISTER" or tx.action is None):
            latest_reg_tx[tx.invoice_key] = tx

    items: list[schemas.RegistryInvoiceItem] = []
    for inv in invoices:
        key = inv.invoice_key or inv.doc_hash
        reg_tx = latest_reg_tx.get(key)
        tx_hash = reg_tx.tx_hash if reg_tx else None
        items.append(
            schemas.RegistryInvoiceItem(
                invoice_key=key,
                invoice_value_cents=int(inv.invoice_value),
                max_financeable_cents=int(inv.max_financeable) if inv.max_financeable is not None else None,
                registered_by=inv.registered_by,
                created_at=int(inv.registered_at),
                tx_hash=tx_hash,
                explorer_url=_explorer_url(tx_hash) if tx_hash else None,
            )
        )
    return items
