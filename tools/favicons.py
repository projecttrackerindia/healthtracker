"""Build the favicon set from the brand icon (web/icon.svg), into web/.

Google Search shows a site's favicon next to its results only when the home page links a crawlable icon file on the
same host (an inline data: URL does not count), square, ideally a multiple of 48 px. Browsers, iOS and Android each
look for their own file at the site root as well, so the whole set lives there:

    favicon.ico            16, 32 and 48 px in one file (old browsers, Windows, and crawlers that ask for /favicon.ico)
    favicon.svg            the vector icon, sharp at any size in modern browsers
    favicon-48x48.png      Google Search's minimum recommended size
    favicon-96x96.png      2x for high-density screens
    favicon-192x192.png    Android home screen and Google's larger slots
    apple-touch-icon.png   180 px, full-bleed square: iOS rounds the corners itself and would show black in a
                           transparent corner

Run after any change to the logo:  python tools/favicons.py && python tools/compress.py
Needs rsvg-convert (librsvg) and Pillow.
"""
from __future__ import annotations

import io
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SVG = (WEB / "icon.svg").read_text(encoding="utf-8")
# the same tile without the rounded corners, for iOS (it applies its own mask)
SQUARE = SVG.replace('rx="16" ', "")


def render(svg: str, px: int) -> Image.Image:
    out = subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px), "-f", "png"], input=svg.encode(), capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(out)).convert("RGBA")


def main() -> None:
    (WEB / "favicon.svg").write_text(SVG, encoding="utf-8")
    for px in (48, 96, 192):
        render(SVG, px).save(WEB / f"favicon-{px}x{px}.png", optimize=True)
    render(SQUARE, 180).convert("RGB").save(WEB / "apple-touch-icon.png", optimize=True)
    big = render(SVG, 256)
    big.save(WEB / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    for f in ("favicon.ico", "favicon.svg", "favicon-48x48.png", "favicon-96x96.png", "favicon-192x192.png", "apple-touch-icon.png"):
        print(f, (WEB / f).stat().st_size, "bytes")


if __name__ == "__main__":
    main()
