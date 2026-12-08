"""Module 4: Multi-Size Campaign Auto-Resizer + UTF-8 Variable Data Printing (VDP) Batch Engine."""

from __future__ import annotations

import csv
import math
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any, Optional

from pypdf import PdfWriter

from config import get_config
from engine import FONTS_DIR, OUTPUT_DIR, UPLOADS_DIR, get_engine
from security import get_allowed_input_roots, resolve_safe_path
from templates import DesignRequest, resolve_page_spec

DEFAULT_CAMPAIGN_SIZES: list[str] = [
    "1/8_demy",
    "A4",
    "visiting_card",
    "10x4_ft_flex",
    "ig_story_9x16",
]

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def _substitute_placeholders(text: str, record: dict[str, Any]) -> str:
    if not text:
        return text

    def _repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in record and record[key] is not None:
            return str(record[key])
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_repl, text)


def _adapt_specs_for_target(
    target_size: str,
    base_req_dict: dict[str, Any],
    base_area_mm2: float,
) -> dict[str, Any]:
    """Adapt bleed, safe margin, aspect-ratio subject/text placement, and proportional font scale."""
    req_data = dict(base_req_dict)
    norm = target_size.strip().lower()
    req_data["size"] = target_size

    # Clear explicit custom overrides when targeting named presets
    if norm not in ("custom", "flex_banner", "flex banner", "flex", "flex_custom"):
        req_data["custom_width_mm"] = None
        req_data["custom_height_mm"] = None
        req_data["custom_width_ft"] = None
        req_data["custom_height_ft"] = None

    _, target_w_mm, target_h_mm, _ = resolve_page_spec(
        target_size,
        req_data.get("custom_width_mm"),
        req_data.get("custom_height_mm"),
        req_data.get("custom_width_ft"),
        req_data.get("custom_height_ft"),
        req_data.get("template_name"),
    )

    # Adapt print specs by medium class
    if norm.startswith("ig_"):
        req_data["bleed_mm"] = 0.0
        req_data["safe_margin_mm"] = 8.0
    elif "flex" in norm or max(target_w_mm, target_h_mm) >= 600.0:
        req_data["bleed_mm"] = 25.4  # 1 inch commercial flex bleed
        req_data["safe_margin_mm"] = 25.4
        if not req_data.get("subject_photo_path"):
            req_data["template_name"] = "flex_banner"
    else:
        req_data["bleed_mm"] = 3.0
        req_data["safe_margin_mm"] = 5.0

    # Aspect-ratio smart reflow for wide landscape formats when a portrait cutout is present
    if req_data.get("subject_photo_path") and target_w_mm > target_h_mm * 1.3:
        req_data["subject_position"] = "left"
        req_data["text_zone"] = "right"

    # Proportional font scaling clamped safely inside print legibility bounds
    target_area = max(1.0, target_w_mm * target_h_mm)
    raw_scale = math.sqrt(target_area / max(1.0, base_area_mm2))
    req_data["font_scale_factor"] = round(max(0.55, min(1.85, raw_scale)), 3)

    slug_size = re.sub(r"[^a-zA-Z0-9]+", "_", norm).strip("_")
    base_prefix = str(base_req_dict.get("filename_prefix") or base_req_dict.get("template_name") or "campaign")
    req_data["filename_prefix"] = f"{base_prefix}_{slug_size}"
    return req_data


def generate_multi_size_campaign(
    base_request: dict[str, Any],
    target_sizes: list[str] | None = None,
    base_url: str = "",
) -> dict[str, Any]:
    """Generate a cohesive multi-size print + flex + social campaign and bundle into one ZIP."""
    cfg = get_config()
    sizes = target_sizes if target_sizes else list(DEFAULT_CAMPAIGN_SIZES)
    if len(sizes) > cfg.max_campaign_sizes:
        raise ValueError(f"target_sizes cannot exceed {cfg.max_campaign_sizes} variants per request.")
    engine = get_engine()

    _, base_w_mm, base_h_mm, _ = resolve_page_spec(
        str(base_request.get("size", "A5")),
        base_request.get("custom_width_mm"),
        base_request.get("custom_height_mm"),
        base_request.get("custom_width_ft"),
        base_request.get("custom_height_ft"),
        base_request.get("template_name"),
    )
    base_area_mm2 = max(1.0, base_w_mm * base_h_mm)

    campaign_id = uuid.uuid4().hex[:8]
    zip_filename = f"campaign_{campaign_id}.zip"
    zip_path = OUTPUT_DIR / zip_filename

    variants: list[dict[str, Any]] = []
    fonts_collected: set[str] = set()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for sz in sizes:
            adapted_dict = _adapt_specs_for_target(sz, base_request, base_area_mm2)
            req = DesignRequest(**adapted_dict)
            res = engine.generate(req, base_url=base_url)

            pdf_path = OUTPUT_DIR / res.pdf_filename
            if pdf_path.is_file():
                zf.write(pdf_path, arcname=f"pdfs/{res.pdf_filename}")
            if res.blueprint_filename and (OUTPUT_DIR / res.blueprint_filename).is_file():
                zf.write(OUTPUT_DIR / res.blueprint_filename, arcname=f"blueprints/{res.blueprint_filename}")
            for font_name in res.fonts_used:
                fonts_collected.add(font_name)

            variants.append(
                {
                    "target_size": sz,
                    "size_label": res.size_label,
                    "trim_dimensions_mm": res.trim_dimensions_mm,
                    "bleed_mm": res.bleed_mm,
                    "pdf_filename": res.pdf_filename,
                    "pdf_download_url": res.pdf_download_url,
                    "blueprint_filename": res.blueprint_filename,
                    "blueprint_url": res.blueprint_url,
                    "vision_qa_passed": (res.vision_qa_report or {}).get("overall_pass"),
                }
            )

        for font_name in sorted(fonts_collected):
            fpath = FONTS_DIR / font_name
            if fpath.is_file():
                zf.write(fpath, arcname=f"fonts/{font_name}")

    prefix_url = base_url.rstrip("/")
    zip_url = f"{prefix_url}/download/{zip_filename}" if prefix_url else f"/download/{zip_filename}"

    return {
        "status": "success",
        "campaign_id": campaign_id,
        "variant_count": len(variants),
        "zip_filename": zip_filename,
        "zip_download_url": zip_url,
        "fonts_used": sorted(fonts_collected),
        "variants": variants,
    }


def generate_vdp_batch(
    base_request: dict[str, Any],
    records: Optional[list[dict[str, Any]]] = None,
    csv_path: Optional[str] = None,
    merge_single_pdf: bool = True,
    base_url: str = "",
) -> dict[str, Any]:
    """Generate personalized Variable Data Printing (VDP) PDFs from records or UTF-8 CSV."""
    cfg = get_config()
    rows: list[dict[str, Any]] = []
    if records:
        if len(records) > cfg.max_vdp_records:
            raise ValueError(f"VDP batch exceeds maximum {cfg.max_vdp_records} records per request.")
        rows = [dict(r) for r in records]
    elif csv_path:
        src = resolve_safe_path(csv_path, get_allowed_input_roots(), default_root=UPLOADS_DIR)
        if src.suffix.lower() != ".csv":
            raise ValueError("VDP csv_path must reference a .csv file.")
        if src.stat().st_size > cfg.max_upload_bytes:
            raise ValueError("CSV file exceeds maximum allowed size.")
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                rows.append(dict(row))
                if len(rows) > cfg.max_vdp_records:
                    raise ValueError(f"VDP CSV exceeds maximum {cfg.max_vdp_records} rows per batch.")
    else:
        raise ValueError("Provide either 'records' (list of dicts) or 'csv_path' for VDP batch generation.")

    if not rows:
        raise ValueError("VDP dataset contains 0 records.")

    engine = get_engine()
    batch_id = uuid.uuid4().hex[:8]
    zip_filename = f"vdp_batch_{batch_id}.zip"
    zip_path = OUTPUT_DIR / zip_filename
    merged_pdf_filename = f"vdp_merged_{batch_id}.pdf"
    merged_pdf_path = OUTPUT_DIR / merged_pdf_filename

    items: list[dict[str, Any]] = []
    individual_pdfs: list[Path] = []
    fonts_collected: set[str] = set()
    base_qa_enabled = bool(base_request.get("enable_vision_qa", True))

    text_fields = ("headline", "subheadline", "offer_text", "body_text", "contact_info")
    base_prefix = str(base_request.get("filename_prefix") or "vdp_item")

    for idx, row in enumerate(rows):
        row_req = dict(base_request)
        for field in text_fields:
            if field in row_req and isinstance(row_req[field], str):
                row_req[field] = _substitute_placeholders(row_req[field], row)

        row_req["filename_prefix"] = f"{base_prefix}_{idx + 1:03d}"
        # Run Vision QA on row 1, skip on rows 2..N for high-throughput batch rendering
        row_req["enable_vision_qa"] = base_qa_enabled if idx == 0 else False

        req = DesignRequest(**row_req)
        res = engine.generate(req, base_url=base_url)

        pdf_p = OUTPUT_DIR / res.pdf_filename
        if pdf_p.is_file():
            individual_pdfs.append(pdf_p)
        for font_name in res.fonts_used:
            fonts_collected.add(font_name)

        items.append(
            {
                "row_index": idx + 1,
                "pdf_filename": res.pdf_filename,
                "pdf_download_url": res.pdf_download_url,
                "blueprint_filename": res.blueprint_filename,
                "vision_qa_report": res.vision_qa_report,
            }
        )

    merged_created = False
    if merge_single_pdf and individual_pdfs:
        writer = PdfWriter()
        for pdf_p in individual_pdfs:
            writer.append(str(pdf_p))
        with merged_pdf_path.open("wb") as out_fh:
            writer.write(out_fh)
        merged_created = True

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for pdf_p in individual_pdfs:
            zf.write(pdf_p, arcname=f"records/{pdf_p.name}")
        if merged_created and merged_pdf_path.is_file():
            zf.write(merged_pdf_path, arcname=merged_pdf_filename)
        for font_name in sorted(fonts_collected):
            fpath = FONTS_DIR / font_name
            if fpath.is_file():
                zf.write(fpath, arcname=f"fonts/{font_name}")

    prefix_url = base_url.rstrip("/")
    zip_url = f"{prefix_url}/download/{zip_filename}" if prefix_url else f"/download/{zip_filename}"
    merged_url = (
        (f"{prefix_url}/download/{merged_pdf_filename}" if prefix_url else f"/download/{merged_pdf_filename}")
        if merged_created
        else None
    )

    return {
        "status": "success",
        "batch_id": batch_id,
        "record_count": len(items),
        "merged_pdf_filename": merged_pdf_filename if merged_created else None,
        "merged_pdf_url": merged_url,
        "zip_filename": zip_filename,
        "zip_download_url": zip_url,
        "fonts_used": sorted(fonts_collected),
        "items": items,
    }
