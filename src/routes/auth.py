"""Authentication and user management routes."""
from datetime import UTC, datetime
from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from src.activity import build_activity_overview
from src.api_keys import create_api_key
from src.extensions import db, limiter
from src.models import ApiKey, Card, PracticeSession, User

auth_bp = Blueprint('auth', __name__)
MIN_PASSWORD_LENGTH = 8

# Used to equalize check_password_hash timing on /login when no user matches,
# so attackers can't distinguish "unknown username" from "wrong password" by latency.
_DUMMY_PASSWORD_HASH = generate_password_hash('dummy-for-timing-equalization')


def _safe_next(next_page):
    """Return next_page only if it's a same-origin path with an http(s) or empty scheme.

    `urlparse('javascript:alert(1)').netloc` is empty, so a netloc-only check
    would let through `javascript:` URLs as redirect targets.
    """
    if not next_page:
        return None
    parsed = urlparse(next_page)
    if parsed.netloc or parsed.scheme not in ('', 'http', 'https'):
        return None
    return next_page


def _password_too_short(password):
    return len(password) < MIN_PASSWORD_LENGTH


@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per hour", methods=['POST'])
def login():
    """User login with username/password."""
    if current_user.is_authenticated:
        return redirect(url_for('practice.practice_home'))

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password')

        if not username or not password:
            flash('Username and password are required')
            return render_template('login.html')

        user = User.query.filter_by(username=username).first()

        # Always run check_password_hash so the response timing doesn't reveal
        # whether the username exists. The dummy hash deliberately won't match.
        hash_to_check = user.password_hash if user and user.password_hash else _DUMMY_PASSWORD_HASH
        password_ok = check_password_hash(hash_to_check, password)

        if user and user.password_hash and password_ok:
            # Update last login timestamp
            user.last_login = datetime.now(UTC)
            db.session.commit()

            login_user(user)

            target = _safe_next(request.args.get('next'))
            if target:
                return redirect(target)
            return redirect(url_for('practice.practice_home'))

        flash('Invalid username or password', 'error')

    return render_template('login.html')


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    """Log out the current user."""
    logout_user()
    flash('You have been logged out.')
    return redirect(url_for('main.index'))


@auth_bp.route('/profile')
@login_required
def profile():
    """User profile page."""
    card_count = db.session.execute(
        select(func.count(Card.id)).where(Card.user_id == current_user.id)
    ).scalar_one()
    session_count = db.session.execute(
        select(func.count(PracticeSession.id)).where(PracticeSession.user_id == current_user.id)
    ).scalar_one()
    return render_template(
        'profile.html',
        card_count=card_count,
        session_count=session_count,
        generated_api_key=session.pop('generated_api_key', None),
        generated_api_key_name=session.pop('generated_api_key_name', None),
        **build_activity_overview(current_user.id),
    )


def _render_profile_api_keys(generated_api_key=None, generated_api_key_name=None):
    return render_template(
        'partials/profile_api_key.html',
        generated_api_key=generated_api_key,
        generated_api_key_name=generated_api_key_name,
    )


@auth_bp.route('/profile/api-keys', methods=['POST'])
@login_required
def create_profile_api_key():
    """Create a new named API key for the current user. Shown once."""
    row, key = create_api_key(current_user, request.form.get('name'))
    db.session.commit()

    if request.headers.get('HX-Request') == 'true':
        return _render_profile_api_keys(generated_api_key=key, generated_api_key_name=row.name)

    session['generated_api_key'] = key
    session['generated_api_key_name'] = row.name
    flash('API key created. Store it now; it will not be shown again.')
    return redirect(url_for('auth.profile'))


@auth_bp.route('/profile/api-keys/<int:key_id>/revoke', methods=['POST'])
@login_required
def revoke_profile_api_key(key_id):
    """Revoke (delete) one of the current user's API keys."""
    row = ApiKey.query.filter_by(id=key_id, user_id=current_user.id).first_or_404()
    db.session.delete(row)
    db.session.commit()

    if request.headers.get('HX-Request') == 'true':
        return _render_profile_api_keys()

    flash(f'API key “{row.name}” revoked.')
    return redirect(url_for('auth.profile'))


@auth_bp.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    """Change password for users with password-based authentication."""
    # Only allow users with password-based authentication to change password
    if not current_user.password_hash:
        flash('You do not have a password set. Ask the server admin to reset one for you.')
        return redirect(url_for('auth.profile'))

    if request.method == 'POST':
        current_password = request.form.get('current_password')
        new_password = request.form.get('new_password')
        confirm_password = request.form.get('confirm_password')

        # Validate input
        if not current_password or not new_password or not confirm_password:
            flash('All fields are required')
            return render_template('change_password.html')

        # Check if current password is correct
        if not check_password_hash(current_user.password_hash, current_password):
            flash('Current password is incorrect')
            return render_template('change_password.html')

        # Check if new passwords match
        if new_password != confirm_password:
            flash('New passwords do not match')
            return render_template('change_password.html')

        if _password_too_short(new_password):
            flash('Password must be at least 8 characters long')
            return render_template('change_password.html')

        # Update password
        current_user.password_hash = generate_password_hash(new_password)
        db.session.commit()

        flash('Password updated successfully', 'success')
        return redirect(url_for('auth.profile'))

    return render_template('change_password.html')
