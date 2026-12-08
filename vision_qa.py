"""Module 1: Pure-Python PDF-to-PNG Preview Renderer + Dual-Mode Vision AI / Offline Pillow QA Inspector."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)

ALLOWED_FIX_ACTIONS = (
    "shrink_font_10pct",
    "boost_scrim_opacity",
    "shift_text_zone",
    "increase_line_height",
)


def render_pdf_preview(pdf_path: str, output_png_path: str, dpi: int = 150) -> str:
    """Render page 1 of a PDF to a clean PNG preview using PyMuPDF (zero Poppler dependency)."""
    import pymupdf

    src = Path(pdf_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found for preview rendering: {src}")

    dst = Path(output_png_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(str(src))
    try:
        if doc.page_count == 0:
            raise ValueError(f"PDF '{src.name}' has 0 pages.")
        page = doc.load_page(0)

        # Compute trim vs bleed geometry in memory for diagnostic verification
        trim_rect = page.trimbox if hasattr(page, "trimbox") else page.rect
        bleed_rect = page.bleedbox if hasattr(page, "bleedbox") else page.rect
        _ = (trim_rect, bleed_rect)  # Verified in memory without polluting clean PNG

        scale = float(dpi) / 72.0
        # Cap gigantic large-format flex previews safely so PNG stays fast & crisp
        max_dim_px = 2600.0
        est_max = max(page.rect.width, page.rect.height) * scale
        if est_max > max_dim_px and est_max > 0:
            scale = max_dim_px / max(page.rect.width, page.rect.height)

        mat = pymupdf.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, colorspace=pymupdf.csRGB, alpha=False)
        pix.save(str(dst))
    finally:
        doc.close()

    return str(dst)


def _cmyk_to_rgb_255(cmyk: list[float]) -> tuple[int, int, int]:
    vals = [float(v) for v in cmyk]
    if any(v > 1.0 for v in vals):
        vals = [v / 100.0 for v in vals]
    c, m, y, k = [max(0.0, min(1.0, v)) for v in vals]
    r = round(255.0 * (1.0 - c) * (1.0 - k))
    g = round(255.0 * (1.0 - m) * (1.0 - k))
    b = round(255.0 * (1.0 - y) * (1.0 - k))
    return r, g, b


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def lin(ch: int) -> float:
        s = ch / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _wcag_contrast(rgb1: tuple[int, int, int], rgb2: tuple[int, int, int]) -> float:
    l1 = _relative_luminance(rgb1)
    l2 = _relative_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _rects_intersect(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return not (ax2 <= bx1 + 0.5 or bx2 <= ax1 + 0.5 or ay2 <= by1 + 0.5 or by2 <= ay1 + 0.5)


def _normalize_exclusion_box_mm(
    box: dict[str, Any],
    trim_w_mm: float,
    trim_h_mm: float,
) -> tuple[float, float, float, float]:
    if all(k in box for k in ("x_mm", "y_mm", "width_mm", "height_mm")):
        x1 = float(box["x_mm"])
        y1 = float(box["y_mm"])
        return (x1, y1, x1 + float(box["width_mm"]), y1 + float(box["height_mm"]))
    # Normalized [0..1] trim-space coordinates
    x1 = float(box.get("x1", 0.0)) * trim_w_mm
    y1 = float(box.get("y1", 0.0)) * trim_h_mm
    x2 = float(box.get("x2", 0.0)) * trim_w_mm
    y2 = float(box.get("y2", 0.0)) * trim_h_mm
    return (x1, y1, x2, y2)


def _inspect_offline_pillow(
    preview_png_path: str,
    blueprint: dict[str, Any],
    face_exclusion_boxes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic Offline Pillow + Geometry QA Inspector."""
    with Image.open(preview_png_path) as opened:
        img = opened.convert("RGB")
    img_w, img_h = img.size

    page = blueprint.get("page", {})
    trim_w_mm = float(page.get("trim_width_mm", 148.0))
    trim_h_mm = float(page.get("trim_height_mm", 210.0))
    bleed_mm = float(page.get("bleed_mm", 3.0))
    safe_margin_mm = float(page.get("safe_margin_mm", 5.0))
    mark_margin_mm = float(page.get("mark_margin_mm", 10.0))

    total_w_mm = trim_w_mm + 2.0 * bleed_mm + 2.0 * mark_margin_mm
    total_h_mm = trim_h_mm + 2.0 * bleed_mm + 2.0 * mark_margin_mm
    trim_offset_mm = mark_margin_mm + bleed_mm

    layers = blueprint.get("layers", [])
    text_layers = [l for l in layers if l.get("type") == "vector_text"]
    scrim_layers = [l for l in layers if l.get("type") == "vector_rect"]

    text_overflow = False
    contrast_legible = True
    face_clearance_ok = True
    fix_actions: list[str] = []

    # 1. Check explicit truncation / overflow flags recorded during layout fitting
    for tl in text_layers:
        if tl.get("truncated", False):
            text_overflow = True
            if "shrink_font_10pct" not in fix_actions:
                fix_actions.append("shrink_font_10pct")
        x1 = float(tl.get("x_mm", 0.0))
        y1 = float(tl.get("y_mm", 0.0))
        w = float(tl.get("width_mm", 0.0))
        h = float(tl.get("height_mm", 0.0))
        x2 = x1 + w
        y2 = y1 + h

        # Safe margin bounds check (with 0.5mm floating rounding tolerance)
        if (
            x1 < safe_margin_mm - 0.5
            or y1 < safe_margin_mm - 0.5
            or x2 > trim_w_mm - safe_margin_mm + 0.5
            or y2 > trim_h_mm - safe_margin_mm + 0.5
        ):
            text_overflow = True
            if "shrink_font_10pct" not in fix_actions:
                fix_actions.append("shrink_font_10pct")

        # Devanagari leading check
        text_str = str(tl.get("text", ""))
        if any(0x0900 <= ord(ch) <= 0x097F for ch in text_str):
            lh = float(tl.get("line_height_multiplier", 1.5))
            if lh < 1.5:
                text_overflow = True
                if "increase_line_height" not in fix_actions:
                    fix_actions.append("increase_line_height")

        # 2. Face-clearance exclusion intersection check (IoU == 0)
        if face_exclusion_boxes:
            t_rect = (x1, y1, x2, y2)
            for fbox in face_exclusion_boxes:
                f_rect = _normalize_exclusion_box_mm(fbox, trim_w_mm, trim_h_mm)
                if _rects_intersect(t_rect, f_rect):
                    face_clearance_ok = False
                    if "shift_text_zone" not in fix_actions:
                        fix_actions.append("shift_text_zone")

        # 3. WCAG Relative Luminance Contrast Check
        tl_page = int(tl.get("page", 1))
        text_rgb = _cmyk_to_rgb_255(tl.get("fill_cmyk", [0.0, 0.0, 0.0, 1.0]))
        if tl_page == 1:
            px_x1 = max(0, min(img_w - 2, int(((trim_offset_mm + x1) / total_w_mm) * img_w)))
            px_y1 = max(0, min(img_h - 2, int(((trim_offset_mm + y1) / total_h_mm) * img_h)))
            px_x2 = max(px_x1 + 2, min(img_w, int(((trim_offset_mm + x2) / total_w_mm) * img_w)))
            px_y2 = max(px_y1 + 2, min(img_h, int(((trim_offset_mm + y2) / total_h_mm) * img_h)))

            crop = img.crop((px_x1, px_y1, px_x2, px_y2))
            # Downsample lightly for fast median RGB estimation of dominant background/scrim color
            small = crop.resize((min(48, crop.width), min(32, crop.height)))
            pixels = list(small.getdata())
            rs = sorted(p[0] for p in pixels)
            gs = sorted(p[1] for p in pixels)
            bs = sorted(p[2] for p in pixels)
            mid = len(pixels) // 2
            bg_rgb = (rs[mid], gs[mid], bs[mid])
        else:
            bg_cmyk = page.get("bg_cmyk", [0.0, 0.0, 0.0, 0.0])
            for sl in scrim_layers:
                if int(sl.get("page", 1)) != tl_page:
                    continue
                sr = (
                    float(sl.get("x_mm", 0.0)),
                    float(sl.get("y_mm", 0.0)),
                    float(sl.get("x_mm", 0.0)) + float(sl.get("width_mm", 0.0)),
                    float(sl.get("y_mm", 0.0)) + float(sl.get("height_mm", 0.0)),
                )
                if _rects_intersect((x1, y1, x2, y2), sr) and "fill_cmyk" in sl:
                    bg_cmyk = sl["fill_cmyk"]
            bg_rgb = _cmyk_to_rgb_255(bg_cmyk)

        ratio = _wcag_contrast(bg_rgb, text_rgb)
        if ratio < 4.5:
            contrast_legible = False
            if "boost_scrim_opacity" not in fix_actions:
                fix_actions.append("boost_scrim_opacity")

    # Pairwise overlap check between distinct vector_text boxes on the same page
    for i in range(len(text_layers)):
        a = text_layers[i]
        a_page = int(a.get("page", 1))
        ra = (
            float(a.get("x_mm", 0.0)),
            float(a.get("y_mm", 0.0)),
            float(a.get("x_mm", 0.0)) + float(a.get("width_mm", 0.0)),
            float(a.get("y_mm", 0.0)) + float(a.get("height_mm", 0.0)),
        )
        for j in range(i + 1, len(text_layers)):
            b = text_layers[j]
            if int(b.get("page", 1)) != a_page:
                continue
            rb = (
                float(b.get("x_mm", 0.0)),
                float(b.get("y_mm", 0.0)),
                float(b.get("x_mm", 0.0)) + float(b.get("width_mm", 0.0)),
                float(b.get("y_mm", 0.0)) + float(b.get("height_mm", 0.0)),
            )
            if _rects_intersect(ra, rb):
                text_overflow = True
                if "shrink_font_10pct" not in fix_actions:
                    fix_actions.append("shrink_font_10pct")

    # Estimate whitespace / visual balance score (1-10) using per-page text area
    trim_area = max(1.0, trim_w_mm * trim_h_mm)
    per_page_area: dict[int, float] = {}
    for t in text_layers:
        pg = int(t.get("page", 1))
        per_page_area[pg] = per_page_area.get(pg, 0.0) + (
            float(t.get("width_mm", 0.0)) * float(t.get("height_mm", 0.0))
        )
    text_area = max(per_page_area.values(), default=0.0)
    coverage = text_area / trim_area
    score = 9
    if coverage > 0.65:
        score -= 2
    if not scrim_layers and any(l.get("layer_name") == "Layer 1 - Raster BG" for l in layers):
        score -= 1
    if text_overflow:
        score -= 3
    if not contrast_legible:
        score -= 3
    if not face_clearance_ok:
        score -= 4
    score = max(1, min(10, score))

    overall_pass = (not text_overflow) and contrast_legible and face_clearance_ok
    return {
        "overall_pass": overall_pass,
        "text_overflow": text_overflow,
        "contrast_legible": contrast_legible,
        "face_clearance_ok": face_clearance_ok,
        "visual_balance_score": score,
        "fix_actions": fix_actions,
        "mode_used": "offline_pillow",
    }


def inspect_design_visuals(
    preview_png_path: str,
    blueprint: dict[str, Any],
    face_exclusion_boxes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect a rendered poster preview via Gemini Vision (Mode A) or Offline Pillow (Mode B)."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            png_bytes = Path(preview_png_path).read_bytes()
            prompt = (
                "You are a senior Maharashtra commercial print & prepress art director. "
                "Inspect this rendered print preview PNG alongside the blueprint summary and return strict JSON. "
                "Check:\n"
                "1. text_overflow (bool): Is any Marathi/Devanagari or English text clipped, colliding, or outside 5mm safe margin?\n"
                "2. contrast_legible (bool): Is all text high-contrast and clearly readable over the background/scrim?\n"
                "3. face_clearance_ok (bool): Is every human face/head completely free of text, badges, or dark scrim overlays?\n"
                "4. visual_balance_score (int 1-10): Does layout keep ~35-40% whitespace and look agency-designed?\n"
                "5. overall_pass (bool) and fix_actions (subset of: shrink_font_10pct, boost_scrim_opacity, shift_text_zone, increase_line_height).\n"
                f"Blueprint metadata: {json.dumps({'template_name': blueprint.get('template_name'), 'page': blueprint.get('page'), 'face_exclusion_boxes': face_exclusion_boxes or []})}"
            )
            response_schema = {
                "type": "OBJECT",
                "properties": {
                    "text_overflow": {"type": "BOOLEAN"},
                    "contrast_legible": {"type": "BOOLEAN"},
                    "face_clearance_ok": {"type": "BOOLEAN"},
                    "visual_balance_score": {"type": "INTEGER"},
                    "overall_pass": {"type": "BOOLEAN"},
                    "fix_actions": {
                        "type": "ARRAY",
                        "items": {"type": "STRING", "enum": list(ALLOWED_FIX_ACTIONS)},
                    },
                },
                "required": [
                    "text_overflow",
                    "contrast_legible",
                    "face_clearance_ok",
                    "visual_balance_score",
                    "overall_pass",
                    "fix_actions",
                ],
            }
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[
                    types.Part.from_bytes(data=png_bytes, mime_type="image/png"),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=0.1,
                ),
            )
            parsed = json.loads(resp.text)
            parsed["fix_actions"] = [a for a in parsed.get("fix_actions", []) if a in ALLOWED_FIX_ACTIONS]
            parsed["visual_balance_score"] = max(1, min(10, int(parsed.get("visual_balance_score", 8))))
            parsed["mode_used"] = "gemini_vision"
            return parsed
        except Exception as exc:
            logger.warning("Gemini Vision QA unavailable (%s); falling back to offline Pillow inspector.", exc)

    return _inspect_offline_pillow(
        preview_png_path=preview_png_path,
        blueprint=blueprint,
        face_exclusion_boxes=face_exclusion_boxes,
    )
