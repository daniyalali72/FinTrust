"""
Reset the local FinTrust SQLite database tables without touching the blockchain.
Prompts for typed confirmation 'RESET' before deleting rows from:
  - invoice_analyses
  - invoice_documents
  - transactions
  - financing_requests
  - invoices
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import models  # noqa: F401 (registers tables on Base)
from backend.app.database import Base, SessionLocal, engine


def reset_local_db() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        for model in (
            models.InvoiceAnalysis,
            models.InvoiceDocument,
            models.Transaction,
            models.FinancingRequest,
            models.Invoice,
        ):
            deleted = db.query(model).delete()
            print(f"Deleted {deleted} row(s) from {model.__tablename__}")
        db.commit()
    finally:
        db.close()


def main() -> None:
    confirm = input("Type RESET to delete all local SQLite app rows (blockchain untouched): ").strip()
    if confirm != "RESET":
        print("Aborted.")
        sys.exit(1)
    reset_local_db()
    print("Local database reset complete.")


if __name__ == "__main__":
    main()
