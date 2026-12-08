# CorelDRAW (.cdr) Desktop Bridge Guide

Reconstruct any AI-generated print design (`output/<id>_blueprint.json`) into a **100% native, layered, editable `.cdr` document** for Windows CorelDRAW (**X7 / 2019 / 2021 / 2024**).

---

## Why Use the `.cdr` Bridge?
While our CMYK PDFs already open cleanly in CorelDRAW as editable vector text, the `.cdr` COM bridge creates **native CorelDRAW named layers**, **bleed guidelines**, **CMYK Uniform Fills**, and **`ParagraphText` Unicode frames** directly via Windows COM automation—eliminating PDF import dialog steps for print-shop operators.

---

## Prerequisites (Windows Print Shop Machine)
1. **Windows 10/11** with **CorelDRAW** installed (X7, 2019, 2020, 2021, 2023, or 2024).
2. **Fonts Installed:** Install the `.ttf` files from `fonts/` (or from the generated `output/<id>_bundle.zip`) into Windows Fonts (`Right-click -> Install for all users`) before running the bridge so Marathi/Devanagari (`Mukta`, `Khand`, `YatraOne`, `Hind`, `NotoSansDevanagari`) and English (`Inter`, `Montserrat`, `Poppins`) render identically.
3. **Python Dependencies:** Ensure `pywin32` is installed in `.venv` (`pip install pywin32`).

---

## Usage

### 1. Dry-Run Verification (Cross-Platform / No CorelDRAW Required)
Validates the blueprint JSON, checks image/font paths, converts top-left blueprint coordinates to CorelDRAW bottom-left coordinates (`corel_y = trim_height_mm - y_mm - height_mm`), and writes `output/<id>_cdr_dryrun.json`:

```powershell
.\.venv\Scripts\python.exe bridge\coreldraw_bridge.py --blueprint output\abc12345_blueprint.json --out output\abc12345.cdr --dry-run
```

### 2. Live CorelDRAW `.cdr` Generation (Windows)
Launches CorelDRAW via COM (`CorelDRAW.Application`), builds all 4 layers bottom-to-top (`Layer 1 - Raster BG` -> `Layer 2 - Subject Cutout` -> `Layer 3 - Vector Shapes` -> `Layer 4 - Editable Text`), adds bleed guidelines, applies CMYK fills, and saves the native `.cdr` file:

```powershell
.\.venv\Scripts\python.exe bridge\coreldraw_bridge.py --blueprint output\abc12345_blueprint.json --out output\abc12345.cdr
```

### 3. Via FastAPI or MCP Server
- **FastAPI:** `POST /export-cdr-bridge` with `{"blueprint_path": "output/<id>_blueprint.json", "dry_run": false}`
- **MCP Tool:** `export_to_coreldraw(blueprint_path="output/<id>_blueprint.json", dry_run=False)`

> If CorelDRAW is not running or you are on Linux/macOS, the bridge automatically falls back to `--dry-run` mode and reports `fallback_reason` cleanly without crashing.
