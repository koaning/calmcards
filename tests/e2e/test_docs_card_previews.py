"""Docs card previews must look exactly like the same content on a real card.

Every ```… card example in the docs is turned into a real card, shown in a
practice session and in Cards View, and compared with its docs preview: same
rendered HTML, and same computed typography for every element in the card body.
"""
import os
import re
from pathlib import Path

import pytest
from flask import Flask
from playwright.sync_api import Page, expect

from src.content.markdown_docs import _CARD_FENCE_RE
from src.content.resources import TOPICS, load_raw
from src.extensions import db
from src.models import Card

SCREENSHOT_DIR = os.environ.get("DOCS_SCREENSHOT_DIR")

EXAMPLES = [
    (topic.slug, index, match["body"])
    for topic in TOPICS
    for index, match in enumerate(_CARD_FENCE_RE.finditer(load_raw(topic.slug)))
]

# Properties that decide what the content looks like. Width-dependent values
# (width, height, horizontal margins that centre things) are left out: the
# docs column is narrower.
STYLE_PROPS = [
    "color", "background-color", "font-family", "font-size", "font-weight",
    "font-style", "line-height", "padding", "margin-top", "margin-bottom", "border",
    "border-radius", "white-space", "list-style-type", "text-align", "display",
]

# MathJax also re-renders KaTeX's visually hidden MathML copy, stamping it with
# a page-global menu counter and a measured font scale. It is never seen, so
# leave it out of the comparison. Likewise MapLibre's controls (their layout
# and attribution depend on width and tile-load timing) and canvas pixel sizes.
# A map without a `height` stretches to fill a review card (a flex layout and
# tighter margins) but not the docs column, so skip those properties there.
SNAPSHOT_JS = """(el, props) => {
  const FILL_LAYOUT = ['display', 'margin-top', 'margin-bottom'];
  const fills = n => n.matches('.geojson-map[data-fill], :has(> .geojson-map[data-fill])');
  const skip = n => n.closest('mjx-container, .maplibregl-control-container');
  const nodes = [el, ...el.querySelectorAll('*')].filter(n => !skip(n));
  const clone = el.cloneNode(true);
  clone.querySelectorAll('mjx-container, .maplibregl-control-container').forEach(n => n.remove());
  // Map canvases size themselves to the (narrower) docs column.
  clone.querySelectorAll('canvas').forEach(n => {
    n.removeAttribute('width'); n.removeAttribute('height'); n.removeAttribute('style');
  });
  return {
    html: clone.innerHTML,
    styles: nodes.map(n => {
      const cs = getComputedStyle(n);
      return [n.tagName, ...props.map(p =>
        fills(n) && FILL_LAYOUT.includes(p) ? '(fill)' : cs.getPropertyValue(p))];
    }),
  };
}"""


RENDERED_JS = """el => el.innerHTML.trim() !== ''
  && (!el.querySelector('.katex') || !window.MathJax?.startup?.promise
      || el.querySelector('mjx-container') !== null)
  && [...el.querySelectorAll('.geojson-map')].every(m => m.querySelector('canvas'))"""


def _snapshot(page: Page, selector: str, nth: int = 0) -> dict:
    body = page.locator(selector).nth(nth)
    body.wait_for()
    page.wait_for_function(RENDERED_JS, arg=body.element_handle())
    return body.evaluate(SNAPSHOT_JS, STYLE_PROPS)


def test_every_writing_cards_page_has_previews():
    slugs = {slug for slug, _, _ in EXAMPLES}
    assert slugs == {"formatting", "widgets", "math", "chords", "maps", "custom-html"}


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
@pytest.mark.parametrize(("slug", "index", "source"), EXAMPLES, ids=[f"{s}-{i}" for s, i, _ in EXAMPLES])
def test_preview_matches_real_cards(
    authenticated_page: Page, app: Flask, test_user_id: int, clean_user_data,
    slug: str, index: int, source: str, dark: bool,
):
    with app.app_context():
        # Same content on both sides, so the practice direction doesn't matter.
        db.session.add(Card(front=source, back=source, user_id=test_user_id))
        db.session.commit()

    page = authenticated_page
    page.evaluate("dark => localStorage.setItem('darkMode', String(dark))", dark)
    page.goto("/practice/start")
    expect(page).to_have_url(re.compile(r"/practice/session"))
    practice = _snapshot(page, '.deck-card[data-top="true"] .face-body[data-face="prompt"]')

    page.goto("/cards")
    cards_view = _snapshot(page, '[x-ref="cardFront"]')

    page.goto(f"/docs/{slug}")
    preview = _snapshot(page, ".card-example .card-content", index)

    for name, real in (("practice", practice), ("cards view", cards_view)):
        assert preview["html"] == real["html"], f"HTML differs from {name}"
        diffs = [
            f"<{real_el[0].lower()}> #{n} {prop}: {name}={a!r} docs={b!r}"
            for n, (real_el, preview_el) in enumerate(zip(real["styles"], preview["styles"], strict=True))
            for prop, a, b in zip(STYLE_PROPS, real_el[1:], preview_el[1:], strict=True)
            if a != b
        ]
        if diffs:
            pytest.fail(f"Preview styling differs from {name}:\n" + "\n".join(diffs), pytrace=False)

    # Previews are not documentation chrome: no copy buttons inside them.
    expect(page.locator(".card-example .copy-code-btn, .card-example .copy-terminal-btn")).to_have_count(0)
    if SCREENSHOT_DIR and index == 0:
        name = f"{slug}-dark" if dark else slug
        page.screenshot(path=str(Path(SCREENSHOT_DIR) / f"{name}.png"), full_page=True)


def test_card_markdown_has_visible_structure(authenticated_page: Page):
    """Tailwind's preflight flattens Markdown; card-content.css must restore it."""
    page = authenticated_page
    page.goto("/docs/formatting")
    article = page.locator("article.prose")
    expect(article.locator(".card-example .card-content blockquote")).to_have_count(1)
    look = article.evaluate("""el => {
      const cs = sel => getComputedStyle(el.querySelector('.card-example .card-content ' + sel));
      return {
        p: parseFloat(cs('p').fontSize), h2: parseFloat(cs('h2').fontSize),
        h2Weight: cs('h2').fontWeight, bullets: cs('ul').listStyleType,
        quoteBorder: parseFloat(cs('blockquote').borderLeftWidth),
      };
    }""")
    assert look["h2"] > look["p"] * 1.2
    assert int(look["h2Weight"]) >= 600
    assert look["bullets"] == "disc"
    assert look["quoteBorder"] > 0
