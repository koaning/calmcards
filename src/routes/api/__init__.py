"""API route blueprints.

Three distinct API surfaces live here, split by audience and auth rather than by version:

- ``web``       — internal browser endpoints (session cookie + CSRF) for the dashboard/practice UI
- ``cli``       — ``/api/cli/*`` API-key endpoints used by the ``calmcards`` CLI
- ``health``    — unauthenticated infrastructure endpoints (``/api/health``, ``/api/ping``)
- ``public_v1`` — the documented public versioned REST API (``/api/v1``)
- ``pairing``   — unauthenticated device-pairing endpoints on ``/api/v1/pair``

``web``, ``cli`` and ``health`` all hang off the shared ``api_bp`` (prefix ``/api``);
``public_v1`` owns its own ``api_v1_bp`` (prefix ``/api/v1``).
"""
from flask import Blueprint

api_bp = Blueprint('api', __name__, url_prefix='/api')

# Import the route modules after api_bp is defined so they can attach routes to it.
from src.routes.api import cli, health, pairing, web  # noqa: E402,F401
from src.routes.api.cli import api_cli_create_card, api_cli_update_card  # noqa: E402
from src.routes.api.public_v1 import api_v1_bp  # noqa: E402

__all__ = [
    'api_bp',
    'api_v1_bp',
    'api_cli_create_card',
    'api_cli_update_card',
]
