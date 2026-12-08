# Business Card Zone Geometry, Palettes & Press Finishes

Production specification for all 8 business card archetypes across Indian commercial sizes (`92 × 54 mm`, `93 × 56 mm`, `54 × 92 mm`, `56 × 93 mm`).

---

## 1. Exact Trim, Bleed & Safe-Zone Geometry (mm)

| Metric | `visiting_card_92x54` | `visiting_card_93x56` | `vertical_card_54x92` | `vertical_card_56x93` |
| :--- | :---: | :---: | :---: | :---: |
| **Trim Width × Height** | `92.0 × 54.0` | `93.0 × 56.0` | `54.0 × 92.0` | `56.0 × 93.0` |
| **Bleed Box (+3mm/side)** | `98.0 × 60.0` | `99.0 × 62.0` | `60.0 × 98.0` | `62.0 × 99.0` |
| **Safe Inner Box (5mm margin)** | `82.0 × 44.0` | `83.0 × 46.0` | `44.0 × 82.0` | `46.0 × 83.0` |
| **Safe X Bounds (from left trim)** | `5.0 .. 87.0` | `5.0 .. 88.0` | `5.0 .. 49.0` | `5.0 .. 51.0` |
| **Safe Y Bounds (from top trim)** | `5.0 .. 49.0` | `5.0 .. 51.0` | `5.0 .. 87.0` | `5.0 .. 88.0` |
| **QR Code Target Size (+2mm quiet)** | `14.0 × 14.0` | `14.0 × 14.0` | `15.0 × 15.0` | `15.0 × 15.0` |

---

## 2. Archetype-by-Archetype Zone Map & 60-30-10 CMYK Palettes

### 1. `marathi_vyapari_classic` (Single-Sided)
- **Top Strip (`y: 5..11 mm`):** Left `proprietor_1` (`>= 7.5pt K:100`), Right `proprietor_2` (`>= 7.5pt K:100`).
- **Hero Title (`y: 12..21 mm`):** Centered bold Marathi business name (`14–17pt`).
- **Thumbnail Strip (`y: 22..35 mm`):** Up to 3 rounded white-bordered `product_thumbnails` (`16 × 12 mm` each, `2 mm` white border + `1.5 mm` corner radius). Optional side `showcase_photo_path` cutout.
- **Service Summary (`y: 36..44 mm`):** Up to 3 centered Marathi lines (`6.8–8pt K:100`, `1.5x` Devanagari leading).
- **Footer Address Bar (`y: 45..54 mm` + bleed):** Full-bleed dark charcoal (`C:0 M:0 Y:0 K:85`), crisp white `contact_info` (`>= 6.8pt`).

### 2. `marathi_bold_geometric` (Single-Sided)
- **Top Accent Ribbons (`y: 4..10 mm`):** Dual high-contrast `primary_cmyk` corner tabs for `proprietor_1` & `proprietor_2`.
- **Center Trapezoid Shield (`y: 11..23 mm`):** Dark vector trapezoid (`C:0.10 M:0.10 Y:0.10 K:0.88`) with bold white Marathi headline.
- **Flanking Thumbnails + Service Pill (`y: 24..43 mm`):** Left/right `product_thumbnails` flanking a white rounded pill (`border-radius: 3.5 mm`) holding `body_text` (`K:100`).
- **Bottom Angled Accent Banner (`y: 44..54 mm` + bleed):** High-visibility yellow/accent band (`C:0 M:0.15 Y:0.95 K:0`) with vector location pin icon + `K:100` address.

### 3. `modern_architectural_split` (Single-Sided)
- **Top 58% Zone (`y: 0..31.3 mm`):**
  - Left `58%` width: Dark charcoal panel (`C:0 M:0 Y:0 K:82`) with two-tone `headline` + spaced uppercase `subheadline`.
  - Diagonal `18°` `primary_cmyk` vector stripe separating left panel from right `showcase_photo_path`.
- **Bottom 42% Zone (`y: 31.3..54 mm`):** Crisp white canvas divided by a `0.5pt` vertical rule at `x = 46 mm`:
  - Left column: `person_name` (`11–13pt Bold K:100`) + `designation` (`7.5–8.5pt`) + `primary_cmyk` underline.
  - Right column: Circular `primary_cmyk` vector icon badges (Phone, Email, Address) + `>= 7pt K:100` text.

### 4. `minimal_executive_single` (Single-Sided)
- **50%+ Active Whitespace:** Top-left vector monogram badge (`8 × 8 mm`), clean left-aligned `person_name` + `designation`, bottom `60%` open space for clean 3-line `contact_info` + `email` + `website`. Uncoated back intentionally left blank.

### 5. `corporate_double_sided` (Double-Sided Front + Back)
- **Page 1 (Front):** White base (`60%+` whitespace), diagonal `primary_cmyk` corner accents, centered brand `headline` + full-width dark tagline ribbon (`subheadline`).
- **Page 2 (Back):** Top-left `person_name` + `designation`; top-right miniature monogram; bottom-left icon-led contact stack (Phone, Email, Website, Address); bottom-right `14 × 14 mm` `100% K` Vector QR Code (`2 mm` white quiet zone).

### 6. `bilingual_back_grid` (Double-Sided Front + Back)
- **Page 1 (Front — English/Brand):** 60-30-10 structural header band, English brand `headline`, `person_name`, `designation`, and `proprietor_1` phone.
- **Page 2 (Back — Marathi + Services + QR):** Left `62%` width (`x: 5..57 mm`): Marathi `services_list` bullets (`Hind`/`Mukta`, `1.5x` leading, `0` tracking), landmark address, and `business_hours` (`>= 6.5pt K:100`). Right `26%` width: `14 × 14 mm` Vector QR Code (`2 mm` quiet zone).

### 7. `luxury_dark_gold_foil` (Double-Sided Front + Back)
- **Page 1 (Front):** Matte Rich Black (`C:0.60 M:0.40 Y:0.40 K:1.0`, `TIC = 240% <= 300%`) or Deep Navy (`C:0.95 M:0.80 Y:0.15 K:0.40`, `TIC = 230%`), centered Gold Foil (`C:0.12 M:0.28 Y:0.68 K:0.10`) vector emblem + `headline`, plus `"Layer - Spot Finish"` recorded in `_blueprint.json`.
- **Page 2 (Back):** Soft Ivory (`C:0.02 M:0.03 Y:0.08 K:0.0`) with pure `K:100` contact details, hairline gold divider, and crisp `100% K` Vector QR Code.

### 8. `vertical_modern_portrait` (`54 × 92 mm` / `56 × 93 mm`, Double-Sided)
- **Page 1 (Front):** Top `65%` duotone `primary_cmyk` color block + Spot Finish layer option, stacked `headline` & `subheadline` typography.
- **Page 2 (Back):** Top-aligned `person_name` + `designation`, horizontal `0.75pt` divider rule, middle contact stack (`>= 7pt K:100`), and bottom-centered `15 × 15 mm` Vector QR Code (`2 mm` quiet zone).

---

## 3. Specialty Press Finish Guidelines
- **Spot UV (`spot_uv`) & Gold Foil (`gold_foil`):**
  - Keep minimum foil stroke/line thickness `>= 0.5 pt` (`0.18 mm`) and avoid tiny body text `< 8 pt` inside foil plates.
  - Both finishes emit `"Layer - Spot Finish"` inside `<id>_blueprint.json` for direct separation in CorelDRAW/Illustrator.
- **Matte / Velvet Lamination (`matte_lamination`, `velvet_touch`):**
  - Ideal for `luxury_dark_gold_foil` and `modern_architectural_split` to prevent ink scuffing on high-coverage dark charcoal/black panels.
- **Rounded Corners (`rounded_corners_5mm`):**
  - Requires keeping all text, borders, and QR quiet zones at least `5.0 mm` inside the trim edge so die-cut corners never clip content.
