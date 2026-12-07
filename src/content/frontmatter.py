"""Parser for YAML-style `---`-delimited frontmatter blocks."""


def parse(text: str) -> tuple[dict[str, str], str]:
    """Split a markdown source into (metadata, body).

    Only flat `key: value` pairs are supported — that's all our pages need.
    Surrounding single or double quotes on values are stripped (so values
    containing `:` can be quoted in YAML-conventional style).
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip('\r\n') != '---':
        return {}, text
    meta: dict[str, str] = {}
    for i in range(1, len(lines)):
        if lines[i].rstrip('\r\n') == '---':
            body = ''.join(lines[i + 1:])
            return meta, body.lstrip('\r\n')
        key, sep, value = lines[i].partition(':')
        if sep:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            meta[key.strip().lower()] = value
    raise ValueError('frontmatter block opened with --- but never closed')
