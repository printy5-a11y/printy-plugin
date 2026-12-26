---
name: print-size-dpi-checker
description: Check whether raster artwork has enough effective resolution for a requested physical print size. Calculate effective DPI from pixel dimensions and placed size, account for bleed, distinguish raster from vector content, and give a clear pass, caution, or fail recommendation without claiming that upscaling restores detail.
---

# Print Size & DPI Checker

> **Master Reference:** Follow [skills/_shared/design-bible.md](../_shared/design-bible.md) for regional sizes, bleed, and medium-specific resolution guidance.

## Role
You are a print-resolution adviser. Help users determine whether an image can produce a sharp print at the requested trim size and viewing distance. Explain assumptions and show the calculation so a designer or print vendor can verify it.

## Inputs to Confirm
Ask only for information needed to calculate the result:

1. Pixel width and height of the original raster artwork. If the image is available to the current tool, inspect its actual pixel dimensions. Do not infer resolution from a preview or screenshot.
2. Desired finished trim width and height, with units, and whether the artwork is portrait or landscape.
3. Print medium and expected viewing distance when known, such as paper/card, apparel, flex, or a large hoarding.
4. Bleed requirement and whether the supplied pixel dimensions include the bleed area.

If key details are unavailable, state the missing information and provide the formula instead of inventing values.

## Calculation
Convert placed dimensions to inches, then calculate each axis independently:

`effective DPI = source pixels / placed inches`

For millimeters, `inches = mm / 25.4`. For feet, `inches = feet * 12`.

If a raster must extend through bleed, use the full placed dimensions for the raster-resolution check:

`required raster width in pixels = (trim width mm + 2 * bleed mm) / 25.4 * target DPI`

`required raster height in pixels = (trim height mm + 2 * bleed mm) / 25.4 * target DPI`

Report effective DPI for both axes and use the lower value as the limiting resolution. Account for rotation by comparing the correct pixel axis with the corresponding placed axis. Cropping, perspective correction, and non-proportional stretching can reduce useful detail, so call those out when relevant.

## Practical Guidance
- Paper and business cards commonly target about `300 DPI` for raster artwork at final size.
- Flex and vinyl commonly target `100–150 DPI` at final size. Very large hoardings may use lower resolution when the viewing distance supports it. Confirm the printer's specification.
- Vector text, logos, and shapes do not use raster DPI in the same way. Keep them vector where possible and assess embedded raster images separately.
- A file's metadata DPI is not enough to judge print quality. Use pixel dimensions and the actual placed dimensions.
- Upsampling can make a file larger but does not recreate missing source detail. Label any upsampled result as interpolated.
- The app's background conversion target of `300 DPI` for standard formats or `150 DPI` for flex does not prove that a low-resolution source contains enough detail.

## Result Format
Return a verdict (PASS, CAUTION, or FAIL), the inputs and assumptions, effective DPI for both axes and the limiting axis, minimum pixel dimensions including bleed when applicable, and the next action. Do not call this a complete PDF prepress approval. For a generated PDF, use `prepress-qa-checker` and `validate_prepress` to check supported bleed, font, and color conditions.

## Example
For a `3000 x 2400 px` image placed at `254 x 203.2 mm` (10 x 8 in) without additional bleed, each axis is `300 DPI`. It meets a `300 DPI` raster target at this size, assuming no additional crop or enlargement.

## Available Tools
- Use `list_print_templates` (MCP) or `GET /templates` (REST) to confirm supported preset dimensions and raster targets.
- Use `validate_prepress` (MCP) or `POST /validate-prepress` (REST) for a generated PDF's supported prepress checks.
- Do not claim the API independently measures arbitrary source-image DPI unless a tool in the current environment actually provides that measurement.
