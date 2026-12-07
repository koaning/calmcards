"""Smoke tests for the Markdown-backed documentation section."""
import pytest

from src.content.resources import TOPICS, render_html

SLUGS = [t.slug for t in TOPICS]


@pytest.mark.parametrize('path', ['/docs', '/docs.md', *(f'/docs/{s}' for s in SLUGS), *(f'/docs/{s}.md' for s in SLUGS)])
def test_docs_are_public(client, path):
    assert client.get(path).status_code == 200


def test_docs_hub_html_renders(logged_in_client):
    response = logged_in_client.get('/docs')
    assert response.status_code == 200
    assert b'Docs' in response.data


def test_docs_hub_markdown_served(logged_in_client):
    response = logged_in_client.get('/docs.md')
    assert response.status_code == 200
    assert response.headers['Content-Type'].startswith('text/markdown')
    assert b'# Docs' in response.data


@pytest.mark.parametrize('slug', SLUGS)
def test_docs_topic_html_renders(logged_in_client, slug):
    response = logged_in_client.get(f'/docs/{slug}')
    assert response.status_code == 200, f'/docs/{slug} returned {response.status_code}'
    assert b'<article class="prose">' in response.data


@pytest.mark.parametrize('slug', SLUGS)
def test_docs_topic_markdown_served(logged_in_client, slug):
    response = logged_in_client.get(f'/docs/{slug}.md')
    assert response.status_code == 200
    assert response.headers['Content-Type'].startswith('text/markdown')
    assert response.data.startswith(b'#')


def test_unknown_slug_returns_404(logged_in_client):
    assert logged_in_client.get('/docs/does-not-exist').status_code == 404
    assert logged_in_client.get('/docs/does-not-exist.md').status_code == 404


@pytest.mark.parametrize('path', ('/resources', '/resources.md', '/resources/api', '/resources/api.md'))
def test_legacy_resources_urls_redirect_to_docs(client, path):
    response = client.get(path)
    assert response.status_code == 308
    assert response.headers['Location'].startswith('/docs')


def test_render_html_unknown_slug():
    assert render_html('does-not-exist') is None


def test_render_html_converts_markdown(monkeypatch):
    monkeypatch.setattr('src.content.resources.load_raw', lambda slug: '# Hello World\n\nThis is a paragraph.')
    html = render_html('fake-slug')
    assert '<h1 id="hello-world">Hello World</h1>' in html
    assert '<p>This is a paragraph.</p>' in html


def test_render_html_extensions(monkeypatch):
    # Test fenced_code and tables extensions
    markdown_text = """
```python
print("hello")
```

| Header 1 | Header 2 |
| -------- | -------- |
| Cell 1   | Cell 2   |
"""
    monkeypatch.setattr('src.content.resources.load_raw', lambda slug: markdown_text)
    html = render_html('fake-slug')

    # fenced_code extension renders as <pre><code class="language-python">
    assert '<pre><code class="language-python">' in html

    # tables extension renders as <table>
    assert '<table>' in html
    assert '<th>Header 1</th>' in html
    assert '<td>Cell 1</td>' in html


CARD_EXAMPLE = """Intro

```markdown card
**Bold** <terminal>ls</terminal>
```

```html
<b>no marker, no preview</b>
```
"""


def test_card_fence_renders_code_and_preview(monkeypatch):
    monkeypatch.setattr('src.content.resources.load_raw', lambda slug: CARD_EXAMPLE)
    html = render_html('fake-slug')

    # The marker is dropped from the code block's language.
    assert '<pre><code class="language-markdown">' in html
    assert '<pre><code class="language-html">' in html
    # The preview carries the server-preprocessed source (widgets expanded) for
    # the browser-side card renderer.
    assert html.count('data-card-example') == 1
    assert 'terminal-widget' in html


def test_markdown_twin_strips_card_markers(logged_in_client):
    body = logged_in_client.get('/docs/chords.md').get_data(as_text=True)
    assert '```html\n<fret-board' in body
    assert 'html card' not in body
