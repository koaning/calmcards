"""Sanitization of user-supplied card content to prevent XSS."""

import bleach
from bleach.css_sanitizer import CSSSanitizer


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

    # Define allowed tags and attributes for safe HTML/Markdown
    # These are commonly used in markdown and are safe
    allowed_tags = [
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

    # Define allowed attributes per tag
    # Allow class and style on all tags for flexibility with styling
    allowed_attributes = {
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

    # Sanitize the content
    # Use CSSSanitizer to allow safe CSS properties in style attributes
    css_sanitizer = CSSSanitizer(
        allowed_css_properties=[
            'color', 'background-color', 'font-size', 'font-weight', 'font-style',
            'text-align', 'text-decoration', 'margin', 'padding', 'border',
            'width', 'height', 'display', 'float', 'clear',
        ]
    )

    return bleach.clean(
        content,
        tags=allowed_tags,
        attributes=allowed_attributes,
        css_sanitizer=css_sanitizer,
        strip=True  # Remove disallowed tags entirely rather than escaping them
    )
