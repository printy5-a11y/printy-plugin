"""Print-ready template definitions, page size presets, and Pydantic request/response schemas."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class PageSizePreset(str, Enum):
    """Supported standard, Maharashtra regional, and custom print trim dimensions."""

    A4 = "A4"
    A5 = "A5"
    ONE_EIGHTH_DEMY = "1/8 Demy"
    ONE_QUARTER_DEMY = "1/4 Demy"
    VISITING_CARD = "Visiting Card"
    LAGNA_PATRIKA_5X7 = "Lagna Patrika 5x7"
    LAGNA_PATRIKA_6X8 = "Lagna Patrika 6x8"
    TSHIRT_11X14 = "11x14"
    FLEX_BANNER = "Flex Banner"
    CUSTOM = "Custom"


FEET_TO_MM = 304.8

PAGE_SIZE_DIMENSIONS_MM: dict[str, tuple[str, float, float, int]] = {
    "a4": ("A4", 210.0, 297.0, 300),
    "a5": ("A5", 148.0, 210.0, 300),
    "1/8 demy": ("1/8 Demy Pamphlet", 139.7, 215.9, 300),
    "1/8_demy": ("1/8 Demy Pamphlet", 139.7, 215.9, 300),
    "1/8 demy pamphlet": ("1/8 Demy Pamphlet", 139.7, 215.9, 300),
    "one_eighth_demy": ("1/8 Demy Pamphlet", 139.7, 215.9, 300),
    "1_8_demy": ("1/8 Demy Pamphlet", 139.7, 215.9, 300),
    "demy_1_8": ("1/8 Demy Pamphlet", 139.7, 215.9, 300),
    "1/4 demy": ("1/4 Demy Flyer", 215.9, 279.4, 300),
    "1/4_demy": ("1/4 Demy Flyer", 215.9, 279.4, 300),
    "1/4 demy flyer": ("1/4 Demy Flyer", 215.9, 279.4, 300),
    "one_quarter_demy": ("1/4 Demy Flyer", 215.9, 279.4, 300),
    "1_4_demy": ("1/4 Demy Flyer", 215.9, 279.4, 300),
    "demy_1_4": ("1/4 Demy Flyer", 215.9, 279.4, 300),
    "visiting card": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "visiting_card": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "visiting_card_92x54": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "visiting card 92x54": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "92x54": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "visiting_card_93x56": ("Visiting Card (93x56mm)", 93.0, 56.0, 300),
    "visiting card 93x56": ("Visiting Card (93x56mm)", 93.0, 56.0, 300),
    "93x56": ("Visiting Card (93x56mm)", 93.0, 56.0, 300),
    "business_card": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "business card": ("Visiting Card (92x54mm)", 92.0, 54.0, 300),
    "vertical_card": ("Vertical Card (54x92mm)", 54.0, 92.0, 300),
    "vertical card": ("Vertical Card (54x92mm)", 54.0, 92.0, 300),
    "vertical_card_54x92": ("Vertical Card (54x92mm)", 54.0, 92.0, 300),
    "vertical card 54x92": ("Vertical Card (54x92mm)", 54.0, 92.0, 300),
    "54x92": ("Vertical Card (54x92mm)", 54.0, 92.0, 300),
    "vertical_card_56x93": ("Vertical Card (56x93mm)", 56.0, 93.0, 300),
    "vertical card 56x93": ("Vertical Card (56x93mm)", 56.0, 93.0, 300),
    "56x93": ("Vertical Card (56x93mm)", 56.0, 93.0, 300),
    "lagna patrika": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "lagna patrika 5x7": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "lagna_patrika_5x7": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "patrika_5x7": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "patrika 5x7": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "5x7": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "5x7in": ("Lagna Patrika 5x7", 127.0, 177.8, 300),
    "lagna patrika 6x8": ("Lagna Patrika 6x8", 152.4, 203.2, 300),
    "lagna_patrika_6x8": ("Lagna Patrika 6x8", 152.4, 203.2, 300),
    "patrika_6x8": ("Lagna Patrika 6x8", 152.4, 203.2, 300),
    "patrika 6x8": ("Lagna Patrika 6x8", 152.4, 203.2, 300),
    "6x8": ("Lagna Patrika 6x8", 152.4, 203.2, 300),
    "6x8in": ("Lagna Patrika 6x8", 152.4, 203.2, 300),
    "11x14": ("T-Shirt 11x14in", 279.4, 355.6, 300),
    "11x14in": ("T-Shirt 11x14in", 279.4, 355.6, 300),
    "t-shirt 11x14": ("T-Shirt 11x14in", 279.4, 355.6, 300),
    "tshirt 11x14": ("T-Shirt 11x14in", 279.4, 355.6, 300),
    "tshirt_11x14": ("T-Shirt 11x14in", 279.4, 355.6, 300),
    "10x4_ft_flex": ("Flex Banner (10x4ft)", 3048.0, 1219.2, 120),
    "10x4ft": ("Flex Banner (10x4ft)", 3048.0, 1219.2, 120),
    "ig_story_9x16": ("Instagram Story 9:16", 182.88, 325.12, 150),
    "ig_post_4x5": ("Instagram Post 4:5", 182.88, 228.60, 150),
}


def resolve_page_spec(
    size: str,
    custom_width_mm: Optional[float] = None,
    custom_height_mm: Optional[float] = None,
    custom_width_ft: Optional[float] = None,
    custom_height_ft: Optional[float] = None,
    template_name: Optional[str] = None,
) -> tuple[str, float, float, int]:
    """Resolve size input into (canonical_label, width_mm, height_mm, target_raster_dpi)."""
    normalized = (size or "A5").strip().lower()
    is_flex_tpl = (template_name or "").strip().lower() == "flex_banner"

    if normalized in PAGE_SIZE_DIMENSIONS_MM:
        canonical, w, h, dpi = PAGE_SIZE_DIMENSIONS_MM[normalized]
        if is_flex_tpl:
            dpi = 150
        return canonical, w, h, dpi

    if normalized in ("flex banner", "flex_banner", "flex", "flex_custom"):
        if custom_width_ft is not None and custom_height_ft is not None:
            w_mm = round(float(custom_width_ft) * FEET_TO_MM, 2)
            h_mm = round(float(custom_height_ft) * FEET_TO_MM, 2)
            if not (150.0 <= w_mm <= 5000.0 and 150.0 <= h_mm <= 5000.0):
                raise ValueError("Flex banner feet dimensions must convert between 150mm and 5000mm (~16.4 ft max).")
            return f"Flex Banner ({custom_width_ft:g}x{custom_height_ft:g}ft)", w_mm, h_mm, 150
        if custom_width_mm is not None and custom_height_mm is not None:
            return f"Flex Banner ({custom_width_mm:g}x{custom_height_mm:g}mm)", float(custom_width_mm), float(custom_height_mm), 150
        # Default 6x4 ft hoarding if no custom feet specified
        return "Flex Banner (6x4ft)", round(6.0 * FEET_TO_MM, 2), round(4.0 * FEET_TO_MM, 2), 150

    if normalized == "custom":
        if custom_width_ft is not None and custom_height_ft is not None:
            w_mm = round(float(custom_width_ft) * FEET_TO_MM, 2)
            h_mm = round(float(custom_height_ft) * FEET_TO_MM, 2)
            dpi = 150 if (is_flex_tpl or max(w_mm, h_mm) >= 600.0) else 300
            return f"Custom ({custom_width_ft:g}x{custom_height_ft:g}ft)", w_mm, h_mm, dpi
        if custom_width_mm is None or custom_height_mm is None:
            raise ValueError(
                "custom_width_mm/custom_height_mm (or custom_width_ft/custom_height_ft) are required when size is 'Custom'."
            )
        w_mm = float(custom_width_mm)
        h_mm = float(custom_height_mm)
        dpi = 150 if (is_flex_tpl or max(w_mm, h_mm) >= 600.0) else 300
        return "Custom", w_mm, h_mm, dpi

    # Support shorthand like "6x4ft" or "6x4 ft"
    cleaned_ft = normalized.replace("feet", "ft").replace(" ", "")
    if cleaned_ft.endswith("ft") and "x" in cleaned_ft:
        parts = cleaned_ft[:-2].split("x", 1)
        try:
            w_ft, h_ft = float(parts[0]), float(parts[1])
            w_mm = round(w_ft * FEET_TO_MM, 2)
            h_mm = round(h_ft * FEET_TO_MM, 2)
            if 150.0 <= w_mm <= 5000.0 and 150.0 <= h_mm <= 5000.0:
                return f"Flex Banner ({w_ft:g}x{h_ft:g}ft)", w_mm, h_mm, 150
        except ValueError:
            pass

    # Support shorthand like "100x150" or "100x150mm"
    cleaned = normalized.replace("mm", "").replace(" ", "")
    if "x" in cleaned:
        parts = cleaned.split("x", 1)
        try:
            w, h = float(parts[0]), float(parts[1])
            if 20.0 <= w <= 5000.0 and 20.0 <= h <= 5000.0:
                dpi = 150 if (is_flex_tpl or max(w, h) >= 600.0) else 300
                return f"Custom ({w:g}x{h:g}mm)", w, h, dpi
        except ValueError:
            pass

    raise ValueError(
        f"Unsupported page size '{size}'. Use 'A4', 'A5', '1/8 Demy', '1/4 Demy', 'Visiting Card', "
        f"'Lagna Patrika 5x7', 'Lagna Patrika 6x8', '11x14', 'Flex Banner' (or e.g. '6x4ft'), or 'Custom'."
    )


def resolve_page_size_mm(
    size: str,
    custom_width_mm: Optional[float] = None,
    custom_height_mm: Optional[float] = None,
    custom_width_ft: Optional[float] = None,
    custom_height_ft: Optional[float] = None,
) -> tuple[str, float, float]:
    """Backward-compatible wrapper returning (canonical_label, width_mm, height_mm)."""
    label, w, h, _ = resolve_page_spec(
        size=size,
        custom_width_mm=custom_width_mm,
        custom_height_mm=custom_height_mm,
        custom_width_ft=custom_width_ft,
        custom_height_ft=custom_height_ft,
    )
    return label, w, h


class TemplateMetadata(BaseModel):
    """Metadata describing an available print-ready layout template."""

    id: str = Field(..., description="Unique template identifier passed as template_name.")
    name: str = Field(..., description="Human-readable template display name.")
    description: str = Field(..., description="Design style, grid structure, and recommended print use cases.")
    recommended_sizes: list[str] = Field(..., description="Recommended page size presets for this template.")
    default_bg_cmyk: list[float] = Field(..., description="Default background CMYK percentages [C, M, Y, K] (0-100).")
    default_primary_cmyk: list[float] = Field(..., description="Default primary accent CMYK percentages [C, M, Y, K] (0-100).")
    supported_fields: list[str] = Field(..., description="Content fields rendered by this template.")


TEMPLATES: dict[str, TemplateMetadata] = {
    "modern_offer_flyer": TemplateMetadata(
        id="modern_offer_flyer",
        name="Modern Offer Flyer",
        description=(
            "High-impact Swiss retail and promotional flyer featuring a full-bleed header accent band, "
            "bold asymmetric typography, an isolated offer callout pill, structured body copy column, "
            "and a clean hairline-separated footer strip."
        ),
        recommended_sizes=["1/8 Demy", "1/4 Demy", "A5", "A4"],
        default_bg_cmyk=[0.0, 2.0, 5.0, 0.0],
        default_primary_cmyk=[0.0, 88.0, 95.0, 0.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
    "minimal_event_poster": TemplateMetadata(
        id="minimal_event_poster",
        name="Minimal Event Poster",
        description=(
            "Editorial Swiss grid poster with a continuous vertical accent spine, geometric emblem, "
            "monumental headline typography, generous negative space, and an anchored contact footer. "
            "Ideal for exhibitions, workshops, launches, and cultural events."
        ),
        recommended_sizes=["A4", "A5"],
        default_bg_cmyk=[2.0, 2.0, 6.0, 0.0],
        default_primary_cmyk=[92.0, 65.0, 0.0, 15.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
    "business_promo": TemplateMetadata(
        id="business_promo",
        name="Business Promo",
        description=(
            "Executive B2B and service-brand layout with a structured split-panel grid, contrasting brand block, "
            "crisp accent rule, highlighted value-proposition badge, and dedicated contact bar. "
            "Automatically adapts between portrait flyers and landscape cards."
        ),
        recommended_sizes=["A5", "A4", "Visiting Card"],
        default_bg_cmyk=[0.0, 0.0, 0.0, 0.0],
        default_primary_cmyk=[100.0, 72.0, 15.0, 35.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
    "corporate_card": TemplateMetadata(
        id="corporate_card",
        name="Corporate Visiting Card",
        description=(
            "Precision two-zone corporate visiting card and mini-promo layout built around a bold left "
            "brand pillar, sharp typographic hierarchy, and balanced contact block with generous trim safety."
        ),
        recommended_sizes=["Visiting Card", "Custom"],
        default_bg_cmyk=[0.0, 1.0, 3.0, 0.0],
        default_primary_cmyk=[85.0, 45.0, 0.0, 45.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
    "wedding_patrika": TemplateMetadata(
        id="wedding_patrika",
        name="Indian / Marathi Wedding Patrika",
        description=(
            "Symmetric ceremonial wedding invitation (Lagna Patrika) featuring a classic double-rule "
            "mandap border, centered auspicious invocation, couple names, muhurta timing, venue/rituals "
            "hierarchy, and Unicode Devanagari Marathi/Hindi + English TrueType support."
        ),
        recommended_sizes=["Lagna Patrika 5x7", "Lagna Patrika 6x8", "A5", "A4"],
        default_bg_cmyk=[0.0, 3.0, 10.0, 0.0],
        default_primary_cmyk=[15.0, 95.0, 75.0, 25.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
    "tshirt_print_11x14": TemplateMetadata(
        id="tshirt_print_11x14",
        name="Apparel & T-Shirt Print (11x14 in)",
        description=(
            "Bold apparel graphic layout tailored for 11x14 inch (279.4x355.6mm) front/back T-shirt prints "
            "with crisp separated vector crest rules, high-contrast display typography, and optional 300 DPI "
            "bottom-layer artwork."
        ),
        recommended_sizes=["11x14", "Custom"],
        default_bg_cmyk=[0.0, 0.0, 0.0, 95.0],
        default_primary_cmyk=[0.0, 15.0, 95.0, 0.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
    "flex_banner": TemplateMetadata(
        id="flex_banner",
        name="Large-Format Flex Banner",
        description=(
            "Outdoor hoarding and shop-front flex banner layout using a 150 DPI CMYK bottom-layer "
            "raster backdrop, mandatory solid vector contrast scrim, high-distance display typography, "
            "and pure K:100 small print contact details."
        ),
        recommended_sizes=["Flex Banner", "Custom"],
        default_bg_cmyk=[0.0, 2.0, 6.0, 0.0],
        default_primary_cmyk=[0.0, 90.0, 95.0, 0.0],
        supported_fields=[
            "headline",
            "subheadline",
            "offer_text",
            "body_text",
            "contact_info",
            "bg_cmyk",
            "primary_cmyk",
            "bg_image_url",
        ],
    ),
}


class CardArchetypeSpec(BaseModel):
    """Metadata for a single-sided or double-sided commercial business card archetype."""

    id: str
    name: str
    double_sided: bool
    orientation: Literal["landscape", "portrait"]
    description: str
    default_bg_cmyk: list[float]
    default_primary_cmyk: list[float]
    default_font_pairing: str = "card"


CARD_ARCHETYPES: dict[str, CardArchetypeSpec] = {
    "marathi_vyapari_classic": CardArchetypeSpec(
        id="marathi_vyapari_classic",
        name="Marathi Vyapari Classic (Single-Sided)",
        double_sided=False,
        orientation="landscape",
        description=(
            "Local trade & material suppliers card with dual proprietor headers, centered Marathi "
            "headline, up to 3 white-framed rounded product thumbnails, 3-line service summary, "
            "and dark charcoal K=85% bottom address bar."
        ),
        default_bg_cmyk=[0.0, 2.0, 6.0, 0.0],
        default_primary_cmyk=[0.0, 88.0, 90.0, 8.0],
        default_font_pairing="card",
    ),
    "marathi_bold_geometric": CardArchetypeSpec(
        id="marathi_bold_geometric",
        name="Marathi Bold Geometric (Single-Sided)",
        double_sided=False,
        orientation="landscape",
        description=(
            "Service, repair & technical card featuring top accent ribbons, central dark trapezoid "
            "shield, flanking thumbnails, white rounded service pill, and bright yellow/accent bottom address bar."
        ),
        default_bg_cmyk=[0.0, 2.0, 4.0, 0.0],
        default_primary_cmyk=[0.0, 15.0, 95.0, 0.0],
        default_font_pairing="ads",
    ),
    "modern_architectural_split": CardArchetypeSpec(
        id="modern_architectural_split",
        name="Modern Architectural Split (Single-Sided)",
        double_sided=False,
        orientation="landscape",
        description=(
            "Top 58% dark charcoal left brand block separated by an 18-degree diagonal accent stripe "
            "from a right-side showcase photo; bottom 42% crisp white split contact zone with vector icons."
        ),
        default_bg_cmyk=[0.0, 0.0, 0.0, 0.0],
        default_primary_cmyk=[0.0, 80.0, 95.0, 0.0],
        default_font_pairing="clean",
    ),
    "minimal_executive_single": CardArchetypeSpec(
        id="minimal_executive_single",
        name="Minimal Executive Single (Single-Sided)",
        double_sided=False,
        orientation="landscape",
        description=(
            "Swiss-grid minimalist card for doctors, CAs, advocates & consultants with 50%+ active "
            "whitespace, top-left monogram emblem, bold Name + Designation, and clean 3-line contact stack."
        ),
        default_bg_cmyk=[0.0, 1.0, 3.0, 0.0],
        default_primary_cmyk=[92.0, 65.0, 0.0, 20.0],
        default_font_pairing="editorial",
    ),
    "corporate_double_sided": CardArchetypeSpec(
        id="corporate_double_sided",
        name="Corporate Double-Sided (Front + Back)",
        double_sided=True,
        orientation="landscape",
        description=(
            "Clean white base with diagonal corner accents; Page 1 centered wordmark + dark tagline ribbon; "
            "Page 2 Person Name, miniature logo, icon-led contact stack, and 14x14mm Vector QR code."
        ),
        default_bg_cmyk=[0.0, 0.0, 0.0, 0.0],
        default_primary_cmyk=[95.0, 72.0, 12.0, 30.0],
        default_font_pairing="clean",
    ),
    "bilingual_back_grid": CardArchetypeSpec(
        id="bilingual_back_grid",
        name="Bilingual English + Marathi Double-Sided",
        double_sided=True,
        orientation="landscape",
        description=(
            "Page 1 English brand front in 60-30-10 palette; Page 2 Marathi services list, landmark address, "
            "shop hours, and scannable 14x14mm Vector QR code."
        ),
        default_bg_cmyk=[0.0, 2.0, 5.0, 0.0],
        default_primary_cmyk=[80.0, 15.0, 78.0, 25.0],
        default_font_pairing="card",
    ),
    "luxury_dark_gold_foil": CardArchetypeSpec(
        id="luxury_dark_gold_foil",
        name="Luxury Dark & Gold Foil (Front + Back)",
        double_sided=True,
        orientation="landscape",
        description=(
            "Page 1 Matte Rich Black (C:60 M:40 Y:40 K:100) with centered Gold Foil crest & Spot Finish layer; "
            "Page 2 Soft Ivory contact stack, hairline gold divider, and high-contrast Vector QR code."
        ),
        default_bg_cmyk=[60.0, 40.0, 40.0, 100.0],
        default_primary_cmyk=[12.0, 28.0, 68.0, 10.0],
        default_font_pairing="editorial",
    ),
    "vertical_modern_portrait": CardArchetypeSpec(
        id="vertical_modern_portrait",
        name="Vertical Modern Portrait (54x92 / 56x93mm)",
        double_sided=True,
        orientation="portrait",
        description=(
            "Portrait double-sided card: Page 1 bold duotone top 65% brand block + Spot Finish option; "
            "Page 2 Name & Designation, divider rule, contact stack, and bottom-centered Vector QR code."
        ),
        default_bg_cmyk=[0.0, 1.0, 4.0, 0.0],
        default_primary_cmyk=[90.0, 60.0, 0.0, 15.0],
        default_font_pairing="clean",
    ),
}


def _validate_cmyk_list(value: Optional[list[float]], field_name: str) -> Optional[list[float]]:
    """Accept CMYK in either 0.0-1.0 normalized scale or 0-100 percentages; normalize internally to 0-100."""
    if value is None:
        return None
    if len(value) != 4:
        raise ValueError(f"{field_name} must contain exactly 4 values [C, M, Y, K].")
    floats = [float(v) for v in value]
    for fv in floats:
        if fv < 0.0 or fv > 100.0:
            raise ValueError(f"{field_name} values must be between 0.0-1.0 or 0-100 (got {fv}).")
    # If all 4 components are <= 1.0, treat as normalized 0.0-1.0 CMYK scale (Design Bible format)
    if all(fv <= 1.0 for fv in floats):
        return [round(fv * 100.0, 2) for fv in floats]
    return floats


class PatrikaSection(BaseModel):
    """One labelled detail block on a photo-style Lagna Patrika (e.g. स्थळ, हळदी समारंभ, निमंत्रक)."""

    label: str = Field(..., min_length=1, max_length=40, description="Short gold pill label, e.g. 'स्थळ' or 'हळदी समारंभ'.")
    title: Optional[str] = Field(
        default=None,
        max_length=90,
        description="Optional highlighted red title line, e.g. venue name 'श्री सोमेश्वर मंगल कार्यालय'.",
    )
    text: str = Field(default="", max_length=320, description="Detail lines (newline separated).")


class DesignRequest(BaseModel):
    """Structured request payload for generating a print-ready CMYK vector PDF and font bundle."""

    template_name: str = Field(
        default="modern_offer_flyer",
        description=(
            "Layout template ID. Options: 'modern_offer_flyer', 'minimal_event_poster', "
            "'business_promo', 'corporate_card', 'wedding_patrika', 'tshirt_print_11x14', 'flex_banner'."
        ),
        examples=["modern_offer_flyer"],
    )
    size: str = Field(
        default="A5",
        description=(
            "Target trim page size: 'A4', 'A5', '1/8 Demy', '1/4 Demy', 'Visiting Card', "
            "'Lagna Patrika 5x7', 'Lagna Patrika 6x8', '11x14', 'Flex Banner' (or '6x4ft'), or 'Custom'."
        ),
        examples=["A5"],
    )
    custom_width_mm: Optional[float] = Field(
        default=None,
        gt=20.0,
        le=5000.0,
        description="Trim width in millimeters (when size is 'Custom' or 'Flex Banner' in mm).",
        examples=[120.0],
    )
    custom_height_mm: Optional[float] = Field(
        default=None,
        gt=20.0,
        le=5000.0,
        description="Trim height in millimeters (when size is 'Custom' or 'Flex Banner' in mm).",
        examples=[180.0],
    )
    custom_width_ft: Optional[float] = Field(
        default=None,
        ge=0.5,
        le=16.0,
        description="Optional trim width in feet for large-format Flex Banners (1 ft = 304.8 mm; 150 DPI raster layer).",
        examples=[6.0],
    )
    custom_height_ft: Optional[float] = Field(
        default=None,
        ge=0.5,
        le=16.0,
        description="Optional trim height in feet for large-format Flex Banners (1 ft = 304.8 mm; 150 DPI raster layer).",
        examples=[4.0],
    )
    bleed_mm: float = Field(
        default=3.0,
        ge=0.0,
        le=60.0,
        description="Print bleed margin in mm on all four sides (3.0 mm for paper/cards, 25.4-50.8 mm for flex).",
        examples=[3.0],
    )
    font_pairing: str = Field(
        default="auto",
        description=(
            "Design Bible Marathi+English font pairing: 'auto' (template default), 'clean' (Mukta+Inter), "
            "'ads' (Khand+Montserrat), 'editorial' (NotoSansDevanagari+Poppins), "
            "'wedding' (YatraOne+Mukta), or 'card' (Hind+Poppins)."
        ),
        examples=["auto"],
    )
    headline: str = Field(
        ...,
        min_length=1,
        max_length=240,
        description="Primary display headline (supports English and Unicode Devanagari Marathi/Hindi).",
        examples=["GRAND DIWALI MEGA SALE"],
    )
    subheadline: str = Field(
        default="",
        max_length=300,
        description="Secondary supporting tagline placed below or alongside the headline.",
        examples=["Handcrafted Festive Collections & Studio Exclusives"],
    )
    offer_text: str = Field(
        default="",
        max_length=160,
        description="Short high-contrast badge, discount callout, or event date/tag pill.",
        examples=["FLAT 40% OFF • LIMITED TIME"],
    )
    body_text: str = Field(
        default="",
        max_length=1200,
        description="Supporting paragraph or multi-line details rendered as one unified editable text block.",
        examples=[
            "Visit our flagship showroom for bespoke ethnic wear, artisan home decor, and custom gift hampers."
        ],
    )
    contact_info: str = Field(
        default="",
        max_length=400,
        description="Footer contact strip (address, phone, website, social handle).",
        examples=["+91 98765 43210  |  FC Road, Pune  |  www.atelierstudio.in"],
    )
    bg_cmyk: Optional[list[float]] = Field(
        default=None,
        description="Background CMYK [C, M, Y, K] in 0.0-1.0 (or 0-100%). Uses template default if omitted.",
        examples=[[0.0, 0.02, 0.06, 0.0]],
    )
    primary_cmyk: Optional[list[float]] = Field(
        default=None,
        description="Primary brand/accent CMYK [C, M, Y, K] in 0.0-1.0 (or 0-100%). Uses template default if omitted.",
        examples=[[0.0, 0.88, 0.95, 0.0]],
    )
    bg_image_url: Optional[str] = Field(
        default=None,
        description=(
            "Optional HTTP/HTTPS URL or local file path for a background image. "
            "Converted to 300 DPI CMYK (150 DPI for flex) and placed strictly on Layer 1 scaled to the bleed area."
        ),
        examples=[None],
    )
    subject_photo_path: Optional[str] = Field(
        default=None,
        description=(
            "Optional local file path or URL to a transparent PNG subject cutout (or raw portrait photo) "
            "placed untouched on Layer 2 for 5-Layer Zero-Drift Print Compositing."
        ),
        examples=[None],
    )
    subject_position: Literal["center", "left", "right", "bottom-center"] = Field(
        default="bottom-center",
        description="Anchor zone for the subject cutout: 'bottom-center', 'left', 'right', or 'center'.",
    )
    text_zone: Literal["auto", "top", "bottom", "left", "right"] = Field(
        default="auto",
        description=(
            "Placement zone for vector scrims and typography. 'auto' locks text strictly away from "
            "subject_position (Face-Clearance Collision Avoidance)."
        ),
    )
    auto_remove_bg: bool = Field(
        default=False,
        description=(
            "If True and rembg is installed, automatically removes the background from a non-transparent "
            "subject_photo_path. Falls back gracefully with a warning if rembg is unavailable."
        ),
    )
    subject_bottom_feather: bool = Field(
        default=True,
        description=(
            "When True, applies a smooth Pillow alpha-channel gradient fade on only the bottom 18% "
            "of the subject cutout so the waist/torso blends smoothly without touching the face."
        ),
    )
    export_mode: Literal["editable", "print"] = Field(
        default="editable",
        description="Export mode: 'editable' (native vector text + .ttf font bundle) or 'print'.",
    )
    enable_vision_qa: bool = Field(
        default=True,
        description="Run Module 1 Vision AI / Offline Pillow QA self-critique and auto-fix loop after rendering.",
    )
    max_qa_retries: int = Field(
        default=2,
        ge=0,
        le=5,
        description="Maximum auto-correction retries when Vision QA flags layout or contrast defects.",
    )
    auto_generate_bg: bool = Field(
        default=False,
        description=(
            "When True and bg_image_url is omitted, generates a clean, text-free 300 DPI studio background "
            "via Gemini Imagen or offline Pillow gradient+paper-grain."
        ),
    )
    bg_prompt: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Optional background scene prompt used when auto_generate_bg=True.",
    )
    font_scale_factor: float = Field(
        default=1.0,
        ge=0.5,
        le=2.0,
        description="Proportional typography scale factor (used by batch auto-resizer & Vision QA shrink).",
    )
    scrim_opacity: float = Field(
        default=0.85,
        ge=0.2,
        le=1.0,
        description="Opacity (0.2-1.0) applied to Layer 3 vector contrast scrims.",
    )
    line_height_boost: float = Field(
        default=0.0,
        ge=0.0,
        le=0.5,
        description="Additional line-height multiplier offset applied by Vision QA auto-fix.",
    )
    safe_margin_mm: Optional[float] = Field(
        default=None,
        ge=2.0,
        le=60.0,
        description="Optional explicit inner safe margin in mm (defaults to 5mm paper, 25.4mm flex, 8mm social).",
    )
    card_archetype: Optional[str] = Field(
        default=None,
        description=(
            "Optional business card archetype: 'marathi_vyapari_classic', 'marathi_bold_geometric', "
            "'modern_architectural_split', 'minimal_executive_single', 'corporate_double_sided', "
            "'bilingual_back_grid', 'luxury_dark_gold_foil', or 'vertical_modern_portrait'."
        ),
    )
    double_sided: Optional[bool] = Field(
        default=None,
        description="Render 2-page Front+Back PDF when True (auto-inferred from card_archetype if None).",
    )
    proprietor_1: Optional[str] = Field(default=None, max_length=140, description="Top-left proprietor header (e.g. 'प्रो. प्रा. आकाश दोरगे | मो. 9146402966').")
    proprietor_2: Optional[str] = Field(default=None, max_length=140, description="Optional top-right second proprietor header.")
    person_name: Optional[str] = Field(default=None, max_length=120, description="Cardholder full name.")
    designation: Optional[str] = Field(default=None, max_length=140, description="Cardholder role/title.")
    email: Optional[str] = Field(default=None, max_length=160, description="Business email address.")
    website: Optional[str] = Field(default=None, max_length=200, description="Website URL.")
    business_hours: Optional[str] = Field(default=None, max_length=180, description="Shop or clinic operating hours.")
    services_list: Optional[list[str]] = Field(default=None, max_length=25, description="List of service bullet points (used on bilingual_back_grid).")
    product_thumbnails: Optional[list[str]] = Field(default=None, max_length=3, description="Up to 3 uploaded asset names or public HTTP(S) URLs for rounded white-framed thumbnails.")
    showcase_photo_path: Optional[str] = Field(default=None, max_length=512, description="Optional uploaded asset name or public HTTP(S) URL for architectural split or trade cards.")
    qr_data: Optional[str] = Field(default=None, max_length=1024, description="URL/WhatsApp/vCard string rendered as a native 100% K Vector QR Code.")
    finish_type: Literal["none", "matte_lamination", "velvet_touch", "spot_uv", "gold_foil", "rounded_corners_5mm"] = Field(
        default="none",
        description="Specialty press finish; 'spot_uv' and 'gold_foil' emit a dedicated 'Layer - Spot Finish' in blueprint JSON.",
    )
    patrika_style: Literal["classic", "photo"] = Field(
        default="classic",
        description=(
            "wedding_patrika only. 'classic' = symmetric bordered card. 'photo' = traditional photo patrika: "
            "hanging corner pennants, bride (left) / groom (right) name columns with family details, a maroon "
            "'शुभविवाह' badge (headline) with ribbon (subheadline), invitation note (body_text), labelled "
            "patrika_sections and the couple photo (subject_photo_path) at bottom-right."
        ),
    )
    patrika_theme: Literal["haldi_watercolor", "peach_classic", "royal_maroon", "cinematic_mandap"] = Field(
        default="haldi_watercolor",
        description=(
            "Photo patrika theme preset: 'haldi_watercolor' (yellow watercolour, saffron pennants, white name panel, "
            "maroon cloud badge, gold pill labels), 'peach_classic' (peach paper, cream temple-arch frame, green "
            "details, maroon ribbon labels, ornamental bottom border), 'royal_maroon' (maroon top band with gold "
            "drapes and cream names, cream scalloped arch below, maroon ribbon labels), or 'cinematic_mandap' "
            "(dark emerald-bronze temple mandap backdrop, center-top hero couple, stacked 3D gold names + details, "
            "maroon scroll plaque, scalloped cream lower panel with tutari players)."
        ),
    )
    frame_style: Optional[Literal["panel", "arch", "scallop"]] = Field(
        default=None, description="Photo patrika: override the theme's frame ('panel', 'arch' or 'scallop')."
    )
    label_style: Optional[Literal["gold_pill", "maroon_ribbon"]] = Field(
        default=None, description="Photo patrika: override the theme's section label style."
    )
    photo_position: Literal["right", "left"] = Field(
        default="right", description="Photo patrika: side of the bottom zone used by the couple photo."
    )
    name_order: Literal["bride_first", "groom_first"] = Field(
        default="bride_first", description="Photo patrika: 'bride_first' puts the bride on the left column."
    )
    muhurta_text: Optional[str] = Field(
        default=None,
        max_length=160,
        description="Photo patrika: prominent wedding date + muhurta line under the badge (newline allowed).",
    )
    bride_prefix: str = Field(default="चि.सौ.कां.", max_length=30, description="Photo patrika: bride honorific prefix.")
    bride_name: Optional[str] = Field(default=None, max_length=40, description="Photo patrika: bride's first name.")
    bride_details: Optional[str] = Field(
        default=None, max_length=300, description="Photo patrika: bride's parents / village lines (newline separated)."
    )
    groom_prefix: str = Field(default="चि.", max_length=30, description="Photo patrika: groom honorific prefix.")
    groom_name: Optional[str] = Field(default=None, max_length=40, description="Photo patrika: groom's first name.")
    groom_details: Optional[str] = Field(
        default=None, max_length=300, description="Photo patrika: groom's parents / village lines (newline separated)."
    )
    badge_top_text: str = Field(default="यांचा", max_length=30, description="Photo patrika: small line above the badge headline.")
    patrika_sections: Optional[list[PatrikaSection]] = Field(
        default=None,
        max_length=5,
        description="Photo patrika: up to 5 labelled blocks (स्थळ, शुभमुहूर्त, हळदी समारंभ, निमंत्रक ...).",
    )
    corner_left_text: str = Field(
        default="शुभ\nविवाह\nनिमंत्रण", max_length=60, description="Photo patrika: text on the top-left hanging pennant."
    )
    corner_quote: Optional[str] = Field(
        default=None, max_length=160, description="Photo patrika: optional short verse on a top-right pennant."
    )
    header_art_path: Optional[str] = Field(
        default=None,
        max_length=512,
        description=(
            "Photo patrika: optional built-in preset (e.g. 'patrika:ganesh_gold'), uploaded asset name, or public "
            "HTTP(S) URL of header artwork (transparent PNG) shown above the names. Defaults to bundled "
            "ganesh_gold.png when use_patrika_elements=True."
        ),
    )
    use_patrika_elements: bool = Field(
        default=True,
        description=(
            "wedding_patrika: when True, decorates classic and photo invitations with the bundled original "
            "300 DPI transparent PNG elements from assets/patrika/ (Ganesh, marigold garlands, banana leaves, "
            "floral corners, lotus, chaughada/shehnai, tutari, peacock). Set False for pure vector minimalism."
        ),
    )
    filename_prefix: Optional[str] = Field(
        default=None,
        max_length=60,
        description="Optional clean prefix for generated PDF and ZIP filenames.",
        examples=["diwali_flyer"],
    )

    @field_validator("template_name")
    @classmethod
    def validate_template_name(cls, v: str) -> str:
        key = v.strip().lower()
        if key in TEMPLATES or key in CARD_ARCHETYPES:
            return key
        available = ", ".join(list(TEMPLATES.keys()) + list(CARD_ARCHETYPES.keys()))
        raise ValueError(f"Unknown template_name '{v}'. Available templates: {available}.")

    @field_validator("card_archetype")
    @classmethod
    def validate_card_archetype(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        key = v.strip().lower()
        if key not in CARD_ARCHETYPES:
            available = ", ".join(CARD_ARCHETYPES.keys())
            raise ValueError(f"Unknown card_archetype '{v}'. Available card archetypes: {available}.")
        return key

    @model_validator(mode="after")
    def sync_card_archetype_defaults(self) -> "DesignRequest":
        if self.card_archetype is None and self.template_name in CARD_ARCHETYPES:
            self.card_archetype = self.template_name
            self.template_name = "corporate_card"
        if self.card_archetype and self.double_sided is None:
            self.double_sided = CARD_ARCHETYPES[self.card_archetype].double_sided
        resolve_page_spec(
            self.size,
            self.custom_width_mm,
            self.custom_height_mm,
            self.custom_width_ft,
            self.custom_height_ft,
            self.template_name,
        )
        return self

    @field_validator("bg_cmyk")
    @classmethod
    def validate_bg_cmyk(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        return _validate_cmyk_list(v, "bg_cmyk")

    @field_validator("primary_cmyk")
    @classmethod
    def validate_primary_cmyk(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        return _validate_cmyk_list(v, "primary_cmyk")


class DesignGenerationResponse(BaseModel):
    """Response returned after generating a print-ready PDF and editable font ZIP bundle."""

    status: str = Field(default="success", description="Generation status.")
    template_name: str = Field(..., description="Template used to render the design.")
    size_label: str = Field(..., description="Resolved page size label.")
    trim_dimensions_mm: dict[str, float] = Field(..., description="Trim width and height in millimeters.")
    bleed_mm: float = Field(..., description="Bleed margin applied on all four sides in millimeters.")
    pdf_filename: str = Field(..., description="Generated print-ready CMYK vector PDF filename.")
    zip_filename: str = Field(..., description="Generated ZIP bundle filename containing PDF + TTF fonts.")
    pdf_download_url: str = Field(..., description="Relative or absolute URL to download the standalone PDF.")
    zip_download_url: str = Field(..., description="Relative or absolute URL to download the PDF + Fonts ZIP bundle.")
    fonts_used: list[str] = Field(..., description="Exact TrueType (.ttf) font filenames embedded and bundled.")
    background_image_applied: bool = Field(..., description="Whether an optional CMYK raster background layer was embedded.")
    background_dpi: int = Field(default=300, description="Target CMYK raster DPI standard applied (300 for paper, 150 for flex).")
    subject_layer_applied: bool = Field(default=False, description="Whether a Layer 2 zero-drift subject cutout was composited.")
    resolved_text_zone: Optional[str] = Field(default=None, description="Resolved face-clearance text zone when subject compositing is active.")
    design_id: str = Field(default="", description="Unique 8-char design identifier matching sidecar filenames.")
    blueprint_filename: Optional[str] = Field(default=None, description="Generated structured blueprint JSON sidecar filename.")
    blueprint_url: Optional[str] = Field(default=None, description="Download URL for the blueprint JSON sidecar.")
    preview_filename: Optional[str] = Field(default=None, description="Generated 150 DPI PNG preview filename.")
    preview_url: Optional[str] = Field(default=None, description="Download URL for the 150 DPI PNG preview.")
    vision_qa_report: Optional[dict[str, Any]] = Field(default=None, description="Module 1 Vision QA report summary.")
    face_detection_report: Optional[dict[str, Any]] = Field(default=None, description="Module 2 OpenCV face detection & exclusion-zone summary.")
    page_count: int = Field(default=1, description="Number of pages in the PDF (1 = single-sided, 2 = double-sided Front+Back).")
    double_sided: bool = Field(default=False, description="Whether double-sided Front + Back output was generated.")
    card_archetype: Optional[str] = Field(default=None, description="Business card archetype used, if applicable.")
    finish_type: str = Field(default="none", description="Specialty press finish applied/recorded in blueprint.")
    notes: str = Field(..., description="Prepress verification summary for CorelDRAW / Adobe Illustrator.")


class TemplateListResponse(BaseModel):
    """Response payload for GET /templates."""

    templates: list[TemplateMetadata] = Field(..., description="Available designer-grade print templates.")
    card_archetypes: list[CardArchetypeSpec] = Field(default_factory=list, description="Available 8 single-sided and double-sided business card archetypes.")
    supported_sizes: list[dict[str, Any]] = Field(..., description="Supported standard and custom page size specs.")


class PrepressValidationRequest(BaseModel):
    """Request payload for auditing a generated PDF against print-ready CMYK prepress standards."""

    filename: str = Field(
        ...,
        description="PDF filename inside output/ (e.g. 'sample_a5_flyer_0331796b.pdf') or absolute path to inspect.",
        examples=["sample_a5_flyer_0331796b.pdf"],
    )
    expected_bleed_mm: float = Field(
        default=3.0,
        ge=0.0,
        le=60.0,
        description="Expected bleed margin in millimeters on all four sides (default 3.0 mm).",
        examples=[3.0],
    )
    expected_width_mm: Optional[float] = Field(
        default=None,
        gt=10.0,
        description="Optional expected trim width in mm to verify against PDF TrimBox.",
        examples=[148.0],
    )
    expected_height_mm: Optional[float] = Field(
        default=None,
        gt=10.0,
        description="Optional expected trim height in mm to verify against PDF TrimBox.",
        examples=[210.0],
    )


class PrepressCheckItem(BaseModel):
    """Individual prepress inspection check result."""

    check: str = Field(..., description="Check identifier.")
    status: str = Field(..., description="Result status: 'PASS', 'WARN', or 'FAIL'.")
    detail: str = Field(..., description="Human-readable diagnostic detail.")


class PrepressValidationResponse(BaseModel):
    """Full prepress audit report for CorelDRAW / Adobe Illustrator print readiness."""

    passed: bool = Field(..., description="True when all critical prepress checks pass without errors.")
    filename: str = Field(..., description="Audited PDF filename.")
    page_count: int = Field(..., description="Number of pages in the PDF.")
    trim_dimensions_mm: dict[str, float] = Field(..., description="Measured TrimBox width and height in mm.")
    bleed_margins_mm: dict[str, float] = Field(..., description="Measured bleed margin on left/right/top/bottom in mm.")
    embedded_fonts: list[str] = Field(..., description="Font resource names detected and embedded in the PDF.")
    text_object_count: int = Field(..., description="Count of unified native PDF vector text objects (BT..ET).")
    total_ink_coverage_max_pct: float = Field(default=0.0, description="Peak Total Ink Coverage ((C+M+Y+K)*100) found in PDF stream.")
    checks: list[PrepressCheckItem] = Field(..., description="Detailed list of individual prepress audit checks.")
    warnings: list[str] = Field(default_factory=list, description="Non-fatal prepress warnings.")
    errors: list[str] = Field(default_factory=list, description="Fatal prepress errors requiring regeneration.")
    summary: str = Field(..., description="Concise prepress sign-off summary.")


class FaceDriftAssessmentRequest(BaseModel):
    """Input parameters for quantifying facial identity drift risk (0-10 rubric)."""

    subject_count: int = Field(
        default=1,
        ge=1,
        le=50,
        description="Number of people/faces in the reference photo (1 = single, 2 = couple, 3+ = group).",
    )
    background_change: bool = Field(
        default=True,
        description="Whether the poster changes the background scene (+1 drift point).",
    )
    lighting_change: bool = Field(
        default=False,
        description="Whether lighting direction or Kelvin color temperature shifts (+2 drift points).",
    )
    outfit_change: bool = Field(
        default=False,
        description="Whether subject attire/costume is changed (+3 drift points).",
    )
    pose_or_expression_change: bool = Field(
        default=False,
        description="Whether head angle, gaze, or facial expression changes (+3 drift points).",
    )


class FaceDriftAssessmentResponse(BaseModel):
    """Quantitative drift risk score and zero-drift workflow recommendation."""

    drift_score: int = Field(..., ge=0, le=10, description="Total drift risk score on the 0-10 rubric.")
    risk_level: Literal["Low", "Medium", "High"] = Field(..., description="Risk tier: Low (0-2), Medium (3-5), High (6-10).")
    recommended_workflow: str = Field(..., description="Recommended identity preservation workflow.")
    use_zero_drift_cutout: bool = Field(..., description="True when 5-Layer Zero-Drift Cutout compositing should be used.")
    warnings: list[str] = Field(default_factory=list, description="Specific drift risk warnings.")
