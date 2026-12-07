"""Unauthenticated device-pairing endpoints on ``/api/v1``.

These hang off ``api_v1_bp`` so they share its CSRF exemption. The browser
half of the flow (approve / deny) lives in ``src/routes/pairing.py``.
"""
from flask import jsonify, request

from src.extensions import db, limiter
from src.pairing import PAIRING_TTL_SECONDS, POLL_INTERVAL_SECONDS, poll, public_base_url, start_pairing
from src.routes.api.public_v1 import api_v1_bp

# Rate-limit buckets are per client IP only when TRUSTED_PROXY_COUNT matches
# the deployment; otherwise every client behind the proxy shares one. Keep
# them generous enough for a few devices pairing at once.
PAIR_START_LIMIT = '30 per hour'
# A device polls every POLL_INTERVAL_SECONDS (~20/min); leave headroom.
PAIR_POLL_LIMIT = '120 per minute'

POLL_STATUS_CODES = {'pending': 202, 'approved': 200, 'denied': 403, 'expired': 410}


@api_v1_bp.route('/pair', methods=['POST'])
@limiter.limit(PAIR_START_LIMIT)
def pair_start():
    payload = request.get_json(silent=True)
    device_name = payload.get('device_name') if isinstance(payload, dict) else None

    row, token = start_pairing(device_name)
    db.session.commit()

    response = jsonify({
        'code': row.code,
        'device_token': token,
        'pair_url': f'{public_base_url()}/pair?code={row.code}',
        'expires_in': PAIRING_TTL_SECONDS,
        'interval': POLL_INTERVAL_SECONDS,
    })
    response.headers['Cache-Control'] = 'no-store'
    return response


@api_v1_bp.route('/pair/poll', methods=['POST'])
@limiter.limit(PAIR_POLL_LIMIT)
def pair_poll():
    payload = request.get_json(silent=True)
    token = payload.get('device_token') if isinstance(payload, dict) else None

    status, api_key = poll(token)
    db.session.commit()

    body = {'status': status}
    if api_key:
        body['api_key'] = api_key
    response = jsonify(body)
    response.status_code = POLL_STATUS_CODES[status]
    response.headers['Cache-Control'] = 'no-store'
    return response
