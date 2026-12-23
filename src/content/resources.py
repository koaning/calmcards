"""Loader for the Markdown-backed resources section (a nested Section -> Topic tree).

Owns only the resources' data shape and nav taxonomy; the read/render/serve
plumbing lives in `markdown_docs`.
"""
from dataclasses import dataclass

from src.content import DOCS_ROOT, frontmatter, markdown_docs

DOCS_DIR = DOCS_ROOT / 'resources'


@dataclass(frozen=True)
class Topic:
    slug: str
    title: str
    blurb: str


@dataclass(frozen=True)
class Section:
    title: str
    topics: tuple[Topic, ...]


# Site structure: section name + ordered slugs. Each slug must have a .md file
# with `title:` and `blurb:` frontmatter. This is the single place where the
# nav taxonomy lives; per-page display text lives in the .md itself.
SECTIONS_STRUCTURE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('Writing cards', ('formatting', 'widgets', 'math', 'chords', 'maps', 'custom-html')),
    ('Library & integrations', ('import-export', 'cli', 'api', 'desktop', 'handheld')),
    ('Hosting', ('self-host', 'text-mode')),
    ('Reference', ('shortcuts',)),
)


def _load_topic(slug: str) -> Topic:
    path = DOCS_DIR / f'{slug}.md'
    meta, _ = frontmatter.parse(path.read_text(encoding='utf-8'))
    return Topic(slug=slug, title=meta['title'], blurb=meta['blurb'])


SECTIONS: tuple[Section, ...] = tuple(
    Section(name, tuple(_load_topic(slug) for slug in slugs))
    for name, slugs in SECTIONS_STRUCTURE
)
TOPICS: tuple[Topic, ...] = tuple(t for s in SECTIONS for t in s.topics)
_BY_SLUG: dict[str, Topic] = {t.slug: t for t in TOPICS}


def get_topic(slug: str) -> Topic | None:
    return _BY_SLUG.get(slug)


def load_raw(slug: str) -> str | None:
    return markdown_docs.load_raw(DOCS_DIR, slug, _BY_SLUG)


def render_html(slug: str) -> str | None:
    raw = load_raw(slug)
    return None if raw is None else markdown_docs.to_html(raw)
