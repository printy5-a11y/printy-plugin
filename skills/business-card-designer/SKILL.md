---
name: business-card-designer
description: Specialist commercial designer for single-sided and double-sided (Front + Back) business cards and visiting cards in Indian commercial print sizes (92x54mm, 93x56mm, and vertical 54x92mm / 56x93mm). Always confirms size (92x54mm vs 93x56mm) and side option (Single-Sided vs Double-Sided) before generating, and implements 8 proven layout archetypes (marathi_vyapari_classic, marathi_bold_geometric, modern_architectural_split, minimal_executive_single, corporate_double_sided, bilingual_back_grid, luxury_dark_gold_foil, vertical_modern_portrait), native vector QR codes, micro-typography legibility limits, 100% K pure black small ink, and Spot UV / Gold Foil layers for CorelDRAW and Illustrator.
---

# Business & Visiting Card Designer

> **Master Print Reference:** Follow [skills/_shared/design-bible.md](../_shared/design-bible.md) and [references/card-layouts-and-finishes.md](references/card-layouts-and-finishes.md) for zone geometry, 60-30-10 CMYK palettes, Devanagari `1.5x` leading & `0` tracking, and specialty press finishes.

---

## 1. Mandatory Intake Questions (Ask Before Generating)

Whenever a user requests a visiting card or business card and hasn't explicitly specified these parameters, **ALWAYS ask concisely before generating**:

1. **Card Size:** Which commercial size do you want — **`92 × 54 mm`** (Standard Indian commercial) or **`93 × 56 mm`** (Offset Full-Cut)? *(Also supports vertical `54 × 92 mm` / `56 × 93 mm`.)*
2. **Print Sides:** Do you want a **Single-Sided** (एका बाजूचे) card or a **Double-Sided** (दोन्ही बाजूंचे — Front + Back) card?
3. **Content, QR & Finish Details:** Confirm Business/Brand Name, Proprietor/Person Name & Designation, Phone/WhatsApp, Address, optional QR link (WhatsApp/Maps/Website), and optional finish (`none`, `matte_lamination`, `velvet_touch`, `spot_uv`, `gold_foil`, `rounded_corners_5mm`).

> **Auto-Default Rule:** If the user says *"you decide"*, default to **`visiting_card_92x54`** (`92 × 54 mm`) and choose **Single-Sided** (`double_sided=false`) for simple local trade cards, or **Double-Sided** (`double_sided=true`) whenever a QR code, service list, or bilingual back is requested.

---

## 2. Standard Commercial Card Dimensions & Safe Margins

| Preset Key | Trim Size | Orientation | Bleed (All 4 Sides) | Inner Safe Margin |
| :--- | :--- | :--- | :--- | :--- |
| `visiting_card_92x54` (alias `visiting_card`) | `92.0 × 54.0 mm` | Landscape | `3.0 mm` | `5.0 mm` |
| `visiting_card_93x56` | `93.0 × 56.0 mm` | Landscape | `3.0 mm` | `5.0 mm` |
| `vertical_card_54x92` (alias `vertical_card`) | `54.0 × 92.0 mm` | Portrait | `3.0 mm` | `5.0 mm` |
| `vertical_card_56x93` | `56.0 × 93.0 mm` | Portrait | `3.0 mm` | `5.0 mm` |

- Keep all text, logos, thumbnails, and QR codes strictly inside the **`5 mm` inner safe margin** (especially critical for `rounded_corners_5mm`).

---

## 3. The 8 Reference-Calibrated Layout Archetypes

### Single-Sided Archetypes (`double_sided=false` — 4 Presets)
1. **`marathi_vyapari_classic`** *(Local Trade & Material Suppliers)*:
   - Top-left & top-right dual/single proprietor blocks (`प्रो. प्रा. [Name]` + `मो. [Phone]`).
   - Bold centered Marathi business title over soft light gradient/raster backdrop.
   - Middle horizontal strip of up to 3 white-framed rounded `product_thumbnails` + optional bottom-corner equipment `showcase_photo_path`.
   - 3-line centered Marathi service summary (`body_text`).
   - Full-width dark charcoal (`K=85%`) bottom address bar with crisp white text.
2. **`marathi_bold_geometric`** *(Service, Repair & Technical Businesses)*:
   - Top-left & top-right high-contrast accent ribbons (`प्रो. प्रा.` and `मो.`).
   - Center dark trapezoid shield housing vector badge + bold white Marathi headline.
   - Flanking service/product thumbnails (`product_thumbnails`).
   - Central white rounded pill container (`corner_radius`) with 3-line black service copy.
   - Angled bright yellow/accent bottom banner with vector location pin icon + pure black address text.
3. **`modern_architectural_split`** *(Construction, Real Estate, Studio & Corporate)*:
   - Top `58%` split zone: dark charcoal left panel (`K=82%`) with two-tone brand title + uppercase spaced tagline, separated by an `18°` diagonal accent stripe from a right-side `showcase_photo_path`.
   - Bottom `42%` crisp white contact zone split by a thin vertical divider rule: Left (`person_name` + tracked uppercase `designation` + accent underline); Right (circular accent vector icon badges for Phone, Email, and Address).
4. **`minimal_executive_single`** *(Doctors, CAs, Advocates & Consultants)*:
   - Swiss-grid minimalist card with `50%+` active whitespace, top-left vector monogram/emblem, bold `person_name` + `designation`, clean 3-line contact stack, and intentionally blank uncoated back for appointment notes.

### Double-Sided Front + Back Archetypes (`double_sided=true` — 2-Page PDF — 4 Presets)
5. **`corporate_double_sided`**:
   - Clean white base (`60%+` whitespace) with diagonal geometric corner accents.
   - **Page 1 (Front):** Centered brand wordmark/logo + angled dark full-width tagline ribbon.
   - **Page 2 (Back):** Top-left `person_name` & `designation`, top-right miniature monogram, bottom-left icon-led contact stack (Address, Phone, Email), and bottom-right dedicated **Vector QR Code** (`14 × 14 mm` + `2 mm` quiet zone).
6. **`bilingual_back_grid`** *(Indian Retail & Service Double-Sided)*:
   - **Page 1 (Front — English/Brand):** Clean brand mark, business name, `person_name`, `designation`, and primary phone in 60-30-10 palette.
   - **Page 2 (Back — Marathi Regional + Services + QR):** Structured Marathi `services_list` bullets (`Hind` / `Mukta`), landmark address (`जवळ...`), `business_hours`, and scannable **Vector QR Code**.
7. **`luxury_dark_gold_foil`**:
   - **Page 1 (Front):** Matte Rich Black (`C:0.60 M:0.40 Y:0.40 K:1.0`) or Deep Navy (`C:0.95 M:0.80 Y:0.15 K:0.40`) background with centered Gold Foil / Spot UV vector crest and display title.
   - **Page 2 (Back):** Soft ivory (`C:0.02 M:0.03 Y:0.08 K:0.0`) or matte dark card with crisp contact stack, hairline gold divider, and high-contrast **Vector QR Code**.
8. **`vertical_modern_portrait`** *(`54 × 92 mm` / `56 × 93 mm`)*:
   - **Page 1 (Front):** Bold duotone color block or Spot UV pattern in top `65%` with stacked brand typography & emblem.
   - **Page 2 (Back):** Top-aligned `person_name` & `designation`, horizontal divider rule, middle contact stack, and bottom-centered **Vector QR Code**.

---

## 4. Micro-Typography & Print Ink Clarity Rules

- **Minimum Font Size Floor (`>= 6.5 pt`):**
  - Address / Hours: `>= 6.5 pt`
  - Phone / Email / Website: `>= 7.5 pt`
  - Designation / Role: `7.5–9.0 pt`
  - Person Name: `11–14 pt Bold`
  - Business Headline: `13–18 pt Bold/ExtraBold`
- **Strict Pure Black (`C:0 M:0 Y:0 K:100`):** Mandatory for all dark text under `14 pt` (and `< 18 pt`) and all Vector QR code modules.
- **Bilingual Marathi + English Pairings:** Use `font_pairing: "card"` (`Hind` + `Poppins`) or `"clean"` (`Mukta` + `Inter`) or `"editorial"` (`NotoSansDevanagari` + `Poppins`). Enforce `1.5x` Devanagari line-height and `0px` letter-spacing (never break the *shirorekha*).
- **Specialty Print Finishes (`finish_type`):** Supports `"none"`, `"matte_lamination"`, `"velvet_touch"`, `"spot_uv"`, `"gold_foil"`, `"rounded_corners_5mm"`. Selecting `"spot_uv"` or `"gold_foil"` automatically adds a dedicated `"Layer - Spot Finish"` in `_blueprint.json` for CorelDRAW/Illustrator mask plates.

---

## 5. Step-by-Step Workflow & Tool Invocation

1. **Intake:** Ask the 3 mandatory questions above if size (`92x54mm` vs `93x56mm`) or sides (`Single` vs `Double`) or content is missing.
2. **Select Archetype & Pairing:** Choose one of the 8 `card_archetype` presets and matching `font_pairing` (`card`, `clean`, `ads`, or `editorial`).
3. **Generate Card PDF & Blueprint:** Call `generate_print_design` (MCP) or `POST /generate-design` (REST).
4. **Verify Prepress & Vision QA:** Call `validate_prepress` confirming `3.0 mm` bleed, `K:100` small text, `TIC <= 300%`, embedded `.ttf` fonts, and 1-page (`double_sided=false`) or 2-page (`double_sided=true`) TrimBox geometry.

### JSON Blueprint Example
```json
{
  "template_name": "corporate_card",
  "card_archetype": "bilingual_back_grid",
  "double_sided": true,
  "size": "visiting_card_93x56",
  "bleed_mm": 3.0,
  "font_pairing": "card",
  "headline": "SHREE GANESH ENTERPRISES",
  "subheadline": "Industrial Hardware & Plumbing Solutions",
  "person_name": "राजेश कुलकर्णी",
  "designation": "Managing Partner",
  "proprietor_1": "मो. +91 98220 44556",
  "email": "sales@shreeganeshent.in",
  "website": "www.shreeganeshent.in",
  "business_hours": "सोम–शनि: स. ९:३० ते रा. ८:३०",
  "services_list": [
    "औद्योगिक पाईप आणि फिटिंग्ज",
    "सॅनिटरीवेअर व बाथरूम ॲक्सेसरीज",
    "होलसेल व रिटेल पुरवठा"
  ],
  "contact_info": "गाळा क्र. १२, टिळक रोड, सदाशिव पेठ, पुणे - ३०",
  "qr_data": "https://wa.me/919822044556",
  "finish_type": "matte_lamination",
  "enable_vision_qa": true
}
```
