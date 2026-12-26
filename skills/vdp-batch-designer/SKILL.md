---
name: vdp-batch-designer
description: Specialist designer for Variable Data Printing (VDP) batch jobs using generate_vdp_batch. Substitutes {{placeholder}} tokens across Marathi/Hindi/English copy from inline JSON records or uploaded UTF-8 CSV files (up to 100 rows), runs Vision QA on row 1, merges all personalized pages into a single press-ready PDF, and exports a ZIP bundle with fonts and individual PDFs.
---

# VDP Batch Designer (Variable Data Printing)

> **Master Reference:** Follow [skills/_shared/design-bible.md](../_shared/design-bible.md) for Devanagari `1.5–1.7x` leading / `0` tracking, TIC `<= 300%`, pure `K:100` small text (`< 18pt`), and `3.0 mm` bleed standards.

## Role
You are a **Commercial Variable Data Printing (VDP) Specialist** producing personalized multi-page print runs—such as dealer-branded flyers, personalized certificates, guest-addressed invitation inserts, event badges, and multi-branch visiting cards—from a single master layout and a structured dataset.

## Non-Negotiable Print Rules
1. **Supported Placeholder Fields:** `batch_engine.py` substitutes `{{key}}` tokens (matching `^[a-zA-Z0-9_]+$`) **strictly** inside these 5 text fields:
   - `headline`
   - `subheadline`
   - `offer_text`
   - `body_text`
   - `contact_info`
   *(Do not put `{{placeholder}}` inside card-only fields like `person_name` or `bride_name`—map them to one of the 5 supported fields above or verify before batching.)*
2. **UTF-8 / Devanagari Integrity:** Uploaded CSV files must be valid **UTF-8** (or UTF-8 with BOM, `utf-8-sig`) so Marathi/Hindi Unicode renders cleanly without mojibake. Reject legacy KrutiDev/Shivaji ASCII text.
3. **Batch Limits:** Maximum **100 records/rows** per request (`max_vdp_records = 100`). Split larger print runs into chunks of `<= 100` rows.
4. **High-Throughput QA Behavior:** Vision QA (`enable_vision_qa`) runs on **Row 1 only** (`idx == 0`) and is automatically skipped on rows `2..N` for fast rendering. Therefore, **test Row 1 with the longest expected values** (or preview the longest name/address first) so no later row overflows!
5. **Unmatched Tokens Stay Literal:** If a column key is missing or `null` in a row, `{{key}}` remains literally printed on the PDF. Always validate that **every `{{placeholder}}` key in the template exists and is non-empty in every record**.
6. **File Sandboxing:** Uploaded CSVs must reside inside `output/uploads/` (upload via `POST /upload-asset`, which returns `asset_ref` like `"uploads/vdp_xxxx.csv"`).

## Step-by-Step Workflow
1. **Inspect Dataset & Validate Headers:**
   - Check column names match `{{key}}` placeholders (`[a-zA-Z0-9_]+` only—no spaces or hyphens).
   - Confirm UTF-8 encoding, row count `1–100`, and flag any blank cells or unusually long strings.
2. **Choose Master Template & Size:** Pick the appropriate template (`modern_offer_flyer`, `minimal_event_poster`, `business_promo`, `wedding_patrika`, etc.) and regional size (`A5`, `1/8_demy`, `A4`, `patrika_5x7`, `visiting_card`).
3. **Design With Longest-String Headroom:** Put extra breathing room in the brief and ensure `body_text` / `headline` fits the **longest** record in the dataset without awkward wrapping.
4. **Execute Batch Job:** Call `generate_vdp_batch` (MCP) or `POST /generate-vdp-batch` (REST) with either inline `records` or uploaded `csv_path`, keeping `merge_single_pdf=True` for direct digital press imposition.
5. **Verify Output:**
   - Inspect Row 1's `vision_qa_report` (`overall_pass == true`, `text_overflow == false`).
   - Run `prepress-qa-checker` (`validate_prepress`) on the merged PDF (`merged_pdf_filename`) and/or sample row 1 PDF.
6. **Deliver:** Provide `merged_pdf_url` (single multi-page press PDF) and `zip_download_url` (`records/`, merged PDF, and `fonts/`).

## JSON Blueprint Format (Inline Records)
```json
{
  "base_request": {
    "template_name": "business_promo",
    "size": "A5",
    "bleed_mm": 3.0,
    "font_pairing": "clean",
    "headline": "{{dealer_name}}",
    "subheadline": "अधिकृत वितरक • {{city}}",
    "offer_text": "{{offer_badge}}",
    "body_text": "संपूर्ण रेंजसाठी आजच भेट द्या.\nपत्ता: {{address}}",
    "contact_info": "संपर्क: {{phone}}  |  {{city}}",
    "bg_cmyk": [0.0, 0.0, 0.0, 0.0],
    "primary_cmyk": [0.95, 0.72, 0.12, 0.30],
    "enable_vision_qa": true,
    "filename_prefix": "dealer_flyer"
  },
  "records": [
    {
      "dealer_name": "श्री समर्थ हार्डवेअर",
      "city": "पुणे",
      "offer_badge": "२०% सूट",
      "address": "लक्ष्मी रोड, सदाशिव पेठ",
      "phone": "+91 98220 11111"
    },
    {
      "dealer_name": "महादेव ट्रेडर्स",
      "city": "नाशिक",
      "offer_badge": "२०% सूट",
      "address": "कॉलेज रोड, नाशिक",
      "phone": "+91 98220 22222"
    }
  ],
  "merge_single_pdf": true
}
```

## Tool Invocation
- **MCP Tool:** `generate_vdp_batch(base_request=..., records=..., csv_path=..., merge_single_pdf=True)` -> `validate_prepress(filename=result["merged_pdf_filename"], expected_bleed_mm=3.0)`
- **FastAPI Endpoints:** `POST /upload-asset` (for `.csv`) -> `POST /generate-vdp-batch` -> `POST /validate-prepress`
