"""End-to-end verification and sample A5 CMYK flyer generator for CorelDRAW / Illustrator."""

from __future__ import annotations

import asyncio
import tempfile
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

from engine import OUTPUT_DIR, PrintDesignEngine
from install_skills import discover_skills, install_skills
from main import app
from mcp_server import mcp
from templates import TEMPLATES, DesignRequest


def verify_pdf_prepress(pdf_path: Path, expected_trim_mm: tuple[float, float], bleed_mm: float = 3.0) -> None:
    """Assert TrimBox, BleedBox, embedded fonts, and editable vector text operators."""
    reader = PdfReader(str(pdf_path))
    assert len(reader.pages) == 1, f"Expected 1 page, got {len(reader.pages)}"
    page = reader.pages[0]

    trim_box = [float(v) for v in page.trimbox]
    bleed_box = [float(v) for v in page.bleedbox]

    trim_w_mm = (trim_box[2] - trim_box[0]) * 25.4 / 72.0
    trim_h_mm = (trim_box[3] - trim_box[1]) * 25.4 / 72.0
    bleed_w_mm = (bleed_box[2] - bleed_box[0]) * 25.4 / 72.0
    bleed_h_mm = (bleed_box[3] - bleed_box[1]) * 25.4 / 72.0

    assert abs(trim_w_mm - expected_trim_mm[0]) < 0.1, f"Trim width mismatch: {trim_w_mm}"
    assert abs(trim_h_mm - expected_trim_mm[1]) < 0.1, f"Trim height mismatch: {trim_h_mm}"
    assert abs(bleed_w_mm - (expected_trim_mm[0] + 2 * bleed_mm)) < 0.1, f"Bleed width mismatch: {bleed_w_mm}"
    assert abs(bleed_h_mm - (expected_trim_mm[1] + 2 * bleed_mm)) < 0.1, f"Bleed height mismatch: {bleed_h_mm}"

    # Verify raw stream contains PDF text blocks (BT..ET) and CMYK fill/stroke operators
    raw_stream = page.get_contents().get_data().decode("latin1", errors="ignore")
    assert "BT" in raw_stream and "ET" in raw_stream, "PDF stream missing editable vector text objects (BT..ET)"
    assert (" k" in raw_stream or " K" in raw_stream), "PDF stream missing CMYK color operators"

    # Verify fonts are embedded in PDF resources
    resources = page.get("/Resources", {})
    if hasattr(resources, "get_object"):
        resources = resources.get_object()
    fonts = resources.get("/Font", {})
    if hasattr(fonts, "get_object"):
        fonts = fonts.get_object()
    assert len(fonts) >= 1, "Expected embedded fonts in PDF resources"


def verify_zip_bundle(zip_path: Path, pdf_filename: str, expected_fonts: list[str]) -> None:
    """Assert ZIP bundle contains the PDF, prepress notes, and exact TTF fonts used."""
    assert zip_path.is_file(), f"Missing ZIP bundle: {zip_path}"
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert pdf_filename in names, f"{pdf_filename} missing from ZIP"
        assert "PREPRESS_INFO.txt" in names, "PREPRESS_INFO.txt missing from ZIP"
        for font_name in expected_fonts:
            assert f"fonts/{font_name}" in names, f"fonts/{font_name} missing from ZIP"


def run_all_tests() -> None:
    engine = PrintDesignEngine()

    # 1. Sample A5 CMYK Flyer (CorelDRAW / Illustrator verification target)
    a5_req = DesignRequest(
        template_name="modern_offer_flyer",
        size="A5",
        bleed_mm=3.0,
        headline="AUTUMN DESIGN STUDIO SHOWCASE",
        subheadline="Bespoke Print, Packaging & Editorial Identity",
        offer_text="FLAT 35% OFF • STUDIO LAUNCH",
        body_text=(
            "Crafted on a precision Swiss grid with pure CMYK inks, 3mm bleed, "
            "and unified editable vector typography so your print vendor can adjust "
            "every line cleanly in CorelDRAW or Adobe Illustrator."
        ),
        contact_info="+91 98765 43210  |  FC Road, Pune  |  studio@atelierprint.in",
        bg_cmyk=[0, 2, 5, 0],
        primary_cmyk=[0, 88, 95, 0],
        filename_prefix="sample_a5_flyer",
    )
    a5_res = engine.generate(a5_req)
    a5_pdf = OUTPUT_DIR / a5_res.pdf_filename
    a5_zip = OUTPUT_DIR / a5_res.zip_filename
    verify_pdf_prepress(a5_pdf, expected_trim_mm=(148.0, 210.0), bleed_mm=3.0)
    verify_zip_bundle(a5_zip, a5_res.pdf_filename, a5_res.fonts_used)
    print(f"[PASS] Sample A5 CMYK Flyer: {a5_pdf}")
    print(f"       ZIP Font Bundle:    {a5_zip}")
    print(f"       Fonts Embedded:     {', '.join(a5_res.fonts_used)}")

    # 2. Multilingual Marathi/Hindi Devanagari + English Minimal Event Poster (A4)
    deva_req = DesignRequest(
        template_name="minimal_event_poster",
        size="A4",
        bleed_mm=3.0,
        headline="मराठी साहित्य व कला महोत्सव २०२६",
        subheadline="पुणे सांस्कृतिक केंद्र • विशेष निमंत्रण",
        offer_text="प्रवेश मोफत • १२ डिसेंबर",
        body_text=(
            "कविता वाचन, ग्रंथ प्रदर्शन आणि हस्तकला कार्यशाळा.\n"
            "सर्व रसिकांसाठी खुले व्यासपीठ व थेट संवाद सत्र."
        ),
        contact_info="संपर्क: +91 98220 11223  |  टिळक रोड, पुणे",
        bg_cmyk=[2, 2, 6, 0],
        primary_cmyk=[92, 65, 0, 15],
        filename_prefix="sample_marathi_poster",
    )
    deva_res = engine.generate(deva_req)
    deva_pdf = OUTPUT_DIR / deva_res.pdf_filename
    verify_pdf_prepress(deva_pdf, expected_trim_mm=(210.0, 297.0), bleed_mm=3.0)
    verify_zip_bundle(OUTPUT_DIR / deva_res.zip_filename, deva_res.pdf_filename, deva_res.fonts_used)
    assert any(
        any(tag in f for tag in ("Devanagari", "Mukta", "Khand", "YatraOne", "Hind"))
        for f in deva_res.fonts_used
    ), f"Expected Devanagari font in bundle, got {deva_res.fonts_used}"
    print(f"[PASS] Marathi A4 Poster:    {deva_pdf}")
    print(f"       Fonts Embedded:     {', '.join(deva_res.fonts_used)}")

    # 3. Visiting Card (90x54mm) + Optional Bottom-Layer 300 DPI Background Image
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_img:
        img = Image.new("RGB", (800, 600), (235, 228, 215))
        img.save(tmp_img.name, format="PNG")
        tmp_img_path = tmp_img.name

    try:
        card_req = DesignRequest(
            template_name="business_promo",
            size="Visiting Card",
            bleed_mm=3.0,
            headline="ATELIER PRINT LABS",
            subheadline="Aarav Deshmukh • Creative Director",
            offer_text="OFFSET & VECTOR SPECIALISTS",
            body_text="Commercial Packaging • Corporate Stationery • Prepress Consulting",
            contact_info="+91 98765 43210  |  hello@atelierprint.in",
            bg_image_url=tmp_img_path,
            filename_prefix="sample_visiting_card",
        )
        card_res = engine.generate(card_req)
        card_pdf = OUTPUT_DIR / card_res.pdf_filename
        verify_pdf_prepress(card_pdf, expected_trim_mm=(92.0, 54.0), bleed_mm=3.0)
        assert card_res.background_image_applied is True
        print(f"[PASS] Visiting Card + BG: {card_pdf}")
    finally:
        Path(tmp_img_path).unlink(missing_ok=True)

    # 3b. Wedding Patrika (A5 Marathi Devanagari) + Prepress Validator
    patrika_req = DesignRequest(
        template_name="wedding_patrika",
        size="A5",
        bleed_mm=3.0,
        offer_text="॥ श्री गणेशाय नमः ॥",
        headline="चि. आदित्य  आणि  चि. सौ. का. मीरा",
        subheadline="रविवार, दि. २० डिसेंबर २०२६ • सायं. ६:१५ वा.",
        body_text=(
            "सस्नेह निमंत्रण! आपल्या उपस्थितीत हा मंगल सोहळा संपन्न होत आहे.\n"
            "स्थळ: मंगलम लॉन्स, कोथरूड, पुणे • निमंत्रक: देशमुख परिवार"
        ),
        contact_info="संपर्क: +91 98220 44556 | कोथरूड, पुणे",
        filename_prefix="sample_wedding_patrika",
    )
    patrika_res = engine.generate(patrika_req)
    patrika_pdf = OUTPUT_DIR / patrika_res.pdf_filename
    verify_pdf_prepress(patrika_pdf, expected_trim_mm=(148.0, 210.0), bleed_mm=3.0)
    qa_patrika = engine.validate_prepress(
        patrika_res.pdf_filename,
        expected_bleed_mm=3.0,
        expected_width_mm=148.0,
        expected_height_mm=210.0,
    )
    assert qa_patrika.passed is True, qa_patrika.summary
    assert all(c.status == "PASS" for c in qa_patrika.checks), qa_patrika.checks
    print(f"[PASS] Marathi Wedding Card: {patrika_pdf}")
    print(f"       Prepress QA:          {qa_patrika.summary}")

    # 3b-2. Photo-style Lagna Patrika 6x8 (pennants, name columns, badge, sections, transparent couple cutout)
    from PIL import ImageDraw

    couple_png = OUTPUT_DIR / "uploads" / "test_photo_patrika_couple.png"
    couple_png.parent.mkdir(parents=True, exist_ok=True)
    cutout = Image.new("RGBA", (600, 800), (0, 0, 0, 0))
    ImageDraw.Draw(cutout).rounded_rectangle((80, 120, 520, 800), radius=90, fill=(176, 40, 52, 255))
    cutout.save(couple_png)
    try:
        photo_req = DesignRequest(
            template_name="wedding_patrika",
            patrika_style="photo",
            size="patrika_6x8",
            font_pairing="wedding",
            offer_text="॥ श्री गणेशाय नमः ॥",
            bride_name="मीरा",
            bride_details="श्री. अनिल पाटील यांची कन्या\nरा. कोथरूड, जि. पुणे.",
            groom_name="आदित्य",
            groom_details="श्री. सुरेश देशमुख यांचे सुपुत्र\nरा. बाणेर, जि. पुणे.",
            headline="शुभविवाह",
            subheadline="सोहळा",
            body_text="या मंगल प्रसंगी आपण सहकुटुंब उपस्थित राहावे ही नम्र विनंती.",
            patrika_sections=[
                {"label": "स्थळ", "title": "मंगलम लॉन्स", "text": "कर्वे रोड, कोथरूड, पुणे."},
                {"label": "हळदी समारंभ", "text": "शनिवार, दि. १९ डिसेंबर, सकाळी १० वा."},
                {"label": "निमंत्रक", "title": "समस्त देशमुख परिवार"},
            ],
            corner_quote="नव्या नात्याची सुंदर सुरुवात ॥",
            subject_photo_path=couple_png.name,
            filename_prefix="sample_photo_patrika",
        )
        photo_res = engine.generate(photo_req)
        qa_photo = engine.validate_prepress(
            photo_res.pdf_filename, expected_bleed_mm=3.0, expected_width_mm=152.4, expected_height_mm=203.2
        )
        assert qa_photo.passed is True, qa_photo.summary
        # Photo style must not divert into the generic 5-layer subject compositor
        assert photo_res.subject_layer_applied is False
        # pennant, invocation, 2 x (prefix, name, details), badge top, headline, ribbon, note, sections ...
        assert qa_photo.text_object_count >= 15, qa_photo.summary
        print(f"[PASS] Photo-style Lagna Patrika 6x8: {photo_res.pdf_filename} ({qa_photo.text_object_count} text blocks)")

        # Theme presets + layout options (groom-first, photo left, muhurta line, ribbon labels, no-photo layout)
        for theme, extra in (
            ("peach_classic", {"name_order": "groom_first", "photo_position": "left", "subject_photo_path": couple_png.name}),
            ("royal_maroon", {"subject_photo_path": None}),
        ):
            theme_req = photo_req.model_copy(
                update={
                    "patrika_theme": theme,
                    "muhurta_text": "रविवार, दि. २० डिसेंबर २०२६ रोजी सायं. ६:१५ वा.",
                    "filename_prefix": f"sample_photo_patrika_{theme}",
                    **extra,
                }
            )
            theme_res = engine.generate(theme_req)
            qa_theme = engine.validate_prepress(
                theme_res.pdf_filename, expected_bleed_mm=3.0, expected_width_mm=152.4, expected_height_mm=203.2
            )
            assert qa_theme.passed is True, qa_theme.summary
            print(f"[PASS] Photo patrika theme '{theme}': {theme_res.pdf_filename}")
    finally:
        couple_png.unlink(missing_ok=True)

    # 3c. T-Shirt Print 11x14 inch (0mm DTG artboard)
    tshirt_req = DesignRequest(
        template_name="tshirt_print_11x14",
        size="11x14",
        bleed_mm=0.0,
        offer_text="LIMITED EDITION • DROP 04",
        headline="CRAFTED IN MOTION",
        subheadline="PUNE DESIGN COLLECTIVE",
        body_text="100% COMBED COTTON • 280 GSM\nARCHITECTURAL SERIES ARCHIVE",
        contact_info="ATELIER PRINT LABS | EST. 2026",
        filename_prefix="sample_tshirt_11x14",
    )
    tshirt_res = engine.generate(tshirt_req)
    tshirt_pdf = OUTPUT_DIR / tshirt_res.pdf_filename
    verify_pdf_prepress(tshirt_pdf, expected_trim_mm=(279.4, 355.6), bleed_mm=0.0)
    qa_tshirt = engine.validate_prepress(
        tshirt_res.pdf_filename,
        expected_bleed_mm=0.0,
        expected_width_mm=279.4,
        expected_height_mm=355.6,
    )
    assert qa_tshirt.passed is True, qa_tshirt.summary
    print(f"[PASS] T-Shirt 11x14 Print:  {tshirt_pdf}")

    # 3d. Maharashtra Regional Sizes & Design Bible Pairings (0.0-1.0 CMYK + TIC clamping)
    demy_18_res = engine.generate(
        DesignRequest(
            template_name="modern_offer_flyer",
            size="1/8_demy",
            bleed_mm=3.0,
            font_pairing="ads",
            headline="पुणे बुक फेस्टिव्हल २०२६",
            subheadline="विशेष सवलत प्रदर्शन",
            offer_text="२०% ते ४०% सूट",
            body_text="मराठी व इंग्रजी पुस्तकांचे भव्य प्रदर्शन आणि लेखक संवाद.",
            contact_info="संपर्क: +91 98220 99887 | सदाशिव पेठ, पुणे",
            bg_cmyk=[0.0, 0.02, 0.06, 0.0],
            primary_cmyk=[0.05, 0.88, 0.90, 0.08],
            filename_prefix="sample_1_8_demy",
        )
    )
    verify_pdf_prepress(OUTPUT_DIR / demy_18_res.pdf_filename, expected_trim_mm=(139.7, 215.9), bleed_mm=3.0)
    assert demy_18_res.background_dpi == 300
    assert any("Khand" in f for f in demy_18_res.fonts_used), demy_18_res.fonts_used

    demy_14_res = engine.generate(
        DesignRequest(
            template_name="business_promo",
            size="1/4_demy",
            bleed_mm=3.0,
            font_pairing="card",
            headline="MAHARASHTRA INDUSTRIAL EXPO",
            subheadline="Precision Manufacturing & Packaging Summit",
            offer_text="BOOK YOUR STALL",
            body_text="Connect with 250+ regional print, machinery, and packaging vendors.",
            contact_info="+91 98765 11122 | MIDC Bhosari, Pune",
            primary_cmyk=[0.90, 0.90, 0.90, 0.90],  # Intentionally >300% TIC to verify automatic TIC clamp
            filename_prefix="sample_1_4_demy",
        )
    )
    verify_pdf_prepress(OUTPUT_DIR / demy_14_res.pdf_filename, expected_trim_mm=(215.9, 279.4), bleed_mm=3.0)
    qa_tic = engine.validate_prepress(demy_14_res.pdf_filename, expected_bleed_mm=3.0)
    assert qa_tic.passed is True and qa_tic.total_ink_coverage_max_pct <= 300.5, qa_tic.summary

    patrika_5x7_res = engine.generate(
        DesignRequest(
            template_name="wedding_patrika",
            size="patrika_5x7",
            bleed_mm=3.0,
            font_pairing="wedding",
            offer_text="॥ श्री गणेशाय नमः ॥",
            headline="चि. साकेत आणि चि. सौ. का. अनुजा",
            subheadline="शनिवार, दि. २६ डिसेंबर २०२६",
            body_text="स्थळ: सभागृह, शिवाजीनगर, पुणे",
            contact_info="निमंत्रक: कुलकर्णी परिवार | +91 98220 55443",
            filename_prefix="sample_patrika_5x7",
        )
    )
    verify_pdf_prepress(OUTPUT_DIR / patrika_5x7_res.pdf_filename, expected_trim_mm=(127.0, 177.8), bleed_mm=3.0)
    assert any("YatraOne" in f or "Mukta" in f for f in patrika_5x7_res.fonts_used), patrika_5x7_res.fonts_used

    patrika_6x8_res = engine.generate(
        DesignRequest(
            template_name="wedding_patrika",
            size="Lagna Patrika 6x8",
            bleed_mm=3.0,
            offer_text="॥ श्री गणेशाय नमः ॥",
            headline="चि. प्रतीक आणि चि. सौ. का. तन्वी",
            subheadline="रविवार, दि. २७ डिसेंबर २०२६",
            body_text="स्थळ: रत्नम हॉल, नाशिक",
            contact_info="निमंत्रक: पाटील परिवार | +91 98230 77665",
            filename_prefix="sample_patrika_6x8",
        )
    )
    verify_pdf_prepress(OUTPUT_DIR / patrika_6x8_res.pdf_filename, expected_trim_mm=(152.4, 203.2), bleed_mm=3.0)
    print("[PASS] Regional Sizes: 1/8 Demy, 1/4 Demy, Lagna Patrika 5x7, Lagna Patrika 6x8")

    # 3e. Large-Format Flex Banner (6x4 ft -> 1828.8 x 1219.2 mm, 150 DPI CMYK bottom raster + vector scrim)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_flex:
        flex_bg = Image.new("RGB", (600, 400), (245, 210, 140))
        flex_bg.save(tmp_flex.name, format="PNG")
        tmp_flex_path = tmp_flex.name

    try:
        flex_res = engine.generate(
            DesignRequest(
                template_name="flex_banner",
                size="Flex Banner",
                custom_width_ft=6.0,
                custom_height_ft=4.0,
                bleed_mm=3.0,
                offer_text="भव्य उद्घाटन सोहळा",
                headline="श्री समर्थ इलेक्ट्रॉनिक्स अँड होम अप्लायन्सेस",
                subheadline="दिवाळी धमाका • सर्व उत्पादनांवर विशेष सूट",
                body_text="पत्ता: मेन रोड, कोल्हापूर • सकाळी १० ते रात्री ९ वाजेपर्यंत सुरू",
                contact_info="संपर्क: +91 98221 33445",
                bg_image_url=tmp_flex_path,
                filename_prefix="sample_flex_6x4ft",
            )
        )
        assert flex_res.background_dpi == 150
        assert flex_res.background_image_applied is True
        verify_pdf_prepress(OUTPUT_DIR / flex_res.pdf_filename, expected_trim_mm=(1828.8, 1219.2), bleed_mm=3.0)
        qa_flex = engine.validate_prepress(
            flex_res.pdf_filename,
            expected_bleed_mm=3.0,
            expected_width_mm=1828.8,
            expected_height_mm=1219.2,
        )
        assert qa_flex.passed is True, qa_flex.summary
        print(f"[PASS] Flex Banner (6x4ft @ 150 DPI): {OUTPUT_DIR / flex_res.pdf_filename}")
    finally:
        Path(tmp_flex_path).unlink(missing_ok=True)

    # 4. FastAPI Endpoint & OpenAPI Schema Verification
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200 and r_health.json()["status"] == "ok"

    r_tpl = client.get("/templates")
    assert r_tpl.status_code == 200
    assert len(r_tpl.json()["templates"]) == len(TEMPLATES) == 7

    r_openapi = client.get("/openapi.json")
    assert r_openapi.status_code == 200
    openapi_spec = r_openapi.json()
    assert "/generate-design" in openapi_spec["paths"]
    assert "/validate-prepress" in openapi_spec["paths"]
    assert "/templates" in openapi_spec["paths"]

    r_gen = client.post(
        "/generate-design",
        json={
            "template_name": "corporate_card",
            "size": "Custom",
            "custom_width_mm": 100,
            "custom_height_mm": 70,
            "headline": "API GENERATED TEST CARD",
            "subheadline": "FastAPI + OpenAPI Verified",
            "offer_text": "CMYK 300DPI READY",
            "body_text": "Clean vector output tested via FastAPI TestClient.",
            "contact_info": "https://example.com",
        },
    )
    assert r_gen.status_code == 200, r_gen.text
    gen_data = r_gen.json()
    r_dl_pdf = client.get(f"/download/{gen_data['pdf_filename']}")
    r_dl_zip = client.get(f"/download/{gen_data['zip_filename']}")
    assert r_dl_pdf.status_code == 200 and r_dl_pdf.headers["content-type"] == "application/pdf"
    assert r_dl_zip.status_code == 200 and r_dl_zip.headers["content-type"] == "application/zip"

    r_qa = client.post(
        "/validate-prepress",
        json={
            "filename": gen_data["pdf_filename"],
            "expected_bleed_mm": 3.0,
            "expected_width_mm": 100.0,
            "expected_height_mm": 70.0,
        },
    )
    assert r_qa.status_code == 200 and r_qa.json()["passed"] is True, r_qa.text
    print("[PASS] FastAPI /health, /templates (7), /generate-design, /validate-prepress, /download, /openapi.json")

    # 5. FastMCP Server Tool Registration & Prepress Invocation Check
    async def verify_mcp() -> None:
        tools = await mcp.list_tools()
        tool_names = {t.name for t in tools}
        assert "generate_print_design" in tool_names
        assert "list_print_templates" in tool_names
        assert "validate_prepress" in tool_names

        qa_res = await mcp.call_tool(
            "validate_prepress",
            {
                "filename": a5_res.pdf_filename,
                "expected_bleed_mm": 3.0,
                "expected_width_mm": 148.0,
                "expected_height_mm": 210.0,
            },
        )
        assert bool(qa_res)

    asyncio.run(verify_mcp())
    print("[PASS] FastMCP tools verified: generate_print_design, list_print_templates, validate_prepress")

    # 6. Modular Skills Discovery & Installer Check
    found_skills = discover_skills()
    expected_skills = {
        "creative-director",
        "business-card-designer",
        "face-consistent-poster-designer",
        "flyer-poster-designer",
        "wedding-card-designer",
        "tshirt-print-designer",
        "prepress-qa-checker",
        "flex-banner-designer",
        "social-media-post-designer",
        "multi-size-campaign-designer",
        "vdp-batch-designer",
        "coreldraw-cdr-bridge",
        "print-size-dpi-checker",
        "print-cost-estimator",
        "color-palette-director",
        "rgb-cmyk-converter",
        "color-contrast-accessibility",
        "color-separation-prepress",
    }
    assert set(found_skills.keys()) == expected_skills, f"Unexpected skills: {found_skills.keys()}"
    with tempfile.TemporaryDirectory() as tmp_skills_dir:
        installed = install_skills(target_dir=Path(tmp_skills_dir), force=True)
        assert len(installed) == len(expected_skills)
        assert (Path(tmp_skills_dir) / "_shared" / "design-bible.md").is_file()
        assert (Path(tmp_skills_dir) / "business-card-designer" / "references" / "card-layouts-and-finishes.md").is_file()
        for p in installed:
            assert (p / "SKILL.md").is_file()
    print(f"[PASS] Skills discovery, _shared/design-bible.md & install_skills.py verified ({len(expected_skills)}/{len(expected_skills)} skills)")


if __name__ == "__main__":
    run_all_tests()
