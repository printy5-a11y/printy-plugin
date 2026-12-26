# Printy Plugin — Complete Codebase & Security Audit (`CODEBASE_AUDIT.md`)

**Repository:** `https://github.com/printy5-a11y/printy-plugin`  
**Production URL:** `https://printy-plugin.onrender.com`  
**Audit Scope:** Full repository (`main.py`, `mcp_server.py`, `engine.py`, `templates.py`, `batch_engine.py`, `prepress.py`, `vision_qa.py`, `face_detector.py`, `bridge/coreldraw_bridge.py`, `scripts/`, `skills/`, `requirements.txt`, `Dockerfile`, `render.yaml`, `pyproject.toml`, `README.md`)  
**Runtime Packages Verified:** `fastmcp==4.2.7`, `fastapi`, `uvicorn`, `httpx`, `reportlab`, `pypdf`, `pymupdf`, `opencv-python-headless==4.14.0.94`, `segno==1.6.6`, `uharfbuzz`.

---

## 1. Architecture & Execution Flow Summary

1. **Core Rendering Engine ([engine.py](file:///d:/Plugin/engine.py)):**
   - `PrintDesignEngine` manages `FontManager` (17 bundled `.ttf` fonts across Devanagari & Latin with `uharfbuzz` HarfBuzz shaping), CMYK vector PDF rendering via ReportLab (`Canvas`), 5-Layer Zero-Drift Portrait Compositor (`_render_zero_drift_5layer`), 7 core templates + 8 single/double-sided Business Card archetypes (`_render_card_archetype`, `_render_card_back_side`), native vector CMYK QR (`_draw_vector_qr` via `segno`), structured `<stem>_blueprint.json` recording, and ZIP bundling (`PDF` + exact used `.ttf` files + `PREPRESS_INFO.txt`).
   - `generate()` executes an optional multi-attempt Vision QA auto-fix loop calling `render_pdf_preview()` + `inspect_design_visuals()` (`vision_qa.py`) and adjusting `font_scale_factor`, `scrim_opacity`, `text_zone`, or `line_height_boost`.
   - `validate_prepress()` audits generated PDFs across all pages for `TrimBox`, `BleedBox`, CMYK operators, `100% K` crop marks, `BT..ET` vector text objects, `TIC <= 300%`, pure `K:100` small text (`< 18pt`), embedded fonts, and raster DPI.
2. **REST API + Remote MCP Host ([main.py](file:///d:/Plugin/main.py)):**
   - FastAPI serves `/`, `/health`, `/templates`, `/generate-design`, `/download/{filename}`, `/validate-prepress`, `/assess-face-drift`, `/generate-multi-size`, `/generate-vdp-batch`, `/export-cdr-bridge`, plus OpenAPI `/openapi.json` and Swagger `/docs`.
   - Mounts `mcp.http_app(path="/mcp", stateless_http=True)` from `mcp_server.py` at `"/"` (`lifespan=mcp_http_app.lifespan`), exposing Streamable HTTP MCP directly at `/mcp` on the same port.
   - **Live Production Probe Verified (`https://printy-plugin.onrender.com`):** `/health` returns `200 OK` (17 fonts loaded, 7 templates); `/mcp` `initialize`, `notifications/initialized` (`202`), and `tools/list` (`200`, 12,236 bytes) all succeed.
3. **FastMCP Server ([mcp_server.py](file:///d:/Plugin/mcp_server.py)):**
   - Exposes 7 MCP tools: `list_print_templates`, `generate_print_design`, `validate_prepress`, `assess_face_drift_risk`, `generate_multi_size_campaign`, `generate_vdp_batch`, `export_to_coreldraw`.
   - Supports `stdio` (local) and `http`/`sse` transports.
4. **Batch & VDP ([batch_engine.py](file:///d:/Plugin/batch_engine.py)):**
   - `generate_multi_size_campaign()` adapts bleed, safe margin, aspect placement, and `font_scale_factor` across size presets and packages PDFs + blueprints + `.ttf` fonts into `campaign_<id>.zip`.
   - `generate_vdp_batch()` substitutes `{{key}}` placeholders from inline `records` or `csv_path`, merges individual PDFs with `PdfWriter`, and exports `vdp_batch_<id>.zip`.
5. **CorelDRAW Bridge ([bridge/coreldraw_bridge.py](file:///d:/Plugin/bridge/coreldraw_bridge.py)):**
   - Converts top-left blueprint coordinates (mm) to CorelDRAW bottom-left origin coordinates and drives Windows `CorelDRAW.Application` via `win32com.client`, falling back to `<design_id>_cdr_dryrun.json` on non-Windows/headless hosts.
6. **Deployment ([Dockerfile](file:///d:/Plugin/Dockerfile), [render.yaml](file:///d:/Plugin/render.yaml)):**
   - Python `3.12-slim`, installs `requirements.txt`, copies source + 17 `.ttf` fonts + 7 skills, runs `scripts/download_fonts.py`, starts `uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}`.

---

## 2. Verified Findings & Vulnerabilities

| ID | Severity | Category | Affected Files & Lines | Verified Finding | Recommended Fix |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **F-01** | **CRITICAL** | SSRF & Unbounded Fetch | `engine.py:521-535`, `593-607`, `990-996` | `bg_image_url`, `subject_photo_path`, `showcase_photo_path`, and `product_thumbnails` use `httpx.Client(follow_redirects=True)` with no private/loopback/link-local/metadata IP checks, no DNS resolution check, no redirect-target check, and no streaming size cap or MIME validation (`_load_thumbnail_cmyk` has no size limit at all). | Create shared `security.py` `safe_fetch_image_bytes()`: enforce `http/https` only, resolve DNS & block private/loopback/reserved/link-local (`169.254.169.254`, `127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`, `::1`, `fc00::/7`, `fe80::/10`), validate every redirect hop manually (`follow_redirects=False`), pin/re-verify resolved IPs, stream with hard `20 MB` cap, verify `Content-Type` + Pillow image decoding. |
| **F-02** | **CRITICAL** | Arbitrary Local File Read & Write | `engine.py:531-535`, `608-611`, `997-1000`, `4265-4270`; `batch_engine.py:181-188`; `mcp_server.py:231`, `369`, `391`; `bridge/coreldraw_bridge.py:96-108` | Non-HTTP paths passed to image loaders, `generate_vdp_batch(csv_path=...)`, `validate_prepress(filename=...)`, and `export_to_coreldraw(blueprint_path=..., output_cdr_path=...)` call `Path(...).resolve()` and read/write anywhere on the host filesystem. | Introduce sandboxed path helpers (`safe_resolve_output_file`, `safe_resolve_input_asset`) restricting server reads/writes strictly to `OUTPUT_DIR` / `UPLOADS_DIR` (`Path.is_relative_to`, rejecting symlinks and `..`). Support safe `/upload-asset` for user images/CSVs. |
| **F-03** | **HIGH** | Missing Authentication (REST & MCP) | `main.py` (all routes), `mcp_server.py` (HTTP transport) | All generation, VDP, CorelDRAW bridge, download, and `/mcp` endpoints are unauthenticated, letting any internet caller run expensive workloads or download files from `output/`. | Add Bearer Token middleware / FastAPI dependency (`API_AUTH_TOKEN`, `MCP_AUTH_TOKEN` via `secrets.compare_digest`) protecting REST mutations, `/download`, and `/mcp`, with explicit `ENVIRONMENT=development` vs `production` fail-closed rules and public `/health` + `/`. |
| **F-04** | **HIGH** | Missing Rate Limiting & Request Caps | `main.py`; `batch_engine.py:103`, `170` | No per-client rate limiting, no HTTP body size limit, and unbounded `target_sizes` / `records` lists in campaign and VDP generation (risk of OOM on 512MB Render container). | Add sliding-window/token-bucket per-client rate limiter middleware (configurable RPM), HTTP `Content-Length` / body cap middleware (e.g., `2 MB` JSON, `15 MB` upload), and Pydantic bounds (`max_length` on `target_sizes` <= 12, `records` <= 100, `product_thumbnails` <= 3). |
| **F-05** | **HIGH** | Prefix-Bypass Bug & Path Exfiltration | `main.py:394`; `mcp_server.py:200-201`; `engine.py:4095` | `main.py:394` uses string `startswith(str(BASE_DIR.resolve()))` (vulnerable to sibling-dir prefix match) and never checks `output_cdr_path`. `mcp_server.py` returns `pdf_local_path`/`zip_local_path`, and `engine.py:4095` writes `str(bg_sidecar_png.resolve())` into publicly downloadable `*_blueprint.json`. | Replace `startswith` with `Path.is_relative_to(OUTPUT_DIR.resolve())`; remove absolute host paths from MCP tool responses and downloadable `_blueprint.json` (store basenames inside `OUTPUT_DIR` and resolve server-side in `coreldraw_bridge.py`). |
| **F-06** | **HIGH** | Raw Exception Leakage & Wildcard CORS | `main.py:51-56`, `187`, `256`, `291`, `318`, `353` | `HTTPException(detail=f"...: {exc}")` leaks internal trace/path strings; `allow_origins=["*"]` in production; missing HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, etc.). | Return sanitized client error messages + structured server logs (redacting secrets/tokens); make CORS origins env-driven (`CORS_ALLOWED_ORIGINS`); add security response header middleware. |
| **F-07** | **MEDIUM** | Duplicate Engine Instance & Memory Overhead | `main.py:58`, `mcp_server.py:31`, `batch_engine.py:104`, `194`, `prepress.py:18` | `PrintDesignEngine()` is instantiated separately in `main.py`, `mcp_server.py`, `batch_engine.py`, and `prepress.py`, reloading all 17 font cmaps multiple times per process. | Share a singleton `get_engine()` helper so `main.py`, `mcp_server.py`, `batch_engine.py`, and `prepress.py` reuse one initialized `PrintDesignEngine` instance (~512MB RAM savings on Render Free). |
| **F-08** | **MEDIUM** | Download Strictness & Symlink Guard | `main.py:198-224` | `/download/{filename}` blocks `/`, `\`, `..` and checks `target.parent == output_root`, but does not reject symlinks, control chars, or allow upload previews cleanly without strict filename regex. | Enforce `^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$` filename validation and `not target.is_symlink()`, plus `Cache-Control: private, no-store`. |
| **F-09** | **MEDIUM** | Bridge Blueprint Asset Safety | `bridge/coreldraw_bridge.py:76-82`, `194` | CorelDRAW bridge accepts `"vector_qr"` / `"spot_finish"` types only with warnings (`ltype not in ("vector_rect", "vector_text")`) and opens arbitrary `file_path` strings from JSON blueprints. | Update `_validate_blueprint` to recognize `vector_qr` and `spot_finish` layers, and resolve relative/basename `file_path` strictly inside `OUTPUT_DIR` / `UPLOADS_DIR`. |
| **F-10** | **LOW** | Render `HEAD` Probe 404 & Missing Docs/Env Template | `main.py:85, 113`; repo root | Render's default `HEAD /` probe logged `404 Not Found` before `GET /` succeeded; missing `.env.example`, `DEPLOYMENT.md`, `CHATGPT_MCP_SETUP.md`, `SECURITY.md`, `CHANGELOG.md`, and security unit tests. | Support `HEAD` on `/` and `/health`; add structured logging + config/deployment/ChatGPT documentation and security test suite. |

---

## 3. Phased Implementation Plan (Phases 2–10)

- **Phase 2 (API Security & Configuration):**
  - Add `config.py` (dev/prod environment separation, `ENVIRONMENT`, `API_AUTH_TOKEN`, `MCP_AUTH_TOKEN`, `ALLOW_UNAUTHENTICATED_DEV`, `RATE_LIMIT_RPM`, `MAX_JSON_BODY_BYTES`, `MAX_UPLOAD_BYTES`, `CORS_ALLOWED_ORIGINS`, `OUTPUT_RETENTION_HOURS`, secret redaction filter for structured logging) and `.env.example`.
  - Add `security.py` containing constant-time Bearer token validation (`secrets.compare_digest`), per-client rate limiting middleware, request size limit middleware, security response headers middleware, and sanitized exception handlers.
- **Phase 3 (File System Security & Safe Uploads):**
  - Centralize strict path sandboxing (`safe_output_path`, `safe_upload_path`, symlink rejection, filename regex) in `security.py` and apply across `main.py`, `engine.py`, `batch_engine.py`, `mcp_server.py`, and `bridge/coreldraw_bridge.py`.
  - Add authenticated `POST /upload-asset` (supporting PNG/JPEG/WEBP images and UTF-8 CSVs with extension + magic/Pillow verification, UUID-assigned filenames, returned as relative asset tokens/filenames rather than host paths) and strip local host paths from MCP responses & exported `_blueprint.json`.
- **Phase 4 (SSRF & Image URL Hardening):**
  - Implement `safe_fetch_image_bytes()` in `security.py` (`http/https` scheme check, DNS resolution + private/loopback/metadata IP block, manual redirect-by-redirect verification with `follow_redirects=False` up to 3 hops, streaming byte limit, content-type & Pillow decode check) and replace all unguarded `httpx` image downloads in `engine.py`.
- **Phase 5 & Phase 7 (MCP Integration & ChatGPT Compatibility):**
  - Consolidate `get_engine()` singleton; enforce Bearer auth on `/mcp` HTTP transport (`Authorization: Bearer <token>`) with compliant `401 Unauthorized` + `WWW-Authenticate: Bearer`; verify full MCP lifecycle (`initialize` -> `notifications/initialized` -> `tools/list` -> `tools/call`) with `tools/list` schema clarity preserved for all 7 tools.
  - Maintain REST OpenAPI schema (`/openapi.json`) compatibility for Custom GPT Actions and document both ChatGPT Custom MCP / OpenAI Responses API remote MCP and Custom GPT Actions separately in `CHATGPT_MCP_SETUP.md`.
- **Phase 6 & Phase 8 (Print Engine Preservation & Automated Security/Functional Tests):**
  - Create `scripts/test_security_and_mcp.py` testing: `/health`, `/templates`, auth success/failure (REST & `/mcp`), rate limiting, oversized payloads, invalid Pydantic validation, path traversal (`../`, symlinks, sibling prefix), SSRF URL blocking (`127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `file://`, DNS private resolution mock, malicious redirect mock), PDF generation across standard sizes (`A4`, `A5`, `Visiting Card`, `Lagna Patrika 5x7`, `Lagna Patrika 6x8`, `11x14`, `Custom Flex Banner`), prepress validation, multi-size, VDP, and full MCP handshake (`initialize`, `notifications/initialized`, `tools/list`, `tools/call`).
  - Re-run all existing test suites (`test_generate.py`, `scripts/test_business_card.py`, `scripts/test_face_poster.py`, `scripts/test_next_level.py`).
- **Phase 9 & Phase 10 (Deployment Readiness Docs & Final Report):**
  - Review/update `render.yaml`, `Dockerfile`, `.env.example`, `README.md`, and create `DEPLOYMENT.md`, `CHATGPT_MCP_SETUP.md`, `SECURITY.md`, and `CHANGELOG.md` without deploying automatically.

---

## 4. Remediation Status — Fixed Findings (`v1.1.0`)

| ID | Status | Implementation Summary | Verified Files |
| :--- | :--- | :--- | :--- |
| **F-01** | **FIXED** | Replaced raw `httpx` image downloads with `safe_fetch_image_bytes()`: validates `http/https` schemes, blocks private/loopback/link-local/reserved/IPv4-mapped/metadata IPs (`169.254.169.254`, `127.0.0.1`, `10/8`, `172.16/12`, `192.168/16`, `::1`, `metadata.google.internal`), uses custom `_PinnedSyncBackend` (`httpcore.SyncBackend`) pinning `socket.create_connection` strictly to the pre-validated public IP (preventing DNS rebinding while preserving original `Host`, TLS `server_hostname` SNI, and certificate verification), validates every `3xx` redirect hop independently with a fresh pinned transport (`<= 3` hops), enforces streaming `MAX_REMOTE_IMAGE_BYTES` (`20 MB`), checks `Content-Type` (blocks `image/svg+xml`, HTML, text), and verifies image bytes with Pillow. | [security.py](file:///d:/Plugin/security.py), [engine.py](file:///d:/Plugin/engine.py) |
| **F-02 / F-05 / F-08** | **FIXED** | Added strict path sandboxing (`resolve_safe_path`, `validate_safe_filename`, symlink blocking, `Path.is_relative_to`, `_STRICT_REMOTE_IO` context isolation on HTTP & MCP) restricting downloads, VDP CSVs, prepress checks, and CorelDRAW blueprint operations to `output/` and `output/uploads/`. Added `POST /upload-asset` (UUID filenames, Pillow/UTF-8 validation) and `safe_extract_zip()` (ZipSlip & zip-bomb protection). Scrubbed local filesystem paths from MCP outputs and `*_blueprint.json`. | [security.py](file:///d:/Plugin/security.py), [main.py](file:///d:/Plugin/main.py), [engine.py](file:///d:/Plugin/engine.py), [batch_engine.py](file:///d:/Plugin/batch_engine.py), [face_detector.py](file:///d:/Plugin/face_detector.py), [mcp_server.py](file:///d:/Plugin/mcp_server.py), [bridge/coreldraw_bridge.py](file:///d:/Plugin/bridge/coreldraw_bridge.py) |
| **F-03** | **FIXED (Fail-Closed Production)** | Enforced constant-time Bearer token auth (`secrets.compare_digest`) across all operational REST routes and `/mcp`. In `ENVIRONMENT=production`, `ALLOW_UNAUTHENTICATED=true` is explicitly rejected (`validate_runtime_security()` raises `RuntimeError` at `run_server()` startup and HTTP requests fail closed with `503`), and both `API_AUTH_TOKEN` and `MCP_AUTH_TOKEN` are required independently without silent fallback. `/`, `/health`, `/templates`, `/openapi.json`, `/docs`, `/redoc` remain publicly readable. | [config.py](file:///d:/Plugin/config.py), [main.py](file:///d:/Plugin/main.py), [security.py](file:///d:/Plugin/security.py), [.env.example](file:///d:/Plugin/.env.example) |
| **F-04** | **FIXED (Streaming Limit)** | Added pure ASGI `StreamingBodyLimitMiddleware` enforcing `Content-Length` AND chunk-by-chunk streaming size limits (`MAX_JSON_BODY_BYTES=2MB`, `MAX_UPLOAD_BYTES=15MB`) without buffering `await request.body()` into RAM; returns HTTP `413` immediately for both REST and `/mcp` chunked streams. Added per-client `SlidingWindowRateLimiter` (`429` + `Retry-After`) and batch size bounds (`target_sizes <= 12`, `records <= 100`). | [main.py](file:///d:/Plugin/main.py), [security.py](file:///d:/Plugin/security.py), [templates.py](file:///d:/Plugin/templates.py), [batch_engine.py](file:///d:/Plugin/batch_engine.py) |
| **F-06 / F-07 / F-09 / F-10** | **FIXED** | Added `SecretRedactingFilter` + `JsonLogFormatter`, sanitized `500` responses, dynamic `CORS_ALLOWED_ORIGINS`, HTTP security headers, shared `get_engine()` singleton, CorelDRAW bridge `vector_qr`/`spot_finish` validation, `HEAD` routes for `/` & `/health`, `.env.example`, `DEPLOYMENT.md`, `CHATGPT_MCP_SETUP.md`, `SECURITY.md`, `CHANGELOG.md`, and `render.yaml`/`Dockerfile` updates. | [config.py](file:///d:/Plugin/config.py), [main.py](file:///d:/Plugin/main.py), [engine.py](file:///d:/Plugin/engine.py), [bridge/coreldraw_bridge.py](file:///d:/Plugin/bridge/coreldraw_bridge.py), [Dockerfile](file:///d:/Plugin/Dockerfile), [render.yaml](file:///d:/Plugin/render.yaml) |

---

## 5. Remaining Risks & Operational Limitations

1. **Authenticated File Downloads for Interactive Browser Users:** When `ENVIRONMENT=production` and `API_AUTH_TOKEN` is set, `GET /download/{filename}` requires `Authorization: Bearer <API_AUTH_TOKEN>`. Automated REST/API clients handle this seamlessly, whereas an interactive browser click on a raw `pdf_download_url` inside Custom GPT chat will return `401` unless a future short-lived HMAC-signed download token endpoint is added.
2. **In-Memory Rate Limiter Scope:** `SlidingWindowRateLimiter` is stored in process memory (`WEB_CONCURRENCY=1`, matching Render Free). Scaling horizontally to multiple workers/instances later will require a shared Redis/Upstash backend.
3. **Ephemeral Container Storage on Render Free:** Generated `.pdf`, `.zip`, `.png`, `_blueprint.json`, and uploaded assets in `output/` are cleared when a Render Free container sleeps/redeploys and purged after `OUTPUT_RETENTION_HOURS` (`24` hours). Mount a persistent disk at `/app/output` or connect external object storage if long-term retention is needed.
4. **Windows-Only Live CorelDRAW COM Automation:** On Linux/Docker containers (such as Render), `export_to_coreldraw` runs the coordinate-validated `--dry-run` bridge fallback; live `.cdr` file saving requires a Windows host with CorelDRAW installed.
5. **Startup Font Fetch (`FontManager.ensure_fonts`):** All 17 `.ttf` fonts are bundled inside `fonts/` and baked into the Docker image, so external font downloads only trigger if `.ttf` files are deleted.

---

## 6. Tests Executed & Actual Results

All checks ran locally after final Python code edits (`Duration: 1m44s`, **exit code `0`** across all 5 suites):

- [scripts/test_security_and_mcp.py](file:///d:/Plugin/scripts/test_security_and_mcp.py) — **PASS**
  - Production auth fail-closed: verified `validate_runtime_security()` raises `RuntimeError` and protected REST + `/mcp` return `503` when `ALLOW_UNAUTHENTICATED=true`, `API_AUTH_TOKEN=""`, or `MCP_AUTH_TOKEN=""`; verified `/health` and `/` stay `200`; verified `401` + `WWW-Authenticate: Bearer` on invalid/missing/swapped REST vs MCP tokens and `200` with valid tokens + security headers.
  - Streaming body caps & rate limits: verified HTTP `413` on oversized `Content-Length`, **chunked POST streams without `Content-Length`** exceeding limit on BOTH `/generate-design` and `/mcp`, `200` on small chunked POST, `422` on invalid Pydantic schema, and `429` + `Retry-After` on rate-limit breach.
  - Filesystem sandboxing & ZipSlip: verified traversal, arbitrary host CSV/image paths, and `../` archive entries are blocked, `/upload-asset` + VDP CSV works end-to-end, and `*_blueprint.json` / MCP responses contain no host filesystem paths.
  - SSRF & DNS-rebinding IP pinning: verified private/loopback/IPv6/metadata/credentialed/non-HTTP URLs are rejected, mocked DNS flip from `93.184.216.34` -> `127.0.0.1` still connects via `_PinnedSyncBackend` strictly to `93.184.216.34` while preserving `Host` and TLS `start_tls` `server_hostname` (`cdn1.example.com`), and `302` redirect re-validates & pins `cdn2.example.com` (`93.184.216.35`) independently while blocking `302 -> 169.254.169.254`.
  - MCP lifecycle & standard print sizes: verified `/mcp` `initialize`, `notifications/initialized`, `tools/list` (all 7 tools), `tools/call`, and full prepress pass across `A4`, `A5`, `Visiting Card (92x54mm)`, `Lagna Patrika 5x7`, `Lagna Patrika 6x8`, `11x14` T-Shirt, and `8x4ft` Flex Banner.
- [test_generate.py](file:///d:/Plugin/test_generate.py) — **PASS** (flyers, Marathi poster, visiting card, wedding patrika, T-shirt, regional sizes, flex banner, FastAPI, FastMCP, 7/7 skills installer).
- [scripts/test_business_card.py](file:///d:/Plugin/scripts/test_business_card.py) — **PASS** (all 8 business card archetypes, rounded CMYK thumbnails, 2-page double-sided, Vector QR, `gold_foil` spot finish, Vision QA + Prepress QA).
- [scripts/test_face_poster.py](file:///d:/Plugin/scripts/test_face_poster.py) — **PASS** (`assess_face_drift_risk`, 5-layer portrait compositing, skill references).
- [scripts/test_next_level.py](file:///d:/Plugin/scripts/test_next_level.py) — **PASS** (Vision QA loop, OpenCV face solver, CorelDRAW `--dry-run`, Multi-Size Campaign ZIP, 3-Page Marathi VDP batch).

---

## 7. Deployment Requirements

Before deploying updated code to Render (`printy-plugin.onrender.com`):
1. Commit and push changes to `printy5-a11y/printy-plugin` (`git add . && git commit && git push`).
2. Set in Render **Environment**:
   - `ENVIRONMENT=production`
   - `PUBLIC_BASE_URL=https://printy-plugin.onrender.com`
   - `API_AUTH_TOKEN=<32+ char random secret>`
   - `MCP_AUTH_TOKEN=<32+ char random secret>`
   - `CORS_ALLOWED_ORIGINS=https://chatgpt.com,https://printy-plugin.onrender.com`
   - `RATE_LIMIT_RPM=60`
   - `OUTPUT_RETENTION_HOURS=24`
   - `ALLOW_UNAUTHENTICATED=false` (never `true` in production)
3. Redeploy with Render health check set to `/health` and verify authenticated `GET /health` (`200`), unauthenticated `/mcp` (`401`), and authenticated `/mcp` handshake.

