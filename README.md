# AI Print-Ready Design Plugin

Production-ready Python backend API (**FastAPI**) and **MCP Server** (`fastmcp`) that lets ChatGPT (Custom GPT Actions), Gemini (Function Calling), Claude, Cursor, and Antigravity generate **100% editable, prepress-compliant CMYK vector PDFs** (flyers, posters, and visiting cards) with zero text fragmentation in **CorelDRAW** and **Adobe Illustrator**.

---

## Key Capabilities

- **Zero Text Fragmentation:** All headlines, subheadlines, callouts, body paragraphs, and contact strips are rendered as unified native PDF vector `TextObject`s (`BT ... ET`) with embedded TrueType fonts—never flattened into raster images or split word-by-word.
- **CMYK Prepress Standards:** Native `CMYKColor` ink definitions (0–100%), exact `/TrimBox`, `/BleedBox`, and `/CropBox` PDF page geometry, configurable `3mm` bleed on all 4 sides, and crisp `100% K` (`[0, 0, 0, 100]`) trim crop marks outside the bleed margin.
- **7 Designer-Grade Grid Templates (`templates.py`):**
  - `modern_offer_flyer` — Swiss promotional flyer with top brand band, offer pill, structured body card, and footer strip.
  - `minimal_event_poster` — Editorial poster with continuous vertical spine, geometric emblem, and clean typographic hierarchy.
  - `business_promo` — Executive split-panel layout that adapts cleanly between portrait flyers and landscape cards.
  - `corporate_card` — Precision two-zone Visiting Card (`92x54mm`, 5mm safe margin) & 8 Single/Double-Sided Business Card Archetypes (`marathi_vyapari_classic`, `bilingual_back_grid`, `luxury_dark_gold_foil`, `vertical_modern_portrait`, etc.).
  - `wedding_patrika` — Symmetric Indian/Marathi/Hindi/English wedding invitation (`Lagna Patrika 5x7` / `6x8`) with double ceremonial frame and Devanagari typography.
  - `tshirt_print_11x14` — Apparel & T-shirt print layout (`11x14` inches / `279.4x355.6mm`) with crisp separated vector typography.
  - `flex_banner` — Large-format outdoor flex/hoarding layout (`150 DPI` CMYK bottom raster + mandatory vector contrast scrim).
- **Maharashtra Commercial Print Standards (Clarity-First):**
  - **Hybrid 4-Layer Architecture:** `300 DPI` CMYK bottom-layer raster for paper (`100–150 DPI` for large-format flex) extending into bleed, native vector contrast scrims behind text, native vector typography, and `100% K` crop marks.
  - **Regional Size Presets:** `1/8_demy` (`139.7x215.9mm`), `1/4_demy` (`215.9x279.4mm`), `visiting_card` (`92x54mm` standard, `93x56mm` large, vertical `54x92mm` / `56x93mm`, `5mm` safe margin), `patrika_5x7` (`127x177.8mm`), `patrika_6x8` (`152.4x203.2mm`), `tshirt_11x14` (`279.4x355.6mm`), and `flex_custom` (custom feet).
  - **Ink & Devanagari Clarity:** Enforces `TIC <= 300%`, `C:0 M:0 Y:0 K:100` for dark text `< 18pt`, and `1.5–1.7x` Devanagari line-height with `0` letter-spacing (intact *shirorekha*) across `Mukta`, `Khand`, `YatraOne`, `Hind`, and `NotoSansDevanagari` paired with `Inter`, `Montserrat`, and `Poppins`.
- **Role-Based AI Agent Skills (`skills/`) + Master Design Bible (`skills/_shared/design-bible.md`):** Modular `SKILL.md` skills backed by `POST /validate-prepress` and MCP `validate_prepress`.
- **Multi-Language & Devanagari (Marathi/Hindi) Support:** Automatic `.ttf` discovery from `fonts/` (bundled with `NotoSans` and `NotoSansDevanagari`, plus auto-download fallback and `uharfbuzz` Devanagari conjunct/matra shaping).
- **Optional 300 DPI Bottom-Layer Background Image:** Converts `bg_image_url` (HTTP/HTTPS URL or local file path) to **300 DPI CMYK**, center-cropped to cover the full bleed box strictly on the bottom layer beneath all vector shapes and text.
- **Smart Export Bundle (`.zip`):** Every generation produces both a standalone CMYK PDF and a `.zip` bundle containing the PDF + the exact `.ttf` font files used + `PREPRESS_INFO.txt` to prevent font substitution in CorelDRAW and Adobe Illustrator.

---

## Project Structure

```text
.
├── engine.py          # 5-Layer CMYK vector PDF engine, Vision QA auto-fix loop, blueprint JSON exporter
├── prepress.py        # Prepress QA Validator facade (TIC <= 300%, Pure K:100, bleed, fonts)
├── vision_qa.py       # Module 1: PyMuPDF PDF-to-PNG preview + Gemini Vision / Offline Pillow QA loop
├── face_detector.py   # Module 2: OpenCV multi-face exclusion-zone solver + Imagen/Pillow studio BG generator
├── batch_engine.py    # Module 4: Multi-size campaign auto-resizer + UTF-8 CSV Variable Data Printing (VDP)
├── bridge/
│   ├── coreldraw_bridge.py # Module 3: Windows CorelDRAW COM .cdr reconstructor + cross-platform --dry-run
│   └── README_CDR_BRIDGE.md
├── templates.py       # Pre-built Swiss/Patrika/Apparel/Social templates, page sizes, and Pydantic schemas
├── main.py            # FastAPI REST API (/generate-design, /generate-multi-size, /generate-vdp-batch, /export-cdr-bridge, /assess-face-drift, /validate-prepress)
├── mcp_server.py      # FastMCP server exposing all design, batch, VDP, CorelDRAW bridge & QA tools
├── install_skills.py  # CLI installer to copy skills + references/ + _shared/design-bible.md recursively
├── scripts/
│   ├── download_fonts.py    # Auto-downloader for Marathi (Mukta, Khand, YatraOne, Hind, NotoDeva) & English TTFs
│   ├── test_business_card.py # End-to-end verification for 92x54 / 93x56 / 54x92 Single & Double-Sided Cards
│   ├── test_face_poster.py  # End-to-end verification for 5-Layer Zero-Drift Face-Consistent Posters
│   └── test_next_level.py   # End-to-end verification suite for Modules 1-4
├── skills/            # Modular role-based AI Agent Skills (SKILL.md files)
│   ├── _shared/design-bible.md
│   ├── business-card-designer/
│   │   ├── SKILL.md
│   │   └── references/card-layouts-and-finishes.md
│   ├── creative-director/SKILL.md
│   ├── face-consistent-poster-designer/
│   │   ├── SKILL.md
│   │   └── references/ (identity-lock-protocol.md, prompt-templates.md, zero-drift-fallback.md)
│   ├── flyer-poster-designer/SKILL.md
│   ├── flex-banner-designer/SKILL.md
│   ├── social-media-post-designer/SKILL.md
│   ├── wedding-card-designer/SKILL.md
│   ├── tshirt-print-designer/SKILL.md
│   ├── multi-size-campaign-designer/SKILL.md
│   ├── vdp-batch-designer/SKILL.md
│   ├── coreldraw-cdr-bridge/SKILL.md
│   ├── prepress-qa-checker/SKILL.md
│   ├── print-size-dpi-checker/SKILL.md
│   ├── print-cost-estimator/SKILL.md
│   ├── color-palette-director/SKILL.md
│   ├── rgb-cmyk-converter/SKILL.md
│   ├── color-contrast-accessibility/SKILL.md
│   └── color-separation-prepress/SKILL.md
├── test_generate.py   # End-to-end test suite + sample CMYK PDF generators
├── fonts/             # TrueType (.ttf) fonts (Noto Sans + Noto Sans Devanagari included/auto-fetched)
├── output/            # Generated .pdf and _bundle.zip exports
├── requirements.txt   # Python dependencies
└── Dockerfile         # Container ready for Render / Railway deployment
```

---

## Local Setup & Run

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, checks, and pull request guidance. The GitHub Actions workflow runs the security and MCP verification suite on pushes and pull requests targeting `main`.

### 1. Create a virtual environment & install dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

> **Download Full Design Bible Font Suite:** Run `.\.venv\Scripts\python.exe scripts\download_fonts.py` to download and verify all 17 Marathi/Devanagari (`Mukta`, `NotoSansDevanagari`, `Khand`, `YatraOne`, `Hind`) and English (`Inter`, `Montserrat`, `Poppins`, `NotoSans`) `.ttf` files into `fonts/`. You can also drop any custom `.ttf` into `fonts/`.

### 2. Generate Sample A5 CMYK Flyer & Verify Everything

```powershell
.\.venv\Scripts\python.exe test_generate.py
```

Open the generated `output/sample_a5_flyer_*.pdf` in **CorelDRAW** or **Adobe Illustrator** (install the `.ttf` fonts from `output/sample_a5_flyer_*_bundle.zip` first if not already installed on your system) to inspect the editable vector text blocks, 3mm bleed, and 100% K crop marks.

### 3. Start the FastAPI Server & Test via Swagger UI

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

- **Swagger UI:** http://localhost:8000/docs
- **OpenAPI JSON:** http://localhost:8000/openapi.json
- **List Templates:** `GET http://localhost:8000/templates`
- **Generate Design:** `POST http://localhost:8000/generate-design`
- **Validate Prepress:** `POST http://localhost:8000/validate-prepress`
- **Download File:** `GET http://localhost:8000/download/{filename}`

Example `POST /generate-design` payload:
```json
{
  "template_name": "modern_offer_flyer",
  "size": "A5",
  "bleed_mm": 3.0,
  "headline": "FESTIVE STUDIO SALE",
  "subheadline": "Handcrafted Prints & Custom Packaging",
  "offer_text": "FLAT 40% OFF • THIS WEEKEND",
  "body_text": "Visit our studio for custom stationery, wedding suites, and commercial print packages.",
  "contact_info": "+91 98765 43210  |  FC Road, Pune  |  www.atelierprint.in",
  "bg_cmyk": [0, 2, 5, 0],
  "primary_cmyk": [0, 88, 95, 0]
}
```

---

## AI Platform Integrations

### 1. ChatGPT Integrations (Remote MCP, Responses API & Custom GPT Actions)
See [CHATGPT_MCP_SETUP.md](CHATGPT_MCP_SETUP.md) for separate, detailed setup guides for:
- **ChatGPT Remote MCP Connector** (`https://printy-plugin.onrender.com/mcp` + Bearer `MCP_AUTH_TOKEN`)
- **OpenAI Responses API Remote MCP** (`type: "mcp"` pointing to `/mcp`)
- **ChatGPT Custom GPT Actions (REST/OpenAPI)** (`https://printy-plugin.onrender.com/openapi.json` + Bearer `API_AUTH_TOKEN`)

### 2. Gemini (Function Calling)
Use `/openapi.json` (`POST /generate-design` and `GET /templates` schemas) to declare `generate_print_design` and `list_print_templates` tools in the Gemini API (`google-genai`), and forward tool calls to your deployed endpoint.

### 3. Claude Desktop / Cursor / Antigravity (MCP Server)
Add the following entry to your MCP configuration (`claude_desktop_config.json`, `.cursor/mcp.json`, or Antigravity MCP config), adjusting paths for your machine:

```json
{
  "mcpServers": {
    "print-design-plugin": {
      "command": "D:\\Plugin\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Plugin\\mcp_server.py"],
      "env": {
        "PUBLIC_BASE_URL": "http://localhost:8000"
      }
    }
  }
}
```

To run the combined REST + Remote Streamable HTTP MCP server (`http://localhost:8000/mcp`):
```powershell
.\.venv\Scripts\python.exe main.py
```

Or to run standalone FastMCP over Streamable HTTP on port `8001`:
```powershell
.\.venv\Scripts\python.exe mcp_server.py --transport http --port 8001
```

#### Remote MCP (Zero Local Setup for Public Users)
See [DEPLOYMENT.md](DEPLOYMENT.md), [SECURITY.md](SECURITY.md), and [CHATGPT_MCP_SETUP.md](CHATGPT_MCP_SETUP.md). Configure environment variables using [`.env.example`](.env.example), then connect via Streamable HTTP + Bearer auth:
```json
{
  "mcpServers": {
    "print-design-plugin": {
      "url": "https://printy-plugin.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_MCP_AUTH_TOKEN>"
      }
    }
  }
}
```

---

## Modular AI Agent Skills (`skills/`)

The `skills/` folder provides 18 specialized, role-based `SKILL.md` agent skills. Most design and production skills use the project's generation, campaign, VDP, bridge, and prepress tools. Advisory skills include `print-size-dpi-checker`, `print-cost-estimator`, `color-palette-director`, `rgb-cmyk-converter`, `color-contrast-accessibility`, and `color-separation-prepress`. They clearly distinguish guidance and arithmetic from automated image analysis, ICC-managed conversion, calibrated proofing, or live vendor pricing, which the current API does not provide.

| Skill | Role | Target Templates & Sizes | When to Use |
| :--- | :--- | :--- | :--- |
| `creative-director` | Lead Art Director & Router | All templates & sizes | Vague client briefs needing clarification, grid/whitespace discipline, and routing |
| `business-card-designer` | Commercial Visiting & Business Card Specialist | 8 Card Archetypes (`92x54mm`, `93x56mm`, `54x92mm`, `56x93mm`) | Single-sided & double-sided visiting cards with Vector QR (`segno`), Spot UV/Gold Foil, and Marathi+English text |
| `face-consistent-poster-designer` | Face-Consistent Prompt Architect & 5-Layer Compositor | 5-Layer Zero-Drift Pipeline (`A5`, `A4`, `1/8_demy`, `flex_custom`) | Any poster/banner/flyer featuring uploaded real person, couple, portrait, or owner photo(s) |
| `flyer-poster-designer` | Commercial Print Designer | `modern_offer_flyer`, `minimal_event_poster`, `business_promo` (`A4`, `A5`, `1/8 Demy`, `1/4 Demy`) | Sales flyers, event posters, B2B promos, and handbills |
| `flex-banner-designer` | Large-Format Outdoor Signage Specialist | `flex_banner` (`6x4ft`, `10x4_ft_flex`, custom ft up to ~16.4ft) | Shop-front flex boards, hoardings, and event backdrops (`150 DPI`, `25.4–50.8mm` bleed/patti margin) |
| `social-media-post-designer` | Digital & Social Creative Designer | `ig_story_9x16`, `ig_post_4x5` (`bleed_mm=0.0`, `150 DPI`) | Instagram Stories, Reels covers, WhatsApp Status, and portrait Feed posts |
| `wedding-card-designer` | Indian / Marathi Patrika Designer | `wedding_patrika` (`patrika_5x7`, `patrika_6x8`, classic & photo themes) | Marathi, Hindi, English, or bilingual wedding invitations with Devanagari fonts |
| `tshirt-print-designer` | Apparel & Merch Designer | `tshirt_print_11x14` (`11x14` in, `Custom`) | Front/back T-shirt graphics, screen print & DTG layouts |
| `multi-size-campaign-designer` | Campaign Auto-Resize Specialist | `generate_multi_size_campaign` (up to 12 sizes/ZIP) | Turning one brief into paper, card, flex, and social variants in one ZIP |
| `vdp-batch-designer` | Variable Data Printing Specialist | `generate_vdp_batch` (CSV / JSON `{{placeholder}}`, up to 100 rows) | Personalized dealer flyers, certificates, invites, and multi-page press PDFs |
| `coreldraw-cdr-bridge` | CorelDRAW COM Integration Operator | `export_to_coreldraw` (`<id>_blueprint.json` -> `.cdr`) | Windows 4-layer `.cdr` reconstruction and cross-platform coordinate dry-run checks |
| `prepress-qa-checker` | Prepress Production Auditor | `validate_prepress` on any generated PDF | Auditing CMYK mode, bleed, 100% K crop marks, TIC <= 300%, and embedded TTF fonts before printing |
| `print-size-dpi-checker` | Raster Resolution Adviser | Pixel dimensions against requested trim size, bleed, and medium | Checking effective DPI and minimum pixel dimensions before placing raster artwork |
| `print-cost-estimator` | Indicative Print Estimator | User-supplied vendor rates, quantity, substrate, size, and finishing | Building a transparent estimate with shown calculations and exclusions |
| `color-palette-director` | Brand & Campaign Color Direction | Brand brief, audience, medium, and palette roles | Developing a coherent palette and print-proofing guidance |
| `rgb-cmyk-converter` | RGB-to-CMYK Adviser | Supplied HEX/sRGB values and optional printer ICC profile | Giving an approximate CMYK starting point and explaining profile limits |
| `color-contrast-accessibility` | Contrast & Legibility Adviser | Foreground/background colors for screen or print | Reviewing digital WCAG contrast or print legibility with suitable caveats |
| `color-separation-prepress` | Color Production Handoff Adviser | Process/spot requirements, substrate, profile, black, and vendor specs | Preparing a separation checklist and flagging items needing printer confirmation |

### 5-Layer Zero-Drift Print Compositing & Face Drift Risk API

For posters featuring real human portraits or couples, use `POST /assess-face-drift` (MCP `assess_face_drift_risk`) and pass the 5-layer compositing parameters to `POST /generate-design` (MCP `generate_print_design`):

- **`POST /assess-face-drift`**: Evaluates `subject_count`, `background_change`, `lighting_change`, `outfit_change`, and `pose_or_expression_change` on the `0–10` Drift Risk rubric and returns `drift_score`, `risk_level` (`Low` / `Medium` / `High`), and `use_zero_drift_cutout`.
- **5-Layer Zero-Drift Parameters on `POST /generate-design`:**
  - `subject_photo_path` (`str | null`): Local path or URL to transparent PNG cutout or portrait photo (Layer 2, embedded as lossless RGBA PNG).
  - `subject_position` (`"bottom-center" | "left" | "right" | "center"`): Anchor zone for the portrait.
  - `text_zone` (`"auto" | "top" | "bottom" | "left" | "right"`): Face-clearance safe text placement (`"auto"` locks text away from `subject_position`).
  - `auto_remove_bg` (`bool`, default `false`): Optional background removal via `rembg` when installed (graceful warning fallback if not installed).
  - `subject_bottom_feather` (`bool`, default `true`): Smooth bottom 18% alpha feathering so waist/chest blends cleanly without touching the upper 82% face region.
  - `export_mode` (`"editable" | "print"`, default `"editable"`): Native editable vector text + `.ttf` font ZIP bundle.
  - `enable_vision_qa` (`bool`, default `true`) & `max_qa_retries` (`int`, default `2`): Runs Module 1 PyMuPDF preview + Gemini Vision / Offline Pillow QA auto-fix loop.
  - `auto_generate_bg` (`bool`, default `false`) & `bg_prompt` (`str | null`): Generates a clean, text-free 300 DPI backdrop via Imagen or offline studio gradient + paper grain.

### Modules 1–4 Commercial Print Endpoints & Tools
- **Vision QA (`vision_qa.py`):** Renders `output/<id>_preview.png` (`150 DPI`) via PyMuPDF and runs Gemini Vision (when `GEMINI_API_KEY` is set) or Offline Pillow WCAG luminance & safe-margin/face-IoU inspection, automatically applying `shrink_font_10pct`, `boost_scrim_opacity`, `shift_text_zone`, or `increase_line_height`.
- **OpenCV Face-Zone Solver (`face_detector.py`):** Computes multi-face exclusion boxes (+22% headroom for hair/pheta/mukut) and selects the largest collision-free `text_zone` automatically.
- **CorelDRAW `.cdr` Bridge (`POST /export-cdr-bridge` / `export_to_coreldraw`):** Reconstructs `output/<id>_blueprint.json` into a 4-layer native `.cdr` file via Windows COM (`bridge/coreldraw_bridge.py`), with `--dry-run` coordinate verification on non-Windows/headless machines.
- **Multi-Size Campaign Auto-Resize (`POST /generate-multi-size` / `generate_multi_size_campaign`):** Adapts one brief across `["1/8_demy", "A4", "visiting_card", "10x4_ft_flex", "ig_story_9x16"]` with automatic DPI, bleed, aspect-ratio reflow, and proportional font scaling.
- **Variable Data Printing (`POST /generate-vdp-batch` / `generate_vdp_batch`):** Replaces `{{placeholder}}` tokens from inline JSON records or UTF-8 CSV files and exports a merged multi-page press PDF + ZIP bundle.

### Installing Skills (`install_skills.py`)

List available skills:
```powershell
.\.venv\Scripts\python.exe install_skills.py --list
```

Install all skills into `.claude/skills/` (default):
```powershell
.\.venv\Scripts\python.exe install_skills.py --force
```

Install specific skills or target another AI platform:
```powershell
# Cursor workspace skills (.cursor/skills/)
.\.venv\Scripts\python.exe install_skills.py --preset cursor --force

# Antigravity workspace skills (.agent/skills/)
.\.venv\Scripts\python.exe install_skills.py --preset antigravity --force

# Global user skills (~/.claude/skills, ~/.cursor/skills, or ~/.gemini/antigravity/skills)
.\.venv\Scripts\python.exe install_skills.py --preset claude --global --force

# Specific skills only into a custom folder
.\.venv\Scripts\python.exe install_skills.py --skills creative-director wedding-card-designer --target D:\my-project\.claude\skills
```

### Platform Setup & Example Prompts

#### 1. Claude Code
1. Run `python install_skills.py --preset claude --force` (copies into `.claude/skills/`) and ensure the MCP server in `mcp_server.py` is registered.
2. Claude Code automatically loads matching skills based on your prompt.

#### 2. Cursor
1. Run `python install_skills.py --preset cursor --force` (copies into `.cursor/skills/`) and add `mcp_server.py` to `.cursor/mcp.json`.

#### 3. Antigravity
1. Run `python install_skills.py --preset antigravity --force` (or `--global --force` for `~/.gemini/antigravity/skills/`).
2. Register `mcp_server.py` in Antigravity's MCP configuration.

#### 4. ChatGPT Custom GPTs
1. Import `/openapi.json` into your Custom GPT Action (exposing `list_print_templates`, `generate_print_design`, and `validate_prepress`).
2. Paste the **Role**, **Non-Negotiable Print Rules**, and **JSON Blueprint Format** from `skills/creative-director/SKILL.md` (and your chosen specialist skill) into the Custom GPT's **Instructions**.

#### Example Prompts to Test Each Skill
- **Creative Director:** *"I run a boutique coffee roastery in Pune and need something for our weekend tasting launch. Make it look clean and editorial, not AI-generated."*
- **Face-Consistent Poster Designer (Marathi + English Couple/Birthday):** *"Use `face-consistent-poster-designer` to design an A5 Marathi + English anniversary/birthday poster using `couple_cutout.png` (`subject_position="bottom-center"`, `text_zone="auto"`, `subject_bottom_feather=True`). Headline: `वाढदिवस आणि लग्न वाढदिवस शुभेच्छा!`, Subheadline: `Aarav & Meera • Forever Together`, assess drift risk first, generate the 5-layer CMYK PDF, and validate prepress."*
- **Business Card Designer (92x54 / 93x56 Single & Double-Sided):** *"Use `business-card-designer` to create a double-sided `93x56mm` `bilingual_back_grid` visiting card (`double_sided=True`) for 'Shree Mahalaxmi Printers' with English contact on Front, Marathi services list + shop hours + native Vector QR code (`qr_data`) on Back."*
- **Flyer & Poster Designer:** *"Use `flyer-poster-designer` to create an A5 `modern_offer_flyer` for a Diwali Furniture Expo with 30% off, 3mm bleed, and warm cream + crimson CMYK."*
- **Wedding Card Designer:** *"Use `wedding-card-designer` to design a Marathi `wedding_patrika` A5 card for चि. रोहन आणि चि. सौ. का. स्नेहा on 20 Dec 2026 in Pune, then validate prepress."*
- **T-Shirt Print Designer:** *"Use `tshirt-print-designer` to build an 11x14 inch black-tee back print graphic for 'CRAFTED IN MOTION' with gold-yellow CMYK ink."*
- **Prepress QA Checker:** *"Run `prepress-qa-checker` on `sample_a5_flyer_0331796b.pdf` and verify CMYK mode, 3mm bleed, 100% K crop marks, and embedded fonts."*

---

## Deploying to GitHub & Cloud (Render / Railway / Remote MCP)

- **1-Click Render Blueprint:** Includes [`render.yaml`](render.yaml) and [`Dockerfile`](Dockerfile) exposing both the REST API (`/docs`, `/generate-design`, `/download/{filename}`) and Remote Streamable HTTP MCP (`/mcp`) on `$PORT`.
- **Step-by-step GitHub + Public Hosting Guide:** See [deploy/REMOTE_MCP_SETUP.md](deploy/REMOTE_MCP_SETUP.md).

```bash
docker build -t ai-print-design-plugin .
docker run -p 8000:8000 -e PUBLIC_BASE_URL=https://your-domain.com ai-print-design-plugin
```
