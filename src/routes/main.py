"""Main application routes (index, health, legacy redirects, errors)."""
from flask import Blueprint, current_app, jsonify, redirect, render_template, url_for
from flask_login import current_user, login_required

from src.extensions import db

main_bp = Blueprint('main', __name__)


@main_bp.route('/')
def index():
    """Send visitors straight to the only useful starting point."""
    if current_user.is_authenticated:
        return redirect(url_for('practice.practice_home'))
    return redirect(url_for('auth.login'))


@main_bp.route('/health')
def health():
    """Health check endpoint for monitoring and load balancers."""
    try:
        # Test database connection
        db.session.execute(db.text('SELECT 1'))
        return jsonify({
            'status': 'healthy',
            'database': 'connected'
        }), 200
    except Exception as e:
        return jsonify({
            'status': 'unhealthy',
            'database': 'disconnected',
            'error': str(e)
        }), 503


@main_bp.route('/dashboard-overview')
@login_required
def dashboard_overview():
    """The dashboard now lives on the profile page; keep old links working."""
    return redirect(url_for('auth.profile'))


# Error handlers
@main_bp.app_errorhandler(404)
def page_not_found(e):
    """Handle 404 errors."""
    return render_template('errors/404.html'), 404


@main_bp.app_errorhandler(500)
def server_error(e):
    """Handle 500 errors."""
    current_app.logger.error(f"Server error: {str(e)}")
    return render_template('errors/500.html'), 500


@main_bp.app_errorhandler(403)
def forbidden(e):
    """Handle 403 errors (redirect to 404 to avoid revealing that a resource exists)."""
    return render_template('errors/404.html'), 404
