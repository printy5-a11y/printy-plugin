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
