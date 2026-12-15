"""Inline <geojson> maps: validation, rendering, sanitizing, and text fallbacks."""
import html
import json
import re

from src.calmcards_cli.review_tui import normalize_terminal_markdown
from src.content.geojson import expand_geojson_tags, render_geojson
from src.content.markdown import preprocess_markdown
from src.content.markdown_docs import to_html
from src.content.plain_text import markdown_to_plain_text, needs_browser
from src.sanitize import sanitize_card_content

POINT = '{"type": "Point", "coordinates": [4.9041, 52.3676]}'
LAKE = json.dumps({
    "type": "Feature",
    "properties": {"fill": "#2563eb", "label": "Lake_name"},
    "geometry": {"type": "Polygon", "coordinates": [[[6.1, 46.2], [6.9, 46.5], [6.5, 46.3], [6.1, 46.2]]]},
}, indent=2)


def _geojson_attr(rendered: str):
    match = re.search(r'data-geojson=(["\'])(.*?)\1', rendered)
    assert match, rendered
    return json.loads(html.unescape(match.group(2)))


def test_point_becomes_map_placeholder():
    out = render_geojson(POINT)
    assert out.startswith('<div class="geojson-map"')
    assert 'data-fill="true"' in out
    assert _geojson_attr(out) == json.loads(POINT)
    # No height given: the map fills its card, so no fixed inline height.
    assert 'style=' not in out


def test_explicit_height_keeps_fixed_size():
    out = render_geojson(POINT, height='130')
    assert out.startswith('<div class="geojson-map"')
    assert 'data-fill' not in out
    assert 'height:130px' in out
    assert 'height:320px' in render_geojson(POINT, height='tall')  # unparsable → default


def test_attributes_are_validated():
    out = render_geojson(POINT, bbox='-10, 35, 4, 44', height='5000')
    assert 'data-bbox="-10,35,4,44"' in out
    assert 'height:800px' in out  # clamped


def test_zoom_attribute():
    assert 'data-zoom="6.5"' in render_geojson(POINT, zoom='6.5')
    assert 'data-zoom' not in render_geojson(POINT)
    for bad in ('far', '-1', '19', 'nan'):
        out = render_geojson(POINT, zoom=bad)
        assert 'geojson-error' in out and 'zoom' in out, bad
    saved = sanitize_card_content(f'<geojson zoom="5">{POINT}</geojson>')
    assert 'data-zoom="5"' in preprocess_markdown(saved)


def test_invalid_input_shows_readable_error():
    cases = {
        '{not json': 'invalid JSON',
        '': 'empty',
        '{"type": "Blob"}': 'unsupported',
        '{"type": "Point", "coordinates": ["a", 1]}': 'numbers',
        '{"type": "Point", "coordinates": [52.3, 120]}': 'longitude, latitude',
        '{"type": "Polygon", "coordinates": [1, 2]}': 'nested incorrectly',
        '{"type": "FeatureCollection", "features": []}': 'no coordinates',
    }
    for source, message in cases.items():
        out = render_geojson(source)
        assert 'class="geojson-error"' in out, source
        assert message in out, (source, out)
    assert 'geojson-error' in render_geojson(POINT, bbox='1,2,3')


def test_empty_collection_is_fine_with_a_bbox():
    out = render_geojson('{"type": "FeatureCollection", "features": []}', bbox='-10,35,4,44')
    assert 'class="geojson-map"' in out


def test_markdown_does_not_mangle_the_json():
    # Underscores, blank lines and asterisks would all be eaten by Markdown.
    source = 'Which lake?\n\n<geojson>\n' + LAKE.replace('],', '],\n\n') + '\n</geojson>'
    out = preprocess_markdown(source)
    data = _geojson_attr(out)
    assert data['properties']['label'] == 'Lake_name'
    assert out.startswith('Which lake?')


def test_geojson_inside_code_is_left_alone():
    source = '```html\n<geojson>' + POINT + '</geojson>\n```'
    assert preprocess_markdown(source) == source
    docs = to_html('Example:\n\n```html\n<geojson>' + POINT + '</geojson>\n```\n\n<geojson>' + POINT + '</geojson>\n')
    assert '&lt;geojson&gt;' in docs
    assert docs.count('class="geojson-map"') == 1


def test_attribute_values_cannot_break_out():
    out = render_geojson('{"type": "Feature", "properties": {"label": "\\"><script>x</script>"},'
                         ' "geometry": {"type": "Point", "coordinates": [1, 2]}}')
    assert '<script>' not in out
    assert _geojson_attr(out)['properties']['label'] == '"><script>x</script>'


def test_survives_the_save_time_sanitizer():
    saved = sanitize_card_content(f'<geojson bbox="0,0,10,10" onclick="evil()">{LAKE}</geojson>')
    assert 'onclick' not in saved
    out = preprocess_markdown(saved)
    assert _geojson_attr(out) == json.loads(LAKE)
    assert 'data-bbox="0,0,10,10"' in out


def test_sanitizer_ampersand_is_unescaped():
    saved = sanitize_card_content(
        '<geojson>{"type": "Feature", "properties": {"label": "Trinidad & Tobago"},'
        ' "geometry": {"type": "Point", "coordinates": [-61.2, 10.7]}}</geojson>'
    )
    assert '&amp;' in saved
    assert _geojson_attr(preprocess_markdown(saved))['properties']['label'] == 'Trinidad & Tobago'


def test_terminal_widget_survives_the_sanitizer():
    """Regression: saving a card used to strip <terminal>, leaving bare text."""
    saved = sanitize_card_content('<terminal title="Shell">git init</terminal>')
    assert saved == '<terminal title="Shell">git init</terminal>'
    assert 'terminal-widget' in preprocess_markdown(saved)


def test_text_clients_show_a_placeholder_not_json():
    source = f'Which lake?\n\n<geojson>{LAKE}</geojson>'
    for text in (source, preprocess_markdown(source)):
        assert markdown_to_plain_text(text) == 'Which lake?\n\n[map]'
        assert normalize_terminal_markdown(text) == 'Which lake?\n\n*[Map]*'


def test_expand_is_noop_without_tags():
    assert expand_geojson_tags('plain *text*') == 'plain *text*'


def test_preprocess_endpoint_requires_login(client):
    response = client.post('/api/preprocess_markdown', json={'content': 'hi'})
    assert response.status_code in (302, 401)


def test_preprocess_endpoint_renders_maps(logged_in_client):
    response = logged_in_client.post('/api/preprocess_markdown', json={'content': f'<geojson>{POINT}</geojson>'})
    assert response.status_code == 200
    assert 'class="geojson-map"' in response.get_json()['preprocessed']


def test_maps_docs_page_is_public_with_live_card_examples(client):
    response = client.get('/docs/maps')
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    # Each `html card` example becomes a card preview holding a map placeholder.
    assert page.count('class=&quot;geojson-map&quot;') == 3
    assert 'geojson-error' not in page


def test_map_cards_need_a_browser():
    assert needs_browser(f'Which city?\n\n<geojson>{POINT}</geojson>')
    assert not needs_browser(f'```html\n<geojson>{POINT}</geojson>\n```')
