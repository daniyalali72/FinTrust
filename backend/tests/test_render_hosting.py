"""
Tests for Render single-service hosting features:
- GET /api/demo/sample-invoices ZIP generation, 6 PDFs, suffix extraction, uniqueness
- Static SPA serving with a temporary dist folder (and /api + /health priority)
- Lazy blockchain initialization (imports without RPC, returns HTTP 503 when RPC unreachable)
"""
import io
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.main import app, mount_frontend
from backend.app.routers import demo as demo_router
from backend.app.services.blockchain import Blockchain, BlockchainUnavailableError
from backend.app.services.extraction import extract_text, parse_invoice_fields


@pytest.fixture(autouse=True)
def clear_rate_limit():
    demo_router._download_log.clear()
    yield
    demo_router._download_log.clear()


def test_sample_invoices_zip_and_unique_suffixes():
    client = TestClient(app)

    r1 = client.get("/api/demo/sample-invoices")
    assert r1.status_code == 200
    assert r1.headers["content-type"] == "application/zip"
    suf1 = r1.headers.get("x-demo-suffix")
    assert suf1 and len(suf1) == 4 and suf1.isupper()
    assert f"fintrust_demo_invoices_{suf1}.zip" in r1.headers.get("content-disposition", "")

    with zipfile.ZipFile(io.BytesIO(r1.content), "r") as zf:
        names = sorted(zf.namelist())
        assert len(names) == 6
        assert all(n.endswith(".pdf") for n in names)
        first_pdf = zf.read(names[0])
        fields = parse_invoice_fields(extract_text(first_pdf))
        assert suf1 in fields["supplier_id"]

    r2 = client.get("/api/demo/sample-invoices")
    assert r2.status_code == 200
    suf2 = r2.headers.get("x-demo-suffix")
    assert suf2 and len(suf2) == 4
    assert suf1 != suf2


def test_static_serving_and_api_priority(tmp_path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>FINTRUST_SPA</body></html>", encoding="utf-8")
    (assets / "app.js").write_text("console.log('ok');", encoding="utf-8")

    test_app = FastAPI()

    @test_app.get("/health")
    def _health():
        return {"status": "ok"}

    @test_app.get("/api/ping")
    def _ping():
        return {"pong": True}

    assert mount_frontend(test_app, dist) is True

    c = TestClient(test_app)
    assert c.get("/health").json() == {"status": "ok"}
    assert c.get("/api/ping").json() == {"pong": True}
    assert c.get("/api/nonexistent").status_code == 404

    root_resp = c.get("/")
    assert root_resp.status_code == 200
    assert "FINTRUST_SPA" in root_resp.text

    spa_resp = c.get("/invoices/refresh/route")
    assert spa_resp.status_code == 200
    assert "FINTRUST_SPA" in spa_resp.text

    js_resp = c.get("/assets/app.js")
    assert js_resp.status_code == 200
    assert "console.log('ok')" in js_resp.text


def test_lazy_blockchain_init_and_503_when_rpc_unreachable(monkeypatch):
    # Point to an unreachable local port; instantiation must succeed without RPC call
    monkeypatch.setattr("backend.app.config.settings.fuji_rpc_url", "http://127.0.0.1:1")
    bc = Blockchain()
    assert bc._web3 is None

    with pytest.raises(BlockchainUnavailableError):
        bc.get_status()

    client = TestClient(app)
    with patch(
        "backend.app.routers.blockchain.blockchain.get_status",
        side_effect=BlockchainUnavailableError("Fuji RPC unreachable"),
    ):
        resp = client.get("/api/blockchain/status")
    assert resp.status_code == 503
    assert "unreachable" in resp.json()["detail"].lower()
