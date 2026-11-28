"""
Small script to upload and analyze the 6 synthetic invoice PDFs in order 01..06
against a temporary SQLite database and print a summary table.
Does NOT touch the real database.db or the blockchain.
"""
import io
import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.main import app
from backend.app.database import Base
from backend.app.routers.documents import get_db as doc_get_db
from backend.app.routers.analysis import get_db as analysis_get_db


def main() -> None:
    sample_dir = PROJECT_ROOT / "sample_invoices"
    pdfs = sorted(sample_dir.glob("*.pdf"))
    if not pdfs:
        print(f"No PDFs found in {sample_dir}")
        sys.exit(1)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "demo_analysis.db"
        engine = create_engine(
            f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
        )
        SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
        Base.metadata.create_all(bind=engine)

        def override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[doc_get_db] = override_get_db
        app.dependency_overrides[analysis_get_db] = override_get_db

        client = TestClient(app)

        print(f"{'File':<32} | {'Score':>5} | {'Level':<8} | {'Duplicate Type':<16} | {'Similarity'}")
        print("-" * 82)
        for pdf_path in pdfs:
            pdf_bytes = pdf_path.read_bytes()
            up = client.post(
                "/api/documents/upload",
                files=[("file", (pdf_path.name, io.BytesIO(pdf_bytes), "application/pdf"))],
            )
            up.raise_for_status()
            doc_id = up.json()["document_id"]

            an = client.post(
                f"/api/documents/{doc_id}/analyze",
                params={"check_chain": "false"},
            )
            an.raise_for_status()
            res = an.json()
            sim = res["duplicate_similarity"]
            sim_str = f"{sim:.6f}" if sim is not None else "None"
            print(
                f"{pdf_path.name:<32} | {res['risk_score']:>5} | {res['risk_level']:<8} | "
                f"{res['duplicate_type']:<16} | {sim_str}"
            )

        engine.dispose()


if __name__ == "__main__":
    main()
