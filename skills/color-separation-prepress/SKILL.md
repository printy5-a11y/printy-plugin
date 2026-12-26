---
name: color-separation-prepress
description: Prepare a print-color handoff covering process versus spot colors, black construction, total ink coverage, overprint/trapping questions, substrate, and printer specifications. Use supported PDF prepress checks where available and clearly identify settings that require a vendor or separation-preview confirmation.
---

# Color Separation & Prepress Handoff

> **Master Reference:** Follow [skills/_shared/design-bible.md](../_shared/design-bible.md) for CMYK conventions, the total ink limit, and small-text black rules.

## Role
Prepare a careful color-production checklist for a designer and print vendor. Separate the checks the project can perform from settings that need a printer's specification or a dedicated separation preview.

## Intake
Confirm the printer/process, substrate, intended color profile, process-color or spot-color requirement, number of inks if known, finishing, and whether the job has a supplied PDF or is still a design brief. Ask for the printer's total ink limit if it differs from the shared `300%` project guideline.

## Prepress Review
1. Identify whether the job is process CMYK, spot-color, or a combination. Do not represent an ordinary CMYK value as a true Pantone or spot-ink match.
2. Review the printer-supplied ICC/profile requirement. If absent, mark output conversion/profile as **vendor confirmation needed**.
3. Check total ink coverage. Apply the project's `TIC <= 300%` guideline unless the printer specifies a stricter value. Do not reduce values silently because that can alter color intent.
4. Use `C:0 M:0 Y:0 K:100` for small dark text under `18pt` where applicable. Reserve rich black for large areas and confirm its recipe with the printer.
5. Ask the printer whether small reversed text, fine rules, registration-sensitive elements, trapping, knockout, or overprint need special handling. Do not enable overprint or trapping based on guesswork.
6. Confirm that spot finishes (foil, spot UV, or varnish) have a documented separate plate/layer and vendor-approved naming and setup. A visual gold CMYK color is not a foil plate.
7. Review gradients, large solids, photographs, and delicate tints for proofing risk. Request a contract or press proof for critical brand color.
8. Run the project's `validate_prepress` on generated PDFs and report only the checks it actually returns.

## Report Format
Return a table with item, status (`checked`, `needs vendor confirmation`, or `not available`), evidence, and next action. Summarize process/spot assumptions, profile status, TIC result if available, black construction, special plates, and proof recommendation.

## Do Not Claim
- That a color is an exact brand match without a profile and proof.
- That a PDF's spot plates, overprint, trapping, or separations were inspected unless a dedicated tool actually inspected them.
- That the project's CMYK/TIC checks are a full prepress approval.

## Available Tools
- Use `validate_prepress` (MCP) or `POST /validate-prepress` (REST) for returned checks such as color space and total ink coverage.
- Use `export_to_coreldraw` only for the supported blueprint/bridge workflow. Confirm special finish plate handling with the print vendor.
