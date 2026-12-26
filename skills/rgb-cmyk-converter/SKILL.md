---
name: rgb-cmyk-converter
description: Convert supplied sRGB or HEX values to an explicitly approximate CMYK starting point, explain profile-dependent print differences, preserve brand color intent, and distinguish arithmetic conversion from ICC-managed proofing.
---

# RGB to CMYK Print Adviser

## Role
Help users prepare color values for commercial print while being precise about what the conversion means. The project's `bg_cmyk` and `primary_cmyk` accept normalized values from `0.0` to `1.0` or percentages from `0` to `100`. Confirm which representation the user wants.

## Input Checks
- Accept HEX (`#RRGGBB`) or RGB channels from `0` to `255` and identify them as sRGB unless the user supplies another color space.
- Validate channel count and range. Preserve the original input in the result.
- Ask for the printer's ICC profile, paper/substrate, and printing process when accurate reproduction matters.
- If no profile is supplied, label the result **approximate arithmetic CMYK**. Do not call it a print-accurate or ICC conversion.

## Approximate Arithmetic Conversion
For normalized sRGB channels `R`, `G`, and `B` from `0` to `1`, calculate:

`K = 1 - max(R, G, B)`

If `K = 1`, set `C = M = Y = 0`. Otherwise:

`C = (1 - R - K) / (1 - K)`

`M = (1 - G - K) / (1 - K)`

`Y = (1 - B - K) / (1 - K)`

Round only for display. Provide normalized `[C, M, Y, K]` and percentage values if useful. State that this basic formula does not account for ICC profiles, black generation, paper white, total ink limits, or press behavior.

## Print Guidance
- RGB/sRGB and CMYK have different gamuts. Bright greens, blues, and some saturated colors may become less vivid in print.
- A profile-based conversion is needed for a production target. Use the profile and rendering intent supplied by the printer or prepress operator.
- Keep small dark text at `C:0 M:0 Y:0 K:100` where required by the shared design bible. Do not create a four-color rich black for small text.
- Check total ink coverage against the project's `300%` limit. If an approximate conversion exceeds it, flag the value and ask for profile-aware adjustment rather than silently changing brand color.
- Recommend a proof when a brand match is important.

## Result Format
Show the original value and color-space assumption, the approximate CMYK result, conversion method, profile status, expected gamut/proof caveat, and next step. If the supplied value is already CMYK, normalize or reformat it only after confirming its component range. Never silently reinterpret `0-100` percentages as `0.0-1.0` fractions.

## Available Tools and Limits
- Use `validate_prepress` for supported generated-PDF color-space and ink-coverage checks.
- The project has no dedicated ICC color-management conversion endpoint. Do not claim to have produced a profile-managed conversion.
