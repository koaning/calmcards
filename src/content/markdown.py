import html
import re

from jinja2 import Template
from mohtml import div
from mohtml.components import highlight
from mohtml.parser import CustomHTMLParser

from src.content.geojson import expand_geojson_tags

template = Template("""
<div class="terminal-widget" style="
    font-family: 'Menlo', 'Monaco', 'Courier New', monospace;
    background-color: {{ theme.bg|default('#2D2D2D') }};
    color: {{ theme.fg|default('#F9F9F9') }};
    border-radius: 6px;
    overflow: hidden;
    box-shadow: 0 2px 8px rgba(0,0,0,0.15);
    margin: 1em 0;
    position: relative;
">
    {# Terminal Title Bar #}
    <div style="
        background-color: {{ theme.title_bg|default('#383838') }};
        padding: 8px 16px;
        position: relative;
        border-bottom: 1px solid rgba(0,0,0,0.1);
    ">
        {# Window Control Dots #}
        <div style="
            position: absolute;
            left: 12px;
            top: 50%;
            transform: translateY(-50%);
            display: flex;
            gap: 6px;
        ">
            <div style="
                width: 12px;
                height: 12px;
                border-radius: 50%;
                background-color: #FC625D;
            "></div>
            <div style="
                width: 12px;
                height: 12px;
                border-radius: 50%;
                background-color: #FDBC40;
            "></div>
            <div style="
                width: 12px;
                height: 12px;
                border-radius: 50%;
                background-color: #35CD4B;
            "></div>
        </div>

        {# Terminal Title #}
        <div style="
            text-align: center;
            font-size: 13px;
            font-weight: 500;
        ">
            {{ title|default('Terminal')|e }}
        </div>
    </div>

    {# Terminal Content #}
    <div style="
        padding-top: 8px;
        padding-bottom: 12px;
        padding-left: 18px;
        padding-right: 18px;
        font-size: 14px;
        line-height: 1.1;
        font-family: 'Menlo', 'Monaco', 'Courier New', monospace;
        white-space: pre-wrap;
        overflow-x: auto;
    ">
    <style>
        .terminal-content p {
            margin: 0;
            padding: 0;
            display: inline;
            font-family: inherit;
            white-space: inherit;
        }
    </style>
    <div class="terminal-content">{{ content }}</div>
    </div>
</div>
""")

def terminal(content, title="terminal", theme="dark"):
    dark_theme = {
        'bg': '#2D2D2D',
        'fg': '#F9F9F9',
        'title_bg': '#383838'
    }
    light_theme = {
        'bg': '#F0F0F0',
        'fg': '#2D2D2D',
        'title_bg': '#E0E0E0'
    }
    context = {
        'content': content,
        'title': title,
        'theme': dark_theme if theme == "dark" else light_theme
    }

    return div(template.render(context), style="all: initial;")


# Regions whose contents must pass through verbatim — widget tags inside them
# are documentation, not real widgets. Covers both raw-markdown input (cards,
# which run before markdown.convert) and already-rendered HTML input (resources,
# which runs after markdown.convert):
#   - ``` … ```  or  ~~~ … ~~~   markdown fenced code
#   - <pre>…</pre>                HTML pre block (what fences become post-convert)
_CODE_REGION_RE = re.compile(
    r'(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?P=fence)'
    r'|<pre\b[^>]*>.*?</pre>',
    flags=re.DOTALL | re.IGNORECASE,
)


def outside_code(content: str, transform) -> str:
    """Apply ``transform`` to every part of ``content`` outside code regions."""
    parts: list[str] = []
    cursor = 0
    for match in _CODE_REGION_RE.finditer(content):
        parts.append(transform(content[cursor:match.start()]))
        parts.append(match.group(0))
        cursor = match.end()
    parts.append(transform(content[cursor:]))
    return "".join(parts)


_TERMINAL_TAG_RE = re.compile(
    r'<terminal\b(?P<attrs>[^>]*)>(?P<body>.*?)</terminal\s*>',
    flags=re.DOTALL | re.IGNORECASE,
)
_ATTR_RE = re.compile(r'([a-zA-Z][\w-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))')


def _terminal_attrs(raw: str) -> dict[str, str]:
    return {
        match.group(1).lower(): html.unescape(next(g for g in match.groups()[1:] if g is not None))
        for match in _ATTR_RE.finditer(raw or '')
    }


def expand_terminal_tags(content: str) -> str:
    """Replace every ``<terminal>…</terminal>`` in ``content`` with its widget HTML."""
    if '<terminal' not in content.lower():
        return content

    def replace(match: re.Match) -> str:
        attrs = _terminal_attrs(match.group('attrs'))
        kwargs = {}
        if 'title' in attrs:
            kwargs['title'] = attrs['title']
        if 'theme' in attrs:
            kwargs['theme'] = attrs['theme']
        return str(terminal(match.group('body'), **kwargs))

    return _TERMINAL_TAG_RE.sub(replace, content)


class CustomMarkdownParser:
    def __init__(self):
        self.parser = CustomHTMLParser()

    def register(self, tag_name: str):
        return self.parser.register(tag_name)

    def __call__(self, content) -> str:
        return outside_code(content, self._maybe_replace_widgets)

    def _maybe_replace_widgets(self, chunk: str) -> str:
        if not chunk:
            return chunk
        # Expand <geojson> and <terminal> by regex rather than mohtml's HTML
        # balancer: <geojson>'s body is JSON, and regex expansion avoids ~1 ms
        # per <terminal> tag of html.parser + markdown round-tripping.
        chunk = expand_geojson_tags(chunk)
        chunk = expand_terminal_tags(chunk)
        # Only run the HTML-balancing parser when another registered tag
        # actually appears as a tag (`<highlight`, not a bare word).
        if any(f'<{name}' in chunk for name in self.parser.components):
            return self.parser(chunk)
        return chunk

markdown_parser = CustomMarkdownParser()
markdown_parser.register("highlight")(highlight)


def preprocess_markdown(markdown_content):
    """Render raw markdown text to HTML for display (empty input -> empty string)."""
    if not markdown_content:
        return ""

    return markdown_parser(markdown_content)
