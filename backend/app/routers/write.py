"""Write API router for FinTrust backend Stage 2C / Stage 3C-1.
Provides POST endpoints for invoice registration, financing requests, approvals,
rejections, and duplicate flagging.
All endpoints sign transactions with server-side bank private keys (DEMO-ONLY role
selector, not authentication), wait for receipt confirmation, decode ABI events,
and persist Transaction / FinancingRequest rows in SQLite.
"""

import time
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import SessionLocal
from ..services.blockchain import BlockchainUnavailableError, ContractRevertError, blockchain

router = APIRouter(prefix="/api", tags=["write"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _explorer_url(tx_hash: str) -> str:
    base = (settings.explorer_base_url or "https://testnet.snowscan.xyz").rstrip("/")
    return f"{base}/tx/{tx_hash}"


def _persist_pending_tx(
    db: Session,
    tx_hash: str,
    invoice_key: str,
    institution: str,
    amount: int,
    action: str | None = None,
) -> models.Transaction:
    tx_rec = models.Transaction(
        tx_hash=tx_hash,
        action=action,
        invoice_key=invoice_key,
        institution=institution,
        amount=amount,
        timestamp=int(time.time()),
        status="PENDING",
    )
    db.add(tx_rec)
    db.commit()
    db.refresh(tx_rec)
    return tx_rec


def _finalize_tx(db: Session, tx_rec: models.Transaction | None, result: dict) -> None:
    if tx_rec is None:
        return
    tx_rec.status = result.get("status", "PENDING_UNKNOWN")
    tx_rec.block_number = result.get("block_number")
    tx_rec.gas_used = result.get("gas_used")
    db.commit()
    db.refresh(tx_rec)


def _normalize_result(raw, fallback_invoice_key: str) -> dict:
    """Support both dict returns from Stage 3C-1 and plain str tx_hash from legacy mocks."""
    if isinstance(raw, str):
        return {
            "tx_hash": raw,
            "status": "CONFIRMED",
            "block_number": None,
            "gas_used": None,
            "invoice_key": fallback_invoice_key,
        }
    return raw


def _build_response(result: dict, extra: dict | None = None) -> JSONResponse | schemas.TxResponse:
    tx_hash = result["tx_hash"]
    tx_status = result["status"]
    payload = schemas.TxResponse(
        tx_hash=tx_hash,
        status=tx_status,
        block_number=result.get("block_number"),
        explorer_url=_explorer_url(tx_hash),
        **(extra or {}),
    )
    if tx_status == "PENDING_UNKNOWN":
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=payload.model_dump())
    return payload


def _run_write(db: Session, invoice_key: str, institution: str, amount: int, fn_call, action: str | None = None):
    tx_holder: list[models.Transaction] = []

    def on_broadcast(tx_hash: str) -> None:
        tx_holder.append(_persist_pending_tx(db, tx_hash, invoice_key, institution, amount, action=action))

    try:
        raw = fn_call(on_broadcast)
    except BlockchainUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except ContractRevertError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))

    result = _normalize_result(raw, invoice_key)
    if not tx_holder:
        # Legacy/direct mock that did not invoke on_broadcast
        tx_holder.append(_persist_pending_tx(db, result["tx_hash"], invoice_key, institution, amount, action=action))
    _finalize_tx(db, tx_holder[0], result)
    return result


@router.post("/invoices/{invoice_key}/register", response_model=schemas.TxResponse)
def register_invoice(
    invoice_key: str,
    req: schemas.RegisterInvoiceRequest,
    db: Session = Depends(get_db),
):
    if invoice_key != req.invoice_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path invoice_key does not match body invoice_key")
    bank = req.resolved_bank()
    result = _run_write(
        db,
        req.invoice_key,
        bank,
        req.invoice_value,
        lambda cb: blockchain.register_invoice(
            invoice_key=req.invoice_key,
            doc_hash=req.doc_hash,
            invoice_value=req.invoice_value,
            advance_rate_bps=req.advance_rate_bps,
            bank_id=bank,
            on_broadcast=cb,
        ),
        action="REGISTER",
    )
    if result.get("status") == "CONFIRMED":
        try:
            existing_inv = db.query(models.Invoice).filter_by(doc_hash=req.doc_hash).first()
            if existing_inv is None:
                max_fin = result.get("max_financeable_cents")
                if max_fin is None:
                    max_fin = (req.invoice_value * req.advance_rate_bps) // 10000
                inv = models.Invoice(
                    invoice_key=result.get("invoice_key") or req.invoice_key,
                    doc_hash=req.doc_hash,
                    invoice_value=req.invoice_value,
                    max_financeable=max_fin,
                    registered_at=int(time.time()),
                    registered_by=bank,
                    status=models.InvoiceStatus.REGISTERED,
                )
                db.add(inv)
                db.commit()
        except Exception:
            db.rollback()
    return _build_response(
        result,
        {
            "invoice_key": result.get("invoice_key") or req.invoice_key,
            "max_financeable_cents": result.get("max_financeable_cents"),
        },
    )


@router.post("/invoices/{invoice_key}/request", response_model=schemas.TxResponse)
def request_financing(
    invoice_key: str,
    req: schemas.FinancingRequestBody,
    db: Session = Depends(get_db),
):
    if invoice_key != req.invoice_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path invoice_key does not match body invoice_key")
    bank = req.resolved_bank()
    result = _run_write(
        db,
        req.invoice_key,
        bank,
        req.amount,
        lambda cb: blockchain.request_financing(
            invoice_key=req.invoice_key,
            amount=req.amount,
            bank_id=bank,
            on_broadcast=cb,
        ),
        action="REQUEST",
    )
    req_id = result.get("request_id")
    req_status = result.get("request_status")
    reject_reason = result.get("reject_reason")
    if result.get("status") == "CONFIRMED" and req_id is not None:
        try:
            fr = models.FinancingRequest(
                request_id=req_id,
                invoice_key=req.invoice_key,
                institution=bank,
                amount=req.amount,
                status=models.RequestStatus(req_status or "PENDING"),
                reason=models.RejectReason(reject_reason or "NONE"),
            )
            db.add(fr)
            db.commit()
        except Exception:
            db.rollback()

    return _build_response(
        result,
        {
            "invoice_key": req.invoice_key,
            "request_id": req_id,
            "request_status": req_status,
            "reject_reason": reject_reason,
        },
    )


@router.post("/invoices/{invoice_key}/approve", response_model=schemas.TxResponse)
def approve_financing(
    invoice_key: str,
    req: schemas.ApproveRejectRequest,
    db: Session = Depends(get_db),
):
    if invoice_key != req.invoice_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path invoice_key does not match body invoice_key")
    bank = req.resolved_bank()
    result = _run_write(
        db,
        req.invoice_key,
        bank,
        0,
        lambda cb: blockchain.approve_financing(
            request_id=req.request_id,
            bank_id=bank,
            invoice_key=req.invoice_key,
            on_broadcast=cb,
        ),
        action="APPROVE",
    )
    if result.get("status") == "CONFIRMED":
        try:
            fr = (
                db.query(models.FinancingRequest)
                .filter_by(request_id=result.get("request_id") or req.request_id)
                .first()
            )
            if fr is not None:
                fr.status = models.RequestStatus.APPROVED
                db.commit()
        except Exception:
            db.rollback()
    return _build_response(
        result,
        {
            "invoice_key": req.invoice_key,
            "request_id": result.get("request_id") or req.request_id,
            "total_financed_cents": result.get("total_financed_cents"),
            "total_reserved_cents": result.get("total_reserved_cents"),
            "remaining_capacity_cents": result.get("remaining_capacity_cents"),
        },
    )


@router.post("/invoices/{invoice_key}/reject", response_model=schemas.TxResponse)
def reject_financing(
    invoice_key: str,
    req: schemas.ApproveRejectRequest,
    db: Session = Depends(get_db),
):
    if invoice_key != req.invoice_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path invoice_key does not match body invoice_key")
    bank = req.resolved_bank()
    result = _run_write(
        db,
        req.invoice_key,
        bank,
        0,
        lambda cb: blockchain.reject_financing(
            request_id=req.request_id,
            bank_id=bank,
            on_broadcast=cb,
        ),
        action="REJECT",
    )
    if result.get("status") == "CONFIRMED":
        try:
            fr = (
                db.query(models.FinancingRequest)
                .filter_by(request_id=result.get("request_id") or req.request_id)
                .first()
            )
            if fr is not None:
                fr.status = models.RequestStatus.REJECTED_BY_BANK
                db.commit()
        except Exception:
            db.rollback()
    return _build_response(
        result,
        {
            "invoice_key": req.invoice_key,
            "request_id": result.get("request_id") or req.request_id,
            "request_status": result.get("request_status"),
        },
    )


@router.post("/invoices/{invoice_key}/duplicate", response_model=schemas.TxResponse)
def flag_duplicate(
    invoice_key: str,
    req: schemas.DuplicateFlagRequest,
    db: Session = Depends(get_db),
):
    if invoice_key != req.invoice_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path invoice_key does not match body invoice_key")
    bank = req.resolved_bank()
    result = _run_write(
        db,
        req.invoice_key,
        bank,
        0,
        lambda cb: blockchain.flag_duplicate(
            invoice_key=req.invoice_key,
            new_doc_hash=req.new_doc_hash,
            similarity_bps=req.similarity_bps,
            bank_id=bank,
            on_broadcast=cb,
        ),
        action="DUPLICATE",
    )
    return _build_response(
        result,
        {
            "invoice_key": req.invoice_key,
            "duplicate_attempts": result.get("duplicate_attempts"),
        },
    )
