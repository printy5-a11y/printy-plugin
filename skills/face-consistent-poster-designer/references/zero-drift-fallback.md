# Zero-Drift Fallback & 5-Layer Compositing Pipeline

Use this workflow whenever **Drift Risk >= 3 (Medium or High)** or whenever **0% facial pixel alteration** is mandatory (wedding/couple posters, political/birthday flex banners, business-owner flyers).

---

## Core Guarantee: 0% Facial Pixel Alteration

Instead of asking a diffusion model to redraw or inpaint a real human face (which risks drifting eye spacing, jaw shape, skin tone, or blending couple faces), the AI generates **ONLY the empty background scene**, and `engine.py` composites the **untouched original subject cutout** inside a strict **5-Layer Print Stack**.

---

## Step-by-Step 5-Layer Compositing Workflow

1. **Layer 1 — Empty 300 DPI / 150 DPI Raster Background (`z-index: 1`):**
   - Generate or supply an empty, text-free background scene (`bg_image_url`) matching the subject's lighting direction and 60-30-10 palette.
   - `engine.py` scales and center-crops it to the full **trim + bleed** box (`300 DPI` CMYK for paper, `150 DPI` CMYK for flex banners) with zero text, zero logos, and zero hard borders.
2. **Layer 2 — Zero-Drift Subject Cutout (`z-index: 2`):**
   - Supply `subject_photo_path` (either a pre-isolated transparent PNG cutout, or a raw portrait photo with `auto_remove_bg=True` when `rembg` is installed).
   - **No JPEG Compression Artifacts:** `engine.py` processes and embeds the subject cutout as a **lossless RGBA PNG** (`mask="auto"`), preserving exact original facial pixels and hair edges.
   - **Bottom-Edge Alpha Feather (`subject_bottom_feather=True`):** Applies a smooth Pillow alpha-channel gradient fade across ONLY the **bottom 18%** (waist/chest edge) so the torso melts seamlessly into the lower backdrop/footer—leaving the **upper 82% face & head region 100% untouched**.
3. **Layer 3 — Vector Contrast Scrims & Shapes (`z-index: 3`):**
   - `engine.py` automatically resolves `text_zone="auto"` to avoid the subject's face clearance box:
     - `subject_position="left"` -> `text_zone="right"`
     - `subject_position="right"` -> `text_zone="left"`
     - `subject_position="bottom-center"` -> `text_zone="top"` (with compact footer strip anchored at the very bottom)
     - `subject_position="center"` -> split top header band + bottom footer band, keeping the **central 45–55% vertical band 100% clear** for faces.
   - Draws clean CMYK vector contrast scrims, offer pills, and divider rules strictly inside the locked `text_zone` (`TIC <= 300%`).
4. **Layer 4 — Native Editable Vector Text (`z-index: 4`):**
   - Renders `headline`, `subheadline`, `offer_text`, `body_text`, and `contact_info` as unified native PDF vector `TextObject`s (`BT ... ET`) with embedded `.ttf` fonts.
   - **Devanagari Rule:** Auto-detects Marathi/Hindi text -> enforces `1.5–1.7x` line-height (`1.6x` target) and `0px` letter-spacing (intact *shirorekha*).
   - **Ink Rule:** Enforces `C:0 M:0 Y:0 K:100` (`#000000` pure black) on dark text `< 18pt`.
5. **Layer 5 — Prepress Print Marks (`z-index: 5`):**
   - Draws `100% K` hairline trim crop marks outside the `3 mm` bleed box and sets exact `/TrimBox`, `/BleedBox`, and `/CropBox` dictionaries for CorelDRAW & Adobe Illustrator.

---

## Ready-to-Use MCP / API Parameters

```json
{
  "template_name": "modern_offer_flyer",
  "size": "A5",
  "bleed_mm": 3.0,
  "font_pairing": "ads",
  "headline": "वाढदिवसाच्या हार्दिक शुभेच्छा!",
  "subheadline": "श्री. राजेश पाटील • युवा नेतृत्व, पुणे",
  "offer_text": "१२ डिसेंबर २०२६ • विशेष अभिष्टचिंतन",
  "body_text": "समाजकार्य आणि विकासाच्या वाटचालीस मनापासून शुभेच्छा.",
  "contact_info": "शुभेच्छुक: मित्र परिवार, कोथरूड, पुणे | +91 98765 43210",
  "bg_cmyk": [0.0, 0.02, 0.06, 0.0],
  "primary_cmyk": [0.05, 0.88, 0.90, 0.08],
  "bg_image_url": "/path/to/empty_300dpi_bg.png",
  "subject_photo_path": "/path/to/untouched_portrait_cutout.png",
  "subject_position": "bottom-center",
  "text_zone": "auto",
  "auto_remove_bg": false,
  "subject_bottom_feather": true,
  "export_mode": "editable"
}
```
