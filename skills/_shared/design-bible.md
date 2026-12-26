# Maharashtra Commercial Print & Graphic Design Bible

Master reference for all AI print-design specialist skills (`creative-director`, `flyer-poster-designer`, `wedding-card-designer`, `tshirt-print-designer`, and `prepress-qa-checker`). Every generated artwork must follow these rules so outputs look designer-crafted, pass commercial prepress inspection, and open with 100% editable vector typography in **CorelDRAW** and **Adobe Illustrator**.

---

## 1. Visual Hierarchy & Grid Architecture

- **Reading Patterns:**
  - **Z-Pattern:** Mandatory for flyers, promotional posters, flex banners, and visiting cards (top-left brand/offer -> top-right anchor -> diagonal sweep across hero headline -> bottom-left CTA/body -> bottom-right contact).
  - **F-Pattern:** Mandatory for multi-block brochures, menus, and information-dense layouts.
- **Strict 3-Tier Hierarchy:**
  1. **Primary (Hero):** Main headline or offer callout—readable in **2–3 seconds** at arm's length (or roadside distance for flex).
  2. **Secondary:** Subheadline, date/muhurta, key highlights, or badge.
  3. **Tertiary:** Supporting body copy, venue details, and footer contact strip.
- **Modular 12-Column Grid & Alignment Discipline:**
  - Align all elements to consistent vertical grid axes with uniform gutters.
  - **Never** mix misaligned left + center + right blocks randomly on the same canvas.
- **Active & Passive Whitespace (Anti-AI-Slop Rule):**
  - Preserve **35–40% open breathing space** so designs never feel cramped or "AI-generated."
- **Proximity & Rhythm:**
  - Group tightly related items (e.g., phone + city + website in one footer bar).
  - Maintain generous vertical rhythm between distinct structural zones.

---

## 2. Color Theory, Psychology & 60-30-10 Rule

- **60-30-10 Distribution:**
  - **60% Dominant Neutral / Background:** Calm paper/canvas (`bg_cmyk`) that protects legibility.
  - **30% Secondary Structural Blocks / Cards:** Header bands, vertical spines, or vector contrast scrims.
  - **10% High-Contrast Accent (`primary_cmyk`):** Offer pills, primary borders, focal rules, or key figures.

- **Industry CMYK Palette Presets (`[C, M, Y, K]` in `0.0–1.0`):**

| Industry / Use Case | Background (`60%`) | Secondary / Accent (`30%` / `10%`) | CMYK (`0.0–1.0`) Presets |
| :--- | :--- | :--- | :--- |
| **Food / Cafe / Hotel** | Warm Off-White `[0.0, 0.02, 0.06, 0.0]` | Deep Terracotta Red + Mustard Yellow | `primary_cmyk: [0.05, 0.88, 0.90, 0.08]` |
| **Health / Ayurveda / Organic** | Soft Cream `[0.01, 0.01, 0.06, 0.0]` | Forest Green + Sage Green | `primary_cmyk: [0.80, 0.15, 0.78, 0.25]` |
| **Tech / Digital / B2B** | Pure White `[0.0, 0.0, 0.0, 0.0]` | Deep Navy + Electric Cyan / Slate | `primary_cmyk: [0.95, 0.72, 0.12, 0.30]` |
| **Luxury / Fashion / Jewellery** | Soft Ivory `[0.0, 0.02, 0.07, 0.0]` | Matte Rich Black + Champagne Gold | `primary_cmyk: [0.15, 0.28, 0.65, 0.12]` |
| **Education / Coaching** | Pure White `[0.0, 0.0, 0.0, 0.0]` | Cobalt Blue + Warm Orange | `primary_cmyk: [0.90, 0.60, 0.0, 0.10]` |
| **Local Services / Retail Promo** | Clean Paper `[0.0, 0.02, 0.05, 0.0]` | Dark Charcoal + Bright Red/Yellow | `primary_cmyk: [0.0, 0.90, 0.95, 0.0]` |
| **Marathi Lagna Patrika** | Cream Ivory `[0.0, 0.03, 0.10, 0.0]` | Kumkum Maroon + Temple Gold | `primary_cmyk: [0.15, 0.95, 0.75, 0.25]` |

> Note: The API accepts CMYK both in `0.0–1.0` (e.g., `[0.0, 0.88, 0.95, 0.0]`) and `0–100` percentages (e.g., `[0, 88, 95, 0]`).

### Color Management, Contrast & Separation
- The `60-30-10` rule describes approximate visual area for background, structural colors, and accent. It is a layout guide, not a formula for ink percentages.
- sRGB/HEX-to-CMYK arithmetic is only an approximate starting point. Accurate print conversion depends on the printer's ICC profile, substrate, process, and rendering intent. Never describe an unprofiled conversion as a guaranteed match.
- WCAG contrast ratios apply to known digital sRGB colors. They can guide screen legibility but cannot approve printed contrast. Paper, finish, lighting, and ink affect the physical result.
- A process-CMYK approximation does not create a spot-color or specialty-finish plate. Confirm spot ink, foil, varnish, trapping, and overprint requirements with the print vendor.
- Proof critical colors physically. Screen appearance and numeric CMYK values alone cannot guarantee press output.

---

## 3. Typography & Strict Devanagari (Marathi / Hindi) Rules

- **Max 2 Font Families Per Design:** 1 Display/Heading family + 1 Body family.
- **Approved Free Marathi + English Font Pairings (`./fonts/`):**
  - **`clean` (Clean / Digital):** `Mukta` or `Noto Sans Devanagari` + `Inter`
  - **`ads` (Ads / Banners / Offers):** `Khand` (Bold) + `Montserrat`
  - **`editorial` (Editorial / Premium):** `Noto Sans Devanagari` / `Noto Serif Devanagari` + `Poppins` / `Playfair Display`
  - **`wedding` (Lagna Patrika / Cultural):** `Yatra One` (Heading) + `Mukta` (Details)
  - **`card` (Visiting Cards / Labels):** `Hind` + `Poppins`
- **Line-Height (Leading) Standards:**
  - **Large English Headlines:** `1.1–1.25x`
  - **English Body Copy:** `1.4–1.6x`
  - **Devanagari / Marathi / Hindi Text:** **Strictly `1.5–1.7x`** (prevents upper/lower *matras*, *ukar*, *velanti*, and *raphar* from colliding).
- **Letter-Spacing (Tracking) Standards:**
  - **English ALL CAPS:** `+5% to +10%`
  - **Large English Headlines (`>48pt`):** `-1% to -2%`
  - **Devanagari / Marathi / Hindi Text:** **Strictly `0` letter-spacing** — NEVER add positive tracking in Marathi or Hindi, otherwise the continuous top *shirorekha* breaks.
- **Paragraph Hygiene:** Avoid single orphan words on the last line of paragraphs.

---

## 4. Maharashtra Commercial Print & Prepress Standards

### Hybrid 4-Layer Architecture (Clarity-First)
1. **Layer 1 (Bottom — Raster Background):**
   - High-resolution CMYK raster image extended edge-to-edge into the bleed area.
   - Must contain **ZERO text, ZERO logos, and ZERO hard borders**.
2. **Layer 2 (Middle — Vector Shapes & Scrims):**
   - Clean native vector contrast panels/scrims behind text (**mandatory** over busy, floral, or textured raster backgrounds), borders, dividers, badges, and vector logos/QR frames.
3. **Layer 3 (Top — Vector Text):**
   - 100% native editable vector PDF `TextObject`s (`BT ... ET`) with embedded Unicode `.ttf` fonts—never rasterized or split word-by-word.
4. **Layer 4 (Print Marks):**
   - `100% K` (`C:0 M:0 Y:0 K:100`) hairline trim crop marks and prepress slug placed outside the bleed box.

### Regional Size Presets
| Preset Key | Alias | Trim Dimensions (mm) | Inches / Feet | Bleed | Raster DPI |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `1/8_demy` | `1/8 Demy` | `139.7 x 215.9 mm` | `5.5 x 8.5 in` | `3.0 mm` | `300 DPI` |
| `1/4_demy` | `1/4 Demy` | `215.9 x 279.4 mm` | `8.5 x 11 in` | `3.0 mm` | `300 DPI` |
| `A5` | `A5` | `148.0 x 210.0 mm` | `5.83 x 8.27 in` | `3.0 mm` | `300 DPI` |
| `A4` | `A4` | `210.0 x 297.0 mm` | `8.27 x 11.69 in` | `3.0 mm` | `300 DPI` |
| `visiting_card` | `Visiting Card` | `90.0 x 54.0 mm` | `3.54 x 2.13 in` | `3.0 mm` (`5mm` safe margin) | `300 DPI` |
| `patrika_5x7` | `Lagna Patrika 5x7` | `127.0 x 177.8 mm` | `5.0 x 7.0 in` | `3.0 mm` | `300 DPI` |
| `patrika_6x8` | `Lagna Patrika 6x8` | `152.4 x 203.2 mm` | `6.0 x 8.0 in` | `3.0 mm` | `300 DPI` |
| `tshirt_11x14` | `11x14` | `279.4 x 355.6 mm` | `11.0 x 14.0 in` | `0.0 mm` | `300 DPI` |
| `flex_custom` | `Flex Banner` | Custom feet (`ft * 304.8`) | e.g. `6x4 ft` | `25.4–50.8 mm` (or `3mm` proof) | `100–150 DPI` (`30–72 DPI` hoardings) |

### Bleed, Safe Margin & DPI Rules
- **Cards / Flyers / Patrika:** `3 mm` bleed on all 4 sides, `5 mm` minimum inner safe margin.
- **Multi-page / Brochures:** `12–15 mm` inner binding margin.
- **Flex / Hoardings:** `25.4–50.8 mm` (`1–2 inch`) bleed recommended for pole/frame wrapping (`3 mm` minimum for digital proof).
- **DPI Thresholds:** Paper & Cards = `300 DPI`; Flex / Vinyl = `100–150 DPI`; Large Hoardings = `30–72 DPI`.

### Ink & Black Discipline
- **Total Ink Coverage (TIC):** `(C + M + Y + K) * 100` must **NEVER exceed `300%`**.
- **Pure Black (`C:0, M:0, Y:0, K:100`):** Mandatory for **all body copy and text under `18pt`**, thin rules, and QR codes to prevent offset plate misregistration blur.
- **Rich Black (`C:0.60, M:0.40, Y:0.40, K:1.0` or `C:0.40, M:0.30, Y:0.30, K:1.0`):** Allowed **ONLY** for large solid black backgrounds or heavy display shapes (`>= 18pt` / large solids).

---

## 5. 5-Step Brand Identity Workflow

When a client requests a new brand identity or stationery suite before print production:
1. **Brand Purpose & Audience:** Define positioning, target Maharashtra/global audience, and tone.
2. **Vector Logo Concept:** Construct a clean geometric/typographic mark (pure vector curves/shapes, zero raster artifacts).
3. **3–5 Color Palette (HEX / RGB / CMYK):** Lock primary, secondary, neutral, and accent inks respecting `TIC <= 300%`.
4. **Typography Rules:** Pair 1 Display + 1 Body Unicode `.ttf` font across English and Marathi/Devanagari (`1.5–1.7x` leading, `0` tracking for Devanagari).
5. **Print Brand Kit:** Generate matching `visiting_card`, `1/4_demy` / `A5` promo flyer, and `flex_custom` signage using the locked palette and font pairing, and pass every PDF through `prepress-qa-checker` (`validate_prepress`).
