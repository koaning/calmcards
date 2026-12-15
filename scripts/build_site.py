"""Build the static GitHub Pages site into ``site/`` using CalmCards' own templates and assets."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

os.environ.setdefault("FLASK_SKIP_DOTENV", "1")
os.environ.setdefault("TESTING", "1")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from flask import render_template  # noqa: E402

from src.app import create_app  # noqa: E402
from src.config import Config  # noqa: E402
from src.content.markdown import preprocess_markdown  # noqa: E402
from src.content.resources import TOPICS  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = REPO_ROOT / "site"
STATIC_SRC = REPO_ROOT / "static"
LLMS_TXT_SRC = REPO_ROOT / "docs" / "llms.txt"

SAMPLE_CARDS_RAW = [
    {
        "id": "chord-c",
        "front": "How do you voice an open **C major** chord on a guitar?",
        "back": (
            '<fret-board frets="4" strings="6" chord="C" style="--fret-board-size: 9.5rem; --fret-board-m: 0.25rem auto;">\n'
            '  <string-note string="6" mute></string-note>\n'
            '  <string-note string="5" fret="3" finger="3"></string-note>\n'
            '  <string-note string="4" fret="2" finger="2"></string-note>\n'
            '  <string-note string="3" open></string-note>\n'
            '  <string-note string="2" fret="1" finger="1"></string-note>\n'
            '  <string-note string="1" open></string-note>\n'
            "</fret-board>"
        ),
    },
    {
        "id": "flag-brazil",
        # Relative path: card Markdown is rendered client-side, and the landing page sits at the site root.
        "front": "Which country flies this flag?\n\n![A national flag](static/images/flag-brazil.svg)",
        "back": "Brazil",
    },
    {
        "id": "choice-canberra",
        "front": "What is the capital of **Australia**?",
        "back": "Canberra",
        # Wrong options. In the app they are drawn from other cards with the same tag.
        "distractors": ["Sydney", "Melbourne", "Perth"],
    },
    {
        "id": "map-geneva",
        "front": (
            "Which lake is this?\n\n"
            '<geojson height="175" zoom="7">\n'
            '{"type": "Feature",\n'
            ' "properties": {"fill": "#2563eb", "stroke": "#1e40af"},\n'
            ' "geometry": {"type": "Polygon", "coordinates": [[\n'
            "   [6.15, 46.18], [6.17, 46.25], [6.24, 46.34], [6.34, 46.42], [6.50, 46.47],\n"
            "   [6.63, 46.48], [6.84, 46.43], [6.92, 46.38], [6.86, 46.35], [6.59, 46.37],\n"
            "   [6.48, 46.35], [6.33, 46.34], [6.24, 46.27], [6.15, 46.18]\n"
            " ]]}}\n"
            "</geojson>"
        ),
        "back": (
            "**Lake Geneva** (*Lac Léman*), on the border of Switzerland and France.\n\n"
            "`<geojson>` strips base-map labels so geography cards never print their own answer."
        ),
    },
    {
        "id": "math-bayes",
        "front": "State **Bayes' theorem** for events $A$ and $B$.",
        "back": "$$P(A \\mid B) = \\frac{P(B \\mid A)\\,P(A)}{P(B)}$$\n\nInline `$...$` and display `$$...$$` equations render with KaTeX.",
    },
    {
        "id": "cli-git-patch",
        "front": "Which Git command stages individual hunks of a modified file interactively?",
        "back": (
            '<terminal title="terminal">\ngit add -p\n</terminal>\n\n'
            "Press <kbd>y</kbd> to stage, <kbd>n</kbd> to skip, or <kbd>s</kbd> to split a hunk."
        ),
    },
]

_ATTR_URL_RE = re.compile(
    r'(?P<attr>\b(?:href|src|value)=["\'])(?P<path>/(?:static/[^"\']+|docs(?:/[^"\']*)?(?:\.md)?|docs\.md|llms\.txt|))(?P<quote>["\'])'
)


def _rewrite_relative_urls(html_text: str, depth: int) -> str:
    prefix = "./" if depth == 0 else "../" * depth

    def repl(match: re.Match[str]) -> str:
        attr, path, quote = match["attr"], match["path"], match["quote"]
        if path in ("", "/"):
            return f"{attr}{prefix}{quote}"
        rel = path.lstrip("/")
        if rel == "docs" or (rel.startswith("docs/") and not rel.endswith(".md") and "." not in Path(rel).name):
            rel = f"{rel.rstrip('/')}/"
        return f"{attr}{prefix}{rel}{quote}"

    return _ATTR_URL_RE.sub(repl, html_text)


def build(out_dir: Path = SITE_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for item in out_dir.iterdir():
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()

    # 1. Copy static assets used by base.html, landing.html, and docs previews.
    static_dst = out_dir / "static"
    for subdir in ("css", "js", "icons", "images", "vendor"):
        src = STATIC_SRC / subdir
        if src.is_dir():
            shutil.copytree(
                src,
                static_dst / subdir,
                ignore=shutil.ignore_patterns("tailwind.input.css"),
            )

    # 2. Copy /llms.txt and .nojekyll.
    shutil.copy2(LLMS_TXT_SRC, out_dir / "llms.txt")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    # 3. Render HTML and Markdown pages through the real Flask app + Jinja templates.
    class StaticSiteConfig(Config):
        TESTING = True
        SECRET_KEY = "static-site-build"
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        WTF_CSRF_ENABLED = False

    app = create_app(StaticSiteConfig)

    @app.context_processor
    def _inject_public_site():
        return {"public_site": True}

    demo_cards = []
    for card in SAMPLE_CARDS_RAW:
        demo = {
            "id": card["id"],
            "prompt": preprocess_markdown(card["front"]),
            "answer": preprocess_markdown(card["back"]),
        }
        if "distractors" in card:
            # Same shape as the practice session's options; the deck shuffles them.
            demo["options"] = [{"content": preprocess_markdown(card["back"]), "correct": True}] + [
                {"content": preprocess_markdown(text), "correct": False} for text in card["distractors"]
            ]
        demo_cards.append(demo)
    # Escape `</` so `</script>` can never break the inline JSON tag.
    demo_cards_json = json.dumps(demo_cards).replace("</", "<\\/")

    with app.test_request_context("/"):
        landing_html = render_template("landing.html", demo_cards_json=demo_cards_json)
    (out_dir / "index.html").write_text(_rewrite_relative_urls(landing_html, depth=0), encoding="utf-8")

    client = app.test_client()

    # /docs hub + /docs.md
    docs_hub = client.get("/docs")
    assert docs_hub.status_code == 200
    docs_dir = out_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "index.html").write_text(
        _rewrite_relative_urls(docs_hub.get_data(as_text=True), depth=1),
        encoding="utf-8",
    )

    docs_md = client.get("/docs.md")
    assert docs_md.status_code == 200
    (out_dir / "docs.md").write_text(docs_md.get_data(as_text=True), encoding="utf-8")

    # /docs/<slug>/ + /docs/<slug>.md
    for topic in TOPICS:
        page_resp = client.get(f"/docs/{topic.slug}")
        assert page_resp.status_code == 200, f"/docs/{topic.slug} failed"
        topic_dir = docs_dir / topic.slug
        topic_dir.mkdir(parents=True, exist_ok=True)
        (topic_dir / "index.html").write_text(
            _rewrite_relative_urls(page_resp.get_data(as_text=True), depth=2),
            encoding="utf-8",
        )

        md_resp = client.get(f"/docs/{topic.slug}.md")
        assert md_resp.status_code == 200, f"/docs/{topic.slug}.md failed"
        (docs_dir / f"{topic.slug}.md").write_text(md_resp.get_data(as_text=True), encoding="utf-8")


if __name__ == "__main__":
    build()
