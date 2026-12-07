"""Unit tests for HTML sanitization to prevent XSS attacks."""

from src.content.markdown import preprocess_markdown
from src.extensions import db
from src.models import Card
from src.sanitize import sanitize_card_content


def test_script_tag_removed():
    """Test that script tags are completely removed."""
    malicious_input = '<script>alert("XSS")</script>Hello World'
    result = sanitize_card_content(malicious_input)

    assert '<script>' not in result.lower()
    assert '</script>' not in result.lower()
    assert 'Hello World' in result


def test_onclick_handler_removed():
    """Test that event handlers are removed."""
    malicious_input = '<div onclick="alert(\'XSS\')">Click me</div>'
    result = sanitize_card_content(malicious_input)

    assert 'onclick' not in result.lower()
    assert 'Click me' in result


def test_onerror_handler_removed():
    """Test that onerror handlers are removed."""
    malicious_input = '<img src="x" onerror="alert(\'XSS\')">'
    result = sanitize_card_content(malicious_input)

    assert 'onerror' not in result.lower()
    assert 'alert' not in result


def test_safe_markdown_preserved():
    """Test that safe markdown HTML is preserved."""
    safe_input = '**Bold** and *italic* text'
    result = sanitize_card_content(safe_input)

    assert result == safe_input


def test_safe_html_tags_preserved():
    """Test that safe HTML tags are preserved."""
    safe_input = '<strong>Bold</strong> and <em>italic</em>'
    result = sanitize_card_content(safe_input)

    assert '<strong>' in result
    assert '<em>' in result
    assert 'Bold' in result
    assert 'italic' in result


def test_links_preserved():
    """Test that links with safe attributes are preserved."""
    safe_input = '<a href="https://example.com" title="Example">Link</a>'
    result = sanitize_card_content(safe_input)

    assert '<a href="https://example.com"' in result
    assert 'Link' in result


def test_code_blocks_preserved():
    """Test that code blocks are preserved."""
    safe_input = '<code class="language-python">print("hello")</code>'
    result = sanitize_card_content(safe_input)

    assert '<code' in result
    assert 'print("hello")' in result


def test_empty_string_handled():
    """Test that empty strings are handled correctly."""
    result = sanitize_card_content('')
    assert result == ''


def test_none_handled():
    """Test that None is handled correctly."""
    result = sanitize_card_content(None)
    assert result == ''


def test_javascript_protocol_removed():
    """Test that javascript: protocol in links is sanitized."""
    malicious_input = '<a href="javascript:alert(\'XSS\')">Click</a>'
    result = sanitize_card_content(malicious_input)

    assert 'javascript:' not in result.lower()


def test_create_card_with_script_tag(logged_in_client, test_user):
    """Test that creating a card with a script tag sanitizes it."""
    response = logged_in_client.post(
        '/cards/add',
        data={
            'front': '<script>alert("XSS")</script>What is 2+2?',
            'back': '4',
            'tags': '',
            'csrf_token': 'test_csrf_token'
        },
        follow_redirects=True
    )

    assert response.status_code == 200

    card = Card.query.filter_by(user_id=test_user.id).first()
    assert card is not None
    assert '<script>' not in card.front.lower()
    assert '</script>' not in card.front.lower()
    assert 'What is 2+2?' in card.front


def test_quick_edit_card_with_xss(logged_in_client, test_user):
    """Test that quick edit API endpoint sanitizes content."""
    card = Card(
        front="Original Front",
        back="Original Back",
        user_id=test_user.id
    )
    db.session.add(card)
    db.session.commit()

    response = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}',
        data={
            'front': '<script>window.hacked=true;</script>New Question',
            'back': '<div onclick="bad()">New Answer</div>',
            'csrf_token': 'test_csrf_token'
        }
    )

    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data['success'] is True

    updated_card = db.session.get(Card, card.id)
    assert '<script>' not in updated_card.front.lower()
    assert 'onclick' not in updated_card.back.lower()
    assert 'New Question' in updated_card.front
    assert 'New Answer' in updated_card.back


def test_widget_tags_survive_sanitization():
    """Documented widgets must be storable; their attributes are allowlisted."""
    cleaned = sanitize_card_content(
        '<terminal title="Shell" onclick="x()">ls</terminal> <highlight color="green">hi</highlight>'
    )
    assert cleaned == '<terminal title="Shell">ls</terminal> <highlight color="green">hi</highlight>'


def test_terminal_title_is_escaped():
    html = preprocess_markdown('<terminal title="&lt;img src=x onerror=alert(1)&gt;">ls</terminal>')
    assert '<img' not in html
