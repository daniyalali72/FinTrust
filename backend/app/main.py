"""Backend FastAPI application entry point.
Provides a minimal health check endpoint.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings

app = FastAPI(title="FinTrust Backend", version="3C-1")

_origins = [o.strip() for o in (settings.cors_origins or "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include all routers
from .routers import blockchain, write, documents, analysis, dashboard
app.include_router(blockchain.router)
app.include_router(write.router)
app.include_router(documents.router)
app.include_router(analysis.router)
app.include_router(dashboard.router)

@app.get("/health")
def health_check():
    return {"status": "ok"}
