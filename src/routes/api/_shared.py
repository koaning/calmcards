"""Helpers shared across the API route modules.

These exist to remove copy-paste between the internal browser API (``web``) and the
public versioned API (``public_v1``) — both parse the same card query parameters and
list non-orphan tags identically. The card *serializers* are intentionally NOT shared:
each surface has its own response contract (see the module docstrings).
"""
from flask import request

from src.routes.card_query import RATING_RANK, apply_card_filters, non_orphan_tags

__all__ = ['RATING_RANK', 'apply_card_filters', 'non_orphan_tags', 'request_api_key']


def request_api_key():
    """Pull an API key from the ``Authorization: Bearer`` header, falling back to
    the ``X-API-Key`` header."""
    auth_header = request.headers.get('Authorization', '')
    if auth_header.lower().startswith('bearer '):
        return auth_header[7:].strip()
    return request.headers.get('X-API-Key', '').strip()
