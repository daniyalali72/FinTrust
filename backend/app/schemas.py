'''Pydantic request and response schemas for FinTrust backend write API.'''

from pydantic import BaseModel, Field, conint, validator
from typing import Literal, Optional, Any
import datetime

class _BankSelectionMixin(BaseModel):
    # DEMO-ONLY role selector — not authentication.
    # Accepts 'bank' ("BANK_A" | "BANK_B") or legacy 'bank_id' ("A" | "B"), defaulting to BANK_A.
    bank: Optional[Literal["BANK_A", "BANK_B"]] = Field(
        default=None,
        description="DEMO-ONLY role selector: BANK_A or BANK_B",
    )
    bank_id: Optional[Literal["A", "B"]] = Field(
        default=None,
        description="Legacy bank identifier (A or B)",
    )

    def resolved_bank(self) -> Literal["BANK_A", "BANK_B"]:
        if self.bank is not None:
            return self.bank
        if self.bank_id == "B":
            return "BANK_B"
        return "BANK_A"


class RegisterInvoiceRequest(_BankSelectionMixin):
    invoice_key: str = Field(..., description="Hex string (bytes32) of the invoice fingerprint")
    doc_hash: str = Field(..., description="Hex string (bytes32) of the document hash")
    invoice_value: conint(gt=0) = Field(..., description="Total invoice amount in cents")
    advance_rate_bps: conint(gt=0, le=10000) = Field(..., description="Advance rate in basis points")


class FinancingRequestBody(_BankSelectionMixin):
    invoice_key: str
    amount: conint(gt=0)


class ApproveRejectRequest(_BankSelectionMixin):
    invoice_key: str
    request_id: conint(gt=0)


class DuplicateFlagRequest(_BankSelectionMixin):
    invoice_key: str
    new_doc_hash: str
    similarity_bps: conint(gt=0, le=10000)


class TxResponse(BaseModel):
    tx_hash: str
    status: str = Field(..., description="Transaction status: CONFIRMED, FAILED, PENDING_UNKNOWN")
    block_number: Optional[int] = None
    explorer_url: Optional[str] = None
    # Endpoint-specific decoded fields
    invoice_key: Optional[str] = None
    max_financeable_cents: Optional[int] = None
    request_id: Optional[int] = None
    request_status: Optional[str] = None
    reject_reason: Optional[str] = None
    total_financed_cents: Optional[int] = None
    total_reserved_cents: Optional[int] = None
    remaining_capacity_cents: Optional[int] = None
    duplicate_attempts: Optional[int] = None


# ---------------------------------------------------------------------------
# Stage 3A: Document upload / field correction schemas
# ---------------------------------------------------------------------------

class DocumentUploadResponse(BaseModel):
    document_id: int
    filename: str
    file_sha256: str
    fields: dict[str, Any]
    missing_fields: list[str]
    warnings: list[str]
    invoice_key: Optional[str]


class FieldCorrectionRequest(BaseModel):
    """Partial dict of correctable invoice fields."""
    invoice_number: Optional[str] = None
    supplier_name: Optional[str] = None
    supplier_id: Optional[str] = None
    supplier_tax_id: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_id: Optional[str] = None
    buyer_tax_id: Optional[str] = None
    invoice_date: Optional[str] = None   # ISO YYYY-MM-DD
    due_date: Optional[str] = None       # ISO YYYY-MM-DD
    currency: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[int] = None
    unit_price_cents: Optional[int] = None
    tax_amount_cents: Optional[int] = None
    total_amount_cents: Optional[int] = None
    payment_terms: Optional[str] = None


class DocumentResponse(BaseModel):
    document_id: int
    filename: str
    file_sha256: str
    file_size: int
    uploaded_by: str
    fields: Optional[dict[str, Any]]
    missing_fields: Optional[list[str]]
    warnings: Optional[list[str]]
    invoice_key: Optional[str]
    status: str
    created_at: Optional[datetime.datetime]
    updated_at: Optional[datetime.datetime]


# ---------------------------------------------------------------------------
# Stage 3B: Analysis schemas
# ---------------------------------------------------------------------------

class BlockchainVerification(BaseModel):
    available: bool
    exists: Optional[bool] = None
    status: Optional[Any] = None
    remaining_capacity_cents: Optional[int] = None
    error: Optional[str] = None


class AnomalyResult(BaseModel):
    code: str
    message: str
    points: int


class AnalysisResponse(BaseModel):
    document_id: int
    risk_score: int
    risk_level: str
    duplicate_type: str
    duplicate_similarity: Optional[float]
    matched_document_id: Optional[int]
    matched_invoice_key: Optional[str]
    matching_fields: list[str]
    differences: list[dict[str, Any]]
    detected_anomalies: list[AnomalyResult]
    explanation: list[str]
    recommendation: str
    disclaimer: str
    blockchain_verification: Optional[BlockchainVerification] = None


class AnalysisRecord(BaseModel):
    id: int
    document_id: int
    risk_score: int
    risk_level: str
    result_json: str
    created_at: Optional[datetime.datetime]


# ---------------------------------------------------------------------------
# Stage 3C-2: Dashboard, transactions, and registry read-only schemas
# ---------------------------------------------------------------------------

class DashboardStatsResponse(BaseModel):
    documents_total: int
    analyses_total: int
    duplicate_attempts_detected: int
    risk_counts: dict[str, int]
    invoices_registered: int
    financing_requests_total: int
    financing_by_status: dict[str, int]
    total_approved_cents: int
    transactions_by_status: dict[str, int]
    institutions: int = 2


class TransactionItem(BaseModel):
    id: int
    action: Optional[str] = None
    bank: str
    invoice_key: str
    tx_hash: str
    status: Optional[str] = None
    block_number: Optional[int] = None
    explorer_url: str
    created_at: int


class RegistryInvoiceItem(BaseModel):
    invoice_key: str
    invoice_value_cents: int
    max_financeable_cents: Optional[int] = None
    registered_by: str
    created_at: int
    tx_hash: Optional[str] = None
    explorer_url: Optional[str] = None
