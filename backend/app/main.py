"""Backend FastAPI application entry point.
Registers all API routers, creates SQLite tables at startup, and serves the
built React frontend (frontend/dist) if present.
"""

from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .database import Base, engine
from . import models  # noqa: F401 (ensures all tables are registered on Base)

app = FastAPI(title="FinTrust Backend", version="3C-2")

# Ensure SQLite tables exist at startup
Base.metadata.create_all(bind=engine)

_origins = [o.strip() for o in (settings.cors_origins or "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include all API routers
from .routers import blockchain, write, documents, analysis, dashboard, demo
app.include_router(blockchain.router)
app.include_router(write.router)
app.include_router(documents.router)
app.include_router(analysis.router)
app.include_router(dashboard.router)
app.include_router(demo.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


def mount_frontend(target_app: FastAPI, dist_dir: Path) -> bool:
    """Mount built Vite SPA from dist_dir if index.html exists.
    All /api/* and /health routes keep priority.
    """
    index_file = dist_dir / "index.html"
    if not dist_dir.is_dir() or not index_file.is_file():
        return False

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        target_app.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="frontend-assets",
        )

    @target_app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/") or full_path == "health":
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist_dir / full_path).resolve()
        if full_path and candidate.is_file() and dist_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index_file)

    return True


_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
mount_frontend(app, _FRONTEND_DIST)
