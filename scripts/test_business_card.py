"""End-to-end verification script for Business/Visiting Card Designer (92x54mm, 93x56mm, 54x92mm + 8 archetypes)."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from engine import OUTPUT_DIR, PrintDesignEngine
from install_skills import discover_skills, install_skills
from mcp_server import list_print_templates, mcp
from templates import CARD_ARCHETYPES, DesignRequest


def _make_sample_thumb(path: Path, color: tuple[int, int, int]) -> str:
    img = Image.new("RGB", (320, 280), color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([28, 28, 292, 252], outline=(255, 255, 255), width=12)
    draw.ellipse([90, 70, 230, 210], fill=(240, 240, 240))
    img.save(path, format="PNG")
    return str(path)


def run_business_card_tests() -> None:
    print("=== Running Business Card Designer Verification Suite ===")
    assert len(CARD_ARCHETYPES) == 8, f"Expected 8 card archetypes, got {len(CARD_ARCHETYPES)}"

    mcp_tpls = list_print_templates()
    assert len(mcp_tpls["card_archetypes"]) == 8
    print("[PASS] Registered all 8 card archetypes in templates.py & MCP list_print_templates")

    engine = PrintDesignEngine()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        t1 = _make_sample_thumb(tmp / "thumb1.png", (190, 55, 45))
        t2 = _make_sample_thumb(tmp / "thumb2.png", (35, 95, 175))
        t3 = _make_sample_thumb(tmp / "thumb3.png", (210, 145, 30))

        # ------------------------------------------------------------------
        # Card A: Single-Sided 92x54mm Marathi Vyapari Classic + 3 Thumbnails
        # ------------------------------------------------------------------
        req_a = DesignRequest(
            template_name="marathi_vyapari_classic",
            size="Visiting Card",
            double_sided=False,
            proprietor_1="प्रो. प्रा. राजेश पाटील",
            proprietor_2="प्रो. प्रा. संजय मोरे",
            headline="श्री महालक्ष्मी प्रिंटर्स",
            subheadline="सर्व प्रकारचे कमर्शियल व डिजिटल प्रिंटिंग",
            body_text="लग्नपत्रिका • व्हिजिटिंग कार्ड्स • बिल बुक्स • फ्लेक्स बॅनर • ब्रोशर",
            contact_info="मो. ९८७६५ ४३२१० | दुकान नं. ४, लक्ष्मी रोड, पुणे - ४११०३०",
            product_thumbnails=[t1, t2, t3],
            enable_vision_qa=True,
            filename_prefix="test_card_a_92x54_vyapari",
        )
        res_a = engine.generate(req_a)
        assert res_a.page_count == 1
        assert res_a.double_sided is False
        assert res_a.trim_dimensions_mm == {"width_mm": 92.0, "height_mm": 54.0}
        assert res_a.vision_qa_report is not None and res_a.vision_qa_report["overall_pass"] is True, (
            f"Card A Vision QA failed: {res_a.vision_qa_report}"
        )

        qa_a = engine.validate_prepress(
            res_a.pdf_filename,
            expected_bleed_mm=3.0,
            expected_width_mm=92.0,
            expected_height_mm=54.0,
        )
        assert qa_a.passed is True, f"Card A prepress failed: {qa_a.errors}"
        assert qa_a.page_count == 1

        bp_a = json.loads((OUTPUT_DIR / res_a.blueprint_filename).read_text(encoding="utf-8"))
        thumbs_a = [l for l in bp_a["layers"] if l.get("layer_name") == "Layer 2 - Product Showcase"]
        assert len(thumbs_a) == 3, f"Expected 3 product thumbnail layers, got {len(thumbs_a)}"
        print(f"[PASS] Card A (Single-Sided 92x54mm Marathi Vyapari + 3 Thumbs): {res_a.pdf_filename}")

        # ------------------------------------------------------------------
        # Card B: Double-Sided 93x56mm Bilingual Back Grid + Marathi Services + Vector QR
        # ------------------------------------------------------------------
        req_b = DesignRequest(
            template_name="bilingual_back_grid",
            size="Visiting Card 93x56",
            double_sided=True,
            person_name="Rohan Deshmukh",
            designation="Director — Commercial Offset",
            headline="SAHYADRI OFFSET PRESS",
            subheadline="ISO Certified Colour Printing Studio",
            email="info@sahyadriprint.in",
            website="www.sahyadriprint.in",
            contact_info="+91 98220 11223 | FC Road, Pune",
            services_list=[
                "लग्नपत्रिका व आमंत्रण कार्ड्स",
                "मल्टीकलर ब्रोशर व कॅटलॉग",
                "कार्पोरेट स्टेशनरी व पॅकेजिंग",
                "लेबल व स्टिकर प्रिंटिंग",
            ],
            business_hours="सोम-शनि: स. ९:३० ते रा. ८:३०",
            qr_data="https://sahyadriprint.in/vcard",
            enable_vision_qa=True,
            filename_prefix="test_card_b_93x56_bilingual",
        )
        res_b = engine.generate(req_b)
        assert res_b.page_count == 2
        assert res_b.double_sided is True
        assert res_b.trim_dimensions_mm == {"width_mm": 93.0, "height_mm": 56.0}
        assert res_b.vision_qa_report is not None and res_b.vision_qa_report["overall_pass"] is True, (
            f"Card B Vision QA failed: {res_b.vision_qa_report}"
        )

        qa_b = engine.validate_prepress(
            res_b.pdf_filename,
            expected_bleed_mm=3.0,
            expected_width_mm=93.0,
            expected_height_mm=56.0,
        )
        assert qa_b.passed is True, f"Card B prepress failed: {qa_b.errors}"
        assert qa_b.page_count == 2

        bp_b = json.loads((OUTPUT_DIR / res_b.blueprint_filename).read_text(encoding="utf-8"))
        qr_b = [l for l in bp_b["layers"] if l.get("type") == "vector_qr" and l.get("page") == 2]
        assert len(qr_b) == 1, "Expected 1 native Vector QR layer on Page 2 (Back)"
        assert any(l.get("page") == 2 and l.get("type") == "vector_text" for l in bp_b["layers"])
        print(f"[PASS] Card B (Double-Sided 93x56mm Bilingual + Vector QR): {res_b.pdf_filename}")

        # ------------------------------------------------------------------
        # Card C: Double-Sided Vertical 54x92mm Portrait + Gold Foil Spot Finish + QR via MCP tool
        # ------------------------------------------------------------------
        async def _call_mcp_card_c() -> dict:
            res = await mcp.call_tool(
                "generate_print_design",
                {
                    "headline": "ATELIER LUXE",
                    "template_name": "vertical_modern_portrait",
                    "size": "Vertical Card 54x92",
                    "double_sided": True,
                    "person_name": "Meera Joshi",
                    "designation": "Principal Interior Architect",
                    "subheadline": "Bespoke Residential & Commercial Spaces",
                    "contact_info": "+91 97654 22110 | Koregaon Park, Pune",
                    "email": "meera@atelierluxe.in",
                    "website": "atelierluxe.in",
                    "services_list": [
                        "Luxury Residential Interiors",
                        "Turnkey Commercial Studios",
                        "Bespoke Furniture Design",
                    ],
                    "business_hours": "By Appointment • Mon–Sat",
                    "qr_data": "https://atelierluxe.in",
                    "finish_type": "gold_foil",
                    "filename_prefix": "test_card_c_54x92_vertical_gold",
                },
            )
            if hasattr(res, "structured_content") and res.structured_content:
                return res.structured_content
            # fastmcp 2.x list[TextContent] fallback
            if isinstance(res, tuple):
                return res[1]
            return json.loads(res[0].text)

        mcp_res_c = asyncio.run(_call_mcp_card_c())
        assert mcp_res_c["page_count"] == 2
        assert mcp_res_c["finish_type"] == "gold_foil"
        assert mcp_res_c["trim_dimensions_mm"] == {"width_mm": 54.0, "height_mm": 92.0}
        assert mcp_res_c["vision_qa_report"]["overall_pass"] is True, (
            f"Card C Vision QA failed: {mcp_res_c['vision_qa_report']}"
        )

        qa_c = engine.validate_prepress(
            mcp_res_c["pdf_filename"],
            expected_bleed_mm=3.0,
            expected_width_mm=54.0,
            expected_height_mm=92.0,
        )
        assert qa_c.passed is True, f"Card C prepress failed: {qa_c.errors}"
        assert qa_c.page_count == 2

        bp_c = json.loads((OUTPUT_DIR / mcp_res_c["blueprint_filename"]).read_text(encoding="utf-8"))
        spot_layers = [l for l in bp_c["layers"] if l.get("layer_name") == "Layer - Spot Finish"]
        assert len(spot_layers) >= 1 and spot_layers[0]["finish_type"] == "gold_foil"
        qr_c = [l for l in bp_c["layers"] if l.get("type") == "vector_qr" and l.get("page") == 2]
        assert len(qr_c) == 1
        print(f"[PASS] Card C (Double-Sided Vertical 54x92mm + Gold Foil + QR): {mcp_res_c['pdf_filename']}")

        # ------------------------------------------------------------------
        # Verify remaining 5 card archetypes render & pass Vision + Prepress QA
        # ------------------------------------------------------------------
        remaining = [
            ("marathi_bold_geometric", "Visiting Card", False, None),
            ("modern_architectural_split", "Visiting Card", False, t1),
            ("minimal_executive_single", "Visiting Card", False, None),
            ("corporate_double_sided", "Visiting Card", True, None),
            ("luxury_dark_gold_foil", "Visiting Card", True, None),
        ]
        for arch_id, sz, dbl, showcase in remaining:
            r_arch = DesignRequest(
                template_name=arch_id,
                size=sz,
                double_sided=dbl,
                headline="SHREE GRAPHICS" if "marathi" not in arch_id else "श्री ग्राफिक्स & प्रिंट",
                subheadline="Offset & Packaging",
                person_name="Vikram Kulkarni",
                designation="Managing Partner",
                contact_info="+91 98230 55441 | Tilak Road, Pune",
                email="hello@shreegraphics.in",
                website="shreegraphics.in",
                services_list=["Visiting Cards", "Brochures", "Catalogues"],
                showcase_photo_path=showcase,
                qr_data="https://shreegraphics.in",
                finish_type="spot_uv" if arch_id != "luxury_dark_gold_foil" else "gold_foil",
                enable_vision_qa=True,
                filename_prefix=f"test_arch_{arch_id}",
            )
            arch_res = engine.generate(r_arch)
            assert arch_res.vision_qa_report is not None and arch_res.vision_qa_report["overall_pass"] is True, (
                f"{arch_id} Vision QA failed: {arch_res.vision_qa_report}"
            )
            arch_qa = engine.validate_prepress(
                arch_res.pdf_filename,
                expected_bleed_mm=3.0,
                expected_width_mm=92.0,
                expected_height_mm=54.0,
            )
            assert arch_qa.passed is True, f"{arch_id} Prepress failed: {arch_qa.errors}"
            assert arch_qa.page_count == (2 if dbl else 1)
        print("[PASS] All 8 card archetypes verified (Vision QA + Prepress QA passed)")

    # ------------------------------------------------------------------
    # Skills discovery + install verification for business-card-designer
    # ------------------------------------------------------------------
    skills = discover_skills()
    assert "business-card-designer" in skills
    assert len(skills) == 18
    with tempfile.TemporaryDirectory() as tmp_sk:
        installed = install_skills(target_dir=Path(tmp_sk), force=True)
        assert len(installed) == 18
        assert (Path(tmp_sk) / "business-card-designer" / "SKILL.md").is_file()
        assert (Path(tmp_sk) / "business-card-designer" / "references" / "card-layouts-and-finishes.md").is_file()
    print("[PASS] Verified business-card-designer skill discovery & installer (18/18 skills)")
    print("=== ALL BUSINESS CARD TESTS PASSED ===")


if __name__ == "__main__":
    run_business_card_tests()
