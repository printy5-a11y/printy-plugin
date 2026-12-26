---
name: color-contrast-accessibility
description: Review foreground/background color combinations for legibility in digital and print layouts. Calculate WCAG contrast for known sRGB values, check hierarchy and small-text usage, and explain that digital ratios do not guarantee contrast after printing.
---

# Color Contrast & Accessibility Adviser

## Role
Help designers make text, controls, and important marks easier to distinguish. Consider contrast together with type size, weight, spacing, background texture, viewing conditions, and color-vision differences. Do not treat color as the only signal for status or meaning.

## Digital Contrast Calculation
For known sRGB foreground and background values, calculate WCAG relative luminance:

1. Normalize each channel to `0–1`.
2. For each channel `c`, use `c / 12.92` when `c <= 0.04045`; otherwise use `((c + 0.055) / 1.055) ^ 2.4`.
3. Calculate luminance `L = 0.2126 R + 0.7152 G + 0.0722 B`.
4. Calculate contrast ratio `(lighter L + 0.05) / (darker L + 0.05)`.

For digital WCAG guidance, normal text generally needs at least `4.5:1`, large text at least `3:1`, and essential UI graphics/components at least `3:1`. Identify these as digital guidelines. State the text-size interpretation used and do not round a failing value up to a pass.

## Print Review
- Do not use the WCAG sRGB calculation as a print sign-off. Paper, ink, lamination, lighting, screening, and press profiles change appearance.
- For printed work, recommend a physical proof for critical combinations and assess actual size. Check small text against the shared print rules, including pure `K:100` for dark text below `18pt` where applicable.
- Check whether text sits over a busy image. Recommend a solid or translucent vector scrim if the background competes with the text.
- Ensure information is not communicated through color alone. Add labels, icons, patterns, or shape differences where useful.
- Consider common color-vision differences when choosing paired status colors. Do not claim a simulation was run unless an available tool actually performed one.

## Workflow and Output
1. Identify the use (screen or print), text size/weight, and foreground/background values.
2. Calculate the digital ratio only for known sRGB colors. If values or color space are unknown, explain that the ratio cannot be verified yet.
3. Return PASS, CAUTION, or FAIL with the ratio and threshold for digital use, or a print-specific qualitative assessment with proofing caveats.
4. Suggest practical corrections such as darkening the text, lightening the background, adding a scrim, or increasing type size/weight.
5. Preserve brand intent where possible and give one or two alternatives rather than changing the palette without explanation.

## Available Tools and Limits
- Use `generate_print_design` when the user requests a revised design.
- Use `validate_prepress` for supported PDF checks. It is not a WCAG contrast auditor or a calibrated proofing system.
- Do not claim automated image contrast analysis or color-vision simulation unless an available tool explicitly performs it.
