"""Inline GeoJSON maps: ``<geojson>{…}</geojson>`` on a card.

CalmCards hosts no map data of its own: authors paste their own shapes — a
country, a lake, a river, a handful of cities — and the browser draws them with
MapLibre on OpenFreeMap's vector tiles with every label layer removed (see
``static/js/geojson-map.js``), so a geography card shows real context without
giving the answer away.

The server's job is to validate the GeoJSON (so a typo shows a readable error on
the card instead of a blank box) and to hand it to the browser in a data
attribute. Keeping the JSON out of the markdown text also stops the markdown
renderer from mangling it (underscores, asterisks, blank lines).
"""
from __future__ import annotations

import html
import json
import math
import re

DEFAULT_HEIGHT = 320  # px
MIN_HEIGHT, MAX_HEIGHT = 120, 800

GEOJSON_TAG_RE = re.compile(
    r'<geojson\b(?P<attrs>[^>]*)>(?P<body>.*?)</geojson\s*>',
    flags=re.DOTALL | re.IGNORECASE,
)
_ATTR_RE = re.compile(r'([a-zA-Z][\w-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))')

_GEOMETRY_DEPTH = {
    'Point': 0, 'MultiPoint': 1, 'LineString': 1,
    'MultiLineString': 2, 'Polygon': 2, 'MultiPolygon': 3,
}


class GeoJSONError(ValueError):
    """The tag body isn't GeoJSON we can draw."""


def _check_position(value) -> None:
    if (
        not isinstance(value, list) or len(value) < 2
        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value[:2])
        or not all(math.isfinite(v) for v in value[:2])
    ):
        raise GeoJSONError('each position must be [longitude, latitude] numbers')
    lon, lat = value[0], value[1]
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise GeoJSONError(
            f'position [{lon}, {lat}] is out of range — GeoJSON is [longitude, latitude]'
        )


def _check_coordinates(value, depth: int, kind: str) -> int:
    """Validate nesting; return how many positions were found."""
    if depth == 0:
        _check_position(value)
        return 1
    if not isinstance(value, list):
        raise GeoJSONError(f'{kind} coordinates are nested incorrectly')
    return sum(_check_coordinates(item, depth - 1, kind) for item in value)


def _check_geometry(geometry) -> int:
    if not isinstance(geometry, dict):
        raise GeoJSONError('a geometry must be an object')
    kind = geometry.get('type')
    if kind == 'GeometryCollection':
        members = geometry.get('geometries')
        if not isinstance(members, list):
            raise GeoJSONError('a GeometryCollection needs a "geometries" list')
        return sum(_check_geometry(member) for member in members)
    if kind not in _GEOMETRY_DEPTH:
        raise GeoJSONError(f'unsupported geometry type: {kind!r}')
    if 'coordinates' not in geometry:
        raise GeoJSONError(f'{kind} is missing its "coordinates"')
    return _check_coordinates(geometry['coordinates'], _GEOMETRY_DEPTH[kind], kind)


def _check(data) -> int:
    """Validate any GeoJSON object; return how many positions it holds."""
    if not isinstance(data, dict):
        raise GeoJSONError('expected a GeoJSON object')
    kind = data.get('type')
    if kind == 'FeatureCollection':
        features = data.get('features')
        if not isinstance(features, list):
            raise GeoJSONError('a FeatureCollection needs a "features" list')
        return sum(_check(feature) for feature in features)
    if kind == 'Feature':
        geometry = data.get('geometry')
        return 0 if geometry is None else _check_geometry(geometry)
    return _check_geometry(data)


def parse_bbox(value) -> list[float] | None:
    """Parse ``"west,south,east,north"`` (degrees) or return None if absent."""
    if value is None or str(value).strip() == '':
        return None
    try:
        west, south, east, north = (float(v) for v in str(value).split(','))
    except ValueError:
        raise GeoJSONError('bbox must be "west,south,east,north" in degrees') from None
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise GeoJSONError('bbox must be "west,south,east,north" in degrees')
    return [west, south, east, north]


def parse_zoom(value) -> float | None:
    """Parse a web-map zoom level (0 = whole world, ~5 = a country, ~10 = a city)."""
    if value is None or str(value).strip() == '':
        return None
    try:
        zoom = float(value)
    except ValueError:
        raise GeoJSONError('zoom must be a number from 0 (whole world) to 18 (street)') from None
    if not (math.isfinite(zoom) and 0 <= zoom <= 18):
        raise GeoJSONError('zoom must be a number from 0 (whole world) to 18 (street)')
    return zoom


def _height(value) -> int:
    try:
        height = int(float(value))
    except (TypeError, ValueError):
        return DEFAULT_HEIGHT
    return max(MIN_HEIGHT, min(MAX_HEIGHT, height))


def render_geojson(source: str, bbox=None, height=None, zoom=None) -> str:
    """Return the HTML placeholder for one ``<geojson>`` tag.

    The browser turns ``<div class="geojson-map" data-geojson=…>`` into a map;
    invalid input becomes a visible error message instead.
    """
    try:
        # Saved card content has been through the HTML sanitizer, which escapes
        # `&`, `<` and `>` in text — undo that before parsing.
        text = html.unescape(source or '').strip()
        if not text:
            raise GeoJSONError('the tag is empty — paste GeoJSON between <geojson> and </geojson>')
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GeoJSONError(f'invalid JSON ({exc.msg}, line {exc.lineno})') from None
        frame = parse_bbox(bbox)
        zoom_level = parse_zoom(zoom)
        if _check(data) == 0 and frame is None:
            raise GeoJSONError('there are no coordinates to draw')
    except GeoJSONError as exc:
        return f'<div class="geojson-error">Map could not be drawn: {html.escape(str(exc))}</div>'

    # Without an explicit height the map fills the space its card leaves
    # (see static/css/geojson.css); elsewhere it falls back to DEFAULT_HEIGHT.
    fill = height is None or str(height).strip() == ''
    attrs = [
        'class="geojson-map"',
        f'data-geojson="{html.escape(json.dumps(data, separators=(",", ":")))}"',
    ]
    if frame is not None:
        attrs.append(f'data-bbox="{",".join(f"{v:g}" for v in frame)}"')
    if zoom_level is not None:
        attrs.append(f'data-zoom="{zoom_level:g}"')
    if fill:
        attrs.append('data-fill="true"')
    else:
        attrs.append(f'style="height:{_height(height)}px"')
    return f'<div {" ".join(attrs)}></div>'


def _tag_attrs(raw: str) -> dict[str, str]:
    return {
        match.group(1).lower(): next(g for g in match.groups()[1:] if g is not None)
        for match in _ATTR_RE.finditer(raw or '')
    }


def expand_geojson_tags(content: str) -> str:
    """Replace every ``<geojson>…</geojson>`` in ``content`` with its map placeholder."""
    if '<geojson' not in content.lower():
        return content

    def replace(match):
        attrs = _tag_attrs(html.unescape(match.group('attrs')))
        return render_geojson(
            match.group('body'), bbox=attrs.get('bbox'), height=attrs.get('height'), zoom=attrs.get('zoom'),
        )

    return GEOJSON_TAG_RE.sub(replace, content)
