"""End-to-end verification for the Face-Consistent Poster skill, drift rubric, and 5-layer compositor."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from engine import OUTPUT_DIR, PrintDesignEngine, assess_face_drift_risk
from install_skills import install_skills, parse_frontmatter
from main import app
from mcp_server import mcp
from templates import DesignRequest


def create_temp_300dpi_bg(path: Path, width: int = 1819, height: int = 2551) -> None:
    """Create a smooth 300 DPI RGB gradient background image (zero text, zero borders)."""
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / float(max(1, height - 1))
        r = int(252 - 18 * t)
        g = int(246 - 28 * t)
        b = int(235 - 42 * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    img.save(path, format="PNG", dpi=(300, 300))


def create_temp_portrait_cutout(path: Path, width: int = 900, height: int = 1200) -> None:
    """Create a transparent RGBA PNG placeholder portrait silhouette cutout."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Torso / shoulders
    draw.pieslice([150, 560, 750, 1450], start=180, end=360, fill=(140, 38, 46, 255))
    # Neck
    draw.rectangle([395, 470, 505, 620], fill=(214, 166, 134, 255))
    # Head + face
    draw.ellipse([300, 170, 600, 520], fill=(222, 174, 142, 255))
    # Hair crown
    draw.pieslice([290, 145, 610, 390], start=180, end=360, fill=(38, 28, 26, 255))
    # Eyes & smile landmarks
    draw.ellipse([375, 315, 410, 338], fill=(42, 32, 30, 255))
    draw.ellipse([490, 315, 525, 338], fill=(42, 32, 30, 255))
    draw.arc([395, 385, 505, 445], start=15, end=165, fill=(145, 62, 62, 255), width=6)
    img.save(path, format="PNG")


def verify_skill_and_references() -> None:
    skill_dir = ROOT_DIR / "skills" / "face-consistent-poster-designer"
    skill_md = skill_dir / "SKILL.md"
    assert skill_md.is_file(), f"Missing {skill_md}"
    name, desc = parse_frontmatter(skill_md)
    assert name == "face-consistent-poster-designer", f"Unexpected skill name: {name}"
    assert len(desc) >= 40, "SKILL.md frontmatter description is missing or too short"

    refs = [
        "identity-lock-protocol.md",
        "prompt-templates.md",
        "zero-drift-fallback.md",
    ]
    for ref in refs:
        ref_path = skill_dir / "references" / ref
        assert ref_path.is_file() and ref_path.stat().st_size > 500, f"Reference missing/empty: {ref_path}"

    # Verify install_skills.py recursively copies SKILL.md AND references/
    with tempfile.TemporaryDirectory() as tmp_dir:
        installed = install_skills(
            selected=["face-consistent-poster-designer"],
            target_dir=Path(tmp_dir),
            force=True,
        )
        assert len(installed) == 1
        dest = Path(tmp_dir) / "face-consistent-poster-designer"
        assert (dest / "SKILL.md").is_file()
        for ref in refs:
            assert (dest / "references" / ref).is_file(), f"install_skills missed references/{ref}"
        assert (Path(tmp_dir) / "_shared" / "design-bible.md").is_file()
    print("[PASS] Skill frontmatter, 3 references, and recursive install_skills.py copy verified")


def verify_drift_risk_rubric() -> None:
    # Low Risk (score 1: background only)
    low = assess_face_drift_risk(subject_count=1, background_change=True)
    assert low.drift_score == 1 and low.risk_level == "Low" and low.use_zero_drift_cutout is False

    # Medium Risk (score 4: background +1, lighting +2, couple +1)
    med = assess_face_drift_risk(subject_count=2, background_change=True, lighting_change=True)
    assert med.drift_score == 4 and med.risk_level == "Medium" and med.use_zero_drift_cutout is True

    # High Risk (score 10: all changes + couple)
    high = assess_face_drift_risk(
        subject_count=2,
        background_change=True,
        lighting_change=True,
        outfit_change=True,
        pose_or_expression_change=True,
    )
    assert high.drift_score == 10 and high.risk_level == "High" and high.use_zero_drift_cutout is True

    # Verify FastAPI /assess-face-drift and FastMCP assess_face_drift_risk
    client = TestClient(app)
    resp = client.post(
        "/assess-face-drift",
        json={"subject_count": 2, "background_change": True, "lighting_change": True},
    )
    assert resp.status_code == 200 and resp.json()["risk_level"] == "Medium"

    async def check_mcp_drift() -> None:
        tools = await mcp.list_tools()
        assert "assess_face_drift_risk" in {t.name for t in tools}
        res = await mcp.call_tool(
            "assess_face_drift_risk",
            {"subject_count": 2, "background_change": True, "outfit_change": True, "pose_or_expression_change": True},
        )
        assert bool(res)

    asyncio.run(check_mcp_drift())
    print("[PASS] assess_face_drift_risk verified (Low=1, Medium=4, High=10) across Engine, FastAPI, FastMCP")


def verify_5_layer_poster_and_prepress() -> None:
    engine = PrintDesignEngine()
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        bg_path = tmp_path / "temp_300dpi_bg.png"
        cutout_path = tmp_path / "temp_portrait_cutout.png"
        create_temp_300dpi_bg(bg_path)
        create_temp_portrait_cutout(cutout_path)

        req = DesignRequest(
            template_name="modern_offer_flyer",
            size="A5",
            bleed_mm=3.0,
            font_pairing="ads",
            offer_text="१२ डिसेंबर २०२६ • विशेष अभिष्टचिंतन",
            headline="वाढदिवसाच्या हार्दिक शुभेच्छा!",
            subheadline="Aarav Deshmukh • Youth Leadership Forum",
            body_text="समाजकार्य, शिक्षण आणि विकासाच्या नव्या वाटचालीस मनापासून शुभेच्छा.",
            contact_info="शुभेच्छुक: पुणे मित्र परिवार | +91 98765 43210",
            bg_cmyk=[0.0, 0.02, 0.06, 0.0],
            primary_cmyk=[0.05, 0.88, 0.90, 0.08],
            bg_image_url=str(bg_path),
            subject_photo_path=str(cutout_path),
            subject_position="bottom-center",
            text_zone="auto",
            auto_remove_bg=True,  # Verify graceful fallback if rembg is absent
            subject_bottom_feather=True,
            export_mode="editable",
            filename_prefix="test_5layer_face_poster",
        )
        result = engine.generate(req)
        assert result.subject_layer_applied is True
        assert result.background_image_applied is True
        assert result.resolved_text_zone == "top"
        assert result.background_dpi == 300

        pdf_path = OUTPUT_DIR / result.pdf_filename
        zip_path = OUTPUT_DIR / result.zip_filename
        assert pdf_path.is_file() and zip_path.is_file()

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            assert result.pdf_filename in names
            assert any(n.startswith("fonts/") and n.endswith(".ttf") for n in names)

        qa = engine.validate_prepress(
            result.pdf_filename,
            expected_bleed_mm=3.0,
            expected_width_mm=148.0,
            expected_height_mm=210.0,
        )
        print("\n=== Prepress QA Report ===")
        print(f"File: {qa.filename}")
        print(f"Summary: {qa.summary}")
        print(f"Peak TIC: {qa.total_ink_coverage_max_pct}%")
        print(f"Embedded Fonts: {', '.join(qa.embedded_fonts)}")
        for chk in qa.checks:
            print(f"  [{chk.status}] {chk.check}: {chk.detail}")

        assert qa.passed is True, qa.summary
        assert qa.total_ink_coverage_max_pct <= 300.5

        # Also test left / right / center auto text_zone collision avoidance
        for pos, expected_zone in [("left", "right"), ("right", "left"), ("center", "split")]:
            zone_res = engine.generate(
                DesignRequest(
                    template_name="business_promo",
                    size="A5",
                    headline="FACE CLEARANCE TEST",
                    subheadline=f"Subject {pos}",
                    contact_info="+91 98765 00000",
                    subject_photo_path=str(cutout_path),
                    subject_position=pos,  # type: ignore[arg-type]
                    text_zone="auto",
                    subject_bottom_feather=True,
                    filename_prefix=f"test_zone_{pos}",
                )
            )
            assert zone_res.resolved_text_zone == expected_zone

        print("[PASS] 5-Layer A5 Marathi + English Face-Consistent Poster & collision avoidance verified")


def main() -> None:
    verify_skill_and_references()
    verify_drift_risk_rubric()
    verify_5_layer_poster_and_prepress()


if __name__ == "__main__":
    main()
