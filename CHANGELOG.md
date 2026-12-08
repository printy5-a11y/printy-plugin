# Changelog (`CHANGELOG.md`)

## [1.1.0] - 2026-12-08 — Production Security, SSRF, Sandboxing & MCP Hardening

### Added
- `CODEBASE_AUDIT.md`: Full codebase & security audit across all Python, bridge, Docker, and Render configuration files.
- `config.py` & `.env.example`: Environment-aware development/production settings (`API_AUTH_TOKEN`, `MCP_AUTH_TOKEN`, `ALLOW_UNAUTHENTICATED`, `RATE_LIMIT_RPM`, `MAX_JSON_BODY_BYTES`, `MAX_UPLOAD_BYTES`, `MAX_REMOTE_IMAGE_BYTES`, `CORS_ALLOWED_ORIGINS`) and secret-redacting JSON logging.
- `security.py`: Constant-time Bearer auth (`secrets.compare_digest`), thread-safe sliding-window rate limiter, strict path sandboxing (`is_relative_to`, filename regex, symlink blocking), `safe_extract_zip` (ZipSlip & zip-bomb protection), and SSRF-safe HTTP image loader (`safe_fetch_image_bytes` with DNS + private/metadata IP block, manual redirect checks, streaming byte cap, MIME + Pillow verification).
- `POST /upload-asset` in `main.py`: Validated multipart upload for PNG/JPEG/WEBP/TIFF images and UTF-8 CSV datasets into `output/uploads/` returning host-path-free references.
- `scripts/test_security_and_mcp.py`: Automated verification suite covering auth, fail-closed production mode, rate limits, body caps, traversal/ZipSlip, SSRF, standard print sizes, and full MCP lifecycle.
- Documentation: `SECURITY.md`, `DEPLOYMENT.md`, `CHATGPT_MCP_SETUP.md`.

### Changed
- `main.py`: Added security headers middleware, Bearer auth for REST & `/mcp`, rate limiting, payload size caps, sanitized error responses, `HEAD` support on `/` and `/health`, dynamic CORS origins, and bounded request schemas.
- `engine.py`, `face_detector.py`, `batch_engine.py`, `prepress.py`, `mcp_server.py`: Consolidated shared `get_engine()` singleton; routed image/CSV/PDF/blueprint operations through `security.py`; removed host filesystem path exposure from MCP tool outputs and `*_blueprint.json`.
- `bridge/coreldraw_bridge.py`: Added `vector_qr` and `spot_finish` blueprint validation support and sandboxed asset/output resolution.
- `Dockerfile`, `pyproject.toml`, `render.yaml`: Included `config.py` and `security.py`, and configured production environment variables & auto-generated tokens in `render.yaml`.

## [1.0.0] - Initial Commercial Release
- CMYK vector PDF engine, 7 templates + 8 single/double-sided business card archetypes, 5-layer portrait compositor, Vision QA loop, OpenCV face solver, Multi-size + VDP batch engine, CorelDRAW bridge, FastAPI + FastMCP, and 7 modular agent skills.
