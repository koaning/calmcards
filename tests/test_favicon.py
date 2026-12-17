"""The favicon sits on a white background so it stays visible on dark browser tabs."""

import json
from pathlib import Path

from PIL import Image

ICONS_DIR = Path(__file__).resolve().parent.parent / "static" / "icons"


def test_pages_link_the_white_background_favicon(client):
    html = client.get('/login').get_data(as_text=True)
    assert 'icons/favicon.svg' in html
    # One favicon for both color schemes: no transparent dark-mode variant.
    assert 'prefers-color-scheme: dark)" href="/static/icons/icon-white.svg' not in html


def test_favicon_svg_has_white_background():
    svg = (ICONS_DIR / "favicon.svg").read_text()
    assert '<rect width="100" height="100" rx="22" fill="#FFFFFF"/>' in svg


def test_manifest_uses_favicon_svg():
    manifest = json.loads((ICONS_DIR / "site.webmanifest").read_text())
    assert manifest["icons"][0]["src"] == "/static/icons/favicon.svg"


def test_raster_icons_have_opaque_white_background():
    for name in ("favicon-32x32.png", "apple-touch-icon.png", "android-chrome-192x192.png",
                 "android-chrome-512x512.png", "favicon.ico"):
        img = Image.open(ICONS_DIR / name).convert("RGBA")
        w, h = img.size
        # A point just inside the rounded corner, between corner and glyph, is opaque white.
        assert img.getpixel((w // 2, h // 10)) == (255, 255, 255, 255), name
