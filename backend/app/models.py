"""
SQLAlchemy models for FinTrust backend.
"""

from sqlalchemy import Column, Integer, String, BigInteger, Enum, Date, Numeric
from sqlalchemy.orm import relationship
from .database import Base
import enum

class InvoiceStatus(str, enum.Enum):
    NONE = "NONE"
    REGISTERED = "REGISTERED"
    PARTIALLY_FINANCED = "PARTIALLY_FINANCED"
    FULLY_FINANCED = "FULLY_FINANCED"

class Invoice(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True, index=True)
    invoice_key = Column(String, nullable=True, index=True)
    doc_hash = Column(String, nullable=False, unique=True)
    invoice_value = Column(BigInteger, nullable=False)
    max_financeable = Column(BigInteger, nullable=False)
    total_financed = Column(BigInteger, default=0)
    total_reserved = Column(BigInteger, default=0)
    registered_at = Column(Integer, nullable=False)  # timestamp
    registered_by = Column(String, nullable=False)
    duplicate_attempts = Column(Integer, default=0)
    status = Column(Enum(InvoiceStatus), default=InvoiceStatus.NONE)

class RequestStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED_BY_CONTRACT = "REJECTED_BY_CONTRACT"
    REJECTED_BY_BANK = "REJECTED_BY_BANK"

class RejectReason(str, enum.Enum):
    NONE = "NONE"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    INVOICE_FULLY_FINANCED = "INVOICE_FULLY_FINANCED"

class FinancingRequest(Base):
    __tablename__ = "financing_requests"
    id = Column(Integer, primary_key=True, index=True)
    request_id = Column(BigInteger, nullable=True, index=True)
    invoice_key = Column(String, nullable=False, index=True)
    institution = Column(String, nullable=False)
    amount = Column(BigInteger, nullable=False)
    status = Column(Enum(RequestStatus), default=RequestStatus.PENDING)
    reason = Column(Enum(RejectReason), default=RejectReason.NONE)

class Transaction(Base):
    __tablename__ = "transactions"
    id = Column(Integer, primary_key=True, index=True)
    tx_hash = Column(String, nullable=False, unique=True)
    action = Column(String, nullable=True)
    invoice_key = Column(String, nullable=False)
    institution = Column(String, nullable=False)
    amount = Column(BigInteger, nullable=False)
    timestamp = Column(Integer, nullable=False)
    status = Column(String, nullable=True)
    block_number = Column(Integer, nullable=True)
    gas_used = Column(BigInteger, nullable=True)


# ---------------------------------------------------------------------------
# Stage 3A: Invoice document upload tracking
# ---------------------------------------------------------------------------
from sqlalchemy import Text, DateTime
import datetime as _dt


class DocumentStatus(str, enum.Enum):
    UPLOADED = "UPLOADED"
    REVIEWED = "REVIEWED"
    ANALYZED = "ANALYZED"


class InvoiceDocument(Base):
    """Tracks uploaded PDF invoices and their extracted fields."""
    __tablename__ = "invoice_documents"
    id = Column(Integer, primary_key=True, index=True)
    original_filename = Column(String, nullable=False)
    file_sha256 = Column(String, nullable=False, index=True)
    file_size = Column(Integer, nullable=False)
    uploaded_by = Column(String, nullable=False, default="SUPPLIER")
    extracted_text = Column(Text, nullable=True)
    fields_json = Column(Text, nullable=True)           # JSON string of parsed fields
    missing_fields_json = Column(Text, nullable=True)   # JSON string list
    warnings_json = Column(Text, nullable=True)         # JSON string list
    invoice_key = Column(String, nullable=True)
    status = Column(String, nullable=False, default="UPLOADED")
    created_at = Column(DateTime, default=_dt.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=_dt.datetime.utcnow, onupdate=_dt.datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Stage 3B: Invoice analysis results (risk + duplicate detection)
# ---------------------------------------------------------------------------

class InvoiceAnalysis(Base):
    """Stores analysis results for a document. Multiple analyses per document allowed;
    the latest (highest id) is returned by default."""
    __tablename__ = "invoice_analyses"
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, nullable=False, index=True)
    risk_score = Column(Integer, nullable=False)
    risk_level = Column(String, nullable=False)
    result_json = Column(Text, nullable=False)   # full JSON risk assessment
    created_at = Column(DateTime, default=_dt.datetime.utcnow, nullable=False)


def _ensure_nullable_columns(target_engine=None) -> None:
    """Safely add Stage 3C-1/3C-2 nullable columns to existing SQLite tables if missing."""
    from sqlalchemy import inspect, text
    from .database import engine

    eng = target_engine or engine
    insp = inspect(eng)
    with eng.begin() as conn:
        if insp.has_table("invoices"):
            cols = {c["name"] for c in insp.get_columns("invoices")}
            if "invoice_key" not in cols:
                conn.execute(text("ALTER TABLE invoices ADD COLUMN invoice_key VARCHAR"))
        if insp.has_table("transactions"):
            cols = {c["name"] for c in insp.get_columns("transactions")}
            if "action" not in cols:
                conn.execute(text("ALTER TABLE transactions ADD COLUMN action VARCHAR"))
            if "status" not in cols:
                conn.execute(text("ALTER TABLE transactions ADD COLUMN status VARCHAR"))
            if "block_number" not in cols:
                conn.execute(text("ALTER TABLE transactions ADD COLUMN block_number INTEGER"))
            if "gas_used" not in cols:
                conn.execute(text("ALTER TABLE transactions ADD COLUMN gas_used BIGINT"))
        if insp.has_table("financing_requests"):
            cols = {c["name"] for c in insp.get_columns("financing_requests")}
            if "request_id" not in cols:
                conn.execute(text("ALTER TABLE financing_requests ADD COLUMN request_id BIGINT"))


from sqlalchemy import event as _sa_event


@_sa_event.listens_for(Base.metadata, "after_create")
def _on_after_create(target, connection, **kw):
    _ensure_nullable_columns(connection.engine)


_ensure_nullable_columns()
