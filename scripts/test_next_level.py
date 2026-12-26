"""End-to-end verification suite for Modules 1-4 (Vision QA, OpenCV Face Solver, CorelDRAW Bridge, Multi-Size & VDP)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFilter
from pypdf import PdfReader

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from batch_engine import generate_multi_size_campaign, generate_vdp_batch
from engine import OUTPUT_DIR, PrintDesignEngine
from face_detector import detect_faces_and_safe_zones
from main import app
from mcp_server import mcp
from templates import DesignRequest


def create_detectable_portrait_png(path: Path) -> None:
    """Create a synthetic portrait RGBA cutout reliably detected by OpenCV Haar frontal face cascade."""
    img = Image.new("RGBA", (800, 1000), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.pieslice([120, 560, 680, 1300], 180, 360, fill=(45, 55, 85, 255))
    d.rectangle([340, 440, 460, 600], fill=(205, 158, 128, 255))
    d.ellipse([240, 130, 560, 500], fill=(225, 178, 146, 255))
    d.pieslice([230, 110, 570, 310], 180, 360, fill=(30, 22, 20, 255))
    d.rectangle([285, 255, 370, 272], fill=(35, 25, 22, 255))
    d.rectangle([430, 255, 515, 272], fill=(35, 25, 22, 255))
    d.ellipse([292, 285, 365, 318], fill=(248, 248, 248, 255))
    d.ellipse([435, 285, 508, 318], fill=(248, 248, 248, 255))
    d.ellipse([315, 288, 342, 315], fill=(32, 24, 20, 255))
    d.ellipse([458, 288, 485, 315], fill=(32, 24, 20, 255))
    d.rectangle([390, 295, 412, 372], fill=(182, 134, 106, 255))
    d.ellipse([376, 362, 396, 378], fill=(150, 102, 82, 255))
    d.ellipse([404, 362, 424, 378], fill=(150, 102, 82, 255))
    d.ellipse([352, 405, 448, 434], fill=(165, 78, 78, 255))
    d.line([(360, 419), (440, 419)], fill=(95, 42, 42, 255), width=4)
    img.filter(ImageFilter.GaussianBlur(radius=1.0)).save(path, format="PNG")


def test_modules_1_to_4() -> None:
    engine = PrintDesignEngine()

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        portrait_path = tmp_path / "synthetic_portrait.png"
        create_detectable_portrait_png(portrait_path)

        # ------------------------------------------------------------------
        # 1. Face Detector + 5-Layer Poster + Auto-BG + Vision QA Loop
        # ------------------------------------------------------------------
        face_info = detect_faces_and_safe_zones(str(portrait_path))
        assert face_info["faces_detected"] >= 1, f"OpenCV failed to detect synthetic face: {face_info}"

        res = engine.generate(
            DesignRequest(
                template_name="modern_offer_flyer",
                size="A5",
                bleed_mm=3.0,
                font_pairing="ads",
                offer_text="भव्य उद्घाटन सोहळा",
                headline="श्री समर्थ मोबाईल अँड इलेक्ट्रॉनिक्स",
                subheadline="Grand Opening • Pune Flagship Store",
                body_text="सर्व नवीन स्मार्टफोन्सवर विशेष सवलत आणि मोफत अ‍ॅक्सेसरीज.",
                contact_info="संपर्क: +91 98220 44556 | एफ.सी. रोड, पुणे",
                subject_photo_path=str(portrait_path),
                subject_position="bottom-center",
                text_zone="auto",
                auto_generate_bg=True,
                bg_prompt="warm subtle festive cream studio background",
                enable_vision_qa=True,
                max_qa_retries=2,
                filename_prefix="nextlevel_face_poster",
            )
        )
        assert res.background_image_applied is True
        assert res.subject_layer_applied is True
        assert res.vision_qa_report is not None
        assert res.vision_qa_report["face_clearance_ok"] is True, res.vision_qa_report
        assert res.vision_qa_report["overall_pass"] is True, res.vision_qa_report
        assert res.preview_filename and (OUTPUT_DIR / res.preview_filename).is_file()
        assert res.blueprint_filename and (OUTPUT_DIR / res.blueprint_filename).is_file()
        blueprint_path = OUTPUT_DIR / res.blueprint_filename
        print(
            f"[PASS] Module 1 & 2 (Face + Auto-BG + Vision QA): {res.pdf_filename} "
            f"(faces={face_info['faces_detected']}, score={res.vision_qa_report['visual_balance_score']}/10, "
            f"mode={res.vision_qa_report['mode_used']})"
        )

        # ------------------------------------------------------------------
        # 2. Module 3: CorelDRAW Bridge CLI Dry-Run & Coordinate Conversion
        # ------------------------------------------------------------------
        cli_proc = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "bridge" / "coreldraw_bridge.py"),
                "--blueprint",
                str(blueprint_path),
                "--dry-run",
            ],
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=True,
        )
        bridge_out = json.loads(cli_proc.stdout)
        assert bridge_out["status"] == "dry_run_ok"
        assert bridge_out["layers_order"] == [
            "Layer 1 - Raster BG",
            "Layer 2 - Subject Cutout",
            "Layer 3 - Vector Shapes",
            "Layer 4 - Editable Text",
        ]
        bp_json = json.loads(blueprint_path.read_text(encoding="utf-8"))
        trim_h = float(bp_json["page"]["trim_height_mm"])
        first_layer = bp_json["layers"][0]
        expected_corel_y1 = round(trim_h - float(first_layer["y_mm"]) - float(first_layer["height_mm"]), 3)
        actual_corel_y1 = bridge_out["converted_operations"][0]["corel_coords"]["corel_y1_mm"]
        assert abs(actual_corel_y1 - expected_corel_y1) < 0.02
        print(f"[PASS] Module 3 (CorelDRAW Bridge --dry-run): {bridge_out['dryrun_log_path']}")

        # ------------------------------------------------------------------
        # 3. Module 4A: Multi-Size Campaign Auto-Resize
        # ------------------------------------------------------------------
        campaign = generate_multi_size_campaign(
            base_request={
                "template_name": "modern_offer_flyer",
                "size": "A5",
                "font_pairing": "ads",
                "offer_text": "MEGA LAUNCH",
                "headline": "दिवाळी धमाका ऑफर २०२६",
                "subheadline": "Up to 40% Off Across All Stores",
                "body_text": "Visit your nearest showroom today.",
                "contact_info": "+91 98765 43210 | Pune",
                "subject_photo_path": str(portrait_path),
                "subject_position": "bottom-center",
                "text_zone": "auto",
                "enable_vision_qa": True,
                "filename_prefix": "nextlevel_camp",
            },
            target_sizes=["1/8_demy", "A4", "10x4_ft_flex"],
        )
        assert campaign["variant_count"] == 3
        camp_zip = OUTPUT_DIR / campaign["zip_filename"]
        assert camp_zip.is_file()
        with zipfile.ZipFile(camp_zip, "r") as zf:
            names = set(zf.namelist())
            for v in campaign["variants"]:
                assert f"pdfs/{v['pdf_filename']}" in names
                assert f"blueprints/{v['blueprint_filename']}" in names
            assert any(n.startswith("fonts/") and n.endswith(".ttf") for n in names)
        print(f"[PASS] Module 4A (Multi-Size Campaign ZIP): {camp_zip} (3 sizes: 1/8_demy, A4, 10x4_ft_flex)")

        # ------------------------------------------------------------------
        # 4. Module 4B: Variable Data Printing (VDP) Batch (Marathi Dealers)
        # ------------------------------------------------------------------
        vdp = generate_vdp_batch(
            base_request={
                "template_name": "business_promo",
                "size": "1/8_demy",
                "font_pairing": "clean",
                "offer_text": "अधिकृत विक्रेता",
                "headline": "{{shop_name}}",
                "subheadline": "शहर: {{city}} • विशेष योजना",
                "body_text": "संपूर्ण महाराष्ट्रात विश्वासार्ह सेवा आणि उत्तम गुणवत्ता.",
                "contact_info": "संपर्क: {{phone}} | {{city}}",
                "enable_vision_qa": True,
                "filename_prefix": "nextlevel_vdp",
            },
            records=[
                {"shop_name": "श्री गणेश ट्रेडर्स", "city": "सांगली", "phone": "98220 11111"},
                {"shop_name": "महाराष्ट्र कृषी केंद्र", "city": "कोल्हापूर", "phone": "98220 22222"},
                {"shop_name": "सह्याद्री इलेक्ट्रॉनिक्स", "city": "सातारा", "phone": "98220 33333"},
            ],
            merge_single_pdf=True,
        )
        assert vdp["record_count"] == 3
        merged_pdf = OUTPUT_DIR / vdp["merged_pdf_filename"]
        vdp_zip = OUTPUT_DIR / vdp["zip_filename"]
        assert merged_pdf.is_file() and vdp_zip.is_file()
        assert len(PdfReader(str(merged_pdf)).pages) == 3
        print(f"[PASS] Module 4B (VDP 3-Page Merged PDF & ZIP): {merged_pdf} | {vdp_zip}")

        # ------------------------------------------------------------------
        # 5. FastAPI & FastMCP Integration Check
        # ------------------------------------------------------------------
        client = TestClient(app)
        r_cdr = client.post(
            "/export-cdr-bridge",
            json={"blueprint_path": res.blueprint_filename, "dry_run": True},
        )
        assert r_cdr.status_code == 200 and r_cdr.json()["status"] == "dry_run_ok"

        r_dl_bp = client.get(f"/download/{res.blueprint_filename}")
        r_dl_png = client.get(f"/download/{res.preview_filename}")
        assert r_dl_bp.status_code == 200 and r_dl_png.status_code == 200

        async def verify_mcp_tools() -> None:
            tools = await mcp.list_tools()
            names = {t.name for t in tools}
            for expected in (
                "list_print_templates",
                "generate_print_design",
                "validate_prepress",
                "assess_face_drift_risk",
                "generate_multi_size_campaign",
                "generate_vdp_batch",
                "export_to_coreldraw",
            ):
                assert expected in names, f"Missing MCP tool: {expected}"

        asyncio.run(verify_mcp_tools())
        print("[PASS] FastAPI (/export-cdr-bridge, /download .json/.png) & all 7 FastMCP tools verified")


if __name__ == "__main__":
    test_modules_1_to_4()
