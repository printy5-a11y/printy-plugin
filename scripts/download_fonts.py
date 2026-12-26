"""Download free Google Fonts TrueType (.ttf) families for Marathi/Devanagari and English print layouts."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import httpx
from reportlab.pdfbase.ttfonts import TTFont

BASE_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = BASE_DIR / "fonts"

# Primary direct static TTF URLs (GitHub google/fonts + jsDelivr notofonts)
DIRECT_FONT_URLS: dict[str, str] = {
    "NotoSans-Regular.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSans/hinted/ttf/NotoSans-Regular.ttf"
    ),
    "NotoSans-Bold.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSans/hinted/ttf/NotoSans-Bold.ttf"
    ),
    "NotoSansDevanagari-Regular.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSansDevanagari/hinted/ttf/NotoSansDevanagari-Regular.ttf"
    ),
    "NotoSansDevanagari-Bold.ttf": (
        "https://cdn.jsdelivr.net/gh/notofonts/notofonts.github.io/"
        "fonts/NotoSansDevanagari/hinted/ttf/NotoSansDevanagari-Bold.ttf"
    ),
    "Mukta-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/Mukta-Regular.ttf",
    "Mukta-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/Mukta-Bold.ttf",
    "Khand-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/khand/Khand-Regular.ttf",
    "Khand-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/khand/Khand-Bold.ttf",
    "YatraOne-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/yatraone/YatraOne-Regular.ttf",
    "Hind-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/hind/Hind-Regular.ttf",
    "Hind-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/hind/Hind-Bold.ttf",
    "Poppins-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Regular.ttf",
    "Poppins-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Bold.ttf",
}

# Google Fonts CSS2 API lookup for families whose repo path uses variable/static subfolders
GOOGLE_CSS2_QUERIES: dict[str, tuple[str, int]] = {
    "Inter-Regular.ttf": ("Inter", 400),
    "Inter-Bold.ttf": ("Inter", 700),
    "Montserrat-Regular.ttf": ("Montserrat", 400),
    "Montserrat-Bold.ttf": ("Montserrat", 700),
    # Also serve as backup for all other families if GitHub raw URL is ever unreachable
    "Mukta-Regular.ttf": ("Mukta", 400),
    "Mukta-Bold.ttf": ("Mukta", 700),
    "Khand-Regular.ttf": ("Khand", 400),
    "Khand-Bold.ttf": ("Khand", 700),
    "YatraOne-Regular.ttf": ("Yatra One", 400),
    "RozhaOne-Regular.ttf": ("Rozha One", 400),
    "Modak-Regular.ttf": ("Modak", 400),
    "Kalam-Bold.ttf": ("Kalam", 700),
    "TiroDevanagariMarathi-Regular.ttf": ("Tiro Devanagari Marathi", 400),
    "Hind-Regular.ttf": ("Hind", 400),
    "Hind-Bold.ttf": ("Hind", 700),
    "Poppins-Regular.ttf": ("Poppins", 400),
    "Poppins-Bold.ttf": ("Poppins", 700),
    "NotoSans-Regular.ttf": ("Noto Sans", 400),
    "NotoSans-Bold.ttf": ("Noto Sans", 700),
    "NotoSansDevanagari-Regular.ttf": ("Noto Sans Devanagari", 400),
    "NotoSansDevanagari-Bold.ttf": ("Noto Sans Devanagari", 700),
}

ALL_TARGET_FONTS: list[str] = [
    # Marathi / Devanagari
    "NotoSansDevanagari-Regular.ttf",
    "NotoSansDevanagari-Bold.ttf",
    "Mukta-Regular.ttf",
    "Mukta-Bold.ttf",
    "Khand-Regular.ttf",
    "Khand-Bold.ttf",
    "YatraOne-Regular.ttf",
    "RozhaOne-Regular.ttf",
    "Modak-Regular.ttf",
    "Kalam-Bold.ttf",
    "TiroDevanagariMarathi-Regular.ttf",
    "Hind-Regular.ttf",
    "Hind-Bold.ttf",
    # English
    "NotoSans-Regular.ttf",
    "NotoSans-Bold.ttf",
    "Inter-Regular.ttf",
    "Inter-Bold.ttf",
    "Montserrat-Regular.ttf",
    "Montserrat-Bold.ttf",
    "Poppins-Regular.ttf",
    "Poppins-Bold.ttf",
]


def _resolve_google_css2_url(client: httpx.Client, family: str, weight: int) -> str | None:
    """Query Google Fonts CSS2 API with a non-woff2 User-Agent to obtain a direct static TTF URL."""
    css_url = f"https://fonts.googleapis.com/css2?family={family.replace(' ', '+')}:wght@{weight}"
    resp = client.get(css_url, headers={"User-Agent": "curl/8.0"})
    if resp.status_code != 200:
        return None
    match = re.search(r"url\((https://[^)]+\.ttf)\)", resp.text)
    return match.group(1) if match else None


def _verify_ttf(path: Path) -> bool:
    """Confirm the downloaded file is a valid static TrueType font readable by ReportLab."""
    try:
        TTFont(path.stem, str(path))
        return True
    except Exception:
        return False


def download_fonts(
    fonts_dir: Path = FONTS_DIR,
    only: list[str] | None = None,
    force: bool = False,
) -> dict[str, str]:
    """Download and verify all requested Google Fonts TTF files into fonts_dir."""
    fonts_dir.mkdir(parents=True, exist_ok=True)
    targets = only if only else ALL_TARGET_FONTS
    results: dict[str, str] = {}

    with httpx.Client(follow_redirects=True, timeout=30.0) as client:
        for filename in targets:
            dest = fonts_dir / filename
            if dest.is_file() and not force and _verify_ttf(dest):
                results[filename] = f"cached ({dest.stat().st_size // 1024} KB)"
                continue

            urls_to_try: list[str] = []
            if filename in DIRECT_FONT_URLS:
                urls_to_try.append(DIRECT_FONT_URLS[filename])
            if filename in GOOGLE_CSS2_QUERIES:
                family, weight = GOOGLE_CSS2_QUERIES[filename]
                try:
                    css_ttf = _resolve_google_css2_url(client, family, weight)
                    if css_ttf:
                        urls_to_try.append(css_ttf)
                except Exception:
                    pass

            downloaded = False
            for url in urls_to_try:
                try:
                    resp = client.get(url)
                    if resp.status_code == 200 and len(resp.content) > 10_000:
                        dest.write_bytes(resp.content)
                        if _verify_ttf(dest):
                            results[filename] = f"downloaded ({len(resp.content) // 1024} KB)"
                            downloaded = True
                            break
                        dest.unlink(missing_ok=True)
                except Exception:
                    continue

            if not downloaded:
                results[filename] = "FAILED"

    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download Design Bible Google Fonts (.ttf) for Marathi/Devanagari and English."
    )
    parser.add_argument(
        "--only",
        nargs="+",
        default=None,
        help="Optional specific .ttf filenames to download.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download fonts even if already present and valid in ./fonts/.",
    )
    args = parser.parse_args()

    results = download_fonts(only=args.only, force=args.force)
    failed = 0
    print(f"Fonts directory: {FONTS_DIR}")
    for fname, status in results.items():
        print(f"  - {fname:32s} {status}")
        if status == "FAILED":
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
