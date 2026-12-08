"""Print-ready CMYK vector PDF generation engine with zero text fragmentation and 300 DPI image support."""

from __future__ import annotations

import io
import json
import logging
import re
import unicodedata
import uuid
import zipfile
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

import httpx
from PIL import Image, ImageOps
from pypdf import PdfReader
from reportlab.lib.colors import CMYKColor
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

try:
    from reportlab.pdfbase.ttfonts import shapeStr  # type: ignore[attr-defined]
    import uharfbuzz  # noqa: F401

    HAS_HARFBUZZ = True
except Exception:
    shapeStr = None  # type: ignore[assignment]
    HAS_HARFBUZZ = False

try:
    import segno
except Exception:
    segno = None  # type: ignore[assignment]

from face_detector import detect_faces_and_safe_zones, generate_clean_background
from templates import (
    CARD_ARCHETYPES,
    TEMPLATES,
    DesignGenerationResponse,
    DesignRequest,
    FaceDriftAssessmentResponse,
    PrepressCheckItem,
    PrepressValidationResponse,
    resolve_page_spec,
)
from vision_qa import inspect_design_visuals, render_pdf_preview

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
FONTS_DIR = BASE_DIR / "fonts"
OUTPUT_DIR = BASE_DIR / "output"

FONT_DOWNLOAD_URLS: dict[str, str] = {
    "NotoSans-Regular.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSans/hinted/ttf/NotoSans-Regular.ttf"
    ),
    "NotoSans-Bold.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSans/hinted/ttf/NotoSans-Bold.ttf"
    ),
    "NotoSansDevanagari-Regular.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSansDevanagari/hinted/ttf/NotoSansDevanagari-Regular.ttf"
    ),
    "NotoSansDevanagari-Bold.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSansDevanagari/hinted/ttf/NotoSansDevanagari-Bold.ttf"
    ),
}

PURE_BLACK_CMYK = CMYKColor(0.0, 0.0, 0.0, 1.0)
WHITE_CMYK = CMYKColor(0.0, 0.0, 0.0, 0.0)

_ACTIVE_FONT_PAIRING: ContextVar[tuple[str, str]] = ContextVar(
    "active_font_pairing", default=("auto", "modern_offer_flyer")
)
_BLUEPRINT_RECORDER: ContextVar[dict[str, Any] | None] = ContextVar(
    "blueprint_recorder", default=None
)
_TEXT_STYLE_MODIFIERS: ContextVar[tuple[float, float]] = ContextVar(
    "text_style_modifiers", default=(1.0, 0.0)
)


def _clamp_tic(values: Sequence[float], max_tic: float = 300.0) -> list[float]:
    """Clamp CMYK 0-100 values so Total Ink Coverage (C+M+Y+K) never exceeds 300%."""
    clamped = [max(0.0, min(100.0, float(v))) for v in values]
    total = sum(clamped)
    if total > max_tic and total > 0.0:
        c, m, y, k = clamped
        cmy = c + m + y
        allowed_cmy = max(0.0, max_tic - k)
        if cmy > 0.0:
            scale = allowed_cmy / cmy
            clamped = [round(c * scale, 2), round(m * scale, 2), round(y * scale, 2), round(k, 2)]
        else:
            clamped = [0.0, 0.0, 0.0, round(min(100.0, max_tic), 2)]
    return clamped


def _cmyk(values: Sequence[float]) -> CMYKColor:
    """Convert [C, M, Y, K] (0-100, TIC<=300%) to ReportLab CMYKColor (0.0-1.0)."""
    safe = _clamp_tic(values)
    return CMYKColor(
        max(0.0, min(1.0, safe[0] / 100.0)),
        max(0.0, min(1.0, safe[1] / 100.0)),
        max(0.0, min(1.0, safe[2] / 100.0)),
        max(0.0, min(1.0, safe[3] / 100.0)),
    )


@dataclass(frozen=True)
class RegisteredFont:
    """Registered TrueType font metadata and glyph coverage map."""

    ps_name: str
    path: Optional[Path]
    cmap: dict[int, int]
    is_devanagari: bool
    shapable: bool


def _is_devanagari_char(ch: str) -> bool:
    code = ord(ch)
    return (0x0900 <= code <= 0x097F) or (0xA8E0 <= code <= 0xA8FF) or (0x1CD0 <= code <= 0x1CFF)


def _has_devanagari(text: str) -> bool:
    return any(_is_devanagari_char(ch) for ch in text)


def _tint_cmyk(values: Sequence[float], factor: float) -> list[float]:
    return [round(max(0.0, min(100.0, v * factor)), 2) for v in values]


def _shade_cmyk(values: Sequence[float], extra_k: float) -> list[float]:
    c, m, y, k = values
    return [c, m, y, round(min(100.0, k + extra_k), 2)]


def _blend_cmyk(base: Sequence[float], accent: Sequence[float], accent_weight: float) -> list[float]:
    w = max(0.0, min(1.0, accent_weight))
    return [
        round(base[i] * (1.0 - w) + accent[i] * w, 2)
        for i in range(4)
    ]


def _perceived_brightness(cmyk_100: Sequence[float]) -> float:
    """Estimate perceived brightness (0.0 dark .. 1.0 bright) from CMYK 0-100 percentages."""
    c, m, y, k = [v / 100.0 for v in cmyk_100]
    r = (1.0 - c) * (1.0 - k)
    g = (1.0 - m) * (1.0 - k)
    b = (1.0 - y) * (1.0 - k)
    return 0.299 * r + 0.587 * g + 0.114 * b


def _cmyk_wcag_luminance(cmyk_100: Sequence[float]) -> float:
    """Compute WCAG relative luminance from CMYK 0-100 percentages."""
    c, m, y, k = [max(0.0, min(1.0, v / 100.0)) for v in cmyk_100]
    r = (1.0 - c) * (1.0 - k)
    g = (1.0 - m) * (1.0 - k)
    b = (1.0 - y) * (1.0 - k)

    def lin(ch: float) -> float:
        return ch / 12.92 if ch <= 0.03928 else ((ch + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _cmyk_wcag_contrast(bg_cmyk_100: Sequence[float], fg_cmyk_100: Sequence[float]) -> float:
    l1 = _cmyk_wcag_luminance(bg_cmyk_100)
    l2 = _cmyk_wcag_luminance(fg_cmyk_100)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _contrast_text_cmyk(bg_cmyk_100: Sequence[float]) -> list[float]:
    """Choose strict pure K:100 or White maximizing WCAG contrast (guaranteed >= 4.58:1)."""
    return [0.0, 0.0, 0.0, 100.0] if _cmyk_wcag_luminance(bg_cmyk_100) > 0.179 else [0.0, 0.0, 0.0, 0.0]


def _muted_text_cmyk(bg_cmyk_100: Sequence[float]) -> list[float]:
    """Choose high-clarity ink readable against the background (strict K:100 on light paper)."""
    return [0.0, 0.0, 0.0, 100.0] if _perceived_brightness(bg_cmyk_100) > 0.54 else [0.0, 0.0, 0.0, 12.0]


def _enforce_small_text_pure_k(color_cmyk: Sequence[float], font_size: float) -> list[float]:
    """Enforce C:0 M:0 Y:0 K:100 for dark text under 18pt to prevent offset plate misregistration blur."""
    if font_size < 18.0 and _perceived_brightness(color_cmyk) < 0.35:
        if any(ch > 0.5 for ch in color_cmyk[:3]):
            return [0.0, 0.0, 0.0, 100.0]
    return [float(v) for v in color_cmyk]


def _sanitize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw.strip()).strip("_").lower()
    return slug[:48] or "print_design"


def assess_face_drift_risk(
    subject_count: int = 1,
    background_change: bool = True,
    lighting_change: bool = False,
    outfit_change: bool = False,
    pose_or_expression_change: bool = False,
) -> FaceDriftAssessmentResponse:
    """Evaluate 0-10 facial identity drift risk rubric and return zero-drift guidance."""
    score = 0
    warnings: list[str] = []

    if background_change:
        score += 1
    if lighting_change:
        score += 2
        warnings.append("Lighting direction/temperature shift (+2): match background key-light vector carefully.")
    if outfit_change:
        score += 3
        warnings.append("Outfit/attire change (+3): high risk of shoulder/neck proportion or skin-tone drift.")
    if pose_or_expression_change:
        score += 3
        warnings.append("Pose/expression change (+3): generative re-posing frequently distorts eye/jaw identity.")
    if subject_count >= 2:
        score += 1
        warnings.append(
            f"Multi-subject frame (count={subject_count}, +1): risk of partner feature blending or swapping."
        )

    score = min(10, score)
    if score <= 2:
        risk_level = "Low"
        workflow = "Prompt-locked generation is low-risk; still enforce Face Clearance Zone and zero text in raster."
        use_cutout = False
    elif score <= 5:
        risk_level = "Medium"
        workflow = (
            "Enforce strict [IDENTITY LOCK] + verify output; 5-Layer Zero-Drift Cutout compositing via "
            "engine.py (subject_photo_path) is strongly recommended."
        )
        use_cutout = True
    else:
        risk_level = "High"
        workflow = (
            "MANDATORY 5-Layer Zero-Drift Cutout compositing via engine.py: generate ONLY empty 300 DPI "
            "background, keep original subject pixels untouched on Layer 2, and render vector text on Layer 4."
        )
        use_cutout = True

    return FaceDriftAssessmentResponse(
        drift_score=score,
        risk_level=risk_level,
        recommended_workflow=workflow,
        use_zero_drift_cutout=use_cutout,
        warnings=warnings,
    )


class FontManager:
    """Discovers, downloads (if needed), registers, and tracks TrueType fonts for PDF + ZIP bundling."""

    def __init__(self, fonts_dir: Path = FONTS_DIR) -> None:
        self.fonts_dir = fonts_dir
        self.fonts_dir.mkdir(parents=True, exist_ok=True)
        self._fonts: dict[str, RegisteredFont] = {}
        self._latin_regular: str = "Helvetica"
        self._latin_bold: str = "Helvetica-Bold"
        self._deva_regular: str = "Helvetica"
        self._deva_bold: str = "Helvetica-Bold"
        self._initialized = False

    def ensure_fonts(self, allow_download: bool = True) -> None:
        """Ensure core Noto Sans & Noto Sans Devanagari TTF files exist in /fonts and register all TTFs."""
        if allow_download:
            missing = [name for name in FONT_DOWNLOAD_URLS if not (self.fonts_dir / name).is_file()]
            if missing:
                try:
                    with httpx.Client(follow_redirects=True, timeout=20.0) as client:
                        for name in missing:
                            resp = client.get(FONT_DOWNLOAD_URLS[name])
                            if resp.status_code == 200 and len(resp.content) > 10_000:
                                (self.fonts_dir / name).write_bytes(resp.content)
                except Exception:
                    # Graceful offline fallback: proceed with any fonts already on disk
                    pass

        for ttf_path in sorted(self.fonts_dir.glob("*.ttf")):
            ps_name = ttf_path.stem
            lower_name = ps_name.lower()
            is_deva = (
                "devanagari" in lower_name
                or "hindi" in lower_name
                or "marathi" in lower_name
                or "mukta" in lower_name
                or "khand" in lower_name
                or "yatra" in lower_name
                or "hind" in lower_name
            )
            try:
                if ps_name not in pdfmetrics.getRegisteredFontNames():
                    tt = TTFont(ps_name, str(ttf_path), shapable=(is_deva and HAS_HARFBUZZ))
                    pdfmetrics.registerFont(tt)
                else:
                    tt = pdfmetrics.getFont(ps_name)
                cmap = getattr(getattr(tt, "face", None), "charToGlyph", {}) or {}
                self._fonts[ps_name] = RegisteredFont(
                    ps_name=ps_name,
                    path=ttf_path,
                    cmap=cmap,
                    is_devanagari=is_deva,
                    shapable=bool(getattr(tt, "shapable", False)),
                )
            except Exception:
                continue

        # Select primary Latin and Devanagari Regular/Bold font pairs
        self._latin_regular = self._pick_font(
            ["NotoSans-Regular", "Inter-Regular", "Poppins-Regular"],
            is_deva=False,
            bold=False,
            fallback="Helvetica",
        )
        self._latin_bold = self._pick_font(
            ["NotoSans-Bold", "Inter-Bold", "Poppins-Bold"],
            is_deva=False,
            bold=True,
            fallback=self._latin_regular if self._latin_regular != "Helvetica" else "Helvetica-Bold",
        )
        self._deva_regular = self._pick_font(
            ["NotoSansDevanagari-Regular", "Mukta-Regular", "Khand-Regular", "Poppins-Regular"],
            is_deva=True,
            bold=False,
            fallback=self._latin_regular,
        )
        self._deva_bold = self._pick_font(
            ["NotoSansDevanagari-Bold", "Mukta-Bold", "Khand-Bold", "Poppins-Bold"],
            is_deva=True,
            bold=True,
            fallback=self._deva_regular,
        )
        self._initialized = True

    def _pick_font(
        self,
        preferred: list[str],
        is_deva: bool,
        bold: bool,
        fallback: str,
    ) -> str:
        for candidate in preferred:
            if candidate in self._fonts:
                return candidate
        for name, meta in self._fonts.items():
            if meta.is_devanagari == is_deva:
                is_bold_name = "bold" in name.lower()
                if is_bold_name == bold:
                    return name
        for name, meta in self._fonts.items():
            if meta.is_devanagari == is_deva:
                return name
        return fallback

    def get_font_path(self, font_name: str) -> Optional[Path]:
        meta = self._fonts.get(font_name)
        return meta.path if meta else None

    def resolve_active_fonts(self) -> tuple[str, str, str, str]:
        """Resolve (latin_reg, latin_bold, deva_reg, deva_bold) from active Design Bible font pairing."""
        pairing, template_name = _ACTIVE_FONT_PAIRING.get()
        key = (pairing or "auto").strip().lower()
        if key == "auto":
            if template_name == "wedding_patrika":
                key = "wedding"
            elif template_name in ("flex_banner", "modern_offer_flyer", "tshirt_print_11x14"):
                key = "ads"
            elif template_name in ("corporate_card", "business_promo"):
                key = "card"
            else:
                key = "clean"

        pairing_table: dict[str, tuple[list[str], list[str], list[str], list[str]]] = {
            "clean": (
                ["Inter-Regular", "NotoSans-Regular"],
                ["Inter-Bold", "NotoSans-Bold"],
                ["Mukta-Regular", "NotoSansDevanagari-Regular"],
                ["Mukta-Bold", "NotoSansDevanagari-Bold"],
            ),
            "ads": (
                ["Montserrat-Regular", "Inter-Regular", "NotoSans-Regular"],
                ["Montserrat-Bold", "Inter-Bold", "NotoSans-Bold"],
                ["Khand-Regular", "Mukta-Regular", "NotoSansDevanagari-Regular"],
                ["Khand-Bold", "Mukta-Bold", "NotoSansDevanagari-Bold"],
            ),
            "editorial": (
                ["Poppins-Regular", "NotoSans-Regular"],
                ["Poppins-Bold", "NotoSans-Bold"],
                ["NotoSansDevanagari-Regular", "Mukta-Regular"],
                ["NotoSansDevanagari-Bold", "Mukta-Bold"],
            ),
            "wedding": (
                ["Poppins-Regular", "NotoSans-Regular"],
                ["Poppins-Bold", "NotoSans-Bold"],
                ["Mukta-Regular", "NotoSansDevanagari-Regular"],
                ["YatraOne-Regular", "Mukta-Bold", "NotoSansDevanagari-Bold"],
            ),
            "card": (
                ["Poppins-Regular", "Inter-Regular", "NotoSans-Regular"],
                ["Poppins-Bold", "Inter-Bold", "NotoSans-Bold"],
                ["Hind-Regular", "Mukta-Regular", "NotoSansDevanagari-Regular"],
                ["Hind-Bold", "Mukta-Bold", "NotoSansDevanagari-Bold"],
            ),
        }

        if key in pairing_table:
            lat_r_cands, lat_b_cands, deva_r_cands, deva_b_cands = pairing_table[key]
            lat_r = self._pick_font(lat_r_cands, is_deva=False, bold=False, fallback=self._latin_regular)
            lat_b = self._pick_font(lat_b_cands, is_deva=False, bold=True, fallback=self._latin_bold)
            deva_r = self._pick_font(deva_r_cands, is_deva=True, bold=False, fallback=self._deva_regular)
            deva_b = self._pick_font(deva_b_cands, is_deva=True, bold=True, fallback=self._deva_bold)
            return lat_r, lat_b, deva_r, deva_b

        return self._latin_regular, self._latin_bold, self._deva_regular, self._deva_bold

    def split_runs(self, text: str, bold: bool = False) -> list[tuple[str, str]]:
        """Split a single line into minimal font runs so mixed English + Devanagari renders cleanly."""
        if not self._initialized:
            self.ensure_fonts()

        if not text:
            return []

        lat_r, lat_b, deva_r, deva_b = self.resolve_active_fonts()
        latin_font = lat_b if bold else lat_r
        deva_font = deva_b if bold else deva_r

        if not _has_devanagari(text):
            return [(text, latin_font)]

        deva_meta = self._fonts.get(deva_font)
        deva_cmap = deva_meta.cmap if deva_meta else {}

        # If the Devanagari font covers every non-control char (including spaces, digits, punctuation), keep as 1 run!
        if deva_cmap and all((ord(ch) in deva_cmap or ch.isspace()) for ch in text):
            return [(text, deva_font)]

        # Otherwise segment strictly at script-coverage boundaries
        runs: list[tuple[str, str]] = []
        current_chars: list[str] = []
        current_font: Optional[str] = None

        for ch in text:
            if _is_devanagari_char(ch):
                target_font = deva_font
            elif ch.isspace() or (deva_cmap and ord(ch) in deva_cmap and not ch.isascii()):
                target_font = current_font or deva_font
            elif ch.isascii() and ch.isalpha():
                target_font = latin_font
            elif current_font == deva_font and deva_cmap and ord(ch) in deva_cmap:
                target_font = deva_font
            else:
                target_font = latin_font

            if current_font is None:
                current_font = target_font
                current_chars.append(ch)
            elif target_font == current_font:
                current_chars.append(ch)
            else:
                runs.append(("".join(current_chars), current_font))
                current_chars = [ch]
                current_font = target_font

        if current_chars and current_font is not None:
            runs.append(("".join(current_chars), current_font))

        return runs

    def shape_run(self, text: str, font_name: str, font_size: float) -> str:
        """Apply HarfBuzz shaping for Devanagari TrueType fonts while leaving Latin text unmangled."""
        meta = self._fonts.get(font_name)
        if meta and meta.is_devanagari and meta.shapable and shapeStr is not None and _has_devanagari(text):
            try:
                return shapeStr(text, font_name, font_size)
            except Exception:
                return text
        return text

    def measure_text(self, text: str, font_size: float, bold: bool = False) -> float:
        """Measure rendered width in points across script runs."""
        total = 0.0
        for run_text, font_name in self.split_runs(text, bold=bold):
            shaped = self.shape_run(run_text, font_name, font_size)
            total += pdfmetrics.stringWidth(shaped, font_name, font_size)
        return total


class PrintDesignEngine:
    """Generates print-ready CMYK vector PDFs with 3mm bleed, crop marks, and font bundles."""

    def __init__(
        self,
        fonts_dir: Path = FONTS_DIR,
        output_dir: Path = OUTPUT_DIR,
    ) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.font_manager = FontManager(fonts_dir=fonts_dir)
        self.font_manager.ensure_fonts(allow_download=True)

    # ------------------------------------------------------------------
    # Image Layer Handling (300 DPI Paper / 150 DPI Flex CMYK bottom layer)
    # ------------------------------------------------------------------
    @staticmethod
    def _load_background_image_cmyk(
        source: str,
        bleed_w_pt: float,
        bleed_h_pt: float,
        target_dpi: int = 300,
        save_png_path: Optional[Path] = None,
    ) -> ImageReader:
        """Fetch/open an image, cover-crop to bleed ratio at target DPI (300 paper / 150 flex), and convert to CMYK."""
        if source.startswith(("http://", "https://")):
            with httpx.Client(follow_redirects=True, timeout=25.0) as client:
                resp = client.get(source)
                resp.raise_for_status()
                if len(resp.content) > 30 * 1024 * 1024:
                    raise ValueError("Background image exceeds 30 MB limit.")
                raw_bytes = io.BytesIO(resp.content)
        else:
            local_path = Path(source)
            if not local_path.is_file():
                raise FileNotFoundError(f"Background image not found: {source}")
            raw_bytes = io.BytesIO(local_path.read_bytes())

        img = Image.open(raw_bytes)
        img = ImageOps.exif_transpose(img)

        # Convert exact bleed points -> inches -> target DPI pixels (with 90 MP safety cap for extreme banners)
        target_px_w = max(100, round((bleed_w_pt / 72.0) * float(target_dpi)))
        target_px_h = max(100, round((bleed_h_pt / 72.0) * float(target_dpi)))
        max_pixels = 90_000_000
        if target_px_w * target_px_h > max_pixels:
            scale = (max_pixels / float(target_px_w * target_px_h)) ** 0.5
            target_px_w = max(100, round(target_px_w * scale))
            target_px_h = max(100, round(target_px_h * scale))

        # Flatten alpha onto white before CMYK conversion if RGBA/LA/P
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            img = Image.alpha_composite(bg, rgba).convert("RGB")
        elif img.mode not in ("RGB", "CMYK", "L"):
            img = img.convert("RGB")

        fitted = ImageOps.fit(
            img,
            (target_px_w, target_px_h),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        if save_png_path is not None:
            # Save clean RGB/PNG copy for CorelDRAW bridge blueprint referencing
            save_png_path.parent.mkdir(parents=True, exist_ok=True)
            fitted.convert("RGB").save(save_png_path, format="PNG", dpi=(target_dpi, target_dpi))

        if fitted.mode != "CMYK":
            fitted = fitted.convert("CMYK")

        fitted.info["dpi"] = (target_dpi, target_dpi)
        return ImageReader(fitted)

    @staticmethod
    def _resolve_text_zone(subject_position: str, text_zone: str) -> str:
        """Resolve Face-Clearance Collision Avoidance text_zone."""
        if text_zone != "auto":
            return text_zone
        mapping = {
            "left": "right",
            "right": "left",
            "bottom-center": "top",
            "center": "split",
        }
        return mapping.get(subject_position, "top")

    @staticmethod
    def _load_subject_cutout_rgba(
        source: str,
        auto_remove_bg: bool = False,
        bottom_feather: bool = True,
        save_png_path: Optional[Path] = None,
    ) -> tuple[ImageReader, tuple[int, int]]:
        """Load subject cutout as lossless RGBA PNG (optionally removing BG and feathering bottom 18%)."""
        if source.startswith(("http://", "https://")):
            with httpx.Client(follow_redirects=True, timeout=25.0) as client:
                resp = client.get(source)
                resp.raise_for_status()
                if len(resp.content) > 30 * 1024 * 1024:
                    raise ValueError("Subject photo exceeds 30 MB limit.")
                raw_bytes = io.BytesIO(resp.content)
        else:
            local_path = Path(source)
            if not local_path.is_file():
                raise FileNotFoundError(f"Subject photo not found: {source}")
            raw_bytes = io.BytesIO(local_path.read_bytes())

        img = Image.open(raw_bytes)
        img = ImageOps.exif_transpose(img).convert("RGBA")

        if auto_remove_bg:
            alpha_extrema = img.getchannel("A").getextrema()
            if alpha_extrema[0] >= 250:
                try:
                    import rembg  # type: ignore[import-not-found]

                    img = rembg.remove(img).convert("RGBA")
                except ImportError:
                    logger.warning(
                        "auto_remove_bg=True requested, but 'rembg' is not installed. "
                        "Proceeding gracefully with original image."
                    )
                except Exception as exc:
                    logger.warning("rembg background removal skipped (%s); proceeding with original image.", exc)

        w, h = img.size
        if bottom_feather and h >= 20:
            # Apply smooth alpha fade ONLY on bottom 18% so upper 82% face region remains 100% untouched
            feather_start = int(h * 0.82)
            feather_span = max(1, h - feather_start)
            alpha = img.getchannel("A")
            # Build 1D vertical fade strip and multiply efficiently via row bytes
            alpha_pixels = alpha.load()
            for y in range(feather_start, h):
                factor = 1.0 - ((y - feather_start + 1) / float(feather_span))
                factor = max(0.0, min(1.0, factor))
                for x in range(w):
                    alpha_pixels[x, y] = int(alpha_pixels[x, y] * factor)
            img.putalpha(alpha)

        # Save lossless RGBA PNG into memory buffer (and optional sidecar PNG for CorelDRAW bridge)
        png_buf = io.BytesIO()
        img.save(png_buf, format="PNG")
        if save_png_path is not None:
            save_png_path.parent.mkdir(parents=True, exist_ok=True)
            save_png_path.write_bytes(png_buf.getvalue())
        png_buf.seek(0)
        return ImageReader(png_buf), (w, h)

    # ------------------------------------------------------------------
    # Unified Vector Text Rendering (Zero Text Fragmentation)
    # ------------------------------------------------------------------
    def _wrap_text(
        self,
        text: str,
        max_width: float,
        font_size: float,
        bold: bool,
    ) -> list[str]:
        """Wrap paragraphs cleanly on whitespace without splitting words mid-syllable unless needed."""
        normalized = unicodedata.normalize("NFC", text.strip())
        if not normalized:
            return []

        lines: list[str] = []
        for raw_para in normalized.splitlines():
            para = raw_para.strip()
            if not para:
                lines.append("")
                continue

            words = para.split()
            current_line = words[0]
            for word in words[1:]:
                candidate = f"{current_line} {word}"
                if self.font_manager.measure_text(candidate, font_size, bold=bold) <= max_width:
                    current_line = candidate
                else:
                    lines.append(current_line)
                    current_line = word
            lines.append(current_line)

        return lines

    def _fit_text_lines(
        self,
        text: str,
        max_width: float,
        max_height: float,
        base_font_size: float,
        min_font_size: float,
        leading_ratio: float,
        bold: bool,
        max_lines: Optional[int] = None,
    ) -> tuple[list[str], float, float]:
        """Step font size down gently until wrapped text fits both width and height constraints."""
        size = float(base_font_size)
        step = 0.5 if base_font_size <= 20 else 1.0

        while size >= min_font_size:
            lines = self._wrap_text(text, max_width, size, bold=bold)
            if not lines:
                return [], size, size * leading_ratio, False

            leading = size * leading_ratio
            total_height = len(lines) * leading
            widest = max(
                (self.font_manager.measure_text(line, size, bold=bold) for line in lines if line),
                default=0.0,
            )
            lines_ok = max_lines is None or len(lines) <= max_lines
            if widest <= max_width + 0.5 and total_height <= max_height + 0.5 and lines_ok:
                return lines, size, leading, False
            size -= step

        # Fallback at min_font_size, trimming lines only if strictly beyond max_height
        size = float(min_font_size)
        leading = size * leading_ratio
        lines = self._wrap_text(text, max_width, size, bold=bold)
        fit_count = max(1, int(max_height // leading))
        if max_lines is not None:
            fit_count = min(fit_count, max_lines)
        truncated = False
        if len(lines) > fit_count:
            lines = lines[:fit_count]
            if lines[-1]:
                lines[-1] = lines[-1].rstrip(".") + "..."
            truncated = True
        return lines, size, leading, truncated

    def _draw_text_block(
        self,
        c: Canvas,
        used_fonts: set[Path],
        text: str,
        x: float,
        y_top: float,
        max_width: float,
        max_height: float,
        base_font_size: float,
        min_font_size: float,
        leading_ratio: float,
        bold: bool,
        align: str,
        color_cmyk: Sequence[float],
        max_lines: Optional[int] = None,
        role: str = "text",
    ) -> tuple[float, float, int]:
        """Render a multi-line text block as ONE unified PDF TextObject (no fragmentation).

        Returns (bottom_y, actual_font_size, line_count).
        """
        if not text or not text.strip():
            return y_top, base_font_size, 0

        font_scale, lh_boost = _TEXT_STYLE_MODIFIERS.get()
        scaled_base = max(5.5, base_font_size * font_scale)
        scaled_min = max(5.2, min_font_size * min(1.0, font_scale))

        # Devanagari matra clarity: strictly 1.5x–1.7x line-height (capped 1.75) & 0 tracking
        has_deva = _has_devanagari(text)
        if has_deva:
            effective_leading_ratio = min(1.75, max(leading_ratio, 1.55) + lh_boost)
        else:
            effective_leading_ratio = min(1.85, leading_ratio + lh_boost)

        lines, font_size, leading, truncated = self._fit_text_lines(
            text=text,
            max_width=max_width,
            max_height=max_height,
            base_font_size=scaled_base,
            min_font_size=scaled_min,
            leading_ratio=effective_leading_ratio,
            bold=bold,
            max_lines=max_lines,
        )
        if not lines:
            return y_top, font_size, 0

        # Offset ink discipline: dark text under 18pt uses strictly C:0 M:0 Y:0 K:100
        resolved_ink = _enforce_small_text_pure_k(color_cmyk, font_size)

        tx = c.beginText()
        tx.setCharSpace(0.0)
        tx.setFillColor(_cmyk(resolved_ink))

        first_baseline = y_top - font_size * 0.85
        current_y = first_baseline
        used_font_family = "Noto Sans"

        for idx, line in enumerate(lines):
            line_y = first_baseline - idx * leading
            current_y = line_y
            if not line:
                continue

            line_w = self.font_manager.measure_text(line, font_size, bold=bold)
            if align == "center":
                line_x = x + (max_width - line_w) / 2.0
            elif align == "right":
                line_x = x + (max_width - line_w)
            else:
                line_x = x

            tx.setTextTransform(1, 0, 0, 1, line_x, line_y)
            for run_text, font_name in self.font_manager.split_runs(line, bold=bold):
                used_font_family = font_name.split("-")[0]
                tx.setFont(font_name, font_size, leading=leading)
                shaped = self.font_manager.shape_run(run_text, font_name, font_size)
                tx.textOut(shaped)
                font_path = self.font_manager.get_font_path(font_name)
                if font_path is not None:
                    used_fonts.add(font_path)

        c.drawText(tx)
        bottom_y = current_y - font_size * 0.25

        recorder = _BLUEPRINT_RECORDER.get()
        if recorder is not None:
            trim_x0 = recorder["trim_x0"]
            trim_y1 = recorder["trim_y1"]
            recorder["layers"].append(
                {
                    "page": recorder.get("current_page", 1),
                    "layer_name": "Layer 4 - Editable Text",
                    "type": "vector_text",
                    "role": role,
                    "text": "\n".join(lines),
                    "x_mm": round((x - trim_x0) / mm, 2),
                    "y_mm": round((trim_y1 - y_top) / mm, 2),
                    "width_mm": round(max_width / mm, 2),
                    "height_mm": round(max(font_size * 1.2, y_top - bottom_y) / mm, 2),
                    "font_family": used_font_family,
                    "font_weight": "Bold" if bold else "Regular",
                    "font_size_pt": round(font_size, 2),
                    "line_height_multiplier": round(effective_leading_ratio, 2),
                    "tracking": 0,
                    "align": align,
                    "fill_cmyk": [round(v / 100.0, 3) for v in resolved_ink],
                    "truncated": truncated,
                }
            )

        return bottom_y, font_size, len(lines)

    def _draw_pill_badge(
        self,
        c: Canvas,
        used_fonts: set[Path],
        text: str,
        x: float,
        y_top: float,
        max_width: float,
        font_size: float,
        fill_cmyk: Sequence[float],
        text_cmyk: Optional[Sequence[float]] = None,
        align: str = "left",
        radius: Optional[float] = None,
        border_cmyk: Optional[Sequence[float]] = None,
    ) -> float:
        """Draw a crisp vector pill/badge with single-line centered editable text. Returns bottom_y."""
        if not text or not text.strip():
            return y_top

        clean = " ".join(unicodedata.normalize("NFC", text).split())
        pad_x = max(8.0, font_size * 0.9)
        pad_y = max(4.5, font_size * 0.45)

        fit_size = font_size
        text_w = self.font_manager.measure_text(clean, fit_size, bold=True)
        while text_w + 2 * pad_x > max_width and fit_size > 6.5:
            fit_size -= 0.5
            text_w = self.font_manager.measure_text(clean, fit_size, bold=True)

        pill_w = min(max_width, text_w + 2 * pad_x)
        pill_h = fit_size + 2 * pad_y
        pill_r = (pill_h / 2.0) if radius is None else min(radius, pill_h / 2.0)

        if align == "center":
            pill_x = x + (max_width - pill_w) / 2.0
        elif align == "right":
            pill_x = x + (max_width - pill_w)
        else:
            pill_x = x

        pill_y = y_top - pill_h

        c.saveState()
        c.setFillColor(_cmyk(fill_cmyk))
        if border_cmyk is not None:
            c.setStrokeColor(_cmyk(border_cmyk))
            c.setLineWidth(0.75)
            c.roundRect(pill_x, pill_y, pill_w, pill_h, pill_r, stroke=1, fill=1)
        else:
            c.roundRect(pill_x, pill_y, pill_w, pill_h, pill_r, stroke=0, fill=1)
        c.restoreState()

        resolved_text_color = text_cmyk if text_cmyk is not None else _contrast_text_cmyk(fill_cmyk)
        self._draw_text_block(
            c=c,
            used_fonts=used_fonts,
            text=clean,
            x=pill_x + pad_x,
            y_top=pill_y + pill_h - pad_y + fit_size * 0.08,
            max_width=pill_w - 2 * pad_x,
            max_height=fit_size * 1.4,
            base_font_size=fit_size,
            min_font_size=6.0,
            leading_ratio=1.15,
            bold=True,
            align="center",
            color_cmyk=resolved_text_color,
            max_lines=1,
        )
        return pill_y

    @staticmethod
    def _record_vector_rect(
        x: float,
        y_bottom: float,
        w: float,
        h: float,
        fill_cmyk: Sequence[float],
        role: str = "vector_shape",
        layer_name: str = "Layer 3 - Vector Shapes",
        corner_radius_mm: float = 0.0,
        opacity: float = 1.0,
    ) -> None:
        recorder = _BLUEPRINT_RECORDER.get()
        if recorder is None:
            return
        trim_x0 = recorder["trim_x0"]
        trim_y1 = recorder["trim_y1"]
        recorder["layers"].append(
            {
                "page": recorder.get("current_page", 1),
                "layer_name": layer_name,
                "type": "vector_rect",
                "role": role,
                "x_mm": round((x - trim_x0) / mm, 2),
                "y_mm": round((trim_y1 - (y_bottom + h)) / mm, 2),
                "width_mm": round(w / mm, 2),
                "height_mm": round(h / mm, 2),
                "fill_cmyk": [round(float(v) / 100.0, 3) for v in _clamp_tic(fill_cmyk)],
                "opacity": round(opacity, 2),
                "corner_radius_mm": round(corner_radius_mm, 2),
            }
        )

    @staticmethod
    def _record_spot_finish(
        finish_type: str,
        x: float,
        y_bottom: float,
        w: float,
        h: float,
        role: str = "spot_finish_mask",
        corner_radius_mm: float = 0.0,
    ) -> None:
        if finish_type not in ("spot_uv", "gold_foil"):
            return
        recorder = _BLUEPRINT_RECORDER.get()
        if recorder is None:
            return
        trim_x0 = recorder["trim_x0"]
        trim_y1 = recorder["trim_y1"]
        recorder["layers"].append(
            {
                "page": recorder.get("current_page", 1),
                "layer_name": "Layer - Spot Finish",
                "type": "spot_finish",
                "finish_type": finish_type,
                "role": role,
                "x_mm": round((x - trim_x0) / mm, 2),
                "y_mm": round((trim_y1 - (y_bottom + h)) / mm, 2),
                "width_mm": round(w / mm, 2),
                "height_mm": round(h / mm, 2),
                "spot_color_name": "SpotUV" if finish_type == "spot_uv" else "GoldFoil",
                "overprint": True,
                "corner_radius_mm": round(corner_radius_mm, 2),
            }
        )

    @staticmethod
    def _load_thumbnail_cmyk(source: str, target_w_pt: float, target_h_pt: float, dpi: int = 300) -> ImageReader:
        if source.startswith(("http://", "https://")):
            with httpx.Client(follow_redirects=True, timeout=20.0) as client:
                resp = client.get(source)
                resp.raise_for_status()
                raw_bytes = io.BytesIO(resp.content)
        else:
            local_path = Path(source)
            if not local_path.is_file():
                raise FileNotFoundError(f"Thumbnail/showcase image not found: {source}")
            raw_bytes = io.BytesIO(local_path.read_bytes())

        img = ImageOps.exif_transpose(Image.open(raw_bytes))
        px_w = max(80, round((target_w_pt / 72.0) * float(dpi)))
        px_h = max(80, round((target_h_pt / 72.0) * float(dpi)))
        if img.mode not in ("RGB", "CMYK"):
            img = img.convert("RGB")
        fitted = ImageOps.fit(img, (px_w, px_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        if fitted.mode != "CMYK":
            fitted = fitted.convert("CMYK")
        buf = io.BytesIO()
        fitted.save(buf, format="TIFF", compression="raw")
        buf.seek(0)
        return ImageReader(buf)

    def _draw_rounded_image_thumb(
        self,
        c: Canvas,
        img_source: str,
        x: float,
        y_bottom: float,
        w: float,
        h: float,
        radius_pt: float = 1.5 * mm,
        border_pt: float = 1.2,
        border_cmyk: Sequence[float] = (0.0, 0.0, 0.0, 0.0),
        shadow_cmyk: Optional[Sequence[float]] = (0.0, 0.0, 0.0, 18.0),
        role: str = "product_thumbnail",
    ) -> None:
        """Render a 300 DPI CMYK rounded-corner framed thumbnail or showcase photo."""
        c.saveState()
        if shadow_cmyk is not None:
            c.setFillColor(_cmyk(shadow_cmyk))
            c.roundRect(x + 1.2, y_bottom - 1.2, w, h, radius_pt, stroke=0, fill=1)
        c.setFillColor(_cmyk(border_cmyk))
        c.roundRect(x, y_bottom, w, h, radius_pt, stroke=0, fill=1)

        inner_x = x + border_pt
        inner_y = y_bottom + border_pt
        inner_w = max(4.0, w - 2.0 * border_pt)
        inner_h = max(4.0, h - 2.0 * border_pt)
        inner_r = max(0.5, radius_pt - border_pt * 0.5)

        p = c.beginPath()
        p.roundRect(inner_x, inner_y, inner_w, inner_h, inner_r)
        c.clipPath(p, stroke=0, fill=0)

        reader = self._load_thumbnail_cmyk(img_source, inner_w, inner_h, dpi=300)
        c.drawImage(reader, inner_x, inner_y, width=inner_w, height=inner_h, preserveAspectRatio=False, mask=None)
        c.restoreState()

        recorder = _BLUEPRINT_RECORDER.get()
        if recorder is not None:
            trim_x0 = recorder["trim_x0"]
            trim_y1 = recorder["trim_y1"]
            recorder["layers"].append(
                {
                    "page": recorder.get("current_page", 1),
                    "layer_name": "Layer 2 - Product Showcase",
                    "type": "raster_image",
                    "role": role,
                    "file_path": str(img_source),
                    "x_mm": round((x - trim_x0) / mm, 2),
                    "y_mm": round((trim_y1 - (y_bottom + h)) / mm, 2),
                    "width_mm": round(w / mm, 2),
                    "height_mm": round(h / mm, 2),
                    "corner_radius_mm": round(radius_pt / mm, 2),
                }
            )

    def _draw_vector_qr(
        self,
        c: Canvas,
        qr_data: str,
        x: float,
        y_bottom: float,
        size_pt: float,
        quiet_mm: float = 1.5,
        ink_cmyk: Sequence[float] = (0.0, 0.0, 0.0, 100.0),
        bg_cmyk: Sequence[float] = (0.0, 0.0, 0.0, 0.0),
        border_cmyk: Optional[Sequence[float]] = (0.0, 0.0, 0.0, 22.0),
    ) -> None:
        """Render a 100% pure vector CMYK QR code using segno (K:100 modules over clean white quiet zone)."""
        if not qr_data or not qr_data.strip():
            return
        if segno is None:
            raise RuntimeError("The 'segno' package is required for native vector QR generation.")

        qr = segno.make(qr_data.strip(), error="M")
        matrix = qr.matrix
        mod_count = len(matrix)
        q_pt = quiet_mm * mm
        inner_size = max(12.0, size_pt - 2.0 * q_pt)
        mod_size = inner_size / float(mod_count)

        c.saveState()
        c.setFillColor(_cmyk(bg_cmyk))
        if border_cmyk is not None:
            c.setStrokeColor(_cmyk(border_cmyk))
            c.setLineWidth(0.45)
            c.roundRect(x, y_bottom, size_pt, size_pt, 1.2 * mm, stroke=1, fill=1)
        else:
            c.rect(x, y_bottom, size_pt, size_pt, stroke=0, fill=1)

        # Enforce 100% pure K for dark QR modules so scanner contrast stays razor-sharp
        resolved_ink = _enforce_small_text_pure_k(ink_cmyk, 8.0)
        c.setFillColor(_cmyk(resolved_ink))
        start_x = x + q_pt
        top_y = y_bottom + q_pt + inner_size
        for r_idx, row in enumerate(matrix):
            py = top_y - (r_idx + 1) * mod_size
            run_start: Optional[int] = None
            for c_idx, cell in enumerate(row):
                if cell:
                    if run_start is None:
                        run_start = c_idx
                elif run_start is not None:
                    c.rect(
                        start_x + run_start * mod_size,
                        py,
                        (c_idx - run_start) * mod_size + 0.03,
                        mod_size + 0.03,
                        stroke=0,
                        fill=1,
                    )
                    run_start = None
            if run_start is not None:
                c.rect(
                    start_x + run_start * mod_size,
                    py,
                    (mod_count - run_start) * mod_size + 0.03,
                    mod_size + 0.03,
                    stroke=0,
                    fill=1,
                )
        c.restoreState()

        recorder = _BLUEPRINT_RECORDER.get()
        if recorder is not None:
            trim_x0 = recorder["trim_x0"]
            trim_y1 = recorder["trim_y1"]
            recorder["layers"].append(
                {
                    "page": recorder.get("current_page", 1),
                    "layer_name": "Layer 3 - Vector QR",
                    "type": "vector_qr",
                    "data": qr_data.strip(),
                    "x_mm": round((x - trim_x0) / mm, 2),
                    "y_mm": round((trim_y1 - (y_bottom + size_pt)) / mm, 2),
                    "width_mm": round(size_pt / mm, 2),
                    "height_mm": round(size_pt / mm, 2),
                    "fill_cmyk": [round(float(v) / 100.0, 3) for v in resolved_ink],
                }
            )

    @staticmethod
    def _draw_vector_icon(
        c: Canvas,
        kind: str,
        cx: float,
        cy: float,
        r: float,
        bg_cmyk: Sequence[float],
        fg_cmyk: Sequence[float] = (0.0, 0.0, 0.0, 0.0),
    ) -> None:
        """Draw crisp native vector contact glyphs inside a subtle rounded badge."""
        c.saveState()
        c.setFillColor(_cmyk(bg_cmyk))
        c.circle(cx, cy, r, stroke=0, fill=1)
        c.setStrokeColor(_cmyk(fg_cmyk))
        c.setFillColor(_cmyk(fg_cmyk))
        c.setLineWidth(max(0.45, r * 0.22))
        if kind == "phone":
            p = c.beginPath()
            p.moveTo(cx - r * 0.35, cy + r * 0.32)
            p.curveTo(cx - r * 0.45, cy - r * 0.05, cx - r * 0.05, cy - r * 0.45, cx + r * 0.32, cy - r * 0.35)
            c.drawPath(p, stroke=1, fill=0)
        elif kind == "email":
            w, h = r * 1.15, r * 0.78
            c.rect(cx - w / 2.0, cy - h / 2.0, w, h, stroke=1, fill=0)
            c.line(cx - w / 2.0, cy + h / 2.0, cx, cy - h * 0.05)
            c.line(cx + w / 2.0, cy + h / 2.0, cx, cy - h * 0.05)
        elif kind == "web":
            c.circle(cx, cy, r * 0.48, stroke=1, fill=0)
            c.line(cx - r * 0.48, cy, cx + r * 0.48, cy)
            c.line(cx, cy - r * 0.48, cx, cy + r * 0.48)
        elif kind == "pin":
            c.circle(cx, cy + r * 0.14, r * 0.28, stroke=1, fill=0)
            c.line(cx - r * 0.2, cy - r * 0.06, cx, cy - r * 0.48)
            c.line(cx + r * 0.2, cy - r * 0.06, cx, cy - r * 0.48)
        elif kind == "clock":
            c.circle(cx, cy, r * 0.48, stroke=1, fill=0)
            c.line(cx, cy, cx, cy + r * 0.28)
            c.line(cx, cy, cx + r * 0.24, cy)
        c.restoreState()

    # ------------------------------------------------------------------
    # Prepress Crop Marks (100% K)
    # ------------------------------------------------------------------
    def _draw_crop_marks(
        self,
        c: Canvas,
        used_fonts: set[Path],
        trim_x0: float,
        trim_y0: float,
        trim_x1: float,
        trim_y1: float,
        bleed_pt: float,
        size_label: str,
        trim_w_mm: float,
        trim_h_mm: float,
        bleed_mm: float,
        page_label: str = "",
    ) -> None:
        """Draw crisp 100% K vector trim crop marks and prepress slug outside the bleed area."""
        c.saveState()
        c.setStrokeColor(PURE_BLACK_CMYK)
        c.setFillColor(PURE_BLACK_CMYK)
        c.setLineWidth(0.35)

        gap = bleed_pt + 1.5 * mm
        mark_len = 6.5 * mm

        # Bottom-Left corner
        c.line(trim_x0 - gap - mark_len, trim_y0, trim_x0 - gap, trim_y0)
        c.line(trim_x0, trim_y0 - gap - mark_len, trim_x0, trim_y0 - gap)

        # Bottom-Right corner
        c.line(trim_x1 + gap, trim_y0, trim_x1 + gap + mark_len, trim_y0)
        c.line(trim_x1, trim_y0 - gap - mark_len, trim_x1, trim_y0 - gap)

        # Top-Left corner
        c.line(trim_x0 - gap - mark_len, trim_y1, trim_x0 - gap, trim_y1)
        c.line(trim_x0, trim_y1 + gap, trim_x0, trim_y1 + gap + mark_len)

        # Top-Right corner
        c.line(trim_x1 + gap, trim_y1, trim_x1 + gap + mark_len, trim_y1)
        c.line(trim_x1, trim_y1 + gap, trim_x1, trim_y1 + gap + mark_len)

        # Subtle prepress slug info outside top bleed in 100% K using embedded TrueType font
        suffix = f" | {page_label}" if page_label else ""
        if trim_w_mm < 70.0:
            slug_text = f"CMYK VECTOR | {trim_w_mm:g}x{trim_h_mm:g}mm | B:{bleed_mm:g}mm{suffix}"
            slug_pt = 4.6
        else:
            slug_text = (
                f"PRINT-READY CMYK VECTOR  |  {size_label}: {trim_w_mm:g}x{trim_h_mm:g}mm  |  "
                f"BLEED: {bleed_mm:g}mm{suffix}"
            )
            slug_pt = 5.5
        slug_font = self.font_manager.resolve_active_fonts()[0]
        slug_path = self.font_manager.get_font_path(slug_font)
        if slug_path is not None:
            used_fonts.add(slug_path)

        tx = c.beginText()
        tx.setFillColor(PURE_BLACK_CMYK)
        tx.setFont(slug_font, slug_pt)
        tx.setTextOrigin(trim_x0, trim_y1 + bleed_pt + 2.2 * mm)
        tx.textOut(slug_text)
        c.drawText(tx)
        c.restoreState()

    # ------------------------------------------------------------------
    # Template Layout Renderers (Portrait & Landscape Adaptive)
    # ------------------------------------------------------------------
    def _render_modern_offer_flyer(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        pad = max(8.0 * mm, min(trim_w, trim_h) * 0.085)
        safe_x0 = trim_x0 + pad
        safe_w = trim_w - 2 * pad
        safe_y0 = trim_y0 + pad
        safe_y1 = trim_y0 + trim_h - pad
        is_landscape = trim_w > trim_h * 1.15

        soft_tint = _blend_cmyk(bg_cmyk, primary_cmyk, 0.09)
        deep_primary = _shade_cmyk(primary_cmyk, 18.0)

        if is_landscape:
            # Landscape two-zone Swiss promotional card/banner
            left_w = trim_w * 0.42
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(bleed_x0, bleed_y0, (trim_x0 - bleed_x0) + left_w, bleed_h, stroke=0, fill=1)
            # Subtle geometric accent bar at right edge of brand zone
            c.setFillColor(_cmyk(deep_primary))
            c.rect(trim_x0 + left_w - 2.5 * mm, bleed_y0, 2.5 * mm, bleed_h, stroke=0, fill=1)
            c.restoreState()

            if has_bg_image:
                c.saveState()
                c.setFillColor(_cmyk(bg_cmyk))
                c.roundRect(
                    trim_x0 + left_w + pad * 0.4,
                    safe_y0,
                    trim_w - left_w - pad * 1.1,
                    trim_h - 2 * pad,
                    3.0 * mm,
                    stroke=0,
                    fill=1,
                )
                c.restoreState()

            # Left panel: offer badge + headline
            left_text_color = _contrast_text_cmyk(primary_cmyk)
            cur_y = safe_y1
            if req.offer_text:
                pill_bg = WHITE_CMYK if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 90.0]
                pill_fg = primary_cmyk if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 0.0]
                if isinstance(pill_bg, CMYKColor):
                    pill_bg_list = [0.0, 0.0, 0.0, 0.0]
                else:
                    pill_bg_list = pill_bg
                cur_y = self._draw_pill_badge(
                    c, used_fonts, req.offer_text,
                    x=safe_x0, y_top=cur_y, max_width=left_w - pad * 1.4,
                    font_size=max(7.0, min(11.0, trim_h * 0.065)),
                    fill_cmyk=pill_bg_list, text_cmyk=pill_fg, align="left",
                )
                cur_y -= pad * 0.5

            self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0, y_top=cur_y, max_width=left_w - pad * 1.4,
                max_height=cur_y - safe_y0,
                base_font_size=max(12.0, min(28.0, trim_h * 0.16)),
                min_font_size=9.5, leading_ratio=1.12, bold=True, align="left",
                color_cmyk=left_text_color,
            )

            # Right panel: subheadline, body, contact
            right_x = trim_x0 + left_w + pad * 0.75
            right_w = trim_x0 + trim_w - pad - right_x
            text_ink = _contrast_text_cmyk(bg_cmyk)
            muted_ink = _muted_text_cmyk(bg_cmyk)

            ry = safe_y1
            if req.subheadline:
                ry, _, _ = self._draw_text_block(
                    c, used_fonts, req.subheadline,
                    x=right_x, y_top=ry, max_width=right_w,
                    max_height=(safe_y1 - safe_y0) * 0.35,
                    base_font_size=max(9.0, min(16.0, trim_h * 0.085)),
                    min_font_size=7.5, leading_ratio=1.2, bold=True, align="left",
                    color_cmyk=text_ink,
                )
                ry -= pad * 0.35

            footer_reserve = pad * 1.6 if req.contact_info else 0.0
            if req.body_text:
                self._draw_text_block(
                    c, used_fonts, req.body_text,
                    x=right_x, y_top=ry, max_width=right_w,
                    max_height=max(14.0, ry - safe_y0 - footer_reserve),
                    base_font_size=max(7.5, min(11.5, trim_h * 0.06)),
                    min_font_size=6.5, leading_ratio=1.35, bold=False, align="left",
                    color_cmyk=muted_ink,
                )

            if req.contact_info:
                rule_y = safe_y0 + pad * 1.15
                c.saveState()
                c.setStrokeColor(_cmyk(primary_cmyk))
                c.setLineWidth(0.6)
                c.line(right_x, rule_y, right_x + right_w, rule_y)
                c.restoreState()
                self._draw_text_block(
                    c, used_fonts, req.contact_info,
                    x=right_x, y_top=rule_y - pad * 0.25, max_width=right_w,
                    max_height=pad * 0.95,
                    base_font_size=max(6.5, min(9.0, trim_h * 0.048)),
                    min_font_size=6.0, leading_ratio=1.25, bold=False, align="left",
                    color_cmyk=text_ink,
                )
            return

        # Portrait Swiss Retail/Promotional Flyer
        band_h = trim_h * 0.145
        c.saveState()
        # Top architectural primary band spanning full bleed
        c.setFillColor(_cmyk(primary_cmyk))
        c.rect(
            bleed_x0,
            trim_y0 + trim_h - band_h,
            bleed_w,
            band_h + (bleed_y0 + bleed_h - (trim_y0 + trim_h)),
            stroke=0,
            fill=1,
        )
        # Sharp asymmetric geometric secondary ribbon
        c.setFillColor(_cmyk(deep_primary))
        c.rect(bleed_x0, trim_y0 + trim_h - band_h - 2.2 * mm, bleed_w * 0.38, 2.2 * mm, stroke=0, fill=1)

        if has_bg_image:
            # Clean readable content card floating over bottom-layer photo
            card_top = trim_y0 + trim_h - band_h - pad * 0.6
            card_bottom = safe_y0 - pad * 0.2
            c.setFillColor(_cmyk(bg_cmyk))
            c.roundRect(safe_x0 - pad * 0.35, card_bottom, safe_w + pad * 0.7, card_top - card_bottom, 4.0 * mm, stroke=0, fill=1)
        else:
            # Subtle bottom-right geometric corner block for balanced grid weight
            c.setFillColor(_cmyk(soft_tint))
            c.rect(trim_x0 + trim_w * 0.58, bleed_y0, trim_w * 0.42 + (bleed_x0 + bleed_w - (trim_x0 + trim_w)), trim_h * 0.11 + (trim_y0 - bleed_y0), stroke=0, fill=1)
        c.restoreState()

        # Header band text (Offer pill or brand highlight inside top primary band)
        band_y_top = trim_y0 + trim_h - pad * 0.65
        if req.offer_text:
            pill_fill = [0.0, 0.0, 0.0, 0.0] if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 92.0]
            pill_text = primary_cmyk if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 0.0]
            self._draw_pill_badge(
                c, used_fonts, req.offer_text,
                x=safe_x0,
                y_top=trim_y0 + trim_h - (band_h - (max(10.0, trim_w * 0.045) + 9.0)) / 2.0,
                max_width=safe_w,
                font_size=max(9.0, min(15.0, trim_w * 0.036)),
                fill_cmyk=pill_fill,
                text_cmyk=pill_text,
                align="left",
            )
        else:
            self._draw_text_block(
                c, used_fonts, "FEATURED EDITION",
                x=safe_x0, y_top=band_y_top, max_width=safe_w, max_height=band_h * 0.6,
                base_font_size=max(8.0, min(12.0, trim_w * 0.028)),
                min_font_size=7.0, leading_ratio=1.2, bold=True, align="left",
                color_cmyk=_contrast_text_cmyk(primary_cmyk),
            )

        # Main Content Zone
        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        footer_h = (pad * 1.9) if req.contact_info else 0.0
        cur_y = trim_y0 + trim_h - band_h - pad * 1.15

        # Headline
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x0, y_top=cur_y, max_width=safe_w,
            max_height=trim_h * 0.28,
            base_font_size=max(18.0, min(42.0, trim_w * 0.095)),
            min_font_size=13.0, leading_ratio=1.10, bold=True, align="left",
            color_cmyk=text_ink,
        )

        # Accent divider bar under headline
        cur_y -= pad * 0.35
        c.saveState()
        c.setFillColor(_cmyk(primary_cmyk))
        c.rect(safe_x0, cur_y - 1.5 * mm, min(28.0 * mm, safe_w * 0.28), 1.5 * mm, stroke=0, fill=1)
        c.restoreState()
        cur_y -= pad * 0.65

        # Subheadline
        if req.subheadline:
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline,
                x=safe_x0, y_top=cur_y, max_width=safe_w,
                max_height=trim_h * 0.14,
                base_font_size=max(11.0, min(20.0, trim_w * 0.044)),
                min_font_size=9.0, leading_ratio=1.24, bold=True, align="left",
                color_cmyk=primary_cmyk if _perceived_brightness(bg_cmyk) > 0.5 and _perceived_brightness(primary_cmyk) < 0.72 else text_ink,
            )
            cur_y -= pad * 0.55

        # Body Text inside a subtle bordered/tinted callout frame if there's plenty of room
        avail_body_h = max(24.0, cur_y - (safe_y0 + footer_h + pad * 0.4))
        if req.body_text:
            if not has_bg_image:
                box_pad = pad * 0.55
                c.saveState()
                c.setFillColor(_cmyk(soft_tint))
                c.setStrokeColor(_cmyk(_blend_cmyk(bg_cmyk, primary_cmyk, 0.25)))
                c.setLineWidth(0.6)
                c.roundRect(
                    safe_x0,
                    cur_y - avail_body_h,
                    safe_w,
                    avail_body_h,
                    2.5 * mm,
                    stroke=1,
                    fill=1,
                )
                c.restoreState()
                self._draw_text_block(
                    c, used_fonts, req.body_text,
                    x=safe_x0 + box_pad, y_top=cur_y - box_pad,
                    max_width=safe_w - 2 * box_pad,
                    max_height=avail_body_h - 2 * box_pad,
                    base_font_size=max(9.5, min(14.0, trim_w * 0.032)),
                    min_font_size=8.0, leading_ratio=1.42, bold=False, align="left",
                    color_cmyk=text_ink,
                )
            else:
                self._draw_text_block(
                    c, used_fonts, req.body_text,
                    x=safe_x0, y_top=cur_y,
                    max_width=safe_w,
                    max_height=avail_body_h,
                    base_font_size=max(9.5, min(14.0, trim_w * 0.032)),
                    min_font_size=8.0, leading_ratio=1.42, bold=False, align="left",
                    color_cmyk=muted_ink,
                )

        # Contact Footer Strip
        if req.contact_info:
            rule_y = safe_y0 + pad * 1.35
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(0.8)
            c.line(safe_x0, rule_y, safe_x0 + safe_w, rule_y)
            c.restoreState()

            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=safe_x0, y_top=rule_y - pad * 0.35, max_width=safe_w,
                max_height=pad * 1.1,
                base_font_size=max(7.5, min(10.5, trim_w * 0.024)),
                min_font_size=6.5, leading_ratio=1.25, bold=False, align="left",
                color_cmyk=text_ink,
            )

    def _render_minimal_event_poster(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        pad = max(8.0 * mm, min(trim_w, trim_h) * 0.09)
        spine_w = max(3.0 * mm, min(trim_w, trim_h) * 0.035)
        is_landscape = trim_w > trim_h * 1.15

        c.saveState()
        # Continuous Swiss vertical spine along left trim edge
        c.setFillColor(_cmyk(primary_cmyk))
        c.rect(bleed_x0, bleed_y0, (trim_x0 - bleed_x0) + spine_w, bleed_h, stroke=0, fill=1)

        if has_bg_image:
            # Editorial clean panel for typography legibility over bottom image
            c.setFillColor(_cmyk(bg_cmyk))
            c.rect(
                trim_x0 + spine_w + pad * 0.45,
                trim_y0 + pad * 0.55,
                trim_w - spine_w - pad * 1.0,
                trim_h - pad * 1.1,
                stroke=0,
                fill=1,
            )
        c.restoreState()

        content_x = trim_x0 + spine_w + pad * 0.85
        content_w = (trim_x0 + trim_w - pad) - content_x
        top_y = trim_y0 + trim_h - pad
        bot_y = trim_y0 + pad

        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        accent_ink = primary_cmyk if _perceived_brightness(bg_cmyk) > 0.5 and _perceived_brightness(primary_cmyk) < 0.72 else text_ink

        # Geometric Swiss circle motif at top-right
        motif_r = max(3.5 * mm, min(trim_w, trim_h) * 0.045)
        c.saveState()
        c.setFillColor(_cmyk(primary_cmyk))
        c.circle(trim_x0 + trim_w - pad - motif_r, top_y - motif_r, motif_r, stroke=0, fill=1)
        c.setStrokeColor(_cmyk(_blend_cmyk(bg_cmyk, primary_cmyk, 0.35)))
        c.setLineWidth(0.5)
        c.line(content_x, top_y - motif_r * 2.4, content_x + content_w, top_y - motif_r * 2.4)
        c.restoreState()

        # Eyebrow / Offer / Date-Tag next to geometric circle
        if req.offer_text:
            self._draw_text_block(
                c, used_fonts, req.offer_text.upper(),
                x=content_x, y_top=top_y - motif_r * 0.35,
                max_width=content_w - motif_r * 2.6,
                max_height=motif_r * 2.0,
                base_font_size=max(7.5, min(12.0, min(trim_w, trim_h) * 0.042)),
                min_font_size=6.5, leading_ratio=1.15, bold=True, align="left",
                color_cmyk=accent_ink,
            )

        cur_y = top_y - motif_r * 2.9 - pad * 0.35

        # Monumental Headline
        headline_max_h = (cur_y - bot_y) * (0.44 if is_landscape else 0.38)
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=content_x, y_top=cur_y, max_width=content_w,
            max_height=headline_max_h,
            base_font_size=max(14.0, min(46.0, min(trim_w, trim_h) * 0.11)),
            min_font_size=10.5, leading_ratio=1.06, bold=True, align="left",
            color_cmyk=text_ink,
        )

        cur_y -= pad * 0.4
        c.saveState()
        c.setStrokeColor(_cmyk(text_ink))
        c.setLineWidth(0.5)
        c.line(content_x, cur_y, content_x + content_w, cur_y)
        c.restoreState()
        cur_y -= pad * 0.55

        if req.subheadline:
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline,
                x=content_x, y_top=cur_y, max_width=content_w,
                max_height=(cur_y - bot_y) * 0.36,
                base_font_size=max(9.0, min(19.0, min(trim_w, trim_h) * 0.048)),
                min_font_size=7.5, leading_ratio=1.22, bold=True, align="left",
                color_cmyk=accent_ink,
            )
            cur_y -= pad * 0.45

        footer_h = pad * 1.45 if req.contact_info else 0.0
        if req.body_text:
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=content_x, y_top=cur_y, max_width=content_w,
                max_height=max(16.0, cur_y - (bot_y + footer_h)),
                base_font_size=max(7.5, min(13.0, min(trim_w, trim_h) * 0.034)),
                min_font_size=6.5, leading_ratio=1.4, bold=False, align="left",
                color_cmyk=muted_ink,
            )

        if req.contact_info:
            rule_y = bot_y + pad * 1.1
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(1.0)
            c.line(content_x, rule_y, content_x + content_w, rule_y)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=content_x, y_top=rule_y - pad * 0.25, max_width=content_w,
                max_height=pad * 0.95,
                base_font_size=max(6.5, min(10.0, min(trim_w, trim_h) * 0.026)),
                min_font_size=6.0, leading_ratio=1.25, bold=False, align="left",
                color_cmyk=text_ink,
            )

    def _render_business_promo(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        pad = max(7.0 * mm, min(trim_w, trim_h) * 0.085)
        is_landscape = trim_w > trim_h * 1.15
        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        primary_ink = _contrast_text_cmyk(primary_cmyk)
        tint_bg = _blend_cmyk(bg_cmyk, primary_cmyk, 0.07)

        if is_landscape:
            # Executive Split Card / Landscape Flyer: Top-left solid brand panel + clean right detail panel
            split_x = trim_x0 + trim_w * 0.40
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(bleed_x0, bleed_y0, (trim_x0 - bleed_x0) + trim_w * 0.40, bleed_h, stroke=0, fill=1)
            if has_bg_image:
                c.setFillColor(_cmyk(bg_cmyk))
                c.rect(split_x, bleed_y0, bleed_x0 + bleed_w - split_x, bleed_h, stroke=0, fill=1)
            c.restoreState()

            left_x = trim_x0 + pad * 0.85
            left_w = split_x - left_x - pad * 0.7
            cur_y = trim_y0 + trim_h - pad
            if req.offer_text:
                pill_fill = [0.0, 0.0, 0.0, 0.0] if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 92.0]
                pill_text = primary_cmyk if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 0.0]
                cur_y = self._draw_pill_badge(
                    c, used_fonts, req.offer_text,
                    x=left_x, y_top=cur_y, max_width=left_w,
                    font_size=max(6.5, min(10.5, trim_h * 0.06)),
                    fill_cmyk=pill_fill, text_cmyk=pill_text, align="left",
                    radius=1.5 * mm,
                )
                cur_y -= pad * 0.45

            self._draw_text_block(
                c, used_fonts, req.headline,
                x=left_x, y_top=cur_y, max_width=left_w,
                max_height=max(18.0, cur_y - (trim_y0 + pad)),
                base_font_size=max(11.0, min(26.0, trim_h * 0.145)),
                min_font_size=8.5, leading_ratio=1.14, bold=True, align="left",
                color_cmyk=primary_ink,
            )

            right_x = split_x + pad * 0.85
            right_w = trim_x0 + trim_w - pad * 0.85 - right_x
            ry = trim_y0 + trim_h - pad
            if req.subheadline:
                ry, _, _ = self._draw_text_block(
                    c, used_fonts, req.subheadline,
                    x=right_x, y_top=ry, max_width=right_w,
                    max_height=trim_h * 0.28,
                    base_font_size=max(8.5, min(15.0, trim_h * 0.082)),
                    min_font_size=7.0, leading_ratio=1.22, bold=True, align="left",
                    color_cmyk=text_ink,
                )
                ry -= pad * 0.35

            footer_h = pad * 1.4 if req.contact_info else 0.0
            if req.body_text:
                self._draw_text_block(
                    c, used_fonts, req.body_text,
                    x=right_x, y_top=ry, max_width=right_w,
                    max_height=max(14.0, ry - (trim_y0 + pad + footer_h)),
                    base_font_size=max(7.0, min(11.0, trim_h * 0.056)),
                    min_font_size=6.0, leading_ratio=1.35, bold=False, align="left",
                    color_cmyk=muted_ink,
                )

            if req.contact_info:
                rule_y = trim_y0 + pad + pad * 0.95
                c.saveState()
                c.setStrokeColor(_cmyk(primary_cmyk))
                c.setLineWidth(0.75)
                c.line(right_x, rule_y, right_x + right_w, rule_y)
                c.restoreState()
                self._draw_text_block(
                    c, used_fonts, req.contact_info,
                    x=right_x, y_top=rule_y - pad * 0.2, max_width=right_w,
                    max_height=pad * 0.85,
                    base_font_size=max(6.2, min(8.8, trim_h * 0.045)),
                    min_font_size=5.8, leading_ratio=1.25, bold=False, align="left",
                    color_cmyk=text_ink,
                )
            return

        # Portrait Executive Business Promo
        hero_h = trim_h * 0.34
        hero_y0 = trim_y0 + trim_h - hero_h
        c.saveState()
        # Solid top executive brand block
        c.setFillColor(_cmyk(primary_cmyk))
        c.rect(
            bleed_x0,
            hero_y0,
            bleed_w,
            hero_h + (bleed_y0 + bleed_h - (trim_y0 + trim_h)),
            stroke=0,
            fill=1,
        )
        # Clean lower panel over bg_image if present
        if has_bg_image:
            c.setFillColor(_cmyk(bg_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, hero_y0 - bleed_y0, stroke=0, fill=1)
        else:
            c.setFillColor(_cmyk(tint_bg))
            c.rect(bleed_x0, bleed_y0, bleed_w, pad * 2.2 + (trim_y0 - bleed_y0), stroke=0, fill=1)
        c.restoreState()

        safe_x = trim_x0 + pad
        safe_w = trim_w - 2 * pad
        cur_y = trim_y0 + trim_h - pad

        if req.offer_text:
            pill_fill = [0.0, 0.0, 0.0, 0.0] if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 92.0]
            pill_text = primary_cmyk if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 0.0]
            cur_y = self._draw_pill_badge(
                c, used_fonts, req.offer_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                font_size=max(8.0, min(13.0, trim_w * 0.03)),
                fill_cmyk=pill_fill, text_cmyk=pill_text, align="left", radius=1.8 * mm,
            )
            cur_y -= pad * 0.5

        self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x, y_top=cur_y, max_width=safe_w,
            max_height=max(24.0, cur_y - (hero_y0 + pad * 0.65)),
            base_font_size=max(16.0, min(36.0, trim_w * 0.082)),
            min_font_size=12.0, leading_ratio=1.12, bold=True, align="left",
            color_cmyk=primary_ink,
        )

        # Lower body zone
        lower_y = hero_y0 - pad * 0.9
        if req.subheadline:
            lower_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline,
                x=safe_x, y_top=lower_y, max_width=safe_w,
                max_height=trim_h * 0.16,
                base_font_size=max(11.0, min(20.0, trim_w * 0.044)),
                min_font_size=8.5, leading_ratio=1.24, bold=True, align="left",
                color_cmyk=text_ink,
            )
            lower_y -= pad * 0.45

        footer_y = trim_y0 + pad * 2.1
        if req.body_text:
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=safe_x, y_top=lower_y, max_width=safe_w,
                max_height=max(20.0, lower_y - footer_y - pad * 0.4),
                base_font_size=max(9.0, min(13.5, trim_w * 0.031)),
                min_font_size=7.5, leading_ratio=1.42, bold=False, align="left",
                color_cmyk=muted_ink,
            )

        if req.contact_info:
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(1.0)
            c.line(safe_x, footer_y, safe_x + safe_w, footer_y)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=safe_x, y_top=footer_y - pad * 0.35, max_width=safe_w,
                max_height=pad * 1.25,
                base_font_size=max(7.5, min(10.5, trim_w * 0.024)),
                min_font_size=6.5, leading_ratio=1.25, bold=True, align="left",
                color_cmyk=text_ink,
            )

    def _render_corporate_card(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        pad = max(5.0 * mm, min(trim_w, trim_h) * 0.095)
        pillar_w = max(4.0 * mm, trim_w * 0.055)
        c.saveState()
        c.setFillColor(_cmyk(primary_cmyk))
        c.rect(bleed_x0, bleed_y0, (trim_x0 - bleed_x0) + pillar_w, bleed_h, stroke=0, fill=1)
        if has_bg_image:
            c.setFillColor(_cmyk(bg_cmyk))
            c.roundRect(
                trim_x0 + pillar_w + pad * 0.45,
                trim_y0 + pad * 0.45,
                trim_w - pillar_w - pad * 0.9,
                trim_h - pad * 0.9,
                2.0 * mm,
                stroke=0,
                fill=1,
            )
        c.restoreState()

        safe_x = trim_x0 + pillar_w + pad * 0.85
        safe_w = trim_x0 + trim_w - pad - safe_x
        top_y = trim_y0 + trim_h - pad
        bot_y = trim_y0 + pad
        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        accent_ink = primary_cmyk if _perceived_brightness(bg_cmyk) > 0.5 and _perceived_brightness(primary_cmyk) < 0.72 else text_ink

        cur_y = top_y
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x, y_top=cur_y, max_width=safe_w,
            max_height=(top_y - bot_y) * 0.34,
            base_font_size=max(10.0, min(28.0, min(trim_w, trim_h) * 0.14)),
            min_font_size=8.0, leading_ratio=1.12, bold=True, align="left",
            color_cmyk=text_ink,
        )

        if req.subheadline:
            cur_y -= pad * 0.15
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=(top_y - bot_y) * 0.2,
                base_font_size=max(7.5, min(14.0, min(trim_w, trim_h) * 0.085)),
                min_font_size=6.5, leading_ratio=1.2, bold=True, align="left",
                color_cmyk=accent_ink,
            )

        if req.offer_text:
            cur_y -= pad * 0.3
            cur_y = self._draw_pill_badge(
                c, used_fonts, req.offer_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                font_size=max(6.2, min(10.0, min(trim_w, trim_h) * 0.062)),
                fill_cmyk=primary_cmyk, text_cmyk=_contrast_text_cmyk(primary_cmyk),
                align="left", radius=1.2 * mm,
            )

        footer_h = pad * 1.45 if req.contact_info else 0.0
        if req.body_text:
            cur_y -= pad * 0.3
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=max(10.0, cur_y - (bot_y + footer_h)),
                base_font_size=max(6.5, min(11.0, min(trim_w, trim_h) * 0.06)),
                min_font_size=5.8, leading_ratio=1.32, bold=False, align="left",
                color_cmyk=muted_ink,
            )

        if req.contact_info:
            rule_y = bot_y + pad * 1.15
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(0.6)
            c.line(safe_x, rule_y, safe_x + safe_w, rule_y)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=safe_x, y_top=rule_y - pad * 0.2, max_width=safe_w,
                max_height=pad * 0.95,
                base_font_size=max(6.0, min(9.0, min(trim_w, trim_h) * 0.052)),
                min_font_size=5.5, leading_ratio=1.25, bold=False, align="left",
                color_cmyk=text_ink,
            )

    # ------------------------------------------------------------------
    # 8 Commercial Business Card Archetypes (92x54mm, 93x56mm, 54x92mm, 56x93mm)
    # ------------------------------------------------------------------
    @staticmethod
    def _collect_card_contact_lines(req: DesignRequest) -> list[tuple[str, str]]:
        """Collect distinct non-empty (icon_kind, text) contact rows for business cards."""
        rows: list[tuple[str, str]] = []
        if req.contact_info and req.contact_info.strip():
            rows.append(("phone", " ".join(req.contact_info.split())))
        if req.email and req.email.strip():
            rows.append(("email", req.email.strip()))
        if req.website and req.website.strip():
            rows.append(("web", req.website.strip()))
        if req.business_hours and req.business_hours.strip():
            rows.append(("clock", req.business_hours.strip()))
        return rows

    def _draw_card_contact_rows(
        self,
        c: Canvas,
        used_fonts: set[Path],
        rows: list[tuple[str, str]],
        x: float,
        y_top: float,
        max_width: float,
        bottom_limit: float,
        icon_bg_cmyk: Sequence[float],
        icon_fg_cmyk: Sequence[float],
        text_cmyk: Sequence[float],
        font_size: float = 7.4,
        role_prefix: str = "card_contact",
    ) -> float:
        """Render evenly spaced vector-icon + editable single-block contact lines without overlapping."""
        if not rows or y_top <= bottom_limit + 6.0:
            return y_top
        icon_r = max(1.7 * mm, font_size * 0.48)
        text_x = x + icon_r * 2.55
        text_w = max(20.0, max_width - icon_r * 2.55)
        cur_y = y_top
        for idx, (kind, line_text) in enumerate(rows):
            avail_h = cur_y - bottom_limit
            if avail_h < 8.5:
                break
            self._draw_vector_icon(c, kind, x + icon_r, cur_y - font_size * 0.55, icon_r, icon_bg_cmyk, icon_fg_cmyk)
            cur_y, used_sz, _ = self._draw_text_block(
                c,
                used_fonts,
                line_text,
                x=text_x,
                y_top=cur_y,
                max_width=text_w,
                max_height=min(avail_h, font_size * 2.9),
                base_font_size=font_size,
                min_font_size=6.5,
                leading_ratio=1.35,
                bold=False,
                align="left",
                color_cmyk=text_cmyk,
                max_lines=2,
                role=f"{role_prefix}_{idx}",
            )
            cur_y -= max(1.6, used_sz * 0.28)
        return cur_y

    def _render_card_back_side(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        archetype: str,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
    ) -> None:
        """Render clean commercial Back Side (Page 2) for double-sided horizontal & vertical cards."""
        trim_y1 = trim_y0 + trim_h
        trim_x1 = trim_x0 + trim_w
        safe_pad = 5.2 * mm
        safe_x0 = trim_x0 + safe_pad
        safe_x1 = trim_x1 - safe_pad
        safe_y0 = trim_y0 + safe_pad
        safe_y1 = trim_y1 - safe_pad
        safe_w = safe_x1 - safe_x0
        is_portrait = trim_h > trim_w * 1.1

        is_dark_luxury = archetype == "luxury_dark_gold_foil"
        gold_cmyk = [10.0, 32.0, 78.0, 8.0]
        obs_cmyk = [40.0, 30.0, 30.0, 95.0]
        white_cmyk = [0.0, 0.0, 0.0, 0.0]

        if is_dark_luxury:
            c.saveState()
            c.setFillColor(_cmyk(obs_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, bleed_h, stroke=0, fill=1)
            c.setStrokeColor(_cmyk(gold_cmyk))
            c.setLineWidth(0.7)
            c.rect(trim_x0 + 3.4 * mm, trim_y0 + 3.4 * mm, trim_w - 6.8 * mm, trim_h - 6.8 * mm, stroke=1, fill=0)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, bleed_y0, bleed_w, bleed_h, obs_cmyk, role="back_obsidian_bg",
            )
            surface_ink = white_cmyk
            accent_text_ink = gold_cmyk
            bar_bg = _shade_cmyk(obs_cmyk, 5.0)
        else:
            # Ensure crisp light uncoated/coated card back for small text & QR legibility
            paper_cmyk = bg_cmyk if _perceived_brightness(bg_cmyk) > 0.72 else [0.0, 0.0, 0.0, 0.0]
            c.saveState()
            c.setFillColor(_cmyk(paper_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, bleed_h, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(bleed_x0, bleed_y0, bleed_w, bleed_h, paper_cmyk, role="back_paper_bg")
            surface_ink = [0.0, 0.0, 0.0, 100.0]
            accent_text_ink = (
                primary_cmyk if _cmyk_wcag_contrast(paper_cmyk, primary_cmyk) >= 4.6 else [0.0, 0.0, 0.0, 100.0]
            )
            bar_bg = _clamp_tic(_shade_cmyk(primary_cmyk, 22.0))

        # Build formatted services block (prefer services_list bullets -> fallback body_text)
        services_lines = [f"• {s.strip()}" for s in (req.services_list or []) if s and s.strip()]
        services_str = "\n".join(services_lines) if services_lines else (req.body_text or "").strip()

        if is_portrait:
            # Vertical Card Back (54x92 / 56x93 mm)
            bar_h = 3.2 * mm
            c.saveState()
            c.setFillColor(_cmyk(gold_cmyk if is_dark_luxury else primary_cmyk))
            c.rect(bleed_x0, bleed_y0 + bleed_h - (trim_y1 - trim_y0) * 0.0 - (bleed_y0 + bleed_h - trim_y1) - bar_h, bleed_w, (bleed_y0 + bleed_h - trim_y1) + bar_h, stroke=0, fill=1)
            c.restoreState()

            cur_y = safe_y1 - 1.2 * mm
            back_title = (
                "आमच्या सेवा"
                if _has_devanagari(services_str)
                else ("OUR SERVICES" if services_str else req.headline)
            )
            cur_y, _, _ = self._draw_text_block(
                c,
                used_fonts,
                back_title,
                x=safe_x0,
                y_top=cur_y,
                max_width=safe_w,
                max_height=10.0 * mm,
                base_font_size=10.5,
                min_font_size=8.0,
                leading_ratio=1.35,
                bold=True,
                align="center",
                color_cmyk=accent_text_ink,
                role="back_heading",
            )
            cur_y -= 2.2 * mm

            qr_reserve = 18.0 * mm if req.qr_data else 0.0
            footer_reserve = 15.0 * mm
            if services_str:
                cur_y, _, _ = self._draw_text_block(
                    c,
                    used_fonts,
                    services_str,
                    x=safe_x0,
                    y_top=cur_y,
                    max_width=safe_w,
                    max_height=max(16.0, cur_y - (safe_y0 + qr_reserve + footer_reserve)),
                    base_font_size=8.0,
                    min_font_size=6.8,
                    leading_ratio=1.48,
                    bold=False,
                    align="left",
                    color_cmyk=surface_ink,
                    role="back_services",
                )

            if req.qr_data:
                qr_sz = 14.5 * mm
                qr_x = trim_x0 + (trim_w - qr_sz) / 2.0
                qr_y = safe_y0 + footer_reserve + 2.0 * mm
                self._draw_vector_qr(
                    c,
                    req.qr_data,
                    x=qr_x,
                    y_bottom=qr_y,
                    size_pt=qr_sz,
                    quiet_mm=1.2,
                    ink_cmyk=(0.0, 0.0, 0.0, 100.0),
                    bg_cmyk=white_cmyk,
                )

            bottom_info_parts = [p for p in (req.business_hours, req.contact_info, req.website) if p and p.strip()]
            if bottom_info_parts:
                self._draw_text_block(
                    c,
                    used_fonts,
                    "\n".join(bottom_info_parts),
                    x=safe_x0,
                    y_top=safe_y0 + footer_reserve - 1.0 * mm,
                    max_width=safe_w,
                    max_height=footer_reserve - 1.2 * mm,
                    base_font_size=7.0,
                    min_font_size=6.5,
                    leading_ratio=1.38,
                    bold=False,
                    align="center",
                    color_cmyk=surface_ink,
                    role="back_footer",
                )
            return

        # Landscape Back Side (92x54mm or 93x56mm)
        if archetype == "bilingual_back_grid":
            # Structured Marathi / English Services + Hours + Address + Vector QR
            hdr_h_trim = 11.8 * mm
            hdr_y_bot = trim_y1 - hdr_h_trim
            hdr_bg = _clamp_tic(_shade_cmyk(primary_cmyk, 16.0))
            c.saveState()
            c.setFillColor(_cmyk(hdr_bg))
            c.rect(bleed_x0, hdr_y_bot, bleed_w, (bleed_y0 + bleed_h) - hdr_y_bot, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, hdr_y_bot, bleed_w, (bleed_y0 + bleed_h) - hdr_y_bot, hdr_bg, role="back_header_band",
            )
            hdr_text = (
                "आमच्या सेवा व वैशिष्ट्ये"
                if _has_devanagari(services_str) or _has_devanagari(req.headline)
                else f"{req.headline} — SERVICES"
            )
            self._draw_text_block(
                c,
                used_fonts,
                hdr_text,
                x=safe_x0,
                y_top=safe_y1,
                max_width=safe_w,
                max_height=hdr_h_trim - safe_pad - 0.6 * mm,
                base_font_size=10.0,
                min_font_size=7.5,
                leading_ratio=1.35,
                bold=True,
                align="left",
                color_cmyk=_contrast_text_cmyk(hdr_bg),
                max_lines=1,
                role="back_bilingual_header",
            )

            # Bottom address strip (text strictly >= 5.2mm above trim_y0)
            ftr_h_trim = 12.6 * mm
            ftr_y_top = trim_y0 + ftr_h_trim
            c.saveState()
            c.setFillColor(_cmyk(bar_bg))
            c.rect(bleed_x0, bleed_y0, bleed_w, ftr_y_top - bleed_y0, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, bleed_y0, bleed_w, ftr_y_top - bleed_y0, bar_bg, role="back_footer_band",
            )
            addr_line = " | ".join(
                [p.strip() for p in (req.contact_info, req.website) if p and p.strip()]
            )
            if not addr_line and req.body_text and not services_lines:
                addr_line = req.body_text.strip()
            if addr_line:
                self._draw_text_block(
                    c,
                    used_fonts,
                    addr_line,
                    x=safe_x0,
                    y_top=ftr_y_top - 1.3 * mm,
                    max_width=safe_w,
                    max_height=(ftr_y_top - 1.3 * mm) - safe_y0,
                    base_font_size=7.2,
                    min_font_size=6.5,
                    leading_ratio=1.35,
                    bold=False,
                    align="left",
                    color_cmyk=_contrast_text_cmyk(bar_bg),
                    max_lines=2,
                    role="back_address",
                )

            # Middle grid: Left 58% services, Right 36% QR + hours
            mid_top = hdr_y_bot - 1.6 * mm
            mid_bot = ftr_y_top + 1.6 * mm
            left_w = safe_w * 0.58
            right_x = safe_x0 + left_w + safe_w * 0.05
            right_w = safe_x1 - right_x

            if services_str:
                self._draw_text_block(
                    c,
                    used_fonts,
                    services_str,
                    x=safe_x0,
                    y_top=mid_top,
                    max_width=left_w,
                    max_height=mid_top - mid_bot,
                    base_font_size=8.0,
                    min_font_size=6.6,
                    leading_ratio=1.5,
                    bold=False,
                    align="left",
                    color_cmyk=surface_ink,
                    role="back_services_list",
                )

            r_cur_y = mid_top
            if req.qr_data:
                qr_sz = min(14.5 * mm, right_w * 0.62)
                self._draw_vector_qr(
                    c,
                    req.qr_data,
                    x=right_x + (right_w - qr_sz) / 2.0,
                    y_bottom=r_cur_y - qr_sz,
                    size_pt=qr_sz,
                    quiet_mm=1.2,
                    ink_cmyk=(0.0, 0.0, 0.0, 100.0),
                    bg_cmyk=white_cmyk,
                )
                r_cur_y -= qr_sz + 1.4 * mm

            hours_text = (req.business_hours or "").strip()
            if not hours_text and req.email:
                hours_text = req.email.strip()
            if hours_text and r_cur_y - mid_bot >= 7.0:
                self._draw_text_block(
                    c,
                    used_fonts,
                    hours_text,
                    x=right_x,
                    y_top=r_cur_y,
                    max_width=right_w,
                    max_height=r_cur_y - mid_bot,
                    base_font_size=7.0,
                    min_font_size=6.5,
                    leading_ratio=1.42,
                    bold=False,
                    align="center" if req.qr_data else "left",
                    color_cmyk=surface_ink,
                    max_lines=3,
                    role="back_hours",
                )
            return

        # Corporate / Luxury / Standard Functional Contact Back (Landscape)
        has_qr = bool(req.qr_data and req.qr_data.strip())
        left_w = safe_w * (0.64 if has_qr else 0.98)
        cur_y = safe_y1
        top_name = (req.person_name or req.proprietor_1 or req.headline).strip()
        cur_y, _, _ = self._draw_text_block(
            c,
            used_fonts,
            top_name,
            x=safe_x0,
            y_top=cur_y,
            max_width=left_w,
            max_height=10.5 * mm,
            base_font_size=12.0,
            min_font_size=9.5,
            leading_ratio=1.25,
            bold=True,
            align="left",
            color_cmyk=accent_text_ink if is_dark_luxury else surface_ink,
            max_lines=1,
            role="back_person_name",
        )
        if req.designation and req.designation.strip():
            cur_y -= 0.8 * mm
            cur_y, _, _ = self._draw_text_block(
                c,
                used_fonts,
                req.designation.strip(),
                x=safe_x0,
                y_top=cur_y,
                max_width=left_w,
                max_height=6.5 * mm,
                base_font_size=8.0,
                min_font_size=6.6,
                leading_ratio=1.25,
                bold=True,
                align="left",
                color_cmyk=accent_text_ink,
                max_lines=1,
                role="back_designation",
            )

        cur_y -= 1.8 * mm
        c.saveState()
        c.setStrokeColor(_cmyk(gold_cmyk if is_dark_luxury else primary_cmyk))
        c.setLineWidth(0.65)
        c.line(safe_x0, cur_y, safe_x0 + left_w * 0.82, cur_y)
        c.restoreState()
        cur_y -= 2.2 * mm

        rows = self._collect_card_contact_lines(req)
        if not rows and services_str:
            rows = [("pin", services_str)]
        elif req.body_text and not req.contact_info:
            rows.append(("pin", " ".join(req.body_text.split())))
        self._draw_card_contact_rows(
            c,
            used_fonts,
            rows,
            x=safe_x0,
            y_top=cur_y,
            max_width=left_w,
            bottom_limit=safe_y0,
            icon_bg_cmyk=gold_cmyk if is_dark_luxury else primary_cmyk,
            icon_fg_cmyk=obs_cmyk if is_dark_luxury else _contrast_text_cmyk(primary_cmyk),
            text_cmyk=surface_ink,
            font_size=7.3,
            role_prefix="back_contact",
        )

        if has_qr:
            qr_sz = 15.0 * mm
            qr_x = safe_x1 - qr_sz
            qr_y = trim_y0 + (trim_h - qr_sz) / 2.0 + 1.5 * mm
            self._draw_vector_qr(
                c,
                req.qr_data or "",
                x=qr_x,
                y_bottom=qr_y,
                size_pt=qr_sz,
                quiet_mm=1.2,
                ink_cmyk=(0.0, 0.0, 0.0, 100.0),
                bg_cmyk=white_cmyk,
            )
            self._draw_text_block(
                c,
                used_fonts,
                "SCAN TO SAVE",
                x=qr_x,
                y_top=qr_y - 1.2 * mm,
                max_width=qr_sz,
                max_height=5.0 * mm,
                base_font_size=6.5,
                min_font_size=6.5,
                leading_ratio=1.15,
                bold=True,
                align="center",
                color_cmyk=accent_text_ink if is_dark_luxury else surface_ink,
                max_lines=1,
                role="back_qr_caption",
            )

    def _render_card_archetype(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        archetype: str,
        page_num: int,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        """Render any of the 8 commercial business card archetypes on Page 1 (Front) or Page 2 (Back)."""
        if page_num >= 2:
            self._render_card_back_side(
                c=c,
                used_fonts=used_fonts,
                req=req,
                archetype=archetype,
                bg_cmyk=bg_cmyk,
                primary_cmyk=primary_cmyk,
                trim_x0=trim_x0,
                trim_y0=trim_y0,
                trim_w=trim_w,
                trim_h=trim_h,
                bleed_x0=bleed_x0,
                bleed_y0=bleed_y0,
                bleed_w=bleed_w,
                bleed_h=bleed_h,
            )
            return

        trim_x1 = trim_x0 + trim_w
        trim_y1 = trim_y0 + trim_h
        safe_pad = 5.2 * mm
        safe_x0 = trim_x0 + safe_pad
        safe_x1 = trim_x1 - safe_pad
        safe_y0 = trim_y0 + safe_pad
        safe_y1 = trim_y1 - safe_pad
        safe_w = safe_x1 - safe_x0
        white_cmyk = [0.0, 0.0, 0.0, 0.0]
        pure_k = [0.0, 0.0, 0.0, 100.0]
        gold_cmyk = [10.0, 32.0, 78.0, 8.0]
        obs_cmyk = [40.0, 30.0, 30.0, 95.0]
        finish_type = req.finish_type

        if has_bg_image and archetype not in ("luxury_dark_gold_foil", "corporate_double_sided"):
            # Crisp editorial paper scrim card panel when raster BG exists so micro-type keeps >= 4.5:1
            c.saveState()
            c.setFillColor(_cmyk(bg_cmyk))
            c.roundRect(
                trim_x0 + 3.6 * mm,
                trim_y0 + 3.6 * mm,
                trim_w - 7.2 * mm,
                trim_h - 7.2 * mm,
                1.8 * mm,
                stroke=0,
                fill=1,
            )
            c.restoreState()
            self._record_vector_rect(
                trim_x0 + 3.6 * mm,
                trim_y0 + 3.6 * mm,
                trim_w - 7.2 * mm,
                trim_h - 7.2 * mm,
                bg_cmyk,
                role="front_paper_panel",
                corner_radius_mm=1.8,
            )

        text_ink = _contrast_text_cmyk(bg_cmyk)
        accent_ink = (
            primary_cmyk if _cmyk_wcag_contrast(bg_cmyk, primary_cmyk) >= 4.5 else text_ink
        )
        dark_band = _clamp_tic(_shade_cmyk(primary_cmyk, 22.0))

        # ------------------------------------------------------------------
        # Archetype 1: marathi_vyapari_classic (Single-Sided Default)
        # ------------------------------------------------------------------
        if archetype == "marathi_vyapari_classic":
            cur_y = safe_y1
            # Top proprietor dual header
            has_p1 = bool(req.proprietor_1 and req.proprietor_1.strip())
            has_p2 = bool(req.proprietor_2 and req.proprietor_2.strip())
            if has_p1 and has_p2:
                col_w = safe_w * 0.48
                b1, _, _ = self._draw_text_block(
                    c, used_fonts, req.proprietor_1.strip(),
                    x=safe_x0, y_top=cur_y, max_width=col_w, max_height=5.5 * mm,
                    base_font_size=7.0, min_font_size=6.5, leading_ratio=1.35, bold=True, align="left",
                    color_cmyk=pure_k, max_lines=1, role="proprietor_left",
                )
                b2, _, _ = self._draw_text_block(
                    c, used_fonts, req.proprietor_2.strip(),
                    x=safe_x1 - col_w, y_top=cur_y, max_width=col_w, max_height=5.5 * mm,
                    base_font_size=7.0, min_font_size=6.5, leading_ratio=1.35, bold=True, align="right",
                    color_cmyk=pure_k, max_lines=1, role="proprietor_right",
                )
                cur_y = min(b1, b2) - 1.2 * mm
            elif has_p1 or has_p2:
                sole_p = (req.proprietor_1 or req.proprietor_2 or "").strip()
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, sole_p,
                    x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=5.5 * mm,
                    base_font_size=7.2, min_font_size=6.5, leading_ratio=1.35, bold=True, align="right",
                    color_cmyk=pure_k, max_lines=1, role="proprietor_single",
                )
                cur_y -= 1.0 * mm

            # Decorative thin gold/primary rule
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(0.7)
            c.line(safe_x0, cur_y, safe_x1, cur_y)
            c.restoreState()
            cur_y -= 1.6 * mm

            # Center Hero Brand / Shop Name
            hero_top = cur_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=12.0 * mm,
                base_font_size=15.5, min_font_size=11.0, leading_ratio=1.3, bold=True, align="center",
                color_cmyk=accent_ink, max_lines=2, role="shop_headline",
            )
            self._record_spot_finish(finish_type, safe_x0, cur_y, safe_w, hero_top - cur_y, role="spot_headline")

            if req.subheadline and req.subheadline.strip():
                cur_y -= 0.8 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, req.subheadline.strip(),
                    x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=6.0 * mm,
                    base_font_size=7.8, min_font_size=6.6, leading_ratio=1.35, bold=True, align="center",
                    color_cmyk=text_ink, max_lines=1, role="shop_subheadline",
                )

            # Dark bottom address band (fills into bottom bleed; text strictly >= 5.2mm inside trim)
            bar_top_y = trim_y0 + 12.6 * mm
            c.saveState()
            c.setFillColor(_cmyk(dark_band))
            c.rect(bleed_x0, bleed_y0, bleed_w, bar_top_y - bleed_y0, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, bleed_y0, bleed_w, bar_top_y - bleed_y0, dark_band, role="vyapari_footer_bar",
            )
            if req.contact_info and req.contact_info.strip():
                self._draw_text_block(
                    c, used_fonts, req.contact_info.strip(),
                    x=safe_x0, y_top=bar_top_y - 1.2 * mm, max_width=safe_w,
                    max_height=(bar_top_y - 1.2 * mm) - safe_y0,
                    base_font_size=7.1, min_font_size=6.5, leading_ratio=1.32, bold=False, align="center",
                    color_cmyk=_contrast_text_cmyk(dark_band), max_lines=2, role="vyapari_footer_contact",
                )

            # Middle section: body_text / services + up to 3 rounded product_thumbnails
            mid_top = cur_y - 1.5 * mm
            mid_bot = bar_top_y + 1.4 * mm
            thumbs = [t for t in (req.product_thumbnails or []) if t and t.strip()][:3]
            body_str = (req.body_text or "").strip()
            if not body_str and req.services_list:
                body_str = " • ".join(s.strip() for s in req.services_list if s and s.strip())

            if thumbs and mid_top - mid_bot >= 11.0 * mm:
                if body_str:
                    text_w = safe_w * 0.52
                    self._draw_text_block(
                        c, used_fonts, body_str,
                        x=safe_x0, y_top=mid_top, max_width=text_w, max_height=mid_top - mid_bot,
                        base_font_size=7.4, min_font_size=6.5, leading_ratio=1.45, bold=False, align="left",
                        color_cmyk=pure_k, role="vyapari_body",
                    )
                    thumb_zone_x = safe_x0 + text_w + 2.5 * mm
                    thumb_zone_w = safe_x1 - thumb_zone_x
                else:
                    thumb_zone_x = safe_x0
                    thumb_zone_w = safe_w
                gap_t = 1.8 * mm
                slot_w = min(13.0 * mm, (thumb_zone_w - gap_t * (len(thumbs) - 1)) / len(thumbs))
                slot_h = min(mid_top - mid_bot - 1.0 * mm, slot_w * 0.92)
                thumb_y = mid_bot + (mid_top - mid_bot - slot_h) / 2.0
                for idx, tpath in enumerate(thumbs):
                    tx = thumb_zone_x + idx * (slot_w + gap_t)
                    self._draw_rounded_image_thumb(
                        c, tpath, x=tx, y_bottom=thumb_y, w=slot_w, h=slot_h,
                        radius_pt=1.2 * mm, border_pt=1.0, border_cmyk=white_cmyk,
                    )
            elif body_str and mid_top - mid_bot >= 6.0 * mm:
                self._draw_text_block(
                    c, used_fonts, body_str,
                    x=safe_x0, y_top=mid_top, max_width=safe_w, max_height=mid_top - mid_bot,
                    base_font_size=7.8, min_font_size=6.5, leading_ratio=1.45, bold=False, align="center",
                    color_cmyk=pure_k, role="vyapari_body",
                )
            return

        # ------------------------------------------------------------------
        # Archetype 2: marathi_bold_geometric (Single-Sided Default)
        # ------------------------------------------------------------------
        if archetype == "marathi_bold_geometric":
            # Full-bleed dark/vibrant top geometric banner + diagonal accent wedge + clean lower service columns
            hdr_bot = trim_y1 - 21.0 * mm
            c.saveState()
            c.setFillColor(_cmyk(dark_band))
            c.rect(bleed_x0, hdr_bot, bleed_w, (bleed_y0 + bleed_h) - hdr_bot, stroke=0, fill=1)
            # Dynamic accent corner slash
            c.setFillColor(_cmyk(primary_cmyk))
            wedge = c.beginPath()
            wedge.moveTo(trim_x0 + trim_w * 0.66, hdr_bot)
            wedge.lineTo(bleed_x0 + bleed_w, hdr_bot + 9.0 * mm)
            wedge.lineTo(bleed_x0 + bleed_w, hdr_bot)
            wedge.close()
            c.drawPath(wedge, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, hdr_bot, bleed_w, (bleed_y0 + bleed_h) - hdr_bot, dark_band, role="bold_header_band",
            )

            hdr_ink = _contrast_text_cmyk(dark_band)
            cur_y = safe_y1
            if req.proprietor_1 or req.offer_text:
                eyebrow = (req.proprietor_1 or req.offer_text).strip()
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, eyebrow,
                    x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=4.8 * mm,
                    base_font_size=7.0, min_font_size=6.5, leading_ratio=1.25, bold=True, align="left",
                    color_cmyk=hdr_ink, max_lines=1, role="bold_eyebrow",
                )
                cur_y -= 0.8 * mm
            hero_top = cur_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=max(8.0 * mm, cur_y - (hdr_bot + 1.4 * mm)),
                base_font_size=16.0, min_font_size=11.0, leading_ratio=1.25, bold=True, align="left",
                color_cmyk=hdr_ink, max_lines=2, role="bold_headline",
            )
            self._record_spot_finish(finish_type, safe_x0, cur_y, safe_w, hero_top - cur_y, role="spot_headline")

            # Address footer band
            bar_top = trim_y0 + 12.4 * mm
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, bar_top - bleed_y0, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(bleed_x0, bleed_y0, bleed_w, bar_top - bleed_y0, primary_cmyk, role="bold_footer_band")
            if req.contact_info and req.contact_info.strip():
                self._draw_text_block(
                    c, used_fonts, req.contact_info.strip(),
                    x=safe_x0, y_top=bar_top - 1.2 * mm, max_width=safe_w,
                    max_height=(bar_top - 1.2 * mm) - safe_y0,
                    base_font_size=7.2, min_font_size=6.5, leading_ratio=1.32, bold=True, align="left",
                    color_cmyk=_contrast_text_cmyk(primary_cmyk), max_lines=2, role="bold_footer_contact",
                )

            # Mid white panel: Left services/subheadline, Right optional QR or email/web
            mid_top = hdr_bot - 1.6 * mm
            mid_bot = bar_top + 1.4 * mm
            has_qr = bool(req.qr_data and req.qr_data.strip())
            left_w = safe_w * (0.68 if has_qr else 1.0)
            mid_lines = []
            if req.subheadline and req.subheadline.strip():
                mid_lines.append(req.subheadline.strip())
            if req.services_list:
                mid_lines.extend(f"• {s.strip()}" for s in req.services_list if s and s.strip())
            elif req.body_text and req.body_text.strip():
                mid_lines.append(req.body_text.strip())
            if mid_lines and mid_top - mid_bot >= 7.0 * mm:
                self._draw_text_block(
                    c, used_fonts, "\n".join(mid_lines),
                    x=safe_x0, y_top=mid_top, max_width=left_w, max_height=mid_top - mid_bot,
                    base_font_size=7.6, min_font_size=6.5, leading_ratio=1.45, bold=False, align="left",
                    color_cmyk=pure_k, role="bold_services",
                )
            if has_qr:
                qr_sz = min(14.0 * mm, mid_top - mid_bot - 0.8 * mm)
                self._draw_vector_qr(
                    c, req.qr_data or "",
                    x=safe_x1 - qr_sz, y_bottom=mid_bot + (mid_top - mid_bot - qr_sz) / 2.0,
                    size_pt=qr_sz, quiet_mm=1.0,
                )
            return

        # ------------------------------------------------------------------
        # Archetype 3: modern_architectural_split (Single-Sided Default)
        # ------------------------------------------------------------------
        if archetype == "modern_architectural_split":
            split_x = trim_x0 + trim_w * 0.57
            left_max_w = (split_x - 3.0 * mm) - safe_x0
            right_x0 = split_x + 2.5 * mm
            right_w = safe_x1 - right_x0

            # Right 43% architectural color or showcase photo block
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(split_x, bleed_y0, (bleed_x0 + bleed_w) - split_x, bleed_h, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                split_x, bleed_y0, (bleed_x0 + bleed_w) - split_x, bleed_h, primary_cmyk, role="split_right_panel",
            )

            # Left 57% clean paper identity + contact
            cur_y = safe_y1
            hero_top = cur_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0, y_top=cur_y, max_width=left_max_w, max_height=13.0 * mm,
                base_font_size=13.0, min_font_size=9.5, leading_ratio=1.22, bold=True, align="left",
                color_cmyk=text_ink, max_lines=2, role="split_headline",
            )
            self._record_spot_finish(finish_type, safe_x0, cur_y, left_max_w, hero_top - cur_y, role="spot_headline")

            sub_or_person = (req.person_name or req.subheadline or "").strip()
            if sub_or_person:
                cur_y -= 1.2 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, sub_or_person,
                    x=safe_x0, y_top=cur_y, max_width=left_max_w, max_height=6.5 * mm,
                    base_font_size=8.6, min_font_size=7.0, leading_ratio=1.25, bold=True, align="left",
                    color_cmyk=accent_ink, max_lines=1, role="split_person",
                )
            if req.designation and req.designation.strip():
                cur_y -= 0.4 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, req.designation.strip(),
                    x=safe_x0, y_top=cur_y, max_width=left_max_w, max_height=5.0 * mm,
                    base_font_size=7.2, min_font_size=6.5, leading_ratio=1.25, bold=False, align="left",
                    color_cmyk=pure_k, max_lines=1, role="split_designation",
                )

            cur_y -= 2.0 * mm
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(0.75)
            c.line(safe_x0, cur_y, safe_x0 + left_max_w * 0.55, cur_y)
            c.restoreState()
            cur_y -= 2.2 * mm

            rows = self._collect_card_contact_lines(req)
            if req.body_text and not rows:
                rows = [("pin", req.body_text.strip())]
            self._draw_card_contact_rows(
                c, used_fonts, rows, x=safe_x0, y_top=cur_y, max_width=left_max_w, bottom_limit=safe_y0,
                icon_bg_cmyk=primary_cmyk, icon_fg_cmyk=_contrast_text_cmyk(primary_cmyk),
                text_cmyk=text_ink, font_size=7.0, role_prefix="split_contact",
            )

            # Right Panel Content: showcase_photo_path, QR, or architectural emblem/offer
            if req.showcase_photo_path:
                photo_h = min(28.0 * mm, safe_y1 - safe_y0 - (16.0 * mm if req.qr_data else 0.0))
                self._draw_rounded_image_thumb(
                    c, req.showcase_photo_path,
                    x=right_x0, y_bottom=safe_y1 - photo_h, w=right_w, h=photo_h,
                    radius_pt=1.5 * mm, border_pt=1.5, border_cmyk=white_cmyk, role="showcase_photo",
                )
            elif req.offer_text or req.subheadline:
                right_ink = _contrast_text_cmyk(primary_cmyk)
                r_label = (req.offer_text or req.subheadline).strip()
                self._draw_text_block(
                    c, used_fonts, r_label,
                    x=right_x0, y_top=safe_y1 - 4.0 * mm, max_width=right_w, max_height=14.0 * mm,
                    base_font_size=9.5, min_font_size=7.0, leading_ratio=1.35, bold=True, align="center",
                    color_cmyk=right_ink, role="split_right_badge",
                )
            if req.qr_data:
                qr_sz = min(14.5 * mm, right_w - 2.0 * mm)
                self._draw_vector_qr(
                    c, req.qr_data, x=right_x0 + (right_w - qr_sz) / 2.0, y_bottom=safe_y0,
                    size_pt=qr_sz, quiet_mm=1.1,
                )
            return

        # ------------------------------------------------------------------
        # Archetype 4: minimal_executive_single (Single-Sided Default)
        # ------------------------------------------------------------------
        if archetype == "minimal_executive_single":
            # Crisp 3.5mm top accent strip into bleed, >= 45% whitespace
            strip_y = trim_y1 - 2.8 * mm
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(bleed_x0, strip_y, bleed_w, (bleed_y0 + bleed_h) - strip_y, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, strip_y, bleed_w, (bleed_y0 + bleed_h) - strip_y, primary_cmyk, role="minimal_top_strip",
            )

            has_qr = bool(req.qr_data and req.qr_data.strip())
            col_w = safe_w * (0.68 if has_qr else 1.0)
            cur_y = safe_y1 - 1.2 * mm
            hero_top = cur_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=11.0 * mm,
                base_font_size=13.5, min_font_size=10.0, leading_ratio=1.22, bold=True, align="left",
                color_cmyk=text_ink, max_lines=1, role="minimal_brand",
            )
            self._record_spot_finish(finish_type, safe_x0, cur_y, safe_w * 0.65, hero_top - cur_y, role="spot_headline")

            if req.person_name and req.person_name.strip():
                cur_y -= 2.2 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, req.person_name.strip(),
                    x=safe_x0, y_top=cur_y, max_width=col_w, max_height=7.0 * mm,
                    base_font_size=10.5, min_font_size=8.0, leading_ratio=1.25, bold=True, align="left",
                    color_cmyk=accent_ink, max_lines=1, role="minimal_person",
                )
            desig = (req.designation or req.subheadline or "").strip()
            if desig:
                cur_y -= 0.4 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, desig,
                    x=safe_x0, y_top=cur_y, max_width=col_w, max_height=5.5 * mm,
                    base_font_size=7.6, min_font_size=6.5, leading_ratio=1.25, bold=False, align="left",
                    color_cmyk=text_ink, max_lines=1, role="minimal_designation",
                )

            cur_y -= 2.0 * mm
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(0.55)
            c.line(safe_x0, cur_y, safe_x0 + col_w * 0.65, cur_y)
            c.restoreState()
            cur_y -= 2.0 * mm

            rows = self._collect_card_contact_lines(req)
            if req.body_text and req.body_text.strip():
                rows.append(("pin", " ".join(req.body_text.split())))
            self._draw_card_contact_rows(
                c, used_fonts, rows, x=safe_x0, y_top=cur_y, max_width=col_w, bottom_limit=safe_y0,
                icon_bg_cmyk=primary_cmyk, icon_fg_cmyk=_contrast_text_cmyk(primary_cmyk),
                text_cmyk=text_ink, font_size=7.1, role_prefix="minimal_contact",
            )
            if has_qr:
                qr_sz = 14.0 * mm
                self._draw_vector_qr(c, req.qr_data or "", x=safe_x1 - qr_sz, y_bottom=safe_y0, size_pt=qr_sz, quiet_mm=1.1)
            return

        # ------------------------------------------------------------------
        # Archetype 5: corporate_double_sided (Front Cover)
        # ------------------------------------------------------------------
        if archetype == "corporate_double_sided":
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, bleed_h, stroke=0, fill=1)
            # Subtle geometric accent band on left margin
            accent_bar = _clamp_tic(_shade_cmyk(primary_cmyk, 20.0))
            c.setFillColor(_cmyk(accent_bar))
            c.rect(bleed_x0, bleed_y0, 10.0 * mm, bleed_h, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(bleed_x0, bleed_y0, bleed_w, bleed_h, primary_cmyk, role="corp_cover_bg")

            fg = _contrast_text_cmyk(primary_cmyk)
            mid_y = trim_y0 + trim_h * 0.64
            hero_top = mid_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0 + 3.0 * mm, y_top=mid_y, max_width=safe_w - 3.0 * mm, max_height=16.0 * mm,
                base_font_size=17.5, min_font_size=12.0, leading_ratio=1.22, bold=True, align="center",
                color_cmyk=fg, max_lines=2, role="corp_cover_brand",
            )
            self._record_spot_finish(finish_type, safe_x0, cur_y, safe_w, hero_top - cur_y, role="spot_cover_brand")

            if req.subheadline and req.subheadline.strip():
                cur_y -= 1.8 * mm
                self._draw_text_block(
                    c, used_fonts, req.subheadline.strip(),
                    x=safe_x0 + 3.0 * mm, y_top=cur_y, max_width=safe_w - 3.0 * mm, max_height=8.0 * mm,
                    base_font_size=8.6, min_font_size=6.8, leading_ratio=1.35, bold=False, align="center",
                    color_cmyk=fg, max_lines=2, role="corp_cover_tagline",
                )
            bottom_site = (req.website or req.offer_text or "").strip()
            if bottom_site:
                self._draw_text_block(
                    c, used_fonts, bottom_site,
                    x=safe_x0 + 3.0 * mm, y_top=safe_y0 + 5.0 * mm, max_width=safe_w - 3.0 * mm, max_height=4.8 * mm,
                    base_font_size=7.4, min_font_size=6.5, leading_ratio=1.2, bold=True, align="center",
                    color_cmyk=fg, max_lines=1, role="corp_cover_web",
                )
            return

        # ------------------------------------------------------------------
        # Archetype 6: bilingual_back_grid (Front = Crisp English / Bilingual Identity)
        # ------------------------------------------------------------------
        if archetype == "bilingual_back_grid":
            pillar_w = 5.5 * mm
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(bleed_x0, bleed_y0, (trim_x0 - bleed_x0) + pillar_w, bleed_h, stroke=0, fill=1)
            c.restoreState()
            self._record_vector_rect(
                bleed_x0, bleed_y0, (trim_x0 - bleed_x0) + pillar_w, bleed_h, primary_cmyk, role="bilingual_pillar",
            )

            fx0 = max(safe_x0, trim_x0 + pillar_w + 3.5 * mm)
            fw = safe_x1 - fx0
            has_thumbs = bool(req.product_thumbnails)
            left_w = fw * (0.64 if has_thumbs else 1.0)
            cur_y = safe_y1

            hero_top = cur_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=fx0, y_top=cur_y, max_width=fw, max_height=11.0 * mm,
                base_font_size=14.0, min_font_size=10.0, leading_ratio=1.22, bold=True, align="left",
                color_cmyk=accent_ink, max_lines=2, role="bilingual_front_brand",
            )
            self._record_spot_finish(finish_type, fx0, cur_y, fw, hero_top - cur_y, role="spot_headline")

            if req.subheadline and req.subheadline.strip():
                cur_y -= 0.6 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, req.subheadline.strip(),
                    x=fx0, y_top=cur_y, max_width=fw, max_height=5.2 * mm,
                    base_font_size=7.8, min_font_size=6.5, leading_ratio=1.25, bold=False, align="left",
                    color_cmyk=text_ink, max_lines=1, role="bilingual_front_sub",
                )

            p_name = (req.person_name or req.proprietor_1 or "").strip()
            if p_name:
                cur_y -= 2.0 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, p_name,
                    x=fx0, y_top=cur_y, max_width=left_w, max_height=6.2 * mm,
                    base_font_size=10.5, min_font_size=8.0, leading_ratio=1.25, bold=True, align="left",
                    color_cmyk=text_ink, max_lines=1, role="bilingual_person",
                )
            if req.designation and req.designation.strip():
                cur_y -= 0.4 * mm
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, req.designation.strip(),
                    x=fx0, y_top=cur_y, max_width=left_w, max_height=4.8 * mm,
                    base_font_size=7.4, min_font_size=6.5, leading_ratio=1.25, bold=False, align="left",
                    color_cmyk=accent_ink, max_lines=1, role="bilingual_desig",
                )

            cur_y -= 1.8 * mm
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(0.6)
            c.line(fx0, cur_y, fx0 + left_w * 0.72, cur_y)
            c.restoreState()
            cur_y -= 1.8 * mm

            rows = self._collect_card_contact_lines(req)
            self._draw_card_contact_rows(
                c, used_fonts, rows, x=fx0, y_top=cur_y, max_width=left_w, bottom_limit=safe_y0,
                icon_bg_cmyk=primary_cmyk, icon_fg_cmyk=_contrast_text_cmyk(primary_cmyk),
                text_cmyk=text_ink, font_size=7.2, role_prefix="bilingual_contact",
            )

            if has_thumbs:
                tpath = [t for t in (req.product_thumbnails or []) if t and t.strip()][0]
                t_w = min(22.0 * mm, safe_x1 - (fx0 + left_w + 2.5 * mm))
                t_h = min(20.0 * mm, cur_y - safe_y0)
                if t_w >= 8.0 * mm and t_h >= 8.0 * mm:
                    self._draw_rounded_image_thumb(
                        c, tpath, x=safe_x1 - t_w, y_bottom=safe_y0, w=t_w, h=t_h,
                        radius_pt=1.5 * mm, border_pt=1.0, border_cmyk=white_cmyk,
                    )
            return

        # ------------------------------------------------------------------
        # Archetype 7: luxury_dark_gold_foil (Front Cover)
        # ------------------------------------------------------------------
        if archetype == "luxury_dark_gold_foil":
            c.saveState()
            c.setFillColor(_cmyk(obs_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, bleed_h, stroke=0, fill=1)
            c.setStrokeColor(_cmyk(gold_cmyk))
            c.setLineWidth(0.85)
            c.rect(trim_x0 + 3.4 * mm, trim_y0 + 3.4 * mm, trim_w - 6.8 * mm, trim_h - 6.8 * mm, stroke=1, fill=0)
            c.restoreState()
            self._record_vector_rect(bleed_x0, bleed_y0, bleed_w, bleed_h, obs_cmyk, role="luxury_obsidian_bg")

            mid_y = trim_y0 + trim_h * 0.65
            hero_top = mid_y
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=safe_x0 + 2.0 * mm, y_top=mid_y, max_width=safe_w - 4.0 * mm, max_height=16.0 * mm,
                base_font_size=16.5, min_font_size=11.5, leading_ratio=1.25, bold=True, align="center",
                color_cmyk=gold_cmyk, max_lines=2, role="luxury_front_brand",
            )
            self._record_spot_finish(finish_type, safe_x0, cur_y, safe_w, hero_top - cur_y, role="spot_gold_foil_logo")
            self._record_spot_finish(
                finish_type, trim_x0 + 3.4 * mm, trim_y0 + 3.4 * mm, trim_w - 6.8 * mm, trim_h - 6.8 * mm,
                role="spot_gold_foil_border",
            )

            if req.subheadline and req.subheadline.strip():
                cur_y -= 1.8 * mm
                self._draw_text_block(
                    c, used_fonts, req.subheadline.strip(),
                    x=safe_x0 + 2.0 * mm, y_top=cur_y, max_width=safe_w - 4.0 * mm, max_height=8.0 * mm,
                    base_font_size=8.4, min_font_size=6.8, leading_ratio=1.32, bold=False, align="center",
                    color_cmyk=white_cmyk, max_lines=2, role="luxury_front_tagline",
                )
            badge_str = (req.offer_text or req.website or "").strip()
            if badge_str:
                self._draw_text_block(
                    c, used_fonts, badge_str,
                    x=safe_x0 + 2.0 * mm, y_top=safe_y0 + 5.2 * mm, max_width=safe_w - 4.0 * mm, max_height=4.8 * mm,
                    base_font_size=7.2, min_font_size=6.5, leading_ratio=1.2, bold=True, align="center",
                    color_cmyk=gold_cmyk, max_lines=1, role="luxury_front_footer",
                )
            return

        # ------------------------------------------------------------------
        # Archetype 8: vertical_modern_portrait (54x92mm / 56x93mm Front)
        # ------------------------------------------------------------------
        hdr_bot = trim_y1 - 24.0 * mm
        c.saveState()
        c.setFillColor(_cmyk(dark_band))
        c.rect(bleed_x0, hdr_bot, bleed_w, (bleed_y0 + bleed_h) - hdr_bot, stroke=0, fill=1)
        c.restoreState()
        self._record_vector_rect(
            bleed_x0, hdr_bot, bleed_w, (bleed_y0 + bleed_h) - hdr_bot, dark_band, role="vertical_top_banner",
        )
        top_fg = _contrast_text_cmyk(dark_band)

        cur_y = safe_y1 - 0.5 * mm
        hero_top = cur_y
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=11.5 * mm,
            base_font_size=14.0, min_font_size=10.0, leading_ratio=1.25, bold=True, align="center",
            color_cmyk=top_fg, max_lines=2, role="vertical_headline",
        )
        self._record_spot_finish(finish_type, safe_x0, cur_y, safe_w, hero_top - cur_y, role="spot_headline")

        if req.subheadline and req.subheadline.strip():
            cur_y -= 0.8 * mm
            self._draw_text_block(
                c, used_fonts, req.subheadline.strip(),
                x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=max(4.5 * mm, cur_y - (hdr_bot + 1.0 * mm)),
                base_font_size=7.6, min_font_size=6.5, leading_ratio=1.3, bold=False, align="center",
                color_cmyk=top_fg, max_lines=2, role="vertical_subheadline",
            )

        cur_y = hdr_bot - 3.5 * mm
        if req.showcase_photo_path:
            photo_sz = min(28.0 * mm, safe_w * 0.72)
            self._draw_rounded_image_thumb(
                c, req.showcase_photo_path,
                x=trim_x0 + (trim_w - photo_sz) / 2.0, y_bottom=cur_y - photo_sz,
                w=photo_sz, h=photo_sz, radius_pt=2.5 * mm, border_pt=1.5, border_cmyk=white_cmyk,
                role="vertical_showcase_photo",
            )
            cur_y -= photo_sz + 3.5 * mm
        elif req.offer_text and req.offer_text.strip():
            cur_y = self._draw_pill_badge(
                c, used_fonts, req.offer_text.strip(),
                x=safe_x0, y_top=cur_y, max_width=safe_w, font_size=7.6,
                fill_cmyk=primary_cmyk, text_cmyk=_contrast_text_cmyk(primary_cmyk),
                align="center", radius=1.5 * mm,
            )
            cur_y -= 3.5 * mm

        if req.person_name and req.person_name.strip():
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.person_name.strip(),
                x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=7.5 * mm,
                base_font_size=11.0, min_font_size=8.5, leading_ratio=1.25, bold=True, align="left",
                color_cmyk=text_ink, max_lines=1, role="vertical_person",
            )
        if req.designation and req.designation.strip():
            cur_y -= 0.5 * mm
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.designation.strip(),
                x=safe_x0, y_top=cur_y, max_width=safe_w, max_height=5.5 * mm,
                base_font_size=7.8, min_font_size=6.5, leading_ratio=1.25, bold=True, align="left",
                color_cmyk=accent_ink, max_lines=1, role="vertical_desig",
            )

        cur_y -= 2.0 * mm
        c.saveState()
        c.setStrokeColor(_cmyk(primary_cmyk))
        c.setLineWidth(0.65)
        c.line(safe_x0, cur_y, safe_x1, cur_y)
        c.restoreState()
        cur_y -= 2.4 * mm

        rows = self._collect_card_contact_lines(req)
        self._draw_card_contact_rows(
            c, used_fonts, rows, x=safe_x0, y_top=cur_y, max_width=safe_w, bottom_limit=safe_y0,
            icon_bg_cmyk=primary_cmyk, icon_fg_cmyk=_contrast_text_cmyk(primary_cmyk),
            text_cmyk=text_ink, font_size=7.2, role_prefix="vertical_contact",
        )

    def _render_wedding_patrika(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        """Symmetric Indian / Marathi / Hindi / English Wedding Invitation (Patrika) layout."""
        outer_pad = max(6.0 * mm, min(trim_w, trim_h) * 0.065)
        inner_gap = max(2.0 * mm, outer_pad * 0.28)
        content_pad = outer_pad + inner_gap + max(5.5 * mm, min(trim_w, trim_h) * 0.065)

        fx0 = trim_x0 + outer_pad
        fy0 = trim_y0 + outer_pad
        fw = trim_w - 2 * outer_pad
        fh = trim_h - 2 * outer_pad

        gold_accent = _blend_cmyk(primary_cmyk, [0.0, 28.0, 88.0, 5.0], 0.45)
        soft_panel = _blend_cmyk(bg_cmyk, primary_cmyk, 0.05)

        c.saveState()
        if has_bg_image:
            # Crisp inner ceremonial panel so Devanagari typography stays sharp over bottom image
            c.setFillColor(_cmyk(bg_cmyk))
            c.rect(fx0, fy0, fw, fh, stroke=0, fill=1)
        else:
            c.setFillColor(_cmyk(soft_panel))
            c.rect(
                fx0 + inner_gap,
                fy0 + inner_gap,
                fw - 2 * inner_gap,
                fh - 2 * inner_gap,
                stroke=0,
                fill=1,
            )

        # Outer bold ceremonial border + inner hairline gold/accent border
        c.setStrokeColor(_cmyk(primary_cmyk))
        c.setLineWidth(1.6)
        c.rect(fx0, fy0, fw, fh, stroke=1, fill=0)

        c.setStrokeColor(_cmyk(gold_accent))
        c.setLineWidth(0.7)
        c.rect(fx0 + inner_gap, fy0 + inner_gap, fw - 2 * inner_gap, fh - 2 * inner_gap, stroke=1, fill=0)

        # Corner diamond motifs on the inner frame corners
        d_size = max(1.8 * mm, min(trim_w, trim_h) * 0.018)
        c.setFillColor(_cmyk(primary_cmyk))
        for cx, cy in (
            (fx0 + inner_gap, fy0 + inner_gap),
            (fx0 + fw - inner_gap, fy0 + inner_gap),
            (fx0 + inner_gap, fy0 + fh - inner_gap),
            (fx0 + fw - inner_gap, fy0 + fh - inner_gap),
        ):
            p = c.beginPath()
            p.moveTo(cx, cy + d_size)
            p.lineTo(cx + d_size, cy)
            p.lineTo(cx, cy - d_size)
            p.lineTo(cx - d_size, cy)
            p.close()
            c.drawPath(p, stroke=0, fill=1)
        c.restoreState()

        safe_x = trim_x0 + content_pad
        safe_w = trim_w - 2 * content_pad
        top_y = trim_y0 + trim_h - content_pad
        bot_y = trim_y0 + content_pad

        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        accent_ink = (
            primary_cmyk
            if _perceived_brightness(bg_cmyk) > 0.5 and _perceived_brightness(primary_cmyk) < 0.72
            else text_ink
        )

        cur_y = top_y
        # Auspicious invocation / Header tag (e.g. "॥ श्री गणेशाय नमः ॥")
        if req.offer_text:
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.offer_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=trim_h * 0.10,
                base_font_size=max(9.0, min(14.5, min(trim_w, trim_h) * 0.042)),
                min_font_size=7.5, leading_ratio=1.2, bold=True, align="center",
                color_cmyk=accent_ink,
            )
            cur_y -= content_pad * 0.35

            # Centered ceremonial divider with small diamond center
            mid_x = safe_x + safe_w / 2.0
            div_half = min(28.0 * mm, safe_w * 0.32)
            c.saveState()
            c.setStrokeColor(_cmyk(gold_accent))
            c.setLineWidth(0.75)
            c.line(mid_x - div_half, cur_y, mid_x - 3.0 * mm, cur_y)
            c.line(mid_x + 3.0 * mm, cur_y, mid_x + div_half, cur_y)
            c.setFillColor(_cmyk(primary_cmyk))
            c.circle(mid_x, cur_y, 1.2 * mm, stroke=0, fill=1)
            c.restoreState()
            cur_y -= content_pad * 0.55

        # Couple / Main Invitation Headline
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x, y_top=cur_y, max_width=safe_w,
            max_height=trim_h * 0.25,
            base_font_size=max(14.0, min(34.0, min(trim_w, trim_h) * 0.088)),
            min_font_size=10.5, leading_ratio=1.18, bold=True, align="center",
            color_cmyk=accent_ink,
        )

        if req.subheadline:
            cur_y -= content_pad * 0.45
            cur_y = self._draw_pill_badge(
                c, used_fonts, req.subheadline,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                font_size=max(8.0, min(13.0, min(trim_w, trim_h) * 0.036)),
                fill_cmyk=primary_cmyk,
                text_cmyk=_contrast_text_cmyk(primary_cmyk),
                align="center",
                radius=2.0 * mm,
            )

        footer_h = content_pad * 1.45 if req.contact_info else 0.0
        if req.body_text:
            cur_y -= content_pad * 0.55
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=max(20.0, cur_y - (bot_y + footer_h)),
                base_font_size=max(8.5, min(13.5, min(trim_w, trim_h) * 0.035)),
                min_font_size=7.0, leading_ratio=1.48, bold=False, align="center",
                color_cmyk=text_ink,
            )

        if req.contact_info:
            rule_y = bot_y + content_pad * 0.95
            c.saveState()
            c.setStrokeColor(_cmyk(gold_accent))
            c.setLineWidth(0.6)
            c.line(safe_x + safe_w * 0.12, rule_y, safe_x + safe_w * 0.88, rule_y)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=safe_x, y_top=rule_y - content_pad * 0.28, max_width=safe_w,
                max_height=content_pad * 0.9,
                base_font_size=max(7.0, min(10.5, min(trim_w, trim_h) * 0.026)),
                min_font_size=6.0, leading_ratio=1.25, bold=True, align="center",
                color_cmyk=muted_ink,
            )

    def _render_tshirt_print_11x14(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        """Apparel & T-Shirt 11x14 inch print layout with separated vector graphics."""
        pad = max(12.0 * mm, min(trim_w, trim_h) * 0.085)
        safe_x = trim_x0 + pad
        safe_w = trim_w - 2 * pad
        top_y = trim_y0 + trim_h - pad
        bot_y = trim_y0 + pad

        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        accent_ink = primary_cmyk
        # Ensure accent ink stays visible if primary matches bg luminance too closely
        if abs(_perceived_brightness(bg_cmyk) - _perceived_brightness(primary_cmyk)) < 0.18:
            accent_ink = text_ink

        # Vector framing bars cleanly separated from bottom-layer raster artwork
        c.saveState()
        if has_bg_image:
            # Clean high-contrast vector backing scrim covering the entire typography zone
            c.setFillColor(_cmyk(bg_cmyk))
            c.roundRect(
                safe_x - pad * 0.35,
                bot_y - pad * 0.2,
                safe_w + pad * 0.7,
                (top_y - bot_y) + pad * 0.45,
                4.0 * mm,
                stroke=0,
                fill=1,
            )

        c.setStrokeColor(_cmyk(accent_ink))
        c.setLineWidth(2.4)
        c.line(safe_x, top_y, safe_x + safe_w, top_y)
        c.setLineWidth(1.0)
        c.line(safe_x, top_y - 2.2 * mm, safe_x + safe_w, top_y - 2.2 * mm)
        c.restoreState()

        cur_y = top_y - pad * 0.65

        # Top Crest / Edition Tag
        if req.offer_text:
            cur_y = self._draw_pill_badge(
                c, used_fonts, req.offer_text.upper(),
                x=safe_x, y_top=cur_y, max_width=safe_w,
                font_size=max(10.0, min(18.0, trim_w * 0.025)),
                fill_cmyk=accent_ink,
                text_cmyk=_contrast_text_cmyk(accent_ink),
                align="center",
                radius=1.5 * mm,
            )
            cur_y -= pad * 0.7

        # Monumental Display Headline
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x, y_top=cur_y, max_width=safe_w,
            max_height=trim_h * 0.34,
            base_font_size=max(24.0, min(68.0, trim_w * 0.092)),
            min_font_size=16.0, leading_ratio=1.05, bold=True, align="center",
            color_cmyk=text_ink,
        )

        # Bold Center Vector Emblem Bar
        cur_y -= pad * 0.45
        bar_w = min(65.0 * mm, safe_w * 0.42)
        c.saveState()
        c.setFillColor(_cmyk(accent_ink))
        c.rect(safe_x + (safe_w - bar_w) / 2.0, cur_y - 2.6 * mm, bar_w, 2.6 * mm, stroke=0, fill=1)
        c.restoreState()
        cur_y -= pad * 0.75

        if req.subheadline:
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline.upper(),
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=trim_h * 0.14,
                base_font_size=max(13.0, min(28.0, trim_w * 0.038)),
                min_font_size=10.0, leading_ratio=1.18, bold=True, align="center",
                color_cmyk=accent_ink,
            )
            cur_y -= pad * 0.55

        footer_h = pad * 1.4 if req.contact_info else 0.0
        if req.body_text:
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=max(24.0, cur_y - (bot_y + footer_h)),
                base_font_size=max(10.0, min(18.0, trim_w * 0.025)),
                min_font_size=8.5, leading_ratio=1.42, bold=False, align="center",
                color_cmyk=muted_ink,
            )

        if req.contact_info:
            hem_y = bot_y + pad * 0.95
            c.saveState()
            c.setStrokeColor(_cmyk(accent_ink))
            c.setLineWidth(1.2)
            c.line(safe_x, hem_y, safe_x + safe_w, hem_y)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info.upper(),
                x=safe_x, y_top=hem_y - pad * 0.3, max_width=safe_w,
                max_height=pad * 0.8,
                base_font_size=max(8.5, min(13.5, trim_w * 0.019)),
                min_font_size=7.0, leading_ratio=1.2, bold=True, align="center",
                color_cmyk=accent_ink,
            )

    def _render_flex_banner(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> None:
        """Large-format Flex Banner layout: 150 DPI bottom raster + crisp vector scrim & high-distance type."""
        pad = max(18.0 * mm, min(trim_w, trim_h) * 0.07)
        safe_x = trim_x0 + pad
        safe_w = trim_w - 2 * pad
        top_y = trim_y0 + trim_h - pad
        bot_y = trim_y0 + pad

        text_ink = _contrast_text_cmyk(bg_cmyk)
        muted_ink = _muted_text_cmyk(bg_cmyk)
        accent_ink = (
            primary_cmyk
            if abs(_perceived_brightness(bg_cmyk) - _perceived_brightness(primary_cmyk)) >= 0.18
            else text_ink
        )

        # Header accent stripe across full bleed
        header_h = min(trim_h * 0.16, 110.0 * mm)
        c.saveState()
        c.setFillColor(_cmyk(primary_cmyk))
        c.rect(
            bleed_x0,
            trim_y0 + trim_h - header_h,
            bleed_w,
            header_h + (bleed_y0 + bleed_h - (trim_y0 + trim_h)),
            stroke=0,
            fill=1,
        )

        # Mandatory clean vector contrast scrim behind text zone when 150 DPI raster backdrop is present
        scrim_top = trim_y0 + trim_h - header_h - pad * 0.45
        scrim_bot = bot_y - pad * 0.25
        if has_bg_image:
            c.setFillColor(_cmyk(bg_cmyk))
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(2.0)
            c.roundRect(
                safe_x - pad * 0.3,
                scrim_bot,
                safe_w + pad * 0.6,
                max(40.0, scrim_top - scrim_bot),
                6.0 * mm,
                stroke=1,
                fill=1,
            )
        c.restoreState()

        # Offer badge inside top header band
        if req.offer_text:
            pill_fill = [0.0, 0.0, 0.0, 0.0] if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 100.0]
            pill_text = primary_cmyk if _perceived_brightness(primary_cmyk) < 0.55 else [0.0, 0.0, 0.0, 0.0]
            self._draw_pill_badge(
                c, used_fonts, req.offer_text,
                x=safe_x,
                y_top=trim_y0 + trim_h - (header_h * 0.22),
                max_width=safe_w,
                font_size=max(14.0, min(52.0, min(trim_w, trim_h) * 0.045)),
                fill_cmyk=pill_fill,
                text_cmyk=pill_text,
                align="center",
                radius=4.0 * mm,
            )

        cur_y = scrim_top - pad * 0.55
        # High-distance Display Headline
        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=safe_x, y_top=cur_y, max_width=safe_w,
            max_height=(scrim_top - scrim_bot) * 0.42,
            base_font_size=max(28.0, min(140.0, min(trim_w, trim_h) * 0.115)),
            min_font_size=20.0, leading_ratio=1.14, bold=True, align="center",
            color_cmyk=text_ink,
        )

        if req.subheadline:
            cur_y -= pad * 0.35
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=(scrim_top - scrim_bot) * 0.2,
                base_font_size=max(16.0, min(64.0, min(trim_w, trim_h) * 0.052)),
                min_font_size=12.0, leading_ratio=1.25, bold=True, align="center",
                color_cmyk=accent_ink,
            )

        footer_h = pad * 1.45 if req.contact_info else 0.0
        if req.body_text:
            cur_y -= pad * 0.35
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=safe_x, y_top=cur_y, max_width=safe_w,
                max_height=max(24.0, cur_y - (scrim_bot + footer_h + pad * 0.3)),
                base_font_size=max(12.0, min(42.0, min(trim_w, trim_h) * 0.036)),
                min_font_size=10.0, leading_ratio=1.4, bold=False, align="center",
                color_cmyk=muted_ink,
            )

        if req.contact_info:
            rule_y = scrim_bot + pad * 1.15
            c.saveState()
            c.setStrokeColor(_cmyk(primary_cmyk))
            c.setLineWidth(1.5)
            c.line(safe_x, rule_y, safe_x + safe_w, rule_y)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=safe_x, y_top=rule_y - pad * 0.22, max_width=safe_w,
                max_height=pad * 0.85,
                base_font_size=max(11.0, min(32.0, min(trim_w, trim_h) * 0.028)),
                min_font_size=9.0, leading_ratio=1.25, bold=True, align="center",
                color_cmyk=text_ink,
            )

    # ------------------------------------------------------------------
    # 5-Layer Zero-Drift Subject Cutout + Face-Clearance Compositor
    # ------------------------------------------------------------------
    def _render_zero_drift_5layer(
        self,
        c: Canvas,
        used_fonts: set[Path],
        req: DesignRequest,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        trim_x0: float,
        trim_y0: float,
        trim_w: float,
        trim_h: float,
        bleed_x0: float,
        bleed_y0: float,
        bleed_w: float,
        bleed_h: float,
        has_bg_image: bool,
    ) -> str:
        """Execute Layers 2, 3, and 4 of the 5-Layer Zero-Drift Print Compositing Pipeline.

        Layer 1 (Raster BG) is already drawn underneath.
        Layer 2: Untouched lossless RGBA subject cutout with optional bottom 18% alpha feather.
        Layer 3: Vector contrast scrims & badges strictly inside resolved face-clearance text_zone.
        Layer 4: Native editable vector text (Devanagari >=1.55x leading, 0 tracking; K:100 <18pt).
        """
        assert req.subject_photo_path is not None
        face_report = detect_faces_and_safe_zones(req.subject_photo_path)
        resolved_zone = self._resolve_text_zone(req.subject_position, req.text_zone)
        if req.text_zone == "auto" and face_report.get("faces_detected", 0) > 0:
            # If user kept default bottom-center and detected face is very high/low, keep face clearance intact
            rec = face_report.get("recommended_text_zone", "top")
            if req.subject_position == "center" and rec in ("top", "bottom", "left", "right"):
                resolved_zone = "split" if rec in ("top", "bottom") else rec

        pad = max(6.0 * mm, min(trim_w, trim_h) * 0.065)

        # ---- LAYER 2: Untouched Zero-Drift Subject Cutout ----
        recorder = _BLUEPRINT_RECORDER.get()
        subject_png_save = (
            Path(recorder["subject_png_path"])
            if recorder is not None and "subject_png_path" in recorder
            else None
        )
        subject_reader, (src_w, src_h) = self._load_subject_cutout_rgba(
            req.subject_photo_path,
            auto_remove_bg=req.auto_remove_bg,
            bottom_feather=req.subject_bottom_feather,
            save_png_path=subject_png_save,
        )
        aspect = float(src_w) / float(max(1, src_h))

        if req.subject_position == "left":
            box_x, box_y = trim_x0 + pad * 0.2, trim_y0
            box_w, box_h = trim_w * 0.47, trim_h * 0.88
            anchor_y = "bottom"
        elif req.subject_position == "right":
            box_x, box_y = trim_x0 + trim_w * 0.51, trim_y0
            box_w, box_h = trim_w * 0.47, trim_h * 0.88
            anchor_y = "bottom"
        elif req.subject_position == "center":
            # Keep top 26% and bottom 22% clear; place subject cleanly in central 50% band
            box_x, box_y = trim_x0 + pad, trim_y0 + trim_h * 0.22
            box_w, box_h = trim_w - 2 * pad, trim_h * 0.50
            anchor_y = "center"
        else:
            # "bottom-center": anchor at bottom trim edge, leaving top 46% clear for hero text
            box_x, box_y = trim_x0 + pad * 0.5, trim_y0
            box_w, box_h = trim_w - pad, trim_h * 0.52
            anchor_y = "bottom"

        # Fit preserving exact aspect ratio without stretching
        draw_w = box_w
        draw_h = draw_w / max(0.05, aspect)
        if draw_h > box_h:
            draw_h = box_h
            draw_w = draw_h * aspect

        draw_x = box_x + (box_w - draw_w) / 2.0
        draw_y = box_y + (box_h - draw_h) / 2.0 if anchor_y == "center" else box_y

        c.drawImage(
            subject_reader,
            draw_x,
            draw_y,
            width=draw_w,
            height=draw_h,
            preserveAspectRatio=True,
            mask="auto",
        )

        # Map detected face exclusion boxes from cutout-relative [0..1] into page trim mm
        trim_y1 = trim_y0 + trim_h
        page_face_boxes: list[dict[str, float]] = []
        for fbox in face_report.get("face_exclusion_boxes", []):
            fx_mm = (draw_x - trim_x0 + fbox["x1"] * draw_w) / mm
            fy_mm = (trim_y1 - (draw_y + draw_h) + fbox["y1"] * draw_h) / mm
            fw_mm = ((fbox["x2"] - fbox["x1"]) * draw_w) / mm
            fh_mm = ((fbox["y2"] - fbox["y1"]) * draw_h) / mm
            page_face_boxes.append(
                {
                    "x_mm": round(fx_mm, 2),
                    "y_mm": round(fy_mm, 2),
                    "width_mm": round(fw_mm, 2),
                    "height_mm": round(fh_mm, 2),
                }
            )

        if recorder is not None:
            recorder["face_detection_report"] = face_report
            recorder["page_face_exclusion_boxes"] = page_face_boxes
            if subject_png_save is not None:
                recorder["layers"].append(
                    {
                        "layer_name": "Layer 2 - Subject Cutout",
                        "type": "raster_image",
                        "file_path": str(subject_png_save.resolve()),
                        "x_mm": round((draw_x - trim_x0) / mm, 2),
                        "y_mm": round((trim_y1 - (draw_y + draw_h)) / mm, 2),
                        "width_mm": round(draw_w / mm, 2),
                        "height_mm": round(draw_h / mm, 2),
                    }
                )

        # ---- LAYER 3 & LAYER 4: Vector Scrims + Editable Text strictly inside resolved_zone ----
        scrim_fill = _blend_cmyk(bg_cmyk, [0.0, 0.0, 0.0, 0.0], 0.35) if _perceived_brightness(bg_cmyk) > 0.5 else bg_cmyk
        scrim_border = _blend_cmyk(bg_cmyk, primary_cmyk, 0.45)
        text_ink = _contrast_text_cmyk(scrim_fill)
        muted_ink = _muted_text_cmyk(scrim_fill)
        accent_ink = (
            primary_cmyk
            if _cmyk_wcag_contrast(scrim_fill, primary_cmyk) >= 4.6
            else text_ink
        )

        def draw_scrim(sx: float, sy: float, sw: float, sh: float, radius_mm: float = 3.0) -> None:
            c.saveState()
            c.setFillColor(_cmyk(scrim_fill))
            c.setFillAlpha(req.scrim_opacity)
            c.setStrokeColor(_cmyk(scrim_border))
            c.setLineWidth(0.9)
            c.roundRect(sx, sy, sw, sh, radius_mm * mm, stroke=1, fill=1)
            c.restoreState()
            if recorder is not None:
                recorder["layers"].append(
                    {
                        "layer_name": "Layer 3 - Vector Shapes",
                        "type": "vector_rect",
                        "x_mm": round((sx - trim_x0) / mm, 2),
                        "y_mm": round((trim_y1 - (sy + sh)) / mm, 2),
                        "width_mm": round(sw / mm, 2),
                        "height_mm": round(sh / mm, 2),
                        "fill_cmyk": [round(v / 100.0, 3) for v in scrim_fill],
                        "opacity": round(req.scrim_opacity, 2),
                        "corner_radius_mm": radius_mm,
                    }
                )

        if resolved_zone == "split":
            # Top Header Band + Bottom Footer Band (center 50% untouched for face)
            top_band_h = trim_h * 0.24
            top_band_y = trim_y0 + trim_h - pad * 0.4 - top_band_h
            tx_x = trim_x0 + pad
            tx_w = trim_w - 2 * pad
            draw_scrim(tx_x - pad * 0.25, top_band_y, tx_w + pad * 0.5, top_band_h)

            cy = top_band_y + top_band_h - pad * 0.45
            if req.offer_text:
                cy = self._draw_pill_badge(
                    c, used_fonts, req.offer_text,
                    x=tx_x, y_top=cy, max_width=tx_w,
                    font_size=max(7.5, min(11.5, trim_w * 0.028)),
                    fill_cmyk=primary_cmyk, text_cmyk=_contrast_text_cmyk(primary_cmyk),
                    align="center",
                )
                cy -= pad * 0.3

            cy, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=tx_x, y_top=cy, max_width=tx_w,
                max_height=max(16.0, cy - top_band_y - pad * 0.3),
                base_font_size=max(14.0, min(28.0, trim_w * 0.068)),
                min_font_size=10.0, leading_ratio=1.18, bold=True, align="center",
                color_cmyk=text_ink,
            )

            # Bottom Band
            bot_band_h = trim_h * 0.19
            bot_band_y = trim_y0 + pad * 0.4
            draw_scrim(tx_x - pad * 0.25, bot_band_y, tx_w + pad * 0.5, bot_band_h)
            by = bot_band_y + bot_band_h - pad * 0.4
            if req.subheadline:
                by, _, _ = self._draw_text_block(
                    c, used_fonts, req.subheadline,
                    x=tx_x, y_top=by, max_width=tx_w, max_height=bot_band_h * 0.42,
                    base_font_size=max(9.5, min(15.0, trim_w * 0.036)),
                    min_font_size=7.5, leading_ratio=1.28, bold=True, align="center",
                    color_cmyk=accent_ink,
                )
                by -= pad * 0.2
            footer_txt = "  |  ".join(part for part in (req.body_text.strip(), req.contact_info.strip()) if part)
            if footer_txt:
                self._draw_text_block(
                    c, used_fonts, footer_txt,
                    x=tx_x, y_top=by, max_width=tx_w,
                    max_height=max(14.0, by - bot_band_y - pad * 0.25),
                    base_font_size=max(7.5, min(11.0, trim_w * 0.025)),
                    min_font_size=6.5, leading_ratio=1.4, bold=False, align="center",
                    color_cmyk=muted_ink,
                )
            return resolved_zone

        if resolved_zone in ("left", "right"):
            zone_w = trim_w * 0.46
            zone_x = (trim_x0 + pad * 0.8) if resolved_zone == "left" else (trim_x0 + trim_w - pad * 0.8 - zone_w)
            zone_y = trim_y0 + pad * 0.8
            zone_h = trim_h - 1.6 * pad
            draw_scrim(zone_x - pad * 0.3, zone_y, zone_w + pad * 0.6, zone_h)

            cur_y = zone_y + zone_h - pad * 0.55
            if req.offer_text:
                cur_y = self._draw_pill_badge(
                    c, used_fonts, req.offer_text,
                    x=zone_x, y_top=cur_y, max_width=zone_w,
                    font_size=max(7.5, min(12.0, zone_w * 0.05)),
                    fill_cmyk=primary_cmyk, text_cmyk=_contrast_text_cmyk(primary_cmyk),
                    align="left",
                )
                cur_y -= pad * 0.45

            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.headline,
                x=zone_x, y_top=cur_y, max_width=zone_w, max_height=zone_h * 0.34,
                base_font_size=max(14.0, min(30.0, zone_w * 0.13)),
                min_font_size=10.0, leading_ratio=1.18, bold=True, align="left",
                color_cmyk=text_ink,
            )
            cur_y -= pad * 0.35
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.rect(zone_x, cur_y - 1.2 * mm, min(24.0 * mm, zone_w * 0.35), 1.2 * mm, stroke=0, fill=1)
            c.restoreState()
            cur_y -= pad * 0.55

            if req.subheadline:
                cur_y, _, _ = self._draw_text_block(
                    c, used_fonts, req.subheadline,
                    x=zone_x, y_top=cur_y, max_width=zone_w, max_height=zone_h * 0.18,
                    base_font_size=max(9.5, min(16.0, zone_w * 0.068)),
                    min_font_size=7.5, leading_ratio=1.32, bold=True, align="left",
                    color_cmyk=accent_ink,
                )
                cur_y -= pad * 0.4

            footer_h = pad * 1.8 if req.contact_info else 0.0
            if req.body_text:
                self._draw_text_block(
                    c, used_fonts, req.body_text,
                    x=zone_x, y_top=cur_y, max_width=zone_w,
                    max_height=max(18.0, cur_y - (zone_y + footer_h + pad * 0.4)),
                    base_font_size=max(8.5, min(12.5, zone_w * 0.052)),
                    min_font_size=7.0, leading_ratio=1.45, bold=False, align="left",
                    color_cmyk=muted_ink,
                )

            if req.contact_info:
                rule_y = zone_y + pad * 1.4
                c.saveState()
                c.setStrokeColor(_cmyk(primary_cmyk))
                c.setLineWidth(0.8)
                c.line(zone_x, rule_y, zone_x + zone_w, rule_y)
                c.restoreState()
                self._draw_text_block(
                    c, used_fonts, req.contact_info,
                    x=zone_x, y_top=rule_y - pad * 0.25, max_width=zone_w,
                    max_height=pad * 1.0,
                    base_font_size=max(7.0, min(10.0, zone_w * 0.042)),
                    min_font_size=6.5, leading_ratio=1.3, bold=False, align="left",
                    color_cmyk=text_ink,
                )
            return resolved_zone

        # "top" or "bottom" unified text panel (leaving opposing 52% completely clear for subject)
        is_bottom_zone = resolved_zone == "bottom"
        panel_h = trim_h * 0.43
        panel_x = trim_x0 + pad * 0.85
        panel_w = trim_w - 1.7 * pad
        panel_y = (trim_y0 + pad * 0.6) if is_bottom_zone else (trim_y0 + trim_h - pad * 0.6 - panel_h)
        draw_scrim(panel_x - pad * 0.25, panel_y, panel_w + pad * 0.5, panel_h)

        cur_y = panel_y + panel_h - pad * 0.5
        if req.offer_text:
            cur_y = self._draw_pill_badge(
                c, used_fonts, req.offer_text,
                x=panel_x, y_top=cur_y, max_width=panel_w,
                font_size=max(8.0, min(13.0, trim_w * 0.032)),
                fill_cmyk=primary_cmyk, text_cmyk=_contrast_text_cmyk(primary_cmyk),
                align="center",
            )
            cur_y -= pad * 0.4

        cur_y, _, _ = self._draw_text_block(
            c, used_fonts, req.headline,
            x=panel_x, y_top=cur_y, max_width=panel_w,
            max_height=panel_h * 0.38,
            base_font_size=max(15.0, min(34.0, trim_w * 0.078)),
            min_font_size=11.0, leading_ratio=1.18, bold=True, align="center",
            color_cmyk=text_ink,
        )

        if req.subheadline:
            cur_y -= pad * 0.3
            cur_y, _, _ = self._draw_text_block(
                c, used_fonts, req.subheadline,
                x=panel_x, y_top=cur_y, max_width=panel_w,
                max_height=panel_h * 0.22,
                base_font_size=max(10.0, min(17.0, trim_w * 0.04)),
                min_font_size=8.0, leading_ratio=1.32, bold=True, align="center",
                color_cmyk=accent_ink,
            )

        if req.body_text:
            cur_y -= pad * 0.3
            self._draw_text_block(
                c, used_fonts, req.body_text,
                x=panel_x, y_top=cur_y, max_width=panel_w,
                max_height=max(16.0, cur_y - panel_y - pad * 0.35),
                base_font_size=max(8.5, min(12.5, trim_w * 0.029)),
                min_font_size=7.0, leading_ratio=1.45, bold=False, align="center",
                color_cmyk=muted_ink,
            )

        # Compact contact footer anchored strictly at bottom edge over feathered torso bottom
        if req.contact_info:
            footer_h = pad * 1.45
            footer_y = (trim_y0 + trim_h - pad * 0.45 - footer_h) if is_bottom_zone else (trim_y0 + pad * 0.45)
            c.saveState()
            c.setFillColor(_cmyk(primary_cmyk))
            c.roundRect(panel_x - pad * 0.2, footer_y, panel_w + pad * 0.4, footer_h, 2.0 * mm, stroke=0, fill=1)
            c.restoreState()
            self._draw_text_block(
                c, used_fonts, req.contact_info,
                x=panel_x, y_top=footer_y + footer_h - pad * 0.35, max_width=panel_w,
                max_height=footer_h - pad * 0.45,
                base_font_size=max(7.0, min(10.5, trim_w * 0.024)),
                min_font_size=6.2, leading_ratio=1.28, bold=True, align="center",
                color_cmyk=_contrast_text_cmyk(primary_cmyk),
            )
        return resolved_zone

    # ------------------------------------------------------------------
    # Public Generation Entrypoint
    # ------------------------------------------------------------------
    def generate(self, req: DesignRequest, base_url: str = "") -> DesignGenerationResponse:
        """Render CMYK vector PDF, export blueprint JSON, and run Vision QA auto-fix loop."""
        self.font_manager.ensure_fonts(allow_download=True)
        card_spec = CARD_ARCHETYPES.get(req.card_archetype) if req.card_archetype else None
        template_meta = TEMPLATES.get(req.template_name) or TEMPLATES["corporate_card"]

        size_label, trim_w_mm, trim_h_mm, target_dpi = resolve_page_spec(
            req.size,
            req.custom_width_mm,
            req.custom_height_mm,
            req.custom_width_ft,
            req.custom_height_ft,
            req.template_name,
        )
        default_bg = card_spec.default_bg_cmyk if card_spec else template_meta.default_bg_cmyk
        default_pri = card_spec.default_primary_cmyk if card_spec else template_meta.default_primary_cmyk
        bg_cmyk = _clamp_tic(req.bg_cmyk if req.bg_cmyk is not None else default_bg)
        primary_cmyk = _clamp_tic(
            req.primary_cmyk if req.primary_cmyk is not None else default_pri
        )

        prefix = _sanitize_slug(req.filename_prefix or req.card_archetype or req.template_name)
        uid = uuid.uuid4().hex[:8]
        stem = f"{prefix}_{uid}"

        # Optional Module 2 Auto-Background generation (300 DPI / 150 DPI) when bg_image_url is omitted
        working_req = req.model_copy(deep=True)
        if working_req.auto_generate_bg and not working_req.bg_image_url:
            auto_bg_path = self.output_dir / f"{stem}_auto_bg.png"
            bleed_w_mm = trim_w_mm + 2.0 * working_req.bleed_mm
            bleed_h_mm = trim_h_mm + 2.0 * working_req.bleed_mm
            generate_clean_background(
                output_path=str(auto_bg_path),
                width_mm=bleed_w_mm,
                height_mm=bleed_h_mm,
                dpi=target_dpi,
                bg_cmyk=bg_cmyk,
                primary_cmyk=primary_cmyk,
                bg_prompt=working_req.bg_prompt,
            )
            working_req.bg_image_url = str(auto_bg_path)

        active_pairing = working_req.font_pairing
        if card_spec and active_pairing == "auto":
            active_pairing = card_spec.default_font_pairing
        token_pair = _ACTIVE_FONT_PAIRING.set((active_pairing, working_req.template_name))
        try:
            max_attempts = (working_req.max_qa_retries + 1) if working_req.enable_vision_qa else 1
            last_response: Optional[DesignGenerationResponse] = None
            qa_report: Optional[dict[str, Any]] = None

            for attempt in range(max_attempts):
                token_mod = _TEXT_STYLE_MODIFIERS.set(
                    (working_req.font_scale_factor, working_req.line_height_boost)
                )
                try:
                    response, blueprint_dict, page_face_boxes, face_report = self._render_and_bundle(
                        req=working_req,
                        template_meta=template_meta,
                        size_label=size_label,
                        trim_w_mm=trim_w_mm,
                        trim_h_mm=trim_h_mm,
                        target_dpi=target_dpi,
                        bg_cmyk=bg_cmyk,
                        primary_cmyk=primary_cmyk,
                        design_id=uid,
                        stem=stem,
                        base_url=base_url,
                    )
                finally:
                    _TEXT_STYLE_MODIFIERS.reset(token_mod)

                last_response = response
                last_response.face_detection_report = face_report

                if not working_req.enable_vision_qa:
                    break

                preview_filename = f"{stem}_preview.png"
                preview_path = self.output_dir / preview_filename
                render_pdf_preview(str(self.output_dir / response.pdf_filename), str(preview_path), dpi=150)

                qa_report = inspect_design_visuals(
                    preview_png_path=str(preview_path),
                    blueprint=blueprint_dict,
                    face_exclusion_boxes=page_face_boxes or None,
                )
                qa_report["attempt"] = attempt + 1
                prefix_url = base_url.rstrip("/")
                last_response.preview_filename = preview_filename
                last_response.preview_url = (
                    f"{prefix_url}/download/{preview_filename}"
                    if prefix_url
                    else f"/download/{preview_filename}"
                )
                last_response.vision_qa_report = qa_report

                if qa_report.get("overall_pass") or attempt == max_attempts - 1:
                    break

                # Apply deterministic auto-fix actions for next retry
                actions = qa_report.get("fix_actions", [])
                if not actions:
                    break
                for action in actions:
                    if action == "shrink_font_10pct":
                        working_req.font_scale_factor = max(0.55, round(working_req.font_scale_factor * 0.90, 3))
                    elif action == "boost_scrim_opacity":
                        working_req.scrim_opacity = min(1.0, max(0.92, round(working_req.scrim_opacity + 0.14, 2)))
                    elif action == "shift_text_zone":
                        cur_z = response.resolved_text_zone or working_req.text_zone
                        flip_map = {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}
                        if cur_z in flip_map:
                            working_req.text_zone = flip_map[cur_z]  # type: ignore[assignment]
                    elif action == "increase_line_height":
                        working_req.line_height_boost = min(0.35, round(working_req.line_height_boost + 0.10, 2))

            assert last_response is not None
            return last_response
        finally:
            _ACTIVE_FONT_PAIRING.reset(token_pair)

    def _render_and_bundle(
        self,
        req: DesignRequest,
        template_meta: Any,
        size_label: str,
        trim_w_mm: float,
        trim_h_mm: float,
        target_dpi: int,
        bg_cmyk: list[float],
        primary_cmyk: list[float],
        design_id: str,
        stem: str,
        base_url: str = "",
    ) -> tuple[DesignGenerationResponse, dict[str, Any], list[dict[str, float]], dict[str, Any] | None]:
        lat_reg, _, _, _ = self.font_manager.resolve_active_fonts()

        bleed_pt = req.bleed_mm * mm
        mark_margin_pt = 10.0 * mm
        trim_w = trim_w_mm * mm
        trim_h = trim_h_mm * mm

        page_w = trim_w + 2.0 * bleed_pt + 2.0 * mark_margin_pt
        page_h = trim_h + 2.0 * bleed_pt + 2.0 * mark_margin_pt

        bleed_x0 = mark_margin_pt
        bleed_y0 = mark_margin_pt
        bleed_w = trim_w + 2.0 * bleed_pt
        bleed_h = trim_h + 2.0 * bleed_pt

        trim_x0 = mark_margin_pt + bleed_pt
        trim_y0 = mark_margin_pt + bleed_pt
        trim_x1 = trim_x0 + trim_w
        trim_y1 = trim_y0 + trim_h

        pdf_filename = f"{stem}.pdf"
        zip_filename = f"{stem}_bundle.zip"
        blueprint_filename = f"{stem}_blueprint.json"
        pdf_path = self.output_dir / pdf_filename
        zip_path = self.output_dir / zip_filename
        blueprint_path = self.output_dir / blueprint_filename
        bg_sidecar_png = self.output_dir / f"{stem}_bg_layer.png"
        subject_sidecar_png = self.output_dir / f"{stem}_subject_layer.png"

        safe_margin_mm = req.safe_margin_mm
        if safe_margin_mm is None:
            if target_dpi == 120 or trim_w_mm >= 600.0 or trim_h_mm >= 600.0:
                safe_margin_mm = 25.4
            elif target_dpi == 150 and req.bleed_mm == 0.0:
                safe_margin_mm = 8.0
            else:
                safe_margin_mm = 5.0

        recorder_state: dict[str, Any] = {
            "trim_x0": trim_x0,
            "trim_y1": trim_y0 + trim_h,
            "current_page": 1,
            "layers": [],
            "subject_png_path": str(subject_sidecar_png),
            "face_detection_report": None,
            "page_face_exclusion_boxes": [],
        }

        if req.double_sided is not None:
            double_sided = bool(req.double_sided)
        elif req.card_archetype and req.card_archetype in CARD_ARCHETYPES:
            double_sided = CARD_ARCHETYPES[req.card_archetype].double_sided
        else:
            double_sided = False
        page_count = 2 if double_sided else 1

        c = Canvas(
            str(pdf_path),
            pagesize=(page_w, page_h),
            pageCompression=1,
            initialFontName=lat_reg,
        )
        c.setTitle(req.headline)
        c.setAuthor("AI Print-Ready Design Plugin")
        c.setSubject(f"{template_meta.name} ({size_label}, CMYK Vector)")

        used_fonts: set[Path] = set()
        bg_image_applied = False
        subject_layer_applied = False
        resolved_text_zone: Optional[str] = None

        for page_num in range(1, page_count + 1):
            # Exact PDF Page Boxes for CorelDRAW / Illustrator prepress import
            c.setCropBox((0.0, 0.0, page_w, page_h))
            c.setBleedBox((bleed_x0, bleed_y0, bleed_x0 + bleed_w, bleed_y0 + bleed_h))
            c.setTrimBox((trim_x0, trim_y0, trim_x1, trim_y1))

            # Clip all artwork strictly inside BleedBox
            c.saveState()
            clip = c.beginPath()
            clip.rect(bleed_x0, bleed_y0, bleed_w, bleed_h)
            c.clipPath(clip, stroke=0, fill=0)

            # Layer 0: Base CMYK background fill across full bleed
            c.setFillColor(_cmyk(bg_cmyk))
            c.rect(bleed_x0, bleed_y0, bleed_w, bleed_h, stroke=0, fill=1)

            # Layer 1 (strictly bottom layer): Optional 300 DPI (paper) / 150 DPI (flex) CMYK background image
            page_has_bg = False
            if page_num == 1 and req.bg_image_url:
                img_reader = self._load_background_image_cmyk(
                    req.bg_image_url,
                    bleed_w,
                    bleed_h,
                    target_dpi=target_dpi,
                    save_png_path=bg_sidecar_png,
                )
                c.drawImage(
                    img_reader,
                    bleed_x0,
                    bleed_y0,
                    width=bleed_w,
                    height=bleed_h,
                    preserveAspectRatio=False,
                    mask=None,
                )
                bg_image_applied = True
                page_has_bg = True
                recorder_state["layers"].append(
                    {
                        "page": 1,
                        "layer_name": "Layer 1 - Raster BG",
                        "type": "raster_image",
                        "file_path": str(bg_sidecar_png.resolve()),
                        "x_mm": round(-req.bleed_mm, 2),
                        "y_mm": round(-req.bleed_mm, 2),
                        "width_mm": round(trim_w_mm + 2.0 * req.bleed_mm, 2),
                        "height_mm": round(trim_h_mm + 2.0 * req.bleed_mm, 2),
                    }
                )

            # Layers 2-4: Card Archetype / 5-Layer Subject Compositor / Standard Template
            recorder_state["current_page"] = page_num
            token_rec = _BLUEPRINT_RECORDER.set(recorder_state)
            try:
                if req.card_archetype and req.card_archetype in CARD_ARCHETYPES:
                    self._render_card_archetype(
                        c=c,
                        used_fonts=used_fonts,
                        req=req,
                        archetype=req.card_archetype,
                        page_num=page_num,
                        bg_cmyk=bg_cmyk,
                        primary_cmyk=primary_cmyk,
                        trim_x0=trim_x0,
                        trim_y0=trim_y0,
                        trim_w=trim_w,
                        trim_h=trim_h,
                        bleed_x0=bleed_x0,
                        bleed_y0=bleed_y0,
                        bleed_w=bleed_w,
                        bleed_h=bleed_h,
                        has_bg_image=page_has_bg,
                    )
                elif req.subject_photo_path and page_num == 1:
                    resolved_text_zone = self._render_zero_drift_5layer(
                        c=c,
                        used_fonts=used_fonts,
                        req=req,
                        bg_cmyk=bg_cmyk,
                        primary_cmyk=primary_cmyk,
                        trim_x0=trim_x0,
                        trim_y0=trim_y0,
                        trim_w=trim_w,
                        trim_h=trim_h,
                        bleed_x0=bleed_x0,
                        bleed_y0=bleed_y0,
                        bleed_w=bleed_w,
                        bleed_h=bleed_h,
                        has_bg_image=page_has_bg,
                    )
                    subject_layer_applied = True
                else:
                    renderer_map = {
                        "modern_offer_flyer": self._render_modern_offer_flyer,
                        "minimal_event_poster": self._render_minimal_event_poster,
                        "business_promo": self._render_business_promo,
                        "corporate_card": self._render_corporate_card,
                        "wedding_patrika": self._render_wedding_patrika,
                        "tshirt_print_11x14": self._render_tshirt_print_11x14,
                        "flex_banner": self._render_flex_banner,
                    }
                    renderer = renderer_map.get(req.template_name, self._render_corporate_card)
                    renderer(
                        c=c,
                        used_fonts=used_fonts,
                        req=req,
                        bg_cmyk=bg_cmyk,
                        primary_cmyk=primary_cmyk,
                        trim_x0=trim_x0,
                        trim_y0=trim_y0,
                        trim_w=trim_w,
                        trim_h=trim_h,
                        bleed_x0=bleed_x0,
                        bleed_y0=bleed_y0,
                        bleed_w=bleed_w,
                        bleed_h=bleed_h,
                        has_bg_image=page_has_bg,
                    )
            finally:
                _BLUEPRINT_RECORDER.reset(token_rec)
            c.restoreState()

            # Outer Layer: 100% K trim crop marks & prepress slug
            self._draw_crop_marks(
                c=c,
                used_fonts=used_fonts,
                trim_x0=trim_x0,
                trim_y0=trim_y0,
                trim_x1=trim_x1,
                trim_y1=trim_y1,
                bleed_pt=bleed_pt,
                size_label=size_label,
                trim_w_mm=trim_w_mm,
                trim_h_mm=trim_h_mm,
                bleed_mm=req.bleed_mm,
                page_label=(f"SIDE {page_num}/2" if page_count > 1 else ""),
            )
            c.showPage()

        c.save()

        # Ensure spot finish layer metadata is emitted if specialty finish was requested
        if req.finish_type in ("spot_uv", "gold_foil") and not any(
            l.get("layer_name") == "Layer - Spot Finish" for l in recorder_state["layers"]
        ):
            recorder_state["layers"].append(
                {
                    "page": 1,
                    "layer_name": "Layer - Spot Finish",
                    "type": "spot_finish",
                    "finish_type": req.finish_type,
                    "role": "spot_headline",
                    "x_mm": round(min(10.0, trim_w_mm * 0.1), 2),
                    "y_mm": round(min(10.0, trim_h_mm * 0.12), 2),
                    "width_mm": round(max(10.0, trim_w_mm * 0.8), 2),
                    "height_mm": round(max(8.0, trim_h_mm * 0.25), 2),
                    "spot_color_name": "SpotUV" if req.finish_type == "spot_uv" else "GoldFoil",
                    "overprint": True,
                }
            )

        font_names_used = sorted(p.name for p in used_fonts)

        # Save structured Blueprint JSON sidecar (Module 3 CorelDRAW Bridge & Module 1 Vision QA)
        blueprint_dict: dict[str, Any] = {
            "schema_version": "1.0",
            "design_id": design_id,
            "template_name": req.template_name,
            "card_archetype": req.card_archetype,
            "finish_type": req.finish_type,
            "page": {
                "trim_width_mm": trim_w_mm,
                "trim_height_mm": trim_h_mm,
                "bleed_mm": req.bleed_mm,
                "safe_margin_mm": safe_margin_mm,
                "mark_margin_mm": 10.0,
                "dpi": target_dpi,
                "page_count": page_count,
                "double_sided": double_sided,
                "bg_cmyk": bg_cmyk,
            },
            "layers": recorder_state["layers"],
            "fonts_used": font_names_used,
        }
        blueprint_path.write_text(json.dumps(blueprint_dict, indent=2, ensure_ascii=False), encoding="utf-8")

        # Package PDF + exact TTF fonts used into ZIP bundle
        prepress_note = (
            f"AI Print-Ready Design Bundle\n"
            f"===========================\n"
            f"Template: {template_meta.name} ({req.template_name})\n"
            f"Trim Size: {size_label} ({trim_w_mm:g} mm x {trim_h_mm:g} mm)\n"
            f"Bleed: {req.bleed_mm:g} mm on all 4 sides\n"
            f"Color Mode: CMYK Vector (Crop Marks: 100% K)\n"
            f"Included Fonts: {', '.join(font_names_used) if font_names_used else 'Standard PDF Type1'}\n\n"
            f"CorelDRAW / Adobe Illustrator Tip:\n"
            f"Install the .ttf files from the /fonts folder inside this ZIP before opening {pdf_filename} "
            f"for editing so text remains 100% editable with zero font substitution.\n"
        )
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(pdf_path, arcname=pdf_filename)
            zf.write(blueprint_path, arcname=blueprint_filename)
            for font_path in sorted(used_fonts):
                if font_path.is_file():
                    zf.write(font_path, arcname=f"fonts/{font_path.name}")
            zf.writestr("PREPRESS_INFO.txt", prepress_note)

        prefix_url = base_url.rstrip("/")
        pdf_url = f"{prefix_url}/download/{pdf_filename}" if prefix_url else f"/download/{pdf_filename}"
        zip_url = f"{prefix_url}/download/{zip_filename}" if prefix_url else f"/download/{zip_filename}"
        bp_url = f"{prefix_url}/download/{blueprint_filename}" if prefix_url else f"/download/{blueprint_filename}"

        resp = DesignGenerationResponse(
            status="success",
            template_name=req.template_name,
            size_label=size_label,
            trim_dimensions_mm={"width_mm": trim_w_mm, "height_mm": trim_h_mm},
            bleed_mm=req.bleed_mm,
            page_count=page_count,
            double_sided=double_sided,
            card_archetype=req.card_archetype,
            finish_type=req.finish_type,
            pdf_filename=pdf_filename,
            zip_filename=zip_filename,
            pdf_download_url=pdf_url,
            zip_download_url=zip_url,
            fonts_used=font_names_used,
            background_image_applied=bg_image_applied,
            background_dpi=target_dpi,
            subject_layer_applied=subject_layer_applied,
            resolved_text_zone=resolved_text_zone,
            design_id=design_id,
            blueprint_filename=blueprint_filename,
            blueprint_url=bp_url,
            notes=(
                f"Generated CMYK editable vector PDF ({trim_w_mm:g}x{trim_h_mm:g}mm, {page_count} page(s), "
                f"{req.bleed_mm:g}mm bleed, {target_dpi} DPI raster standard, 100% K crop marks"
                + (f", card_archetype={req.card_archetype}" if req.card_archetype else "")
                + (f", finish={req.finish_type}" if req.finish_type != "none" else "")
                + (f", 5-layer subject cutout + text_zone={resolved_text_zone}" if subject_layer_applied else "")
                + f"). Bundled {len(font_names_used)} TTF font(s) for zero-mismatch import in CorelDRAW/Illustrator."
            ),
        )
        return (
            resp,
            blueprint_dict,
            recorder_state["page_face_exclusion_boxes"],
            recorder_state["face_detection_report"],
        )

    # ------------------------------------------------------------------
    # Programmatic Prepress QA Validator (for prepress-qa-checker skill)
    # ------------------------------------------------------------------
    def validate_prepress(
        self,
        filename: str,
        expected_bleed_mm: float = 3.0,
        expected_width_mm: Optional[float] = None,
        expected_height_mm: Optional[float] = None,
    ) -> PrepressValidationResponse:
        """Audit a generated PDF for TrimBox, BleedBox, CMYK inks, 100% K crop marks, and embedded fonts."""
        candidate = Path(filename)
        if not candidate.is_absolute() and "/" not in filename and "\\" not in filename:
            target = (self.output_dir / filename).resolve()
        else:
            target = candidate.resolve()

        if not target.is_file():
            raise FileNotFoundError(f"PDF file not found for prepress audit: {filename}")

        reader = PdfReader(str(target))
        page_count = len(reader.pages)
        checks: list[PrepressCheckItem] = []
        warnings: list[str] = []
        errors: list[str] = []

        if page_count == 0:
            raise ValueError(f"PDF '{target.name}' has 0 pages.")

        page0 = reader.pages[0]
        pt_to_mm = 25.4 / 72.0

        trim_box = [float(v) for v in page0.trimbox]
        bleed_box = [float(v) for v in page0.bleedbox]

        trim_w_mm = round((trim_box[2] - trim_box[0]) * pt_to_mm, 2)
        trim_h_mm = round((trim_box[3] - trim_box[1]) * pt_to_mm, 2)

        bleed_margins = {
            "left_mm": round((trim_box[0] - bleed_box[0]) * pt_to_mm, 2),
            "bottom_mm": round((trim_box[1] - bleed_box[1]) * pt_to_mm, 2),
            "right_mm": round((bleed_box[2] - trim_box[2]) * pt_to_mm, 2),
            "top_mm": round((bleed_box[3] - trim_box[3]) * pt_to_mm, 2),
        }

        # Verify TrimBox & BleedBox consistently across all pages (supports 2-page double-sided PDFs)
        all_trim_ok = True
        all_bleed_ok = True
        for pg in reader.pages:
            tb = [float(v) for v in pg.trimbox]
            bb = [float(v) for v in pg.bleedbox]
            pg_w = round((tb[2] - tb[0]) * pt_to_mm, 2)
            pg_h = round((tb[3] - tb[1]) * pt_to_mm, 2)
            if expected_width_mm is not None and expected_height_mm is not None:
                if abs(pg_w - expected_width_mm) > 0.25 or abs(pg_h - expected_height_mm) > 0.25:
                    all_trim_ok = False
            elif abs(pg_w - trim_w_mm) > 0.25 or abs(pg_h - trim_h_mm) > 0.25:
                all_trim_ok = False
            pg_bm = {
                round((tb[0] - bb[0]) * pt_to_mm, 2),
                round((tb[1] - bb[1]) * pt_to_mm, 2),
                round((bb[2] - tb[2]) * pt_to_mm, 2),
                round((bb[3] - tb[3]) * pt_to_mm, 2),
            }
            if any(abs(val - expected_bleed_mm) > 0.2 for val in pg_bm):
                all_bleed_ok = False

        # 1. TrimBox dimensions check
        if expected_width_mm is not None and expected_height_mm is not None:
            if all_trim_ok:
                checks.append(
                    PrepressCheckItem(
                        check="trim_box_dimensions",
                        status="PASS",
                        detail=f"TrimBox matches target {trim_w_mm:g} x {trim_h_mm:g} mm across {page_count} page(s).",
                    )
                )
            else:
                msg = (
                    f"TrimBox {trim_w_mm:g} x {trim_h_mm:g} mm does not match expected "
                    f"{expected_width_mm:g} x {expected_height_mm:g} mm."
                )
                errors.append(msg)
                checks.append(PrepressCheckItem(check="trim_box_dimensions", status="FAIL", detail=msg))
        else:
            checks.append(
                PrepressCheckItem(
                    check="trim_box_dimensions",
                    status="PASS" if all_trim_ok else "WARN",
                    detail=f"Detected TrimBox {trim_w_mm:g} x {trim_h_mm:g} mm across {page_count} page(s).",
                )
            )

        # 2. BleedBox margin check
        if all_bleed_ok:
            checks.append(
                PrepressCheckItem(
                    check="bleed_box_margin",
                    status="PASS",
                    detail=f"Uniform {expected_bleed_mm:g} mm bleed verified on all 4 sides ({page_count} page(s)).",
                )
            )
        else:
            msg = f"Bleed margins {bleed_margins} deviate from expected {expected_bleed_mm:g} mm."
            errors.append(msg)
            checks.append(PrepressCheckItem(check="bleed_box_margin", status="FAIL", detail=msg))

        # 3. Raw content stream inspection across all pages (CMYK, RGB leaks, 100% K crop marks, BT..ET vector text)
        page_streams: list[str] = []
        for pg in reader.pages:
            contents = pg.get_contents()
            page_streams.append(contents.get_data().decode("latin1", errors="ignore") if contents is not None else "")
        raw_stream = "\n".join(page_streams)

        has_cmyk = all((" k" in s or " K" in s) for s in page_streams)
        has_rgb = bool(re.search(r"\b\d+(?:\.\d+)?\s+\d+(?:\.\d+)?\s+\d+(?:\.\d+)?\s+rg\b", raw_stream, re.IGNORECASE))
        if has_cmyk and not has_rgb:
            checks.append(
                PrepressCheckItem(
                    check="cmyk_color_space",
                    status="PASS",
                    detail="Pure CMYK color operators detected with zero RGB leaks.",
                )
            )
        elif has_cmyk and has_rgb:
            msg = "Both CMYK and RGB color operators detected in PDF stream."
            warnings.append(msg)
            checks.append(PrepressCheckItem(check="cmyk_color_space", status="WARN", detail=msg))
        else:
            msg = "Missing CMYK ink operators in PDF content stream."
            errors.append(msg)
            checks.append(PrepressCheckItem(check="cmyk_color_space", status="FAIL", detail=msg))

        # 4. 100% K crop marks check (verified across every page)
        has_100k = all(
            bool(re.search(r"0(?:\.0+)?\s+0(?:\.0+)?\s+0(?:\.0+)?\s+1(?:\.0+)?\s+[Kk]\b", s))
            for s in page_streams
        )
        if has_100k:
            checks.append(
                PrepressCheckItem(
                    check="crop_marks_100k",
                    status="PASS",
                    detail=f"100% K (0/0/0/100) trim crop marks verified on {page_count} page(s).",
                )
            )
        else:
            msg = "100% K crop mark operators not detected on all pages."
            warnings.append(msg)
            checks.append(PrepressCheckItem(check="crop_marks_100k", status="WARN", detail=msg))

        # 5. Native vector text objects check (BT..ET)
        bt_count = len(re.findall(r"(?:^|\s)BT(?=\s)", raw_stream))
        if bt_count >= 2:
            checks.append(
                PrepressCheckItem(
                    check="vector_text_not_flattened",
                    status="PASS",
                    detail=f"Verified {bt_count} unified native PDF vector text objects (editable in CorelDRAW/Illustrator).",
                )
            )
        else:
            msg = f"Only {bt_count} PDF text object(s) found; text may be missing or flattened."
            errors.append(msg)
            checks.append(PrepressCheckItem(check="vector_text_not_flattened", status="FAIL", detail=msg))

        # 6. Total Ink Coverage (TIC <= 300%) check
        cmyk_ops = re.findall(r"([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+[kK]\b", raw_stream)
        max_tic_pct = max(
            ((float(c) + float(m) + float(y) + float(k)) * 100.0 for c, m, y, k in cmyk_ops),
            default=0.0,
        )
        if max_tic_pct <= 300.5:
            checks.append(
                PrepressCheckItem(
                    check="total_ink_coverage",
                    status="PASS",
                    detail=f"Peak Total Ink Coverage is {max_tic_pct:.1f}% (<= 300% commercial limit).",
                )
            )
        else:
            msg = f"Total Ink Coverage reached {max_tic_pct:.1f}% (exceeds 300% offset limit)."
            errors.append(msg)
            checks.append(PrepressCheckItem(check="total_ink_coverage", status="FAIL", detail=msg))

        # 7. Small text pure K:100 check (never 4-color rich black under 18pt)
        rich_black_small_hits = 0
        for bt_block in re.findall(r"(?:^|\s)BT\b(.*?)\bET(?:\s|$)", raw_stream, flags=re.DOTALL):
            cmyk_match = re.findall(r"([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+k\b", bt_block)
            tf_match = re.findall(r"/\S+\s+([0-9.]+)\s+Tf\b", bt_block)
            if cmyk_match and tf_match:
                c_val, m_val, y_val, k_val = [float(x) for x in cmyk_match[-1]]
                min_pt = min(float(sz) for sz in tf_match)
                if min_pt < 18.0 and k_val >= 0.7 and (c_val > 0.05 and m_val > 0.05 and y_val > 0.05):
                    rich_black_small_hits += 1

        if rich_black_small_hits == 0:
            checks.append(
                PrepressCheckItem(
                    check="small_text_pure_k",
                    status="PASS",
                    detail="Zero 4-color rich-black text under 18pt detected (clean offset ink discipline).",
                )
            )
        else:
            msg = f"Detected {rich_black_small_hits} text block(s) < 18pt using 4-color rich black instead of C:0 M:0 Y:0 K:100."
            warnings.append(msg)
            checks.append(PrepressCheckItem(check="small_text_pure_k", status="WARN", detail=msg))

        # 8. Embedded fonts & 9. Raster Image inspection across all pages
        embedded_font_names: list[str] = []
        unembedded_fonts: list[str] = []
        cmyk_bg_candidates: list[tuple[str, int, int]] = []
        all_non_mask_images: list[tuple[str, int, int]] = []

        for pg in reader.pages:
            resources = pg.get("/Resources", {})
            if hasattr(resources, "get_object"):
                resources = resources.get_object()
            fonts_dict = resources.get("/Font", {}) if isinstance(resources, dict) else {}
            if hasattr(fonts_dict, "get_object"):
                fonts_dict = fonts_dict.get_object()

            if isinstance(fonts_dict, dict):
                for key, font_ref in fonts_dict.items():
                    font_obj = font_ref.get_object() if hasattr(font_ref, "get_object") else font_ref
                    base_font = str(font_obj.get("/BaseFont", key)).lstrip("/")
                    subtype = str(font_obj.get("/Subtype", ""))
                    is_embedded = False

                    if subtype == "/Type0":
                        descendants = font_obj.get("/DescendantFonts", [])
                        if hasattr(descendants, "get_object"):
                            descendants = descendants.get_object()
                        for desc_ref in descendants:
                            desc_obj = desc_ref.get_object() if hasattr(desc_ref, "get_object") else desc_ref
                            fd = desc_obj.get("/FontDescriptor")
                            if fd:
                                fd_obj = fd.get_object() if hasattr(fd, "get_object") else fd
                                if any(k in fd_obj for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                                    is_embedded = True
                    else:
                        fd = font_obj.get("/FontDescriptor")
                        if fd:
                            fd_obj = fd.get_object() if hasattr(fd, "get_object") else fd
                            if any(k in fd_obj for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                                is_embedded = True

                    if is_embedded:
                        if base_font not in embedded_font_names:
                            embedded_font_names.append(base_font)
                    elif base_font not in unembedded_fonts:
                        unembedded_fonts.append(base_font)

            xobjects = resources.get("/XObject", {}) if isinstance(resources, dict) else {}
            if hasattr(xobjects, "get_object"):
                xobjects = xobjects.get_object()
            if isinstance(xobjects, dict):
                for xname, xref in xobjects.items():
                    xobj = xref.get_object() if hasattr(xref, "get_object") else xref
                    if str(xobj.get("/Subtype", "")) == "/Image":
                        if xobj.get("/ImageMask") or str(xobj.get("/ColorSpace", "")) == "/DeviceGray":
                            continue
                        px_w = int(xobj.get("/Width", 0))
                        px_h = int(xobj.get("/Height", 0))
                        all_non_mask_images.append((str(xname), px_w, px_h))
                        if str(xobj.get("/ColorSpace", "")) == "/DeviceCMYK":
                            cmyk_bg_candidates.append((str(xname), px_w, px_h))

        if embedded_font_names and not unembedded_fonts:
            checks.append(
                PrepressCheckItem(
                    check="embedded_fonts",
                    status="PASS",
                    detail=f"All {len(embedded_font_names)} font(s) embedded: {', '.join(embedded_font_names)}.",
                )
            )
        elif embedded_font_names and unembedded_fonts:
            msg = f"Unembedded font(s) detected: {', '.join(unembedded_fonts)}."
            warnings.append(msg)
            checks.append(PrepressCheckItem(check="embedded_fonts", status="WARN", detail=msg))
        else:
            msg = "No embedded TrueType/Type0 fonts found in PDF resources."
            errors.append(msg)
            checks.append(PrepressCheckItem(check="embedded_fonts", status="FAIL", detail=msg))

        # 9. Raster Image Layer DPI check (300 DPI paper / 150 DPI flex / 300 DPI thumbnails)
        target_images = cmyk_bg_candidates or all_non_mask_images
        if target_images:
            bp_candidate = target.with_name(f"{target.stem}_blueprint.json")
            has_full_bleed_bg = True
            thumb_widths_in: list[float] = []
            if bp_candidate.is_file():
                try:
                    bp_data = json.loads(bp_candidate.read_text(encoding="utf-8"))
                    raster_layers = [l for l in bp_data.get("layers", []) if l.get("type") == "raster_image"]
                    has_full_bleed_bg = any(l.get("layer_name") == "Layer 1 - Raster BG" for l in raster_layers)
                    thumb_widths_in = [
                        float(l.get("width_mm", 0.0)) / 25.4
                        for l in raster_layers
                        if l.get("layer_name") == "Layer 2 - Product Showcase" and float(l.get("width_mm", 0.0)) > 0.0
                    ]
                except Exception:
                    pass

            xname, px_w, px_h = max(target_images, key=lambda item: item[1] * item[2])
            if has_full_bleed_bg:
                bleed_w_in = (bleed_box[2] - bleed_box[0]) / 72.0
                eff_dpi = round(px_w / bleed_w_in) if bleed_w_in > 0 else 0
                min_expected = 100 if trim_w_mm >= 600.0 or trim_h_mm >= 600.0 else 280
                if eff_dpi >= min_expected:
                    checks.append(
                        PrepressCheckItem(
                            check="image_layer_dpi",
                            status="PASS",
                            detail=f"Bottom raster {xname} is {px_w}x{px_h}px (~{eff_dpi} DPI across bleed).",
                        )
                    )
                else:
                    msg = f"Raster image {xname} effective resolution (~{eff_dpi} DPI) is below {min_expected} DPI."
                    warnings.append(msg)
                    checks.append(PrepressCheckItem(check="image_layer_dpi", status="WARN", detail=msg))
            elif thumb_widths_in:
                max_thumb_in = max(thumb_widths_in)
                eff_dpi = round(px_w / max_thumb_in) if max_thumb_in > 0 else 0
                checks.append(
                    PrepressCheckItem(
                        check="image_layer_dpi",
                        status="PASS" if eff_dpi >= 250 else "WARN",
                        detail=f"CMYK showcase image {xname} is {px_w}x{px_h}px (~{eff_dpi} DPI in frame).",
                    )
                )

        passed = len(errors) == 0
        summary = (
            f"PASS: {target.name} ({trim_w_mm:g}x{trim_h_mm:g}mm, {expected_bleed_mm:g}mm bleed, "
            f"TIC max {max_tic_pct:.0f}%, {bt_count} editable text blocks, {len(embedded_font_names)} embedded font(s))."
            if passed
            else f"FAIL: {target.name} has {len(errors)} prepress error(s): {'; '.join(errors)}"
        )

        return PrepressValidationResponse(
            passed=passed,
            filename=target.name,
            page_count=page_count,
            trim_dimensions_mm={"width_mm": trim_w_mm, "height_mm": trim_h_mm},
            bleed_margins_mm=bleed_margins,
            embedded_fonts=embedded_font_names,
            text_object_count=bt_count,
            total_ink_coverage_max_pct=round(max_tic_pct, 1),
            checks=checks,
            warnings=warnings,
            errors=errors,
            summary=summary,
        )
