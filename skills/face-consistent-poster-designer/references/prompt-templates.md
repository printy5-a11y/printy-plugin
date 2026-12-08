# Copy-Ready Poster Generation Prompt Templates

Use these 5 production templates when generating **Layer 1 (Empty Text-Free Raster Background)** or **Direct Identity-Locked Concepts**. For commercial print via `engine.py`, always enforce the **Zero-Text-in-Raster Rule** so Marathi/English typography stays 100% editable in CorelDRAW and Adobe Illustrator.

---

## Template 1: Single Portrait / Birthday & Felicitations Banner (Maharashtra Flex / A4 / A5)

```text
[IDENTITY LOCK]
Preserve 100% exact facial identity of the single uploaded reference subject: exact eye spacing, brow arch, nose bridge width, lip curvature, jawline, hairline, natural skin tone and pores, and eyewear/facial hair without beautification, slimming, or morphing.

[EXPRESSION & POSE LOCK]
Lock exact head yaw/pitch/roll angle, direct gaze, and warm smile directly from the reference photo. Keep original shoulders and attire intact.

[SCENE, 60-30-10 PALETTE & LIGHTING MATCH]
Celebration backdrop designed on a 60-30-10 palette: 60% deep festive cream/off-white gradient, 30% rich warm marigold-gold bokeh and subtle celebratory architectural arches, 10% warm amber rim accents. Match [DETECTED KEY LIGHT DIRECTION, e.g., Front-Left 45°] and [COLOR TEMP, e.g., 4200K warm] naturally onto the background atmosphere.

[COMPOSITION & TEXT-FREE NEGATIVE SPACE]
Subject anchored cleanly in the [bottom-center / right] quadrant occupying ~45% frame height. Keep the entire [top 45% / left 48%] completely uncluttered, smooth, and open as negative space for native vector Marathi/English typography. Zero text, zero numbers, zero logos, and zero borders inside the generated image.

[NEGATIVE PROMPT]
text, letters, Marathi words, numbers, watermark, signature, logo, frame, border, morphed face, altered eyes, airbrushed plastic skin, extra fingers, cartoon, 3D render, caricature, busy pattern behind head, text over face.
```

---

## Template 2: Couple / Wedding & Anniversary Celebration Poster (Dual-Subject Independent Lock)

```text
[IDENTITY LOCK]
Maintain 100% independent facial fidelity for both uploaded subjects. Person on the left (Partner A): preserve exact eye shape, nose contour, jawline, beard/hairline, skin texture, and relative height. Person on the right (Partner B): preserve exact eye spacing, brow arch, bindi/jewelry, smile curvature, cheekbones, hairline, and natural skin tone. Zero feature blending, swapping, or averaging between Partner A and Partner B.

[EXPRESSION & POSE LOCK]
Lock exact head tilt, gaze vectors, and natural celebratory expressions of both partners from the reference photo. Preserve original wedding/ethnic attire details.

[SCENE, 60-30-10 PALETTE & LIGHTING MATCH]
Regal Indian wedding celebration backdrop: 60% soft ivory-champagne silk drape and subtle out-of-focus mandap depth, 30% warm kumkum maroon and floral depth far behind the couple (heavily defocused), 10% soft temple-gold diya bokeh. Match [DETECTED LIGHT DIRECTION] and [WARM 3500K–4500K] ambient glow seamlessly.

[COMPOSITION & TEXT-FREE NEGATIVE SPACE]
Couple positioned gracefully in the lower-center frame with generous headroom. Reserve a clean, calm, low-contrast open zone across the top 42% and a clean lower margin strip for vector Lagna Patrika / Anniversary typography. Zero text, zero shlokas, zero dates, and zero borders in the raster scene.

[NEGATIVE PROMPT]
blended couple faces, swapped features, altered nose or jaw, extra hands, text, Devanagari script, dates, logos, hard border, cluttered sharp flowers behind faces, over-sharpened skin, anime, painting.
```

---

## Template 3: Festival Greeting Poster (Diwali / Ganeshotsav / Gudi Padwa with Person/Couple Photo)

```text
[IDENTITY LOCK]
Strict pixel-accurate preservation of the uploaded subject(s): lock exact eye geometry, nose bridge, lip shape, cheekbones, jawline, hairstyle, skin tone, and traditional accessories without any AI facial reconstruction or smoothing.

[EXPRESSION & POSE LOCK]
Keep the exact festive pose, folded-hands/smile gesture, and gaze angle from the source photograph.

[SCENE, 60-30-10 PALETTE & LIGHTING MATCH]
Authentic Maharashtra [Diwali / Ganeshotsav / Gudi Padwa] ambient backdrop: 60% rich warm cream-sandstone or deep evening indigo-plum atmosphere, 30% soft blurred warm brass diyas, subtle blurred rangoli/toran depth in the distant background only, 10% glowing saffron-gold highlights. Match [KEY LIGHT VECTOR] and warm festive rim light around outer shoulders.

[COMPOSITION & TEXT-FREE NEGATIVE SPACE]
Subject(s) framed on the [right / bottom-center] half with clean separation from the background. Keep the [left / top] negative-space zone calm, softly lit, and visually unobstructed so crisp Marathi greeting headlines and family/brand names can sit in a pure vector contrast zone. No text or symbols anywhere in the raster image.

[NEGATIVE PROMPT]
text, greetings, Happy Diwali text, Marathi letters, watermark, religious text inside raster, distorted eyes, face morphing, plastic skin, cluttered busy background behind face, hard borders.
```

---

## Template 4: Local Business / Shop Owner Promotional Flyer (`1/8 Demy` / `A5`)

```text
[IDENTITY LOCK]
Preserve 100% authentic likeness of the business owner / founder in the reference photo: exact eye shape, spectacles/mustache if present, nose, smile lines, skin tone, and hair—looking trustworthy, sharp, and natural.

[EXPRESSION & POSE LOCK]
Lock exact confident posture, head angle, and welcoming gaze directly from the reference image.

[SCENE, 60-30-10 PALETTE & LIGHTING MATCH]
Clean commercial studio background aligned with [INDUSTRY, e.g., Jewellery / Real Estate / Academy / Retail]: 60% clean light neutral studio gradient, 30% subtle blurred modern showroom/architectural depth, 10% warm accent light edge matching [KEY LIGHT DIRECTION, e.g., Studio Flat 5500K].

[COMPOSITION & TEXT-FREE NEGATIVE SPACE]
Owner portrait anchored cleanly on the [right / bottom-right] side. Reserve the entire [left 55% / top 50%] as smooth, low-texture open space for high-impact Z-pattern vector headlines, offer badges, and contact strips. Zero text, prices, or icons in the raster image.

[NEGATIVE PROMPT]
text, discount numbers, price tags, phone numbers, QR code, watermark, logo, altered face, swapped glasses, artificial teeth, caricature, cluttered shelves behind head.
```

---

## Template 5: Clean Editorial / Personal Brand Poster (Studio Minimalist)

```text
[IDENTITY LOCK]
Absolute 1:1 facial fidelity to the uploaded portrait: preserve exact bone structure, eye asymmetry, brow line, nose bridge, lip contour, natural skin pores, and hair texture with zero editorial retouching or AI beautification.

[EXPRESSION & POSE LOCK]
Maintain exact poised head tilt, calm focus/gaze, and authentic micro-expression from the reference portrait.

[SCENE, 60-30-10 PALETTE & LIGHTING MATCH]
Minimalist architectural studio environment: 60% matte warm stone/off-white plaster backdrop, 30% subtle soft-edged shadow gradient aligned with [DETECTED LIGHTING VECTOR], 10% crisp directional warm/cool rim accent. Color temperature locked strictly to [3200K / 5500K / 6500K] matching the portrait.

[COMPOSITION & TEXT-FREE NEGATIVE SPACE]
Portrait composed cleanly on a Swiss modular grid in the [left / bottom-center] zone with >= 38% open negative space in the opposing [right / top] quadrant for bold minimalist typography and subtle footer metadata. Zero baked-in text or watermarks.

[NEGATIVE PROMPT]
text, magazine masthead, typography, watermark, logo, borders, smoothed skin, morphed jawline, changed expression, busy props, neon AI glow.
```
