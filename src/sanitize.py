"""Sanitization of user-supplied card content to prevent XSS."""

import threading

import bleach
from bleach.css_sanitizer import CSSSanitizer

_ALLOWED_TAGS = [
    'p', 'br', 'strong', 'em', 'u', 's', 'code', 'pre', 'kbd',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'ul', 'ol', 'li',
    'a', 'img',
    'blockquote',
    'table', 'thead', 'tbody', 'tr', 'th', 'td',
    'span', 'div',
    'fret-board', 'string-note',
    # Widgets expanded at display time (src/content/markdown.py).
    'terminal', 'geojson', 'highlight',
]

_ALLOWED_ATTRIBUTES = {
    '*': ['class', 'style'],  # Global attributes for styling
    'a': ['href', 'title', 'target', 'rel'],
    'img': ['src', 'alt', 'title', 'width', 'height'],
    'fret-board': ['chord', 'frets', 'strings'],
    'string-note': ['barre', 'fret', 'string', 'finger', 'mute', 'open'],
    'li': ['value'],
    'terminal': ['title', 'theme'],
    'geojson': ['bbox', 'height', 'zoom'],
    'highlight': ['color'],
}

_CSS_SANITIZER = CSSSanitizer(
    allowed_css_properties=[
        'color', 'background-color', 'font-size', 'font-weight', 'font-style',
        'text-align', 'text-decoration', 'margin', 'padding', 'border',
        'width', 'height', 'display', 'float', 'clear',
    ]
)

# Reuse a per-thread Cleaner (html5lib's parser instance is stateful per call).
_thread_local = threading.local()


def _get_cleaner():
    cleaner = getattr(_thread_local, 'cleaner', None)
    if cleaner is None:
        cleaner = bleach.Cleaner(
            tags=_ALLOWED_TAGS,
            attributes=_ALLOWED_ATTRIBUTES,
            css_sanitizer=_CSS_SANITIZER,
            strip=True,  # Remove disallowed tags entirely rather than escaping them
        )
        _thread_local.cleaner = cleaner
    return cleaner


def sanitize_card_content(content):
    """
    Sanitize user input to prevent XSS attacks.

    Allows safe HTML tags and attributes while removing potentially malicious content
    like script tags, event handlers, and dangerous attributes.

    Args:
        content: Raw user input string

    Returns:
        Sanitized string safe for storage and display
    """
    if not content:
        return ""

    return _get_cleaner().clean(content)
