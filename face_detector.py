"""Module 2: OpenCV Multi-Face & Exclusion-Zone Solver + Offline/Imagen Clean Background Generator."""

from __future__ import annotations

import io
import logging
import os
import random
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

logger = logging.getLogger(__name__)


def _cmyk_to_rgb_tuple(cmyk: list[float] | None, default_rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    if not cmyk or len(cmyk) != 4:
        return default_rgb
    vals = [float(v) for v in cmyk]
    if any(v > 1.0 for v in vals):
        vals = [v / 100.0 for v in vals]
    c, m, y, k = [max(0.0, min(1.0, v)) for v in vals]
    return (
        round(255.0 * (1.0 - c) * (1.0 - k)),
        round(255.0 * (1.0 - m) * (1.0 - k)),
        round(255.0 * (1.0 - y) * (1.0 - k)),
    )


def detect_faces_and_safe_zones(
    image_path: str,
    top_pad_ratio: float = 0.22,
    side_pad_ratio: float = 0.14,
    bottom_pad_ratio: float = 0.10,
) -> dict[str, Any]:
    """Detect face(s) with OpenCV Haar cascades and solve for the largest collision-free text zone."""
    src = Path(image_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Subject image not found for face detection: {src}")

    with Image.open(src) as opened:
        pil_img = ImageOps.exif_transpose(opened)
        pil_img.load()
    if pil_img.mode in ("RGBA", "LA") or (pil_img.mode == "P" and "transparency" in pil_img.info):
        rgba = pil_img.convert("RGBA")
        # Composite onto neutral mid-gray so transparent alpha edges don't create false contours
        mid_gray_bg = Image.new("RGBA", rgba.size, (128, 128, 128, 255))
        rgb_img = Image.alpha_composite(mid_gray_bg, rgba).convert("RGB")
    else:
        rgb_img = pil_img.convert("RGB")

    img_w, img_h = rgb_img.size
    np_bgr = cv2.cvtColor(np.array(rgb_img), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(np_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)

    cascade_default = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )
    cascade_alt2 = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml"
    )

    min_face_dim = max(24, int(min(img_w, img_h) * 0.06))
    faces = cascade_default.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=4,
        minSize=(min_face_dim, min_face_dim),
    )
    if len(faces) == 0:
        faces = cascade_alt2.detectMultiScale(
            gray,
            scaleFactor=1.08,
            minNeighbors=3,
            minSize=(min_face_dim, min_face_dim),
        )

    exclusion_boxes: list[dict[str, float]] = []
    for (fx, fy, fw, fh) in faces:
        x1 = max(0.0, (float(fx) - side_pad_ratio * float(fw)) / float(img_w))
        y1 = max(0.0, (float(fy) - top_pad_ratio * float(fh)) / float(img_h))
        x2 = min(1.0, (float(fx) + (1.0 + side_pad_ratio) * float(fw)) / float(img_w))
        y2 = min(1.0, (float(fy) + (1.0 + bottom_pad_ratio) * float(fh)) / float(img_h))
        exclusion_boxes.append(
            {
                "x1": round(x1, 4),
                "y1": round(y1, 4),
                "x2": round(x2, 4),
                "y2": round(y2, 4),
            }
        )

    if not exclusion_boxes:
        return {
            "faces_detected": 0,
            "image_size_px": {"width": img_w, "height": img_h},
            "face_exclusion_boxes": [],
            "union_exclusion_box": None,
            "recommended_text_zone": "top",
            "safe_text_rect": {"x": 0.05, "y": 0.04, "w": 0.90, "h": 0.42},
        }

    ux1 = min(b["x1"] for b in exclusion_boxes)
    uy1 = min(b["y1"] for b in exclusion_boxes)
    ux2 = max(b["x2"] for b in exclusion_boxes)
    uy2 = max(b["y2"] for b in exclusion_boxes)
    union_box = {
        "x1": round(ux1, 4),
        "y1": round(uy1, 4),
        "x2": round(ux2, 4),
        "y2": round(uy2, 4),
    }

    candidates = {
        "top": {"x": 0.05, "y": 0.04, "w": 0.90, "h": max(0.0, uy1 - 0.05)},
        "bottom": {"x": 0.05, "y": min(0.95, uy2 + 0.02), "w": 0.90, "h": max(0.0, 0.96 - (uy2 + 0.02))},
        "left": {"x": 0.04, "y": 0.05, "w": max(0.0, ux1 - 0.05), "h": 0.90},
        "right": {"x": min(0.95, ux2 + 0.02), "y": 0.05, "w": max(0.0, 0.96 - (ux2 + 0.02)), "h": 0.90},
    }

    # Prefer zones with both viable width & height
    viable = {
        k: v for k, v in candidates.items() if v["w"] >= 0.25 and v["h"] >= 0.16
    }
    pool = viable if viable else candidates
    best_zone, best_rect = max(pool.items(), key=lambda kv: kv[1]["w"] * kv[1]["h"])
    best_rect_rounded = {k: round(float(v), 4) for k, v in best_rect.items()}

    return {
        "faces_detected": len(exclusion_boxes),
        "image_size_px": {"width": img_w, "height": img_h},
        "face_exclusion_boxes": exclusion_boxes,
        "union_exclusion_box": union_box,
        "recommended_text_zone": best_zone,
        "safe_text_rect": best_rect_rounded,
    }


def generate_clean_background(
    output_path: str,
    width_mm: float,
    height_mm: float,
    dpi: int = 300,
    bg_cmyk: list[float] | None = None,
    primary_cmyk: list[float] | None = None,
    bg_prompt: Optional[str] = None,
) -> str:
    """Generate a clean, text-free 300 DPI studio background via Gemini Imagen or offline Pillow."""
    dst = Path(output_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    target_w = max(300, round((width_mm / 25.4) * float(dpi)))
    target_h = max(300, round((height_mm / 25.4) * float(dpi)))
    # Cap intermediate raster generation safely at 25 MP for speed & memory safety
    max_px = 25_000_000
    if target_w * target_h > max_px:
        scale = (max_px / float(target_w * target_h)) ** 0.5
        target_w = max(300, round(target_w * scale))
        target_h = max(300, round(target_h * scale))

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key and bg_prompt:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            enforced_prompt = (
                f"{bg_prompt}. Clean studio print backdrop with generous open negative space. "
                "STRICT: no text, no words, no letters, no numbers, no logos, no watermarks, no hard borders."
            )
            resp = client.models.generate_images(
                model="imagen-3.0-generate-002",
                prompt=enforced_prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    output_mime_type="image/png",
                ),
            )
            if resp.generated_images:
                img_bytes = resp.generated_images[0].image.image_bytes
                img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                fitted = ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS)
                fitted.save(dst, format="PNG", dpi=(dpi, dpi))
                return str(dst)
        except Exception as exc:
            logger.warning("Gemini Imagen background generation unavailable (%s); using offline studio generator.", exc)

    # Offline studio gradient + subtle paper-grain texture matching bg_cmyk & primary_cmyk
    base_rgb = _cmyk_to_rgb_tuple(bg_cmyk, (250, 246, 238))
    accent_rgb = _cmyk_to_rgb_tuple(primary_cmyk, (215, 72, 42))

    # Build a soft gradient on a smaller canvas then upscale smoothly for fast, silky gradients
    grad_w = min(target_w, 900)
    grad_h = max(120, round(grad_w * (target_h / float(target_w))))
    grad_img = Image.new("RGB", (grad_w, grad_h), base_rgb)
    draw = ImageDraw.Draw(grad_img)

    # Soft top-to-bottom + subtle accent glow blend
    top_rgb = tuple(min(255, int(base_rgb[i] * 0.94 + accent_rgb[i] * 0.06)) for i in range(3))
    bot_rgb = tuple(max(0, int(base_rgb[i] * 0.88 + accent_rgb[i] * 0.12)) for i in range(3))
    for y in range(grad_h):
        t = y / float(max(1, grad_h - 1))
        row_color = tuple(int(top_rgb[i] * (1.0 - t) + bot_rgb[i] * t) for i in range(3))
        draw.line([(0, y), (grad_w, y)], fill=row_color)

    # Soft studio radial vignette glow in corner
    glow = Image.new("RGBA", (grad_w, grad_h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    g_r = int(min(grad_w, grad_h) * 0.65)
    gdraw.ellipse(
        [grad_w - g_r, -int(g_r * 0.35), grad_w + int(g_r * 0.35), g_r],
        fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 32),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(12, grad_w // 12)))
    composed = Image.alpha_composite(grad_img.convert("RGBA"), glow).convert("RGB")

    # Subtle paper-grain texture using deterministic lightweight noise
    rng = random.Random(42)
    noise_tile_size = 128
    noise_vals = bytes(max(0, min(255, 128 + rng.randint(-6, 6))) for _ in range(noise_tile_size * noise_tile_size))
    tile = Image.frombytes("L", (noise_tile_size, noise_tile_size), noise_vals)
    upscaled = composed.resize((target_w, target_h), Image.Resampling.BICUBIC)

    # Blend subtle 3% paper grain efficiently via tiled overlay
    grain_full = Image.new("L", (target_w, target_h))
    for gy in range(0, target_h, noise_tile_size):
        for gx in range(0, target_w, noise_tile_size):
            grain_full.paste(tile, (gx, gy))
    grain_rgb = Image.merge("RGB", (grain_full, grain_full, grain_full))
    final_img = Image.blend(upscaled, grain_rgb, alpha=0.03)
    final_img.save(dst, format="PNG", dpi=(dpi, dpi))
    return str(dst)
