"""Regenerate the PNG/ICO favicons and app icons from ``static/icons/favicon.svg``,
and the LÖVE client's logo PNGs from ``static/icons/icon-{white,black}.svg``
(LÖVE cannot load SVG).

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

LOVE_DIR = ICONS_DIR.parent.parent / "clients" / "love2d" / "lovegame"
# (source SVG, size in px). The game draws at 1:1 pixels, so each size it uses
# is rendered natively: downscaling a 128px PNG blurs the thin strokes.
# 24 is the header pill, 48 the loading card, 128 the store cover art.
LOVE_LOGOS = [("icon-white.svg", 24), ("icon-black.svg", 48), ("icon-black.svg", 128)]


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
        for source, size in LOVE_LOGOS:
            logo = (ICONS_DIR / source).read_text().split("?>", 1)[-1]
            logo = logo.replace('width="100pt" height="100pt"', 'width="100" height="100"', 1)
            name = source.replace("icon-", "logo-").replace(".svg", f"-{size}.png")
            render_png(page, logo, size).save(LOVE_DIR / name, optimize=True)
            print(f"wrote {name}")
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
