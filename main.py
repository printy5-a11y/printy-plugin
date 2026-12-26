"""FastAPI backend API for the AI Print-Ready Design Plugin (ChatGPT Actions, Gemini Function Calling, Swagger UI)."""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from batch_engine import (
    DEFAULT_CAMPAIGN_SIZES,
    generate_multi_size_campaign,
    generate_vdp_batch,
)
from bridge.coreldraw_bridge import reconstruct_cdr_from_blueprint
from config import (
    BASE_DIR,
    OUTPUT_DIR,
    UPLOADS_DIR,
    configure_logging,
    get_config,
    validate_runtime_security,
)
from engine import assess_face_drift_risk, get_engine
from install_skills import discover_skills
from mcp_server import mcp
from security import (
    AUTH_FAILURE_LIMITER,
    GLOBAL_RATE_LIMITER,
    _STRICT_REMOTE_IO,
    PayloadTooLargeError,
    SecurityViolationError,
    extract_bearer_token,
    resolve_client_ip,
    resolve_safe_path,
    validate_safe_filename,
    verify_bearer_token,
    verify_image_bytes,
)
from templates import (
    CARD_ARCHETYPES,
    TEMPLATES,
    DesignGenerationResponse,
    DesignRequest,
    FaceDriftAssessmentRequest,
    FaceDriftAssessmentResponse,
    PrepressValidationRequest,
    PrepressValidationResponse,
    TemplateListResponse,
)

configure_logging()
logger = logging.getLogger(__name__)

_startup_cfg = get_config()
mcp_http_app = mcp.http_app(path="/mcp", stateless_http=True)

servers_config: list[dict[str, str]] | None = None
if _startup_cfg.public_base_url:
    servers_config = [{"url": _startup_cfg.public_base_url, "description": "Production deployment server"}]

app = FastAPI(
    title="AI Print-Ready Design Plugin API",
    description=(
        "Generate 100% editable, prepress-compliant CMYK vector PDFs (with 3mm bleed, 100% K crop marks, "
        "zero text fragmentation, and Unicode English/Marathi/Hindi Devanagari TrueType font bundling) "
        "for CorelDRAW and Adobe Illustrator. Also exposes a Remote Streamable HTTP MCP endpoint at /mcp."
    ),
    version="1.0.0",
    servers=servers_config,
    lifespan=mcp_http_app.lifespan,
)

engine = get_engine()

_PUBLIC_PATHS = {
    "/",
    "/health",
    "/templates",
    "/openapi.json",
    "/docs",
    "/redoc",
    "/docs/oauth2-redirect",
}
_RATE_EXEMPT_PATHS = {"/", "/health", "/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}


def _apply_security_headers(response: Any) -> Any:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


class _StreamPayloadTooLargeError(PayloadTooLargeError):
    """Internal signal raised immediately when a streaming HTTP request exceeds max_body."""


class StreamingBodyLimitMiddleware:
    """Pure ASGI middleware enforcing streaming request size limits across REST and MCP without RAM buffering."""

    def __init__(self, app_asgi: Any) -> None:
        self.app = app_asgi

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        if method not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return

        cfg = get_config()
        path = str(scope.get("path", ""))
        max_body = cfg.max_upload_bytes if path == "/upload-asset" else cfg.max_json_body_bytes

        # 1. Fast reject when Content-Length exceeds limit
        for hdr_name, hdr_val in scope.get("headers", []):
            if hdr_name.lower() == b"content-length":
                try:
                    if int(hdr_val.decode("ascii")) > max_body:
                        await self._send_413(send)
                        return
                except ValueError:
                    await self._send_json(send, 400, {"detail": "Invalid Content-Length header."})
                    return

        # 2. Enforce chunk-by-chunk byte cap while streaming (handles Transfer-Encoding: chunked)
        bytes_seen = 0
        limit_exceeded = False
        response_started = False

        async def _limited_receive() -> dict[str, Any]:
            nonlocal bytes_seen, limit_exceeded
            message = await receive()
            if message.get("type") == "http.request":
                body_chunk = message.get("body", b"")
                bytes_seen += len(body_chunk)
                if bytes_seen > max_body:
                    limit_exceeded = True
                    raise _StreamPayloadTooLargeError("Request payload too large.")
            return message

        async def _tracking_send(message: dict[str, Any]) -> None:
            nonlocal response_started
            if limit_exceeded:
                # Suppress any downstream 500 error generated when stream aborts early
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, _limited_receive, _tracking_send)
        except Exception:
            if not limit_exceeded:
                raise
            if not response_started:
                await self._send_413(send)
            return

        if limit_exceeded and not response_started:
            await self._send_413(send)

    @staticmethod
    async def _send_413(send: Any) -> None:
        await StreamingBodyLimitMiddleware._send_json(send, 413, {"detail": "Request payload too large."})

    @staticmethod
    async def _send_json(send: Any, status_code: int, payload: dict[str, Any]) -> None:
        resp = JSONResponse(status_code=status_code, content=payload)
        _apply_security_headers(resp)
        await resp(
            {"type": "http"},
            lambda: None,
            send,
        )


@app.middleware("http")
async def security_auth_ratelimit_middleware(request: Request, call_next: Any) -> Any:
    """Enforce Bearer auth, per-client rate limiting, strict IO sandboxing & security headers."""
    cfg = get_config()
    path = request.url.path
    method = request.method.upper()

    # Preflight CORS options bypass auth/rate limit
    if method == "OPTIONS":
        return _apply_security_headers(await call_next(request))

    # 1. Authentication (Protected REST endpoints and /mcp; public health/metadata stay accessible)
    is_mcp = path == "/mcp" or path.startswith("/mcp/")
    is_public = (path in _PUBLIC_PATHS and method in ("GET", "HEAD"))
    provided_token = extract_bearer_token(request.headers.get("authorization"))
    client_ip = resolve_client_ip(
        request.client.host if request.client else None,
        request.headers.get("x-forwarded-for"),
        cfg.trusted_proxy_hops,
    )
    authenticated_token: str | None = None

    if is_mcp or not is_public:
        if cfg.is_production and cfg.config_error:
            # Details go to the server log only; never reveal which secret is missing to anonymous callers.
            logger.error("Production security configuration error: %s", cfg.config_error)
            return _apply_security_headers(
                JSONResponse(
                    status_code=503,
                    content={"detail": "Server authentication is not configured."},
                )
            )
        expected_token = cfg.mcp_auth_token if is_mcp else cfg.api_auth_token
        if expected_token:
            # Throttle repeated failed authentication attempts per client IP before checking the token.
            fail_key = f"authfail:{client_ip}"
            auth_allowed, fail_retry = AUTH_FAILURE_LIMITER.peek(fail_key, cfg.auth_failure_limit_rpm)
            if not auth_allowed:
                return _apply_security_headers(
                    JSONResponse(
                        status_code=429,
                        content={"detail": "Too many failed authentication attempts. Please retry shortly."},
                        headers={"Retry-After": str(fail_retry), "X-RateLimit-Remaining": "0"},
                    )
                )
            if not verify_bearer_token(provided_token, expected_token):
                AUTH_FAILURE_LIMITER.check(fail_key, cfg.auth_failure_limit_rpm)
                realm = "printy-mcp" if is_mcp else "printy-api"
                return _apply_security_headers(
                    JSONResponse(
                        status_code=401,
                        content={"detail": "Authentication required: provide a valid Bearer token."},
                        headers={"WWW-Authenticate": f'Bearer realm="{realm}"'},
                    )
                )
            authenticated_token = provided_token
        elif cfg.is_production:
            return _apply_security_headers(
                JSONResponse(
                    status_code=503,
                    content={"detail": "Server authentication token is not configured for production."},
                )
            )

    # 2. Sliding-window per-client Rate Limiting on operational routes.
    # Buckets use the resolved client IP; a VERIFIED token is combined with the IP so callers sharing one
    # token (e.g. many ChatGPT users) do not share one bucket, and unverified/random tokens never mint
    # fresh buckets.
    remaining_rl: int | None = None
    if path not in _RATE_EXEMPT_PATHS:
        if authenticated_token:
            token_digest = hashlib.sha256(authenticated_token.encode("utf-8")).hexdigest()[:16]
            client_id = f"tok:{token_digest}:ip:{client_ip}"
        else:
            client_id = f"ip:{client_ip}"
        allowed, remaining_rl, retry_after = GLOBAL_RATE_LIMITER.check(client_id, cfg.rate_limit_rpm)
        if not allowed:
            return _apply_security_headers(
                JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Please retry shortly."},
                    headers={"Retry-After": str(retry_after), "X-RateLimit-Remaining": "0"},
                )
            )

    # 3. Enforce strict output/uploads filesystem sandboxing during remote HTTP & MCP execution
    io_token = _STRICT_REMOTE_IO.set(True)
    try:
        response = await call_next(request)
    finally:
        _STRICT_REMOTE_IO.reset(io_token)

    _apply_security_headers(response)
    if remaining_rl is not None:
        response.headers["X-RateLimit-Remaining"] = str(remaining_rl)
    return response


# Streaming body-size enforcement + CORS (CORS added last so it wraps outermost on all error responses)
app.add_middleware(StreamingBodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_startup_cfg.cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS", "HEAD"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Mcp-Session-Id"],
    expose_headers=["Mcp-Session-Id", "X-RateLimit-Remaining"],
)


def _cleanup_expired_outputs(max_age_hours: float = 24.0) -> int:
    """Optional cloud disk hygiene helper removing old generated files from output/ and output/uploads/."""
    if max_age_hours <= 0:
        return 0
    cutoff = time.time() - max_age_hours * 3600.0
    removed = 0
    for folder in (OUTPUT_DIR, UPLOADS_DIR):
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            if item.is_file() and item.name != ".gitkeep" and item.stat().st_mtime < cutoff:
                try:
                    item.unlink()
                    removed += 1
                except OSError:
                    pass
    return removed


def _resolve_public_base(request: Request) -> str:
    return get_config().public_base_url or str(request.base_url).rstrip("/")


@app.get("/", tags=["System"], summary="Service overview and Remote MCP endpoint info")
def service_root(request: Request) -> dict[str, Any]:
    """Return quick-start URLs for REST API, Swagger UI, Remote MCP, and installed skill count."""
    base = _resolve_public_base(request)
    return {
        "service": "AI Print-Ready Design Plugin",
        "status": "ok",
        "environment": get_config().environment,
        "remote_mcp_url": f"{base}/mcp",
        "swagger_docs_url": f"{base}/docs",
        "openapi_url": f"{base}/openapi.json",
        "templates_count": len(TEMPLATES),
        "card_archetypes_count": len(CARD_ARCHETYPES),
        "skills_count": len(discover_skills()),
    }


@app.head("/", include_in_schema=False)
def service_root_head(request: Request) -> dict[str, Any]:
    """Lightweight HEAD probe handler for Render health checks."""
    return {}


SUPPORTED_SIZES: list[dict[str, Any]] = [
    {"size": "A4", "width_mm": 210.0, "height_mm": 297.0, "orientation": "portrait", "raster_dpi": 300},
    {"size": "A5", "width_mm": 148.0, "height_mm": 210.0, "orientation": "portrait", "raster_dpi": 300},
    {"size": "1/8 Demy", "width_mm": 139.7, "height_mm": 215.9, "orientation": "portrait (5.5x8.5 in)", "raster_dpi": 300},
    {"size": "1/4 Demy", "width_mm": 215.9, "height_mm": 279.4, "orientation": "portrait (8.5x11 in)", "raster_dpi": 300},
    {"size": "Visiting Card (92x54mm)", "width_mm": 92.0, "height_mm": 54.0, "orientation": "landscape (5mm safe margin)", "raster_dpi": 300},
    {"size": "Visiting Card 93x56", "width_mm": 93.0, "height_mm": 56.0, "orientation": "landscape (5mm safe margin)", "raster_dpi": 300},
    {"size": "Vertical Card 54x92", "width_mm": 54.0, "height_mm": 92.0, "orientation": "portrait (5mm safe margin)", "raster_dpi": 300},
    {"size": "Vertical Card 56x93", "width_mm": 56.0, "height_mm": 93.0, "orientation": "portrait (5mm safe margin)", "raster_dpi": 300},
    {"size": "Lagna Patrika 5x7", "width_mm": 127.0, "height_mm": 177.8, "orientation": "portrait (5x7 in)", "raster_dpi": 300},
    {"size": "Lagna Patrika 6x8", "width_mm": 152.4, "height_mm": 203.2, "orientation": "portrait (6x8 in)", "raster_dpi": 300},
    {"size": "11x14", "width_mm": 279.4, "height_mm": 355.6, "orientation": "portrait (apparel)", "raster_dpi": 300},
    {
        "size": "Flex Banner",
        "width_mm": "custom_width_ft * 304.8 (default 6x4ft)",
        "height_mm": "custom_height_ft * 304.8",
        "orientation": "large-format",
        "raster_dpi": 150,
    },
    {
        "size": "Custom",
        "width_mm": "custom_width_mm (20-5000) or custom_width_ft",
        "height_mm": "custom_height_mm (20-5000) or custom_height_ft",
        "orientation": "adaptive",
        "raster_dpi": "300 (paper) / 150 (flex)",
    },
]


@app.get(
    "/health",
    operation_id="health_check",
    summary="Health check",
    description="Returns service health status and count of registered TrueType fonts.",
    tags=["System"],
)
def health_check() -> dict[str, Any]:
    """Check API readiness and loaded font inventory."""
    return {
        "status": "ok",
        "environment": get_config().environment,
        "fonts_loaded": sorted(engine.font_manager._fonts.keys()),
        "templates_available": len(TEMPLATES),
    }


@app.head("/health", include_in_schema=False)
def health_check_head() -> dict[str, Any]:
    """Lightweight HEAD probe handler for /health."""
    return {}


@app.post(
    "/upload-asset",
    operation_id="upload_print_asset",
    summary="Upload an image (PNG/JPEG/WEBP/TIFF) or UTF-8 VDP CSV into sandboxed storage",
    description=(
        "Validates uploaded images via Pillow or CSV files via UTF-8/row limits and stores them with "
        "UUID filenames inside output/uploads/. Returns an asset reference usable in generate-design or VDP calls."
    ),
    tags=["Design"],
)
async def upload_asset(file: UploadFile = File(...)) -> dict[str, Any]:
    """Securely ingest user images or VDP CSV datasets without exposing host paths."""
    cfg = get_config()
    raw_name = Path(file.filename or "asset").name
    ext = Path(raw_name).suffix.lower()
    allowed_exts = {".png", ".jpg", ".jpeg", ".webp", ".tiff", ".tif", ".csv"}
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file extension. Upload .png, .jpg, .jpeg, .webp, .tiff, or .csv.",
        )

    data = await file.read(cfg.max_upload_bytes + 1)
    if len(data) > cfg.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Uploaded asset exceeds maximum allowed file size.")
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_stem = uuid.uuid4().hex[:12]
    if ext == ".csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="CSV upload must be valid UTF-8.") from exc
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            raise HTTPException(status_code=400, detail="Uploaded CSV contains 0 data rows.")
        if len(rows) > cfg.max_vdp_records:
            raise HTTPException(
                status_code=400,
                detail=f"CSV exceeds maximum {cfg.max_vdp_records} rows per batch.",
            )
        stored_name = f"vdp_{safe_stem}.csv"
        kind = "csv"
    else:
        try:
            verify_image_bytes(data)
        except (ValueError, SecurityViolationError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        stored_name = f"img_{safe_stem}{ext}"
        kind = "image"

    dest = (UPLOADS_DIR / stored_name).resolve()
    if dest.parent != UPLOADS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Invalid upload destination.")
    dest.write_bytes(data)
    return {
        "status": "ok",
        "kind": kind,
        "asset_name": stored_name,
        "asset_ref": f"uploads/{stored_name}",
        "size_bytes": len(data),
    }


@app.get(
    "/templates",
    response_model=TemplateListResponse,
    operation_id="list_print_templates",
    summary="List available print templates and page sizes",
    description=(
        "Returns all designer-grade print templates, their default CMYK palettes, supported content fields, "
        "and supported standard/custom page sizes."
    ),
    tags=["Design"],
)
def list_templates() -> TemplateListResponse:
    """List available print-ready layout templates and supported trim dimensions."""
    return TemplateListResponse(
        templates=list(TEMPLATES.values()),
        supported_sizes=SUPPORTED_SIZES,
        card_archetypes=list(CARD_ARCHETYPES.values()),
    )


@app.post(
    "/generate-design",
    response_model=DesignGenerationResponse,
    operation_id="generate_print_design",
    summary="Generate a print-ready CMYK vector PDF and font ZIP bundle",
    description=(
        "Creates a prepress-ready CMYK vector PDF with 3mm bleed, 100% K trim crop marks, "
        "embedded TrueType fonts (zero text fragmentation in CorelDRAW/Illustrator), and an optional "
        "bottom-layer 300 DPI background image. Returns download URLs for both the standalone PDF and a ZIP "
        "bundle containing the PDF plus all used .ttf font files."
    ),
    tags=["Design"],
)
def generate_design(payload: DesignRequest, request: Request) -> DesignGenerationResponse:
    """Generate a print-ready CMYK vector PDF and font ZIP bundle from structured layout inputs."""
    _cleanup_expired_outputs(get_config().output_retention_hours)
    base_url = _resolve_public_base(request)
    try:
        return engine.generate(payload, base_url=base_url)
    except SecurityViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        logger.exception("Unhandled error in /generate-design")
        raise HTTPException(status_code=500, detail="Failed to generate print design.")


@app.get(
    "/download/{filename}",
    operation_id="download_design_file",
    summary="Download a generated PDF or ZIP bundle",
    description="Downloads a generated CMYK vector PDF (.pdf) or PDF + Fonts export bundle (.zip).",
    tags=["Design"],
)
def download_file(filename: str) -> FileResponse:
    """Serve a generated PDF, ZIP, blueprint JSON, or preview PNG safely from output/."""
    try:
        clean_name = validate_safe_filename(filename)
    except SecurityViolationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    allowed_ext = {".pdf", ".zip", ".json", ".png"}
    suffix = Path(clean_name).suffix.lower()
    if suffix not in allowed_ext:
        raise HTTPException(status_code=400, detail="Only .pdf, .zip, .json, and .png files can be downloaded.")

    try:
        target = resolve_safe_path(clean_name, [OUTPUT_DIR], default_root=OUTPUT_DIR)
    except SecurityViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"File '{clean_name}' not found.") from exc

    media_map = {
        ".pdf": "application/pdf",
        ".zip": "application/zip",
        ".json": "application/json",
        ".png": "image/png",
    }
    return FileResponse(
        path=target,
        media_type=media_map[suffix],
        filename=clean_name,
    )


@app.post(
    "/validate-prepress",
    response_model=PrepressValidationResponse,
    operation_id="validate_prepress",
    summary="Audit a generated PDF against CMYK print-ready prepress standards",
    description=(
        "Inspects a generated PDF in output/ for TrimBox dimensions, BleedBox margin, CMYK ink operators, "
        "100% K trim crop marks, embedded TrueType fonts, and unified native vector text objects."
    ),
    tags=["Prepress"],
)
def validate_prepress_endpoint(payload: PrepressValidationRequest) -> PrepressValidationResponse:
    """Run prepress quality assurance checks on a generated PDF file inside output/."""
    try:
        fname = validate_safe_filename(payload.filename)
        if Path(fname).suffix.lower() != ".pdf":
            raise ValueError("Provide a valid generated .pdf filename inside output/.")
        return engine.validate_prepress(
            filename=fname,
            expected_bleed_mm=payload.expected_bleed_mm,
            expected_width_mm=payload.expected_width_mm,
            expected_height_mm=payload.expected_height_mm,
        )
    except SecurityViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Generated PDF file not found in output/.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        logger.exception("Unhandled error in /validate-prepress")
        raise HTTPException(status_code=500, detail="Prepress audit failed.")


@app.post(
    "/assess-face-drift",
    response_model=FaceDriftAssessmentResponse,
    operation_id="assess_face_drift_risk",
    summary="Assess facial identity drift risk (0-10 rubric)",
    description=(
        "Evaluates planned transformations on uploaded human portrait(s) using the 0-10 Identity Lock rubric "
        "and recommends whether to enforce 5-Layer Zero-Drift Cutout compositing."
    ),
    tags=["Face-Consistent Design"],
)
def assess_face_drift_endpoint(payload: FaceDriftAssessmentRequest) -> FaceDriftAssessmentResponse:
    """Compute quantitative facial drift risk score and zero-drift workflow recommendation."""
    return assess_face_drift_risk(
        subject_count=payload.subject_count,
        background_change=payload.background_change,
        lighting_change=payload.lighting_change,
        outfit_change=payload.outfit_change,
        pose_or_expression_change=payload.pose_or_expression_change,
    )


class MultiSizeCampaignRequest(BaseModel):
    """Request payload for 1-click multi-size print + flex + social campaign resizing."""

    base_request: DesignRequest = Field(..., description="Base design blueprint to adapt across target sizes.")
    target_sizes: list[str] = Field(
        default_factory=lambda: list(DEFAULT_CAMPAIGN_SIZES),
        min_length=1,
        max_length=12,
        description="Target size list (e.g. ['1/8_demy', 'A4', 'visiting_card', '10x4_ft_flex', 'ig_story_9x16']).",
    )


class VDPBatchRequest(BaseModel):
    """Request payload for Variable Data Printing (VDP) batch generation."""

    base_request: DesignRequest = Field(..., description="Template design containing {{placeholder}} tokens.")
    records: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=100,
        description="Inline list of record dictionaries (max 100 per batch).",
    )
    csv_path: str | None = Field(
        default=None,
        max_length=256,
        description="Uploaded CSV filename inside output/uploads/ (e.g. 'uploads/vdp_xxxx.csv').",
    )
    merge_single_pdf: bool = Field(default=True, description="Merge all rows into one multi-page press PDF.")


class CDRExportRequest(BaseModel):
    """Request payload for converting a generated blueprint JSON into a native CorelDRAW .cdr file."""

    blueprint_path: str = Field(..., max_length=256, description="Blueprint JSON filename inside output/.")
    output_cdr_path: str | None = Field(default=None, max_length=256, description="Optional destination .cdr filename inside output/.")
    dry_run: bool = Field(default=False, description="Validate and compute CorelDRAW coordinates without launching COM.")


@app.post(
    "/generate-multi-size",
    operation_id="generate_multi_size_campaign",
    summary="Generate a multi-size print, flex, and social campaign bundle",
    description=(
        "Automatically adapts bleed, DPI, safe margins, aspect-ratio subject placement, and proportional "
        "typography across multiple target sizes and bundles all PDFs, blueprints, and .ttf fonts into one ZIP."
    ),
    tags=["Batch & Campaigns"],
)
def generate_multi_size_endpoint(payload: MultiSizeCampaignRequest, request: Request) -> dict[str, Any]:
    """Generate resized campaign variants into a consolidated ZIP archive."""
    _cleanup_expired_outputs(get_config().output_retention_hours)
    base_url = _resolve_public_base(request)
    try:
        return generate_multi_size_campaign(
            base_request=payload.base_request.model_dump(),
            target_sizes=payload.target_sizes,
            base_url=base_url,
        )
    except SecurityViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        logger.exception("Unhandled error in /generate-multi-size")
        raise HTTPException(status_code=500, detail="Multi-size campaign failed.")


@app.post(
    "/generate-vdp-batch",
    operation_id="generate_vdp_batch",
    summary="Generate Variable Data Printing (VDP) batch PDFs from records or CSV",
    description=(
        "Replaces {{key}} placeholders across Marathi/English fields from inline JSON records or uploaded UTF-8 CSV, "
        "runs Vision QA on row 1, merges all rows into a single multi-page press PDF, and exports a ZIP bundle."
    ),
    tags=["Batch & Campaigns"],
)
def generate_vdp_batch_endpoint(payload: VDPBatchRequest, request: Request) -> dict[str, Any]:
    """Run Variable Data Printing batch generation."""
    _cleanup_expired_outputs(get_config().output_retention_hours)
    base_url = _resolve_public_base(request)
    try:
        return generate_vdp_batch(
            base_request=payload.base_request.model_dump(),
            records=payload.records,
            csv_path=payload.csv_path,
            merge_single_pdf=payload.merge_single_pdf,
            base_url=base_url,
        )
    except SecurityViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        logger.exception("Unhandled error in /generate-vdp-batch")
        raise HTTPException(status_code=500, detail="VDP batch generation failed.")


@app.post(
    "/export-cdr-bridge",
    operation_id="export_to_coreldraw",
    summary="Reconstruct a native CorelDRAW (.cdr) file from a blueprint JSON",
    description=(
        "Converts a generated <design_id>_blueprint.json inside output/ into a native 4-layer CorelDRAW (.cdr) "
        "document via Windows COM automation, automatically falling back to --dry-run on non-Windows/headless servers."
    ),
    tags=["CorelDRAW Bridge"],
)
def export_cdr_bridge_endpoint(payload: CDRExportRequest) -> dict[str, Any]:
    """Run the CorelDRAW COM bridge or dry-run validation safely inside output/."""
    try:
        bp_target = resolve_safe_path(payload.blueprint_path, [OUTPUT_DIR], default_root=OUTPUT_DIR)
        if bp_target.suffix.lower() != ".json":
            raise ValueError("blueprint_path must reference a .json blueprint inside output/.")
        cdr_target = (
            resolve_safe_path(payload.output_cdr_path, [OUTPUT_DIR], default_root=OUTPUT_DIR, allow_missing=True)
            if payload.output_cdr_path
            else None
        )
        return reconstruct_cdr_from_blueprint(
            blueprint_path=bp_target,
            output_cdr_path=cdr_target,
            dry_run=payload.dry_run,
            sandbox_output_only=True,
        )
    except SecurityViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Requested blueprint file not found in output/.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        logger.exception("Unhandled error in /export-cdr-bridge")
        raise HTTPException(status_code=500, detail="CorelDRAW bridge export failed.")


app.mount("/", mcp_http_app)


def run_server() -> None:
    """Console entrypoint to run the combined FastAPI + Remote HTTP MCP server."""
    import uvicorn

    validate_runtime_security()
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    run_server()
