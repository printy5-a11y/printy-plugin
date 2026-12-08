# Deployment Guide (`DEPLOYMENT.md`)

This document describes how to run **AI Print-Ready Design Plugin** locally and deploy it securely to **Render** (Docker Web Service).

---

## 1. Local Development Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\python.exe main.py
```

Verify local endpoints:
- `GET http://localhost:8000/health`
- `GET http://localhost:8000/docs`
- `POST http://localhost:8000/mcp` (Streamable HTTP MCP)

*(Note: When `ENVIRONMENT=development` and `API_AUTH_TOKEN` / `MCP_AUTH_TOKEN` are blank, local REST and `/mcp` calls run without tokens for convenience. Set `API_AUTH_TOKEN` to test auth locally.)*

---

## 2. Production Render Deployment (`render.yaml` & `Dockerfile`)

### Runtime Overview
- **Dockerfile:** `python:3.12-slim` -> installs `requirements.txt`, copies source + 17 `.ttf` fonts + 7 skills, runs `scripts/download_fonts.py`, exposes `$PORT`, starts:
  ```sh
  uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}
  ```
- **Single-Port Dual Architecture:** FastAPI serves REST routes (`/docs`, `/generate-design`, `/upload-asset`, `/download/{filename}`) and mounts FastMCP Streamable HTTP at `/mcp` (`stateless_http=True`).

### Required Render Environment Variables

| Variable | Recommended Production Value | Purpose |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `production` | Enables fail-closed Bearer auth enforcement & tighter path sandboxing |
| `PUBLIC_BASE_URL` | `https://printy-plugin.onrender.com` | Generates valid `pdf_download_url`, `zip_download_url`, and OpenAPI server URLs |
| `API_AUTH_TOKEN` | *(strong random 32+ char secret)* | Bearer token protecting REST operations and `/download/{filename}` |
| `MCP_AUTH_TOKEN` | *(strong random 32+ char secret)* | Bearer token protecting Remote `/mcp` endpoint (defaults to `API_AUTH_TOKEN` if unset) |
| `CORS_ALLOWED_ORIGINS` | `https://chatgpt.com,https://printy-plugin.onrender.com` | Explicit allowed browser origins in production |
| `RATE_LIMIT_RPM` | `60` | Per-client request cap per minute |
| `OUTPUT_RETENTION_HOURS` | `24` | Auto-deletes older generated files in `output/` and `output/uploads/` |
| `GEMINI_API_KEY` | *(optional)* | Enables Gemini Vision QA & Imagen backgrounds (offline Pillow QA runs if omitted) |

Generate strong tokens locally:
```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
```

### Important Render Free Plan Notes
1. **Ephemeral Filesystem:** Render Free containers wipe local `output/` files on redeploy/restart and clean old files after `OUTPUT_RETENTION_HOURS` (24h). Download generated `.pdf`/`.zip` files immediately or upgrade with a Persistent Disk mounted to `/app/output` for long-term retention.
2. **Cold Starts (`spin down`):** After 15 minutes of inactivity on Free plans, the first request wakes the container (~30–50s); set client timeouts >= `60s`.
3. **Health Check:** Configure Render Health Check Path to `/health` (supports both `GET` and `HEAD`).
