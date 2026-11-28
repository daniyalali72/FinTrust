"""
Database configuration using SQLAlchemy and SQLite.
Provides engine and SessionLocal factory.
"""

from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# SQLite file in the project root for simplicity
BASE_DIR = Path(__file__).resolve().parents[2]  # fin_trust
SQLITE_PATH = BASE_DIR / "backend" / "app" / "database.db"

engine = create_engine(f"sqlite:///{SQLITE_PATH}", echo=False, future=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)

Base = declarative_base()
