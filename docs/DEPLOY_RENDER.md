# Deploying FinTrust as a Single Web Service on Render

FinTrust is configured so the FastAPI backend serves the pre-built React frontend (`frontend/dist`) and exposes all `/api/*` and `/health` routes from a single Render Web Service.

> **Note:** On Render's free tier, the service spins down after inactivity (first load can take ~1 minute) and local SQLite data resets on restart/redeploy. Avalanche Fuji testnet records remain permanent.

---

## Build & Start Commands

- **Build Command:**
  ```bash
  pip install -r backend/requirements.txt
  ```
  *(If `frontend/dist` is not committed or you want Render to rebuild the frontend during deploy, ensure Node is available and run `npm --prefix frontend install && npm --prefix frontend run build && pip install -r backend/requirements.txt`.)*

- **Start Command:**
  ```bash
  uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT
  ```

- **Health Check Path:** `/health`

---

## Environment Variables (Names Only — Set Values in Render Dashboard)

- `PYTHON_VERSION`
- `FUJI_RPC_URL`
- `CHAIN_ID`
- `EXPLORER_BASE_URL`
- `CONTRACT_ADDRESS`
- `CORS_ORIGINS`
- `BANK_A_PRIVATE_KEY`
- `BANK_B_PRIVATE_KEY`
- `DEPLOYER_PRIVATE_KEY` *(optional; not required by the backend)*
