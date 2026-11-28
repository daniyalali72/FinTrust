"""
Demo helper router: serves fresh synthetic invoice PDFs as a ZIP download
with a random 4-character uppercase suffix and a light per-IP rate limit.
"""
import io
import random
import string
import tempfile
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response

from ...scripts.generate_synthetic_invoices import generate_all

router = APIRouter(prefix="/api/demo", tags=["demo"])

RATE_LIMIT_MAX = 10
RATE_LIMIT_WINDOW_SECONDS = 3600
_download_log: dict[str, list[float]] = {}


def _check_rate_limit(client_ip: str, now: float | None = None) -> None:
    ts = now if now is not None else time.time()
    cutoff = ts - RATE_LIMIT_WINDOW_SECONDS
    recent = [t for t in _download_log.get(client_ip, []) if t > cutoff]
    if len(recent) >= RATE_LIMIT_MAX:
        _download_log[client_ip] = recent
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded: max 10 demo invoice ZIP downloads per hour per IP.",
        )
    recent.append(ts)
    _download_log[client_ip] = recent


@router.get("/sample-invoices")
def download_sample_invoices(request: Request):
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    suffix = "".join(random.choices(string.ascii_uppercase, k=4))
    zip_buf = io.BytesIO()

    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_paths = generate_all(output_dir=Path(tmpdir), supplier_id_suffix=suffix)
        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in pdf_paths:
                zf.write(p, arcname=p.name)

    zip_buf.seek(0)
    filename = f"fintrust_demo_invoices_{suffix}.zip"
    return Response(
        content=zip_buf.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Demo-Suffix": suffix,
        },
    )
