"""Browser half of device pairing: approve or deny a device's code."""
from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from src.api_keys import API_KEY_NAME_MAX_LENGTH
from src.extensions import db, limiter
from src.pairing import DEFAULT_DEVICE_KEY_NAME, approve, deny, find_pending_by_code

pairing_bp = Blueprint('pairing', __name__)


def _render(pairing=None, code='', error=None, done=None, status=200):
    return render_template(
        'pair.html',
        pairing=pairing,
        code=code,
        error=error,
        done=done,
        default_key_name=(pairing.device_name if pairing else None) or DEFAULT_DEVICE_KEY_NAME,
        key_name_max_length=API_KEY_NAME_MAX_LENGTH,
    ), status


@pairing_bp.route('/pair', methods=['GET'])
@login_required
def pair_page():
    raw_code = (request.args.get('code') or '').strip()
    if not raw_code:
        return _render()

    pairing = find_pending_by_code(raw_code)
    if pairing is None:
        return _render(code=raw_code, error='That code is invalid or has expired. Start pairing again on the device.', status=404)
    return _render(pairing=pairing, code=pairing.code)


@pairing_bp.route('/pair', methods=['POST'])
@login_required
@limiter.limit('60 per hour')
def pair_decide():
    raw_code = (request.form.get('code') or '').strip()
    pairing = find_pending_by_code(raw_code)
    if pairing is None:
        return _render(code=raw_code, error='That code is invalid or has expired. Start pairing again on the device.', status=404)

    device = pairing.device_name or 'The device'
    if request.form.get('action') == 'approve':
        approve(pairing, current_user, request.form.get('key_name'))
        db.session.commit()
        return _render(done={
            'approved': True,
            'message': f'{device} is paired. It will finish connecting in a few seconds.',
            'key_name': pairing.key_name,
        })

    deny(pairing)
    db.session.commit()
    return _render(done={'approved': False, 'message': f'{device} was not paired.'})
