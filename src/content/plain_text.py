"""Best-effort markdown → plain text for clients that can't render HTML.

Used by the device review API so a minimal client (e.g. a LÖVE game on a
handheld) can show card text without a markdown renderer. It is deliberately
lossy: formatting markers are dropped (except bold, kept as ``**bold**`` so a
client can draw it in a bold font), links keep their label, images become a
placeholder, chord diagrams become ``[chord diagram: C]`` and code/maths are
kept verbatim.

Some cards don't survive that: chord diagrams, maths and raw HTML layouts only
make sense rendered. ``needs_browser`` spots them so a client can send the user
to the web app instead. Code blocks, ``<terminal>`` and simple inline tags read
fine as text and don't count.

Images hosted by CalmCards (``![](/media/<sha256>)``) are different: the
review API lists them separately so the client can draw them, so callers pass
the hashes the client will receive in ``hosted`` and those images vanish from
the text instead of turning into ``[image]``.
"""
import html
import re
from html.parser import HTMLParser

_FENCE = re.compile(r"^\s*(```|~~~).*$", re.MULTILINE)
_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]*)\)")
_HTML_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_MEDIA_URL = re.compile(r"^\s*<?/media/([0-9a-f]{64})>?(?:\s+[\"'(].*)?\s*$")
_HTML_MEDIA_SRC = re.compile(r"""\bsrc\s*=\s*["']?/media/([0-9a-f]{64})(?![0-9a-f])""", re.IGNORECASE)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_BLOCKQUOTE = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
_BULLET = re.compile(r"^(\s*)[-*+]\s+", re.MULTILINE)
_HR = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$", re.MULTILINE)
_BOLD = re.compile(r"(\*\*|__)(.+?)\1", re.DOTALL)
_ITALIC = re.compile(r"(?<![\w*])([*_])(?!\s)(.+?)(?<!\s)\1(?![\w*])")
_STRIKE = re.compile(r"~~(.+?)~~")
_INLINE_CODE = re.compile(r"`([^`]+)`")
_GEOJSON = re.compile(r"<geojson\b[^>]*>.*?</geojson\s*>", re.DOTALL | re.IGNORECASE)
_GEOJSON_DIV = re.compile(r"<div\b[^>]*\bclass=[\"']geojson-map[\"'][^>]*>\s*</div>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_HTML_BOLD = re.compile(r"<(b|strong)\b[^>]*>(.*?)</\1\s*>", re.IGNORECASE | re.DOTALL)
# Bold spans are marked with this while the italic pass runs, which would
# otherwise eat ``**``; they become ``**`` again at the end.
_BOLD_MARK = "\x02"
_FRET_BOARD = re.compile(r"<fret-board\b([^>]*)>.*?</fret-board\s*>", re.IGNORECASE | re.DOTALL)
_CHORD_ATTR = re.compile(r"""\bchord\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
_BLANK_RUNS = re.compile(r"\n{3,}")
_FENCED_BLOCK = re.compile(r"^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[ \t]*$", re.MULTILINE | re.DOTALL)
_MATH = re.compile(r"\$\$.+?\$\$|(?<![\\$])\$(?=\S)[^$\n]+?(?<=\S)\$(?!\d)", re.DOTALL)
# Tags that read fine as plain text (images are handled separately).
_TEXT_TAGS = frozenset({
    'img', 'b', 'strong', 'i', 'em', 'u', 's', 'del', 'br', 'kbd', 'code', 'sup', 'sub', 'p', 'span',
    'terminal', 'highlight',
})


class _BrowserTagFinder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = False

    def handle_starttag(self, tag, attrs):
        if tag not in _TEXT_TAGS:
            self.found = True


def hosted_image_hashes(markdown):
    """Return the SHA-256s of ``/media/`` images in ``markdown``, in order, deduplicated."""
    found = []
    text = markdown or ""
    for match in _IMAGE.finditer(text):
        url = _MEDIA_URL.match(match.group(2))
        if url:
            found.append(url.group(1))
    for match in _HTML_IMG.finditer(text):
        src = _HTML_MEDIA_SRC.search(match.group(0))
        if src:
            found.append(src.group(1))
    return list(dict.fromkeys(found))


def _image_placeholder(match, hosted):
    url = _MEDIA_URL.match(match.group(2))
    if url and url.group(1) in hosted:
        return ""  # the client draws this one itself
    return f"[image: {match.group(1)}]" if match.group(1) else "[image]"


def needs_browser(markdown):
    """True if ``markdown`` has chord diagrams, maths or raw HTML layout.

    Fenced and inline code don't count: tags there are examples, not markup.
    """
    text = (markdown or "").replace("\r\n", "\n")
    text = _INLINE_CODE.sub("", _FENCED_BLOCK.sub("", text))
    if _MATH.search(text):
        return True
    finder = _BrowserTagFinder()
    finder.feed(text)
    finder.close()
    return finder.found


def _chord_placeholder(match):
    chord = _CHORD_ATTR.search(match.group(1))
    name = next((g for g in chord.groups() if g), "") if chord else ""
    return f"[chord diagram: {name.strip()}]" if name.strip() else "[chord diagram]"


def _bold(inner):
    inner = inner.strip()
    return f"{_BOLD_MARK}{inner}{_BOLD_MARK}" if inner else ""


def markdown_to_plain_text(markdown, hosted=frozenset()):
    """Return a readable plain-text rendering of ``markdown``.

    ``hosted`` holds the hashes of /media/ images the caller delivers to the
    client separately; those are removed rather than shown as placeholders.
    """
    text = (markdown or "").replace("\r\n", "\n").replace(_BOLD_MARK, "")
    # A map can't be drawn as text; don't dump its GeoJSON on the screen.
    text = _GEOJSON.sub("[map]", text)
    text = _GEOJSON_DIV.sub("[map]", text)
    text = _FENCE.sub("", text)
    text = _FRET_BOARD.sub(_chord_placeholder, text)
    text = _IMAGE.sub(lambda m: _image_placeholder(m, hosted), text)
    text = _LINK.sub(r"\1", text)
    text = _HR.sub("", text)
    text = _HEADING.sub("", text)
    text = _BLOCKQUOTE.sub("", text)
    text = _BULLET.sub(r"\1• ", text)
    text = _BOLD.sub(lambda m: _bold(m.group(2)), text)
    text = _HTML_BOLD.sub(lambda m: _bold(m.group(2)), text)
    text = _STRIKE.sub(r"\1", text)
    text = _ITALIC.sub(r"\2", text)
    text = _INLINE_CODE.sub(r"\1", text)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    text = _BLANK_RUNS.sub("\n\n", text)
    return text.replace(_BOLD_MARK, "**").strip()
