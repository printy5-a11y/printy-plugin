"""FastMCP Server exposing the AI Print-Ready Design Plugin to Claude, Cursor, and Antigravity."""

from __future__ import annotations

import argparse
import os
from typing import Any, Literal, Optional

from fastmcp import FastMCP
from pydantic import Field

from batch_engine import (
    DEFAULT_CAMPAIGN_SIZES,
    generate_multi_size_campaign as _run_multi_size_campaign,
    generate_vdp_batch as _run_vdp_batch,
)
from bridge.coreldraw_bridge import reconstruct_cdr_from_blueprint
from config import OUTPUT_DIR, UPLOADS_DIR, configure_logging, get_config
from engine import assess_face_drift_risk, get_engine
from security import _STRICT_REMOTE_IO, resolve_safe_path, validate_safe_filename
from templates import CARD_ARCHETYPES, TEMPLATES, DesignRequest

configure_logging()

mcp = FastMCP(
    name="ai-print-ready-design-plugin",
    instructions=(
        "Use list_print_templates to inspect available designer-grade CMYK layout templates and business card archetypes, "
        "generate_print_design to create a 100% editable CMYK vector PDF (with bleed, 100% K crop marks, and bundled "
        "TrueType fonts) ready for CorelDRAW and Adobe Illustrator, and validate_prepress to audit any generated PDF "
        "inside output/ before printing."
    ),
)


@mcp.tool(
    name="list_print_templates",
    description="List available print-ready CMYK vector templates, 8 business card archetypes, default palettes, and supported page sizes.",
)
def list_print_templates() -> dict[str, Any]:
    """Return available templates and supported print dimensions."""
    return {
        "templates": [meta.model_dump() for meta in TEMPLATES.values()],
        "card_archetypes": [spec.model_dump() for spec in CARD_ARCHETYPES.values()],
        "supported_sizes": [
            "A4 (210x297mm)",
            "A5 (148x210mm)",
            "1/8 Demy (139.7x215.9mm / 5.5x8.5in)",
            "1/4 Demy (215.9x279.4mm / 8.5x11in)",
            "Visiting Card / Visiting Card 92x54 (92x54mm, 5mm safe margin)",
            "Visiting Card 93x56 (93x56mm, 5mm safe margin)",
            "Vertical Card 54x92 (54x92mm, 5mm safe margin)",
            "Vertical Card 56x93 (56x93mm, 5mm safe margin)",
            "Lagna Patrika 5x7 (127x177.8mm)",
            "Lagna Patrika 6x8 (152.4x203.2mm)",
            "11x14 (279.4x355.6mm T-Shirt)",
            "Flex Banner (custom feet e.g. '6x4ft' at 150 DPI)",
            "Custom",
        ],
    }


@mcp.tool(
    name="generate_print_design",
    description=(
        "Generate a print-ready, 100% editable CMYK vector PDF (zero text fragmentation) and a ZIP bundle "
        "containing the PDF plus all embedded TrueType (.ttf) fonts for CorelDRAW and Adobe Illustrator. "
        "Supports English and Unicode Devanagari (Marathi/Hindi)."
    ),
)
def generate_print_design(
    headline: str = Field(..., description="Primary display headline (English or Marathi/Hindi Unicode)."),
    template_name: str = Field(
        default="modern_offer_flyer",
        description=(
            "Template ID: 'modern_offer_flyer', 'minimal_event_poster', 'business_promo', "
            "'corporate_card', 'wedding_patrika', 'tshirt_print_11x14', 'flex_banner', OR one of the "
            "8 Business Card archetype IDs (e.g. 'marathi_vyapari_classic', 'bilingual_back_grid', 'vertical_modern_portrait')."
        ),
    ),
    size: str = Field(
        default="A5",
        description=(
            "Page trim size: 'A4', 'A5', '1/8 Demy', '1/4 Demy', 'Visiting Card' (92x54mm), "
            "'Visiting Card 93x56', 'Vertical Card 54x92', 'Vertical Card 56x93', "
            "'Lagna Patrika 5x7', 'Lagna Patrika 6x8', '11x14', 'Flex Banner' (or '6x4ft'), or 'Custom'."
        ),
    ),
    custom_width_mm: Optional[float] = Field(
        default=None,
        description="Trim width in mm (if size='Custom' or 'Flex Banner' in mm).",
    ),
    custom_height_mm: Optional[float] = Field(
        default=None,
        description="Trim height in mm (if size='Custom' or 'Flex Banner' in mm).",
    ),
    custom_width_ft: Optional[float] = Field(
        default=None,
        description="Optional trim width in feet for Flex Banners (1 ft = 304.8 mm; 150 DPI).",
    ),
    custom_height_ft: Optional[float] = Field(
        default=None,
        description="Optional trim height in feet for Flex Banners (1 ft = 304.8 mm; 150 DPI).",
    ),
    bleed_mm: float = Field(
        default=3.0,
        description="Bleed margin in mm on all four sides (3.0 for paper/cards, 25.4-50.8 for flex).",
    ),
    font_pairing: str = Field(
        default="auto",
        description=(
            "Design Bible font pairing: 'auto', 'clean' (Mukta+Inter), 'ads' (Khand+Montserrat), "
            "'editorial' (NotoSansDevanagari+Poppins), 'wedding' (YatraOne+Mukta), or 'card' (Hind+Poppins)."
        ),
    ),
    subheadline: str = Field(default="", description="Secondary tagline below or beside the headline."),
    offer_text: str = Field(default="", description="Short badge/callout or date tag (e.g. 'FLAT 40% OFF')."),
    body_text: str = Field(default="", description="Main body copy rendered as a single editable text block."),
    contact_info: str = Field(default="", description="Footer contact strip (phone, address, website)."),
    bg_cmyk: Optional[list[float]] = Field(
        default=None,
        description="Background CMYK [C, M, Y, K] in 0.0-1.0 (or 0-100%).",
    ),
    primary_cmyk: Optional[list[float]] = Field(
        default=None,
        description="Primary brand accent CMYK [C, M, Y, K] in 0.0-1.0 (or 0-100%).",
    ),
    bg_image_url: Optional[str] = Field(
        default=None,
        description="Optional HTTP/HTTPS URL or local path for a 300 DPI CMYK bottom-layer background image.",
    ),
    subject_photo_path: Optional[str] = Field(
        default=None,
        description=(
            "Optional local path or URL to a transparent PNG subject cutout (or raw portrait photo) "
            "for 5-Layer Zero-Drift Print Compositing."
        ),
    ),
    subject_position: Literal["center", "left", "right", "bottom-center"] = Field(
        default="bottom-center",
        description="Anchor position for the subject cutout: 'bottom-center', 'left', 'right', or 'center'.",
    ),
    text_zone: Literal["auto", "top", "bottom", "left", "right"] = Field(
        default="auto",
        description="Placement zone for vector scrims and text ('auto' locks text away from subject_position).",
    ),
    auto_remove_bg: bool = Field(
        default=False,
        description="If True and rembg is installed, removes background from non-transparent subject photos.",
    ),
    subject_bottom_feather: bool = Field(
        default=True,
        description="Apply smooth alpha fade on bottom 18% of subject cutout (upper face remains 100% untouched).",
    ),
    export_mode: Literal["editable", "print"] = Field(
        default="editable",
        description="Export mode: 'editable' (native vector text + .ttf font bundle) or 'print'.",
    ),
    enable_vision_qa: bool = Field(
        default=True,
        description="Run Module 1 Vision QA / Offline Pillow self-critique & auto-fix loop.",
    ),
    auto_generate_bg: bool = Field(
        default=False,
        description="Auto-generate a clean 300 DPI studio background when bg_image_url is omitted.",
    ),
    bg_prompt: Optional[str] = Field(
        default=None,
        description="Optional prompt for auto-generating Layer 1 background when auto_generate_bg=True.",
    ),
    card_archetype: Optional[str] = Field(
        default=None,
        description=(
            "Optional 1 of 8 Business Card archetypes: 'marathi_vyapari_classic', 'marathi_bold_geometric', "
            "'modern_architectural_split', 'minimal_executive_single', 'corporate_double_sided', "
            "'bilingual_back_grid', 'luxury_dark_gold_foil', or 'vertical_modern_portrait'."
        ),
    ),
    double_sided: Optional[bool] = Field(
        default=None,
        description="If True, renders a 2-page Front+Back press PDF (defaults per card_archetype when None).",
    ),
    proprietor_1: str = Field(default="", description="Optional primary proprietor name (e.g. 'प्रो. प्रा. राजेश पाटील')."),
    proprietor_2: str = Field(default="", description="Optional co-proprietor name."),
    person_name: str = Field(default="", description="Cardholder person name."),
    designation: str = Field(default="", description="Role / job title."),
    email: str = Field(default="", description="Business email address."),
    website: str = Field(default="", description="Business website URL."),
    business_hours: str = Field(default="", description="Operating hours (English or Marathi)."),
    services_list: Optional[list[str]] = Field(
        default=None,
        description="Structured list of services/products rendered on card Front/Back grids.",
    ),
    product_thumbnails: Optional[list[str]] = Field(
        default=None,
        description="Up to 3 local/URL product image paths rendered in rounded white frames.",
    ),
    showcase_photo_path: Optional[str] = Field(
        default=None,
        description="Single portrait/product showcase image for architectural split or vertical cards.",
    ),
    qr_data: Optional[str] = Field(
        default=None,
        description="URL, vCard text, or UPI string rendered as a 100% vector CMYK QR code (100% K).",
    ),
    finish_type: Literal[
        "none",
        "matte_lamination",
        "velvet_touch",
        "spot_uv",
        "gold_foil",
        "rounded_corners_5mm",
    ] = Field(
        default="none",
        description="Specialty press finish (emits 'Layer - Spot Finish' in blueprint for 'spot_uv'/'gold_foil').",
    ),
    patrika_style: Literal["classic", "photo"] = Field(
        default="classic",
        description=(
            "wedding_patrika only: 'classic' symmetric bordered card, or 'photo' traditional Marathi photo patrika "
            "(corner pennants, bride/groom name columns, maroon 'शुभविवाह' badge = headline with ribbon = "
            "subheadline, invitation note = body_text, labelled patrika_sections, couple photo = subject_photo_path)."
        ),
    ),
    patrika_theme: Literal["haldi_watercolor", "peach_classic", "royal_maroon", "cinematic_mandap"] = Field(
        default="haldi_watercolor",
        description=(
            "Photo patrika theme: 'haldi_watercolor' (yellow wash, pennants, cloud badge), 'peach_classic' "
            "(peach paper, temple-arch frame, green details, maroon ribbon labels), 'royal_maroon' (maroon band "
            "with gold drapes, cream scalloped arch), or 'cinematic_mandap' (dark emerald temple mandap, center-top "
            "couple, stacked 3D gold names, scroll plaque, scalloped cream panel with tutari players)."
        ),
    ),
    frame_style: Optional[Literal["panel", "arch", "scallop"]] = Field(
        default=None, description="Photo patrika: override the theme frame."
    ),
    label_style: Optional[Literal["gold_pill", "maroon_ribbon"]] = Field(
        default=None, description="Photo patrika: override the theme section-label style."
    ),
    photo_position: Literal["right", "left"] = Field(default="right", description="Photo patrika: couple photo side."),
    name_order: Literal["bride_first", "groom_first"] = Field(
        default="bride_first", description="Photo patrika: 'groom_first' puts the groom in the left column."
    ),
    muhurta_text: Optional[str] = Field(
        default=None, description="Photo patrika: prominent date + muhurta line under the badge."
    ),
    bride_prefix: str = Field(default="चि.सौ.कां.", description="Photo patrika: bride honorific prefix."),
    bride_name: Optional[str] = Field(default=None, description="Photo patrika: bride's first name (e.g. 'मीरा')."),
    bride_details: Optional[str] = Field(
        default=None, description="Photo patrika: bride's parents / village lines, newline separated."
    ),
    groom_prefix: str = Field(default="चि.", description="Photo patrika: groom honorific prefix."),
    groom_name: Optional[str] = Field(default=None, description="Photo patrika: groom's first name (e.g. 'आदित्य')."),
    groom_details: Optional[str] = Field(
        default=None, description="Photo patrika: groom's parents / village lines, newline separated."
    ),
    badge_top_text: str = Field(default="यांचा", description="Photo patrika: small line above the badge headline."),
    patrika_sections: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description=(
            "Photo patrika: up to 5 blocks [{label, title?, text}], e.g. "
            "[{'label': 'स्थळ', 'title': 'श्री सोमेश्वर मंगल कार्यालय', 'text': 'खटव, ता. मिरज'}, "
            "{'label': 'हळदी समारंभ', 'text': 'गुरुवार, दि. ३ डिसेंबर, सकाळी ९:३० वा.'}, "
            "{'label': 'निमंत्रक', 'title': 'समस्त गायकवाड परिवार'}]."
        ),
    ),
    corner_left_text: str = Field(default="शुभ\nविवाह\nनिमंत्रण", description="Photo patrika: top-left pennant text."),
    corner_quote: Optional[str] = Field(default=None, description="Photo patrika: optional short verse on a top-right pennant."),
    header_art_path: Optional[str] = Field(
        default=None,
        description="Photo patrika: built-in preset ('patrika:ganesh_gold'), uploaded asset name, or HTTP(S) URL of header art.",
    ),
    use_patrika_elements: bool = Field(
        default=True,
        description="wedding_patrika: include bundled original 300 DPI transparent PNG elements from assets/patrika/.",
    ),
    filename_prefix: Optional[str] = Field(
        default=None,
        description="Optional custom filename prefix for output files.",
    ),
) -> dict[str, Any]:
    """Generate a print-ready CMYK vector PDF and ZIP font bundle."""
    req = DesignRequest(
        template_name=template_name,
        size=size,
        custom_width_mm=custom_width_mm,
        custom_height_mm=custom_height_mm,
        custom_width_ft=custom_width_ft,
        custom_height_ft=custom_height_ft,
        bleed_mm=bleed_mm,
        font_pairing=font_pairing,
        headline=headline,
        subheadline=subheadline,
        offer_text=offer_text,
        body_text=body_text,
        contact_info=contact_info,
        bg_cmyk=bg_cmyk,
        primary_cmyk=primary_cmyk,
        bg_image_url=bg_image_url,
        subject_photo_path=subject_photo_path,
        subject_position=subject_position,
        text_zone=text_zone,
        auto_remove_bg=auto_remove_bg,
        subject_bottom_feather=subject_bottom_feather,
        export_mode=export_mode,
        enable_vision_qa=enable_vision_qa,
        auto_generate_bg=auto_generate_bg,
        bg_prompt=bg_prompt,
        card_archetype=card_archetype,
        double_sided=double_sided,
        proprietor_1=proprietor_1,
        proprietor_2=proprietor_2,
        person_name=person_name,
        designation=designation,
        email=email,
        website=website,
        business_hours=business_hours,
        services_list=services_list,
        product_thumbnails=product_thumbnails,
        showcase_photo_path=showcase_photo_path,
        qr_data=qr_data,
        finish_type=finish_type,
        patrika_style=patrika_style,
        patrika_theme=patrika_theme,
        frame_style=frame_style,
        label_style=label_style,
        photo_position=photo_position,
        name_order=name_order,
        muhurta_text=muhurta_text,
        bride_prefix=bride_prefix,
        bride_name=bride_name,
        bride_details=bride_details,
        groom_prefix=groom_prefix,
        groom_name=groom_name,
        groom_details=groom_details,
        badge_top_text=badge_top_text,
        patrika_sections=patrika_sections,
        corner_left_text=corner_left_text,
        corner_quote=corner_quote,
        header_art_path=header_art_path,
        use_patrika_elements=use_patrika_elements,
        filename_prefix=filename_prefix,
    )
    public_base_url = get_config().public_base_url
    try:
        result = get_engine().generate(req, base_url=public_base_url)
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise ValueError(str(exc)) from exc
    return result.model_dump()


@mcp.tool(
    name="validate_prepress",
    description=(
        "Audit a generated print PDF in output/ for CMYK ink mode, TrimBox dimensions, BleedBox margin, "
        "100% K crop marks, embedded TrueType fonts, and unified editable vector text objects."
    ),
)
def validate_prepress(
    filename: str = Field(
        ...,
        description="Generated PDF filename inside output/ (e.g. 'sample_a5_flyer_0331796b.pdf').",
    ),
    expected_bleed_mm: float = Field(
        default=3.0,
        description="Expected bleed margin in mm on all four sides (default 3.0; use 0.0 for no-bleed apparel boards).",
    ),
    expected_width_mm: Optional[float] = Field(
        default=None,
        description="Optional expected trim width in mm to verify against TrimBox.",
    ),
    expected_height_mm: Optional[float] = Field(
        default=None,
        description="Optional expected trim height in mm to verify against TrimBox.",
    ),
) -> dict[str, Any]:
    """Run programmatic prepress QA checks on a generated PDF inside output/."""
    try:
        safe_name = validate_safe_filename(filename)
        if not safe_name.lower().endswith(".pdf"):
            raise ValueError("filename must reference a .pdf file in output/.")
        report = get_engine().validate_prepress(
            filename=safe_name,
            expected_bleed_mm=expected_bleed_mm,
            expected_width_mm=expected_width_mm,
            expected_height_mm=expected_height_mm,
        )
        return report.model_dump()
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise ValueError(str(exc)) from exc


@mcp.tool(
    name="assess_face_drift_risk",
    description=(
        "Compute the 0-10 facial identity drift risk score from planned poster edits and return "
        "whether 5-Layer Zero-Drift Cutout compositing (use_zero_drift_cutout) is required."
    ),
)
def assess_face_drift_risk_tool(
    subject_count: int = Field(default=1, description="Number of subjects/faces (1=single, 2=couple, 3+=group)."),
    background_change: bool = Field(default=True, description="Whether background scene changes (+1)."),
    lighting_change: bool = Field(default=False, description="Whether lighting direction/temp shifts (+2)."),
    outfit_change: bool = Field(default=False, description="Whether subject attire changes (+3)."),
    pose_or_expression_change: bool = Field(default=False, description="Whether pose/expression changes (+3)."),
) -> dict[str, Any]:
    """Run the 0-10 Drift Risk Scoring Rubric."""
    return assess_face_drift_risk(
        subject_count=subject_count,
        background_change=background_change,
        lighting_change=lighting_change,
        outfit_change=outfit_change,
        pose_or_expression_change=pose_or_expression_change,
    ).model_dump()


@mcp.tool(
    name="generate_multi_size_campaign",
    description=(
        "Auto-resize one design across multiple print, flex banner, and social sizes "
        "(e.g. ['1/8_demy', 'A4', 'visiting_card', '10x4_ft_flex', 'ig_story_9x16']) "
        "with automatic bleed, DPI, aspect-ratio reflow, and proportional typography scaling."
    ),
)
def generate_multi_size_campaign_tool(
    base_request: dict[str, Any] = Field(..., description="Base DesignRequest dictionary."),
    target_sizes: list[str] = Field(
        default_factory=lambda: list(DEFAULT_CAMPAIGN_SIZES),
        description="Target size keys to generate.",
    ),
) -> dict[str, Any]:
    """Generate a multi-size campaign ZIP bundle."""
    public_base_url = get_config().public_base_url
    try:
        return _run_multi_size_campaign(
            base_request=base_request,
            target_sizes=target_sizes,
            base_url=public_base_url,
        )
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise ValueError(str(exc)) from exc


@mcp.tool(
    name="generate_vdp_batch",
    description=(
        "Generate Variable Data Printing (VDP) personalized PDFs from inline records or an uploaded UTF-8 CSV file, "
        "replacing {{placeholder}} tokens across Marathi/English text and merging into a press-ready PDF + ZIP."
    ),
)
def generate_vdp_batch_tool(
    base_request: dict[str, Any] = Field(..., description="Base DesignRequest dictionary with {{key}} placeholders."),
    records: Optional[list[dict[str, Any]]] = Field(default=None, description="List of record dicts."),
    csv_path: Optional[str] = Field(default=None, description="Uploaded CSV filename inside output/uploads/."),
    merge_single_pdf: bool = Field(default=True, description="Merge all generated PDFs into one multi-page PDF."),
) -> dict[str, Any]:
    """Run Variable Data Printing batch generation."""
    public_base_url = get_config().public_base_url
    tok = _STRICT_REMOTE_IO.set(True)
    try:
        if csv_path:
            resolved_csv = resolve_safe_path(csv_path, [UPLOADS_DIR, OUTPUT_DIR], default_root=UPLOADS_DIR)
            csv_path = str(resolved_csv)
        return _run_vdp_batch(
            base_request=base_request,
            records=records,
            csv_path=csv_path,
            merge_single_pdf=merge_single_pdf,
            base_url=public_base_url,
        )
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise ValueError(str(exc)) from exc
    finally:
        _STRICT_REMOTE_IO.reset(tok)


@mcp.tool(
    name="export_to_coreldraw",
    description=(
        "Reconstruct a native 4-layer CorelDRAW (.cdr) file from a generated <id>_blueprint.json in output/ "
        "via Windows COM, with automatic cross-platform dry-run fallback when CorelDRAW/Windows COM is unavailable."
    ),
)
def export_to_coreldraw_tool(
    blueprint_path: str = Field(..., description="Generated blueprint filename inside output/ (e.g. '<id>_blueprint.json')."),
    output_cdr_path: Optional[str] = Field(default=None, description="Optional destination .cdr filename inside output/."),
    dry_run: bool = Field(default=False, description="Run coordinate validation without launching CorelDRAW."),
) -> dict[str, Any]:
    """Export a blueprint JSON to native CorelDRAW .cdr (or dry-run log)."""
    try:
        safe_bp = resolve_safe_path(blueprint_path, [OUTPUT_DIR], default_root=OUTPUT_DIR)
        safe_cdr = (
            resolve_safe_path(output_cdr_path, [OUTPUT_DIR], default_root=OUTPUT_DIR, allow_missing=True)
            if output_cdr_path
            else None
        )
        return reconstruct_cdr_from_blueprint(
            blueprint_path=safe_bp,
            output_cdr_path=safe_cdr,
            dry_run=dry_run,
            sandbox_output_only=True,
        )
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise ValueError(str(exc)) from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the AI Print-Ready Design Plugin MCP server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http", "sse"],
        default=os.getenv("MCP_TRANSPORT", "stdio"),
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument("--host", default=os.getenv("MCP_HOST", "0.0.0.0"), help="HTTP host (http/sse mode).")
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_PORT", "8001")), help="HTTP port.")
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(transport=args.transport, host=args.host, port=args.port, show_banner=False)


if __name__ == "__main__":
    main()
