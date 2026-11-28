from fastapi import APIRouter, HTTPException
from ..services.blockchain import BlockchainUnavailableError, blockchain

router = APIRouter(prefix="/api", tags=["blockchain"])

@router.get("/blockchain/status")
def status():
    try:
        return blockchain.get_status()
    except BlockchainUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))

@router.get("/invoices/{invoice_key}")
def invoice(invoice_key: str):
    try:
        return blockchain.get_invoice(invoice_key)
    except BlockchainUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/invoices/{invoice_key}/history")
def invoice_history(invoice_key: str):
    try:
        return blockchain.get_invoice_history(invoice_key)
    except BlockchainUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/invoices/{invoice_key}/capacity")
def invoice_capacity(invoice_key: str):
    try:
        return blockchain.get_invoice_capacity(invoice_key)
    except BlockchainUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
