# Identity Lock Protocol & Drift Risk Scoring Rubric

Reference guide for **Dimension 1**, **Dimension 2**, **Dimension 3**, and **Dimension 6** of the `face-consistent-poster-designer` skill.

---

## 1. Facial Anatomy Mapping Checklist (9 Checkpoints)

Before generating prompts or compositing any subject, record all 9 checkpoints verbatim from the reference image(s):

1. **Eye Spacing & Canthal Tilt:** Inter-pupillary distance ratio, almond/round/hooded eyelid fold, upward/neutral/downward outer canthus, iris color, under-eye crease.
2. **Eyebrow Thickness & Arch:** Natural density, inner-brow spacing, peak arch position, tail taper.
3. **Nose Bridge & Alar Width:** Bridge height/straightness, tip roundness or sharpness, nostril flare width relative to inner eye corners.
4. **Philtrum & Lip Ratio:** Philtrum length, Cupid's bow definition, upper-to-lower lip fullness ratio, natural lip corner curvature.
5. **Jawline & Chin Contour:** Square/oval/heart/round mandibular angle, chin projection/cleft/softness.
6. **Cheekbone Structure:** High/prominent vs. soft mid-face fullness, nasolabial fold depth.
7. **Hairline, Parting & Hairstyle:** Exact forehead height, widow's peak or straight hairline, side/center parting, curl/wave pattern, volume.
8. **Skin Undertone & Micro-Texture:** Warm/olive/cool/neutral undertone, natural pores, beauty marks/moles, freckles, laugh lines (no plastic smoothing).
9. **Identity Accessories & Grooming:** Prescription/sunglasses frame shape, bindi size/color/position, mustache/beard trim & density, earrings, mangalsutra, pagdi/pheta, or scarf.

---

## 2. Couple & Group Dual-Lock Protocol

When `subject_count >= 2`:
1. **Positional Anchoring:** Always anchor subjects strictly by frame side:
   - `"Person on the left (Partner A): [9-checkpoint traits + outfit + height reference]"`
   - `"Person on the right (Partner B): [9-checkpoint traits + outfit + height reference]"`
   - For 3+ subjects, index strictly left-to-right (`Subject 1 Far-Left`, `Subject 2 Center`, `Subject 3 Far-Right`).
2. **Anti-Blending / Anti-Swap Guard:** Explicitly forbid feature averaging (`"Keep Partner A's and Partner B's facial bone structures, skin tones, and expressions completely distinct and unblended; do not swap eyes, smiles, or hairlines between subjects."`).
3. **Relative Height & Shoulder Ratio:** Preserve the exact relative eye-level offset and shoulder overlap from the source photo so neither person is artificially scaled.

---

## 3. 8-Point Lighting Vector & Color Temperature Matrix

Map the reference photo's existing light onto the poster background and ambient edge glow:

| # | Detected Reference Lighting | Shadow Falloff Side | Matching Background Light Direction | Recommended Ambient / Rim Harmony | Color Temp (Kelvin) |
| :- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Front-Left 45° (Key Left)** | Right cheek & jaw | Place main warm/bright glow top-left behind/beside subject | Subtle soft rim on left shoulder/hair | `4500K–5500K` |
| 2 | **Front-Right 45° (Key Right)** | Left cheek & jaw | Place main key glow top-right; deeper gradient left | Subtle soft rim on right shoulder/hair | `4500K–5500K` |
| 3 | **Overhead Soft Diffused** | Under brow, nose, chin | Top-down soft skylight / mandap canopy falloff | Soft crown/shoulder top highlight | `5000K–5600K` |
| 4 | **Side Dramatic (90° Left/Right)** | Full opposite half-face | High-contrast dark backdrop on shadow side | Crisp edge rim only on lit side | `3800K–5200K` |
| 5 | **Backlit / Golden-Hour Rim** | Soft front fill, bright edges | Sunset / festive diya / warm bokeh horizon behind | Warm amber/gold edge wrap on hair & shoulders | `3200K–4200K` |
| 6 | **Flat Studio / Passport Even** | Minimal soft shadows | Clean studio backdrop or solid geometric gradient | Even, non-directional neutral tone | `5500K` |
| 7 | **Cool Daylight / Outdoor Shade** | Very soft omnidirectional | Crisp cool-neutral architectural or sky gradient | Cool clean silver-white ambient match | `6200K–7000K` |
| 8 | **Warm Indoor / Tungsten Event** | Warm amber-brown shadows | Rich warm maroon/gold/bokeh indoor backdrop | Soft warm gold ambient tint on outer silhouette | `3000K–3800K` |

---

## 4. Quantitative Drift Risk Scoring Rubric (0–10 Scale)

Compute `drift_score` by summing every transformation requested relative to the uploaded reference photo:

| Transformation Requested | Points |
| :--- | :---: |
| Background change only | `+1` |
| Lighting temperature or key-light direction shift | `+2` |
| Outfit / costume / attire change | `+3` |
| Pose, head-angle, gaze, or expression change | `+3` |
| Multiple subjects (`subject_count >= 2`, couple/group) | `+1` |

### Risk Tiers & Mandatory Action
- **Score `0–2` — `Low` Risk:**
  - Direct prompt-locked generation or background swap is relatively safe, though face-clearance rules still apply.
- **Score `3–5` — `Medium` Risk:**
  - Enforce strict `[IDENTITY LOCK]` + `[EXPRESSION & POSE LOCK]` and inspect output carefully; **Zero-Drift Cutout Mode recommended** for client/commercial delivery.
- **Score `6–10` — `High` Risk:**
  - **MANDATORY Zero-Drift Cutout + 5-Layer Compositing via `engine.py` (`use_zero_drift_cutout=True`)**. Do **NOT** allow generative AI to redraw, re-render, or inpaint the subject's face.

> Programmatic tool: Call `assess_face_drift_risk(...)` (MCP) or `POST /assess-face-drift` (REST) to compute this rubric automatically.
