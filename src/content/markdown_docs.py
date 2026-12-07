"""Read/render/serve plumbing for the Markdown-backed resources section.

The resources loader owns the data shape (a nested Section -> Topic taxonomy)
and templates; the machinery for reading, rendering and serving the `.md` files
lives here.
"""
import html
import re
from collections.abc import Container
from pathlib import Path

import markdown
from flask import make_response

from src.content import frontmatter
from src.content.geojson import expand_geojson_tags
from src.content.markdown import markdown_parser, outside_code, preprocess_markdown

# A fenced example whose info string ends in `card` (```markdown card,
# ```html card) also gets a live card preview, rendered through the same
# pipeline and stylesheet as a practice session. The marker is stripped from
# the code block itself, and from the `.md` twin.
_CARD_FENCE_RE = re.compile(
    r'^(?P<fence>`{3,}|~{3,})(?P<lang>[\w-]*)[ \t]+card[ \t]*\n'
    r'(?P<body>.*?)\n'
    r'(?P=fence)[ \t]*$',
    flags=re.DOTALL | re.MULTILINE,
)

_CARD_CLASSES = (
    'card-example-card relative rounded-lg border border-neutral-200 dark:border-neutral-800 '
    'bg-white dark:bg-neutral-900 p-5 sm:p-8 text-neutral-900 dark:text-neutral-100'
)
_FACE_LABEL_CLASSES = (
    'card-example-label text-xs font-semibold uppercase tracking-wide '
    'text-neutral-500 dark:text-neutral-400 mb-3'
)


def _attr(value: str) -> str:
    """Escape for a double-quoted attribute; newlines become entities so the
    figure stays a single line that Markdown passes through as raw HTML."""
    return html.escape(value, quote=True).replace('\n', '&#10;')


def _face(label: str, content: str) -> str:
    """One card face: an uppercase label plus a body that the browser fills in
    with `renderCardContent`, exactly as the practice screen does."""
    return (
        f'<div class="{_CARD_CLASSES}" style="box-shadow: 0 10px 30px -12px rgba(0,0,0,.18)">'
        f'<div class="{_FACE_LABEL_CLASSES}">{html.escape(label)}</div>'
        '<div class="card-text markdown-body card-content"'
        f' data-card-content="{_attr(preprocess_markdown(content))}"></div>'
        '</div>'
    )


def _card_preview(body: str) -> str:
    return (
        '<figure class="card-example my-6 flex flex-col gap-6" data-card-example>'
        '<figcaption class="text-sm text-neutral-500 dark:text-neutral-400 -mb-3">'
        'On a card, this looks like:</figcaption>'
        f'{_face("Card", body)}'
        '</figure>'
    )


def _expand_card_examples(raw: str) -> str:
    def replace(match: re.Match) -> str:
        fence, lang, body = match['fence'], match['lang'], match['body']
        return f'{fence}{lang}\n{body}\n{fence}\n\n{_card_preview(body)}\n'
    return _CARD_FENCE_RE.sub(replace, raw)


def strip_card_markers(raw: str) -> str:
    """Drop the `card` preview markers, leaving plain fenced code."""
    return _CARD_FENCE_RE.sub(
        lambda m: f'{m["fence"]}{m["lang"]}\n{m["body"]}\n{m["fence"]}', raw
    )


def read_body(docs_dir: Path, slug: str) -> str | None:
    """Read a markdown file and strip its frontmatter. Returns None if missing."""
    name = 'index' if slug == '' else slug
    path = docs_dir / f'{name}.md'
    if not path.is_file():
        return None
    _, body = frontmatter.parse(path.read_text(encoding='utf-8'))
    return body


def load_raw(docs_dir: Path, slug: str, valid_slugs: Container[str]) -> str | None:
    """Return the raw markdown body (frontmatter stripped) for a slug.

    The empty slug maps to the section's `index.md`; any other slug must be in
    `valid_slugs` to be served.
    """
    if slug == '':
        return read_body(docs_dir, '')
    if slug not in valid_slugs:
        return None
    return read_body(docs_dir, slug)


def to_html(raw: str) -> str:
    """Convert a raw markdown body to HTML (with our widget post-processing)."""
    md = markdown.Markdown(
        extensions=['fenced_code', 'tables', 'attr_list', 'toc', 'sane_lists'],
        output_format='html',
    )
    # Expand <geojson> before Markdown sees it, so the JSON body isn't mangled.
    # (Fenced examples are left alone; `card` fences render their own preview.)
    raw = outside_code(raw, expand_geojson_tags)
    return markdown_parser(md.convert(_expand_card_examples(raw)))


def markdown_response(raw: str):
    """Wrap raw markdown in a `text/markdown` response (for the `.md` endpoints)."""
    response = make_response(strip_card_markers(raw))
    response.headers['Content-Type'] = 'text/markdown; charset=utf-8'
    return response
