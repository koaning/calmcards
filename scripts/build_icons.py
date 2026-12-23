"""Regenerate the PNG/ICO favicons and app icons from ``static/icons/favicon.svg``,
and the desktop app's logo PNGs (``clients/blood/assets``) from ``static/icons/icon-white.svg``.

Run with ``make build-icons`` (needs Playwright's Chromium: ``make install-e2e``).
"""

import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ICONS_DIR = Path(__file__).resolve().parent.parent / "static" / "icons"
SOURCE_SVG = ICONS_DIR / "favicon.svg"

# (file name, size in px, keep rounded corners). iOS rounds the apple-touch-icon
# itself, so that one gets a full-bleed white square.
PNG_TARGETS = [
    ("favicon-16x16.png", 16, True),
    ("favicon-32x32.png", 32, True),
    ("apple-touch-icon.png", 180, False),
    ("android-chrome-192x192.png", 192, True),
    ("android-chrome-512x512.png", 512, True),
]
ICO_SIZES = [16, 32, 48]

# The desktop app (clients/blood) draws the white logo on its dark header and landing screens.
# pkg/ui can't load SVG; 64 px serves the 28 pt header and 128 px the larger marks, sharp on
# 2x displays too.
DESKTOP_ASSETS = ICONS_DIR.parent.parent / "clients" / "blood" / "assets"
DESKTOP_LOGO_SIZES = [64, 128]


def render_png(page, svg: str, size: int) -> Image.Image:
    """Render ``svg`` at ``size`` x ``size`` with a transparent background."""
    page.set_viewport_size({"width": size, "height": size})
    sized_svg = svg.replace('width="100" height="100" version', f'width="{size}" height="{size}" version', 1)
    page.set_content(
        "<html><body style='margin:0;background:transparent'>" + sized_svg + "</body></html>"
    )
    png = page.screenshot(omit_background=True, clip={"x": 0, "y": 0, "width": size, "height": size})
    return Image.open(io.BytesIO(png)).convert("RGBA")


def main() -> None:
    svg = SOURCE_SVG.read_text().split("?>", 1)[-1]
    square_svg = svg.replace('rx="22"', 'rx="0"')
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        for name, size, rounded in PNG_TARGETS:
            render_png(page, svg if rounded else square_svg, size).save(ICONS_DIR / name, optimize=True)
            print(f"wrote {name}")
        # Render each ICO size natively rather than downscaling one bitmap.
        ico_images = [render_png(page, svg, size) for size in ICO_SIZES]
        # icon-white.svg is sized in pt; render_png expects a plain 100x100 viewport.
        logo = (ICONS_DIR / "icon-white.svg").read_text().split("?>", 1)[-1]
        logo = logo.replace('width="100pt" height="100pt"', 'width="100" height="100"', 1)
        for size in DESKTOP_LOGO_SIZES:
            render_png(page, logo, size).save(DESKTOP_ASSETS / f"logo-white-{size}.png", optimize=True)
            print(f"wrote logo-white-{size}.png")
        browser.close()
    largest = ico_images[-1]
    largest.save(
        ICONS_DIR / "favicon.ico",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=ico_images[:-1],
    )
    print("wrote favicon.ico")


if __name__ == "__main__":
    main()
