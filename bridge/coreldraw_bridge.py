"""Windows CorelDRAW COM Automation & Cross-Platform Dry-Run Bridge (.cdr reconstructor)."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config import FONTS_DIR, OUTPUT_DIR, UPLOADS_DIR
from security import resolve_safe_path, validate_safe_filename

CDR_MILLIMETER = 3
CDR_ALIGNMENT_MAP = {
    "left": 1,     # cdrLeftAlignment
    "right": 2,    # cdrRightAlignment
    "center": 3,   # cdrCenterAlignment
    "justify": 4,  # cdrFullJustifyAlignment
}

LAYER_ORDER = [
    "Layer 1 - Raster BG",
    "Layer 2 - Subject Cutout",
    "Layer 3 - Vector Shapes",
    "Layer 4 - Editable Text",
]


def to_corel_bottom_left(
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    trim_height_mm: float,
) -> dict[str, float]:
    """Convert top-left page coordinates (mm) to CorelDRAW bottom-left origin coordinates (mm)."""
    corel_y = round(trim_height_mm - y_mm - height_mm, 3)
    corel_top = round(trim_height_mm - y_mm, 3)
    return {
        "x1_mm": round(x_mm, 3),
        "corel_y1_mm": corel_y,
        "x2_mm": round(x_mm + width_mm, 3),
        "corel_y2_mm": corel_top,
        "width_mm": round(width_mm, 3),
        "height_mm": round(height_mm, 3),
    }


def _cmyk_01_to_100(cmyk: list[float]) -> tuple[int, int, int, int]:
    """Normalize [C, M, Y, K] (0.0-1.0 or 0-100) into integer 0-100 tuple for CorelDRAW COM."""
    vals = [float(v) for v in cmyk]
    if all(v <= 1.0 for v in vals):
        vals = [v * 100.0 for v in vals]
    return tuple(max(0, min(100, round(v))) for v in vals)  # type: ignore[return-value]


def _resolve_blueprint_asset(fpath: str) -> Path:
    """Resolve raster asset references from blueprints safely inside OUTPUT_DIR or UPLOADS_DIR."""
    return resolve_safe_path(fpath, [OUTPUT_DIR, UPLOADS_DIR], default_root=OUTPUT_DIR)


def _validate_blueprint(blueprint: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Validate blueprint structure, image assets, and referenced font files."""
    errors: list[str] = []
    warnings: list[str] = []

    if "page" not in blueprint or "layers" not in blueprint:
        errors.append("Blueprint missing required 'page' or 'layers' keys.")
        return errors, warnings

    page = blueprint["page"]
    for key in ("trim_width_mm", "trim_height_mm", "bleed_mm"):
        if key not in page:
            errors.append(f"Blueprint 'page' missing '{key}'.")

    for idx, layer in enumerate(blueprint.get("layers", [])):
        ltype = layer.get("type")
        if ltype == "raster_image":
            fpath = layer.get("file_path")
            if not fpath or fpath == "remote_image":
                continue
            try:
                _resolve_blueprint_asset(str(fpath))
            except Exception as exc:
                errors.append(f"Layer[{idx}] raster_image file_path invalid or missing ({exc}).")
        elif ltype not in ("vector_rect", "vector_text", "vector_qr", "spot_finish"):
            warnings.append(f"Layer[{idx}] uses non-standard type '{ltype}'.")

    for font_name in blueprint.get("fonts_used", []):
        if not (FONTS_DIR / font_name).is_file():
            warnings.append(f"Font '{font_name}' not found in fonts/; ensure it is installed in Windows Fonts.")

    return errors, warnings


def reconstruct_cdr_from_blueprint(
    blueprint_path: str | Path,
    output_cdr_path: str | Path | None = None,
    dry_run: bool = False,
    *,
    sandbox_output_only: bool = False,
) -> dict[str, Any]:
    """Reconstruct a native layered CorelDRAW (.cdr) file via COM or execute a cross-platform dry-run."""
    allowed_roots = [OUTPUT_DIR]
    bp_path = resolve_safe_path(str(blueprint_path), allowed_roots, default_root=OUTPUT_DIR)
    if bp_path.suffix.lower() != ".json":
        raise ValueError("blueprint_path must point to a .json blueprint file inside output/.")

    blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
    raw_id = str(blueprint.get("design_id") or bp_path.stem.replace("_blueprint", ""))
    design_id = validate_safe_filename(raw_id) if raw_id else bp_path.stem.replace("_blueprint", "")
    if output_cdr_path:
        cdr_target = resolve_safe_path(
            str(output_cdr_path),
            allowed_roots,
            default_root=OUTPUT_DIR,
            allow_missing=True,
        )
        if cdr_target.suffix.lower() != ".cdr":
            raise ValueError("output_cdr_path must use a .cdr extension inside output/.")
    else:
        cdr_target = (bp_path.parent / f"{design_id}.cdr").resolve()
    dryrun_log_path = (bp_path.parent / f"{design_id}_cdr_dryrun.json").resolve()

    errors, warnings = _validate_blueprint(blueprint)
    if errors:
        raise ValueError(f"Invalid blueprint '{bp_path.name}': {'; '.join(errors)}")

    page = blueprint["page"]
    trim_w_mm = float(page["trim_width_mm"])
    trim_h_mm = float(page["trim_height_mm"])
    bleed_mm = float(page["bleed_mm"])

    # Pre-compute CorelDRAW bottom-left coordinate conversions for every layer item
    converted_ops: list[dict[str, Any]] = []
    for item in blueprint.get("layers", []):
        coords = to_corel_bottom_left(
            x_mm=float(item["x_mm"]),
            y_mm=float(item["y_mm"]),
            width_mm=float(item["width_mm"]),
            height_mm=float(item["height_mm"]),
            trim_height_mm=trim_h_mm,
        )
        op = {
            "layer_name": item["layer_name"],
            "type": item["type"],
            "corel_coords": coords,
        }
        if item["type"] == "raster_image":
            op["file_path"] = item["file_path"]
        elif item["type"] == "vector_rect":
            op["fill_cmyk_100"] = list(_cmyk_01_to_100(item.get("fill_cmyk", [0, 0, 0, 0])))
            op["opacity"] = item.get("opacity", 1.0)
        elif item["type"] == "vector_text":
            op["role"] = item.get("role", "text")
            op["text"] = item.get("text", "")
            op["font_family"] = item.get("font_family", "Noto Sans")
            op["font_weight"] = item.get("font_weight", "Regular")
            op["font_size_pt"] = item.get("font_size_pt", 12)
            op["fill_cmyk_100"] = list(_cmyk_01_to_100(item.get("fill_cmyk", [0, 0, 0, 1])))
        converted_ops.append(op)

    bleed_guides = {
        "left_mm": round(-bleed_mm, 3),
        "right_mm": round(trim_w_mm + bleed_mm, 3),
        "bottom_mm": round(-bleed_mm, 3),
        "top_mm": round(trim_h_mm + bleed_mm, 3),
    }

    fallback_reason: str | None = None
    win32com_client = None
    if not dry_run:
        if platform.system() != "Windows":
            fallback_reason = f"Live CorelDRAW COM requires Windows (detected {platform.system()}); ran dry-run."
            dry_run = True
        else:
            try:
                import win32com.client as _w32  # type: ignore[import-untyped]

                win32com_client = _w32
            except ImportError:
                fallback_reason = "pywin32 (win32com.client) not available; ran dry-run."
                dry_run = True

    if not dry_run and win32com_client is not None:
        try:
            app = win32com_client.Dispatch("CorelDRAW.Application")
            app.Visible = True
            doc = app.CreateDocument()
            doc.Unit = CDR_MILLIMETER
            active_page = doc.ActivePage
            active_page.SetSize(trim_w_mm, trim_h_mm)

            # Bleed guidelines on Guides layer
            guides_layer = active_page.GuidesLayer
            guides_layer.CreateGuideAngle(bleed_guides["left_mm"], 0.0, 90.0)
            guides_layer.CreateGuideAngle(bleed_guides["right_mm"], 0.0, 90.0)
            guides_layer.CreateGuideAngle(0.0, bleed_guides["bottom_mm"], 0.0)
            guides_layer.CreateGuideAngle(0.0, bleed_guides["top_mm"], 0.0)

            # Create 4 named layers bottom-to-top
            cdr_layers: dict[str, Any] = {}
            for lname in LAYER_ORDER:
                cdr_layers[lname] = active_page.CreateLayer(lname)

            for op in converted_ops:
                target_layer = cdr_layers.get(op["layer_name"]) or active_page.ActiveLayer
                coords = op["corel_coords"]
                if op["type"] == "raster_image":
                    if str(op["file_path"]) == "remote_image":
                        continue
                    resolved_asset = _resolve_blueprint_asset(str(op["file_path"]))
                    target_layer.Import(str(resolved_asset))
                    shape = doc.SelectionRange.FirstShape
                    if shape is not None:
                        shape.SetSize(coords["width_mm"], coords["height_mm"])
                        shape.SetPosition(coords["x1_mm"], coords["corel_y2_mm"])
                elif op["type"] == "vector_rect":
                    rect = target_layer.CreateRectangle2(
                        coords["x1_mm"],
                        coords["corel_y1_mm"],
                        coords["width_mm"],
                        coords["height_mm"],
                    )
                    c, m, y, k = op["fill_cmyk_100"]
                    rect.Fill.ApplyUniformFill(app.CreateCMYKColor(c, m, y, k))
                    rect.Outline.SetNoOutline()
                elif op["type"] == "vector_text":
                    txt_shape = target_layer.CreateParagraphText(
                        coords["x1_mm"],
                        coords["corel_y1_mm"],
                        coords["x2_mm"],
                        coords["corel_y2_mm"],
                        op["text"],
                    )
                    story = txt_shape.Text.Story
                    story.Font = op["font_family"]
                    story.Size = float(op["font_size_pt"])
                    if op.get("font_weight", "").lower() == "bold":
                        story.Bold = True
                    c, m, y, k = op["fill_cmyk_100"]
                    txt_shape.Fill.ApplyUniformFill(app.CreateCMYKColor(c, m, y, k))

            cdr_target.parent.mkdir(parents=True, exist_ok=True)
            doc.SaveAs(str(cdr_target))
            return {
                "status": "cdr_saved",
                "blueprint_filename": bp_path.name,
                "cdr_filename": cdr_target.name,
                **(
                    {}
                    if sandbox_output_only
                    else {"blueprint_path": str(bp_path), "cdr_path": str(cdr_target)}
                ),
                "layers_created": LAYER_ORDER,
                "operations_executed": len(converted_ops),
                "bleed_guides_mm": bleed_guides,
                "warnings": warnings,
            }
        except Exception as exc:
            fallback_reason = f"CorelDRAW COM unavailable or failed ({exc}); completed dry-run verification."
            warnings.append(fallback_reason)

    # Dry-run execution log
    dryrun_payload = {
        "status": "dry_run_ok",
        "blueprint_filename": bp_path.name,
        "target_cdr_filename": cdr_target.name,
        "dryrun_log_filename": dryrun_log_path.name,
        **(
            {}
            if sandbox_output_only
            else {
                "blueprint_path": str(bp_path),
                "target_cdr_path": str(cdr_target),
            }
        ),
        "page": page,
        "bleed_guides_mm": bleed_guides,
        "layers_order": LAYER_ORDER,
        "converted_operations": converted_ops,
        "fonts_used": blueprint.get("fonts_used", []),
        "warnings": warnings,
        "fallback_reason": fallback_reason,
    }
    dryrun_log_path.write_text(json.dumps(dryrun_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    if not sandbox_output_only:
        dryrun_payload["dryrun_log_path"] = str(dryrun_log_path)
    return dryrun_payload


def _force_utf8_stdio() -> None:
    """Emit UTF-8 regardless of the console code page (Windows cp1252 cannot encode Devanagari text)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")


def main() -> int:
    _force_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Reconstruct a native editable CorelDRAW (.cdr) document from a Plugin blueprint JSON."
    )
    parser.add_argument("--blueprint", required=True, help="Path to output/<id>_blueprint.json")
    parser.add_argument("--out", default=None, help="Output .cdr file path (default: output/<id>.cdr)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate blueprint and compute CorelDRAW bottom-left coordinates without launching CorelDRAW.",
    )
    args = parser.parse_args()

    try:
        result = reconstruct_cdr_from_blueprint(
            blueprint_path=args.blueprint,
            output_cdr_path=args.out,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
