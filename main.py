"""FastAPI backend API for the AI Print-Ready Design Plugin (ChatGPT Actions, Gemini Function Calling, Swagger UI)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from batch_engine import (
    DEFAULT_CAMPAIGN_SIZES,
    generate_multi_size_campaign,
    generate_vdp_batch,
)
from bridge.coreldraw_bridge import reconstruct_cdr_from_blueprint
from engine import BASE_DIR, OUTPUT_DIR, PrintDesignEngine, assess_face_drift_risk
from install_skills import discover_skills
from mcp_server import mcp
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

PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
mcp_http_app = mcp.http_app(path="/mcp", stateless_http=True)

servers_config: list[dict[str, str]] | None = None
if PUBLIC_BASE_URL:
    servers_config = [{"url": PUBLIC_BASE_URL, "description": "Production deployment server"}]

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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)

engine = PrintDesignEngine()


def _cleanup_expired_outputs(max_age_hours: float = 24.0) -> int:
    """Optional cloud disk hygiene helper removing old generated files from output/."""
    if max_age_hours <= 0 or not OUTPUT_DIR.is_dir():
        return 0
    cutoff = time.time() - max_age_hours * 3600.0
    removed = 0
    for item in OUTPUT_DIR.iterdir():
        if item.is_file() and item.name != ".gitkeep" and item.stat().st_mtime < cutoff:
            try:
                item.unlink()
                removed += 1
            except OSError:
                pass
    return removed


@app.get("/", tags=["System"], summary="Service overview and Remote MCP endpoint info")
def service_root(request: Request) -> dict[str, Any]:
    """Return quick-start URLs for REST API, Swagger UI, Remote MCP, and installed skill count."""
    base = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    return {
        "service": "AI Print-Ready Design Plugin",
        "status": "ok",
        "remote_mcp_url": f"{base}/mcp",
        "swagger_docs_url": f"{base}/docs",
        "openapi_url": f"{base}/openapi.json",
        "templates_count": len(TEMPLATES),
        "card_archetypes_count": len(CARD_ARCHETYPES),
        "skills_count": len(discover_skills()),
    }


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
        "fonts_loaded": sorted(engine.font_manager._fonts.keys()),
        "templates_available": len(TEMPLATES),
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
    _cleanup_expired_outputs(float(os.getenv("OUTPUT_RETENTION_HOURS", "24")))
    base_url = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    try:
        return engine.generate(payload, base_url=base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to generate print design: {exc}") from exc


@app.get(
    "/download/{filename}",
    operation_id="download_design_file",
    summary="Download a generated PDF or ZIP bundle",
    description="Downloads a generated CMYK vector PDF (.pdf) or PDF + Fonts export bundle (.zip).",
    tags=["Design"],
)
def download_file(filename: str) -> FileResponse:
    """Serve a generated PDF or ZIP file safely from the output directory."""
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    allowed_ext = {".pdf", ".zip", ".json", ".png"}
    suffix = Path(filename).suffix.lower()
    if suffix not in allowed_ext:
        raise HTTPException(status_code=400, detail="Only .pdf, .zip, .json, and .png files can be downloaded.")

    output_root = OUTPUT_DIR.resolve()
    target = (output_root / filename).resolve()
    if target.parent != output_root or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File '{filename}' not found.")

    media_map = {
        ".pdf": "application/pdf",
        ".zip": "application/zip",
        ".json": "application/json",
        ".png": "image/png",
    }
    media_type = media_map[suffix]
    return FileResponse(
        path=target,
        media_type=media_type,
        filename=filename,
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
    """Run prepress quality assurance checks on a generated PDF file."""
    fname = payload.filename.strip()
    if "/" in fname or "\\" in fname or ".." in fname or Path(fname).suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=400,
            detail="Provide a valid generated .pdf filename inside output/ (e.g. 'sample_a5_flyer.pdf').",
        )
    try:
        return engine.validate_prepress(
            filename=fname,
            expected_bleed_mm=payload.expected_bleed_mm,
            expected_width_mm=payload.expected_width_mm,
            expected_height_mm=payload.expected_height_mm,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Prepress audit failed: {exc}") from exc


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
        description="Target size list (e.g. ['1/8_demy', 'A4', 'visiting_card', '10x4_ft_flex', 'ig_story_9x16']).",
    )


class VDPBatchRequest(BaseModel):
    """Request payload for Variable Data Printing (VDP) batch generation."""

    base_request: DesignRequest = Field(..., description="Template design containing {{placeholder}} tokens.")
    records: list[dict[str, Any]] | None = Field(default=None, description="Inline list of record dictionaries.")
    csv_path: str | None = Field(default=None, description="Path to UTF-8 CSV file with variable data columns.")
    merge_single_pdf: bool = Field(default=True, description="Merge all rows into one multi-page press PDF.")


class CDRExportRequest(BaseModel):
    """Request payload for converting a generated blueprint JSON into a native CorelDRAW .cdr file."""

    blueprint_path: str = Field(..., description="Blueprint JSON path or filename inside output/.")
    output_cdr_path: str | None = Field(default=None, description="Optional destination .cdr path.")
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
    base_url = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    try:
        return generate_multi_size_campaign(
            base_request=payload.base_request.model_dump(),
            target_sizes=payload.target_sizes,
            base_url=base_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Multi-size campaign failed: {exc}") from exc


@app.post(
    "/generate-vdp-batch",
    operation_id="generate_vdp_batch",
    summary="Generate Variable Data Printing (VDP) batch PDFs from records or CSV",
    description=(
        "Replaces {{key}} placeholders across Marathi/English fields from inline JSON records or UTF-8 CSV, "
        "runs Vision QA on row 1, merges all rows into a single multi-page press PDF, and exports a ZIP bundle."
    ),
    tags=["Batch & Campaigns"],
)
def generate_vdp_batch_endpoint(payload: VDPBatchRequest, request: Request) -> dict[str, Any]:
    """Run Variable Data Printing batch generation."""
    base_url = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    try:
        return generate_vdp_batch(
            base_request=payload.base_request.model_dump(),
            records=payload.records,
            csv_path=payload.csv_path,
            merge_single_pdf=payload.merge_single_pdf,
            base_url=base_url,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"VDP batch failed: {exc}") from exc


@app.post(
    "/export-cdr-bridge",
    operation_id="export_to_coreldraw",
    summary="Reconstruct a native CorelDRAW (.cdr) file from a blueprint JSON",
    description=(
        "Converts a generated <design_id>_blueprint.json into a native 4-layer CorelDRAW (.cdr) document via "
        "Windows COM automation, automatically falling back to --dry-run on non-Windows/headless servers."
    ),
    tags=["CorelDRAW Bridge"],
)
def export_cdr_bridge_endpoint(payload: CDRExportRequest) -> dict[str, Any]:
    """Run the CorelDRAW COM bridge or dry-run validation."""
    raw_bp = Path(payload.blueprint_path)
    if not raw_bp.is_absolute() and "/" not in payload.blueprint_path and "\\" not in payload.blueprint_path:
        bp_target = (OUTPUT_DIR / raw_bp).resolve()
    else:
        bp_target = (BASE_DIR / raw_bp if not raw_bp.is_absolute() else raw_bp).resolve()

    if not str(bp_target).startswith(str(BASE_DIR.resolve())):
        raise HTTPException(status_code=400, detail="blueprint_path must reside inside the workspace.")

    try:
        return reconstruct_cdr_from_blueprint(
            blueprint_path=bp_target,
            output_cdr_path=payload.output_cdr_path,
            dry_run=payload.dry_run,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"CorelDRAW bridge failed: {exc}") from exc


app.mount("/", mcp_http_app)


def run_server() -> None:
    """Console entrypoint to run the combined FastAPI + Remote HTTP MCP server."""
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port)


if __name__ == "__main__":
    run_server()


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
