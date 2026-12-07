"""Main Flask application factory and initialization."""
import os

from flask import Flask, current_app, render_template
from flask_wtf.csrf import CSRFProtect, generate_csrf
from werkzeug.middleware.proxy_fix import ProxyFix

from src.config import Config
from src.extensions import db, limiter, login_manager
from src.models import User
from src.routes.api import api_bp, api_cli_create_card, api_cli_update_card, api_v1_bp
from src.routes.auth import auth_bp
from src.routes.card import card_bp
from src.routes.main import main_bp
from src.routes.media import media_bp
from src.routes.pairing import pairing_bp
from src.routes.practice import practice_bp
from src.routes.resources import docs_bp

# Prevent Flask from loading .env files automatically
os.environ["FLASK_SKIP_DOTENV"] = "1"


# `calmcards serve --single-user USERNAME`: the named user is signed in on
# every request (see load_single_user below), so there is no login session left
# to protect. The session cookie only carries the CSRF token, which makes it
# safe to send over plain http:// on a private network such as a tailnet, where
# WireGuard already encrypts the traffic. Session protection must be off
# because it treats any session without a login fingerprint, such as one that
# only holds the CSRF token, as tampered with and forces the request to be
# anonymous.
SINGLE_USER_SESSION_CONFIG = {
    'SESSION_PROTECTION': None,
    'SESSION_COOKIE_SECURE': False,
}


def enable_single_user_mode(app, user_id):
    """Sign every request in as the user with ``user_id``, without a password."""
    app.config.update(SINGLE_USER_ID=user_id, **SINGLE_USER_SESSION_CONFIG)


def create_app(config_class=Config):
    """Application factory pattern."""
    app = Flask(__name__,
                template_folder='../templates',
                static_folder='../static')
    app.config.from_object(config_class)

    # Behind a reverse proxy, take the client IP (rate limits, session
    # protection), scheme and host from its X-Forwarded-* headers. Only the
    # configured number of proxies is trusted, so clients can't spoof them.
    proxies = app.config.get('TRUSTED_PROXY_COUNT', 0)
    if proxies > 0:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies, x_host=proxies)

    # Initialize CSRF protection
    csrf = CSRFProtect(app)

    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    # 'strong' invalidates the session if its identifier (IP + user-agent)
    # changes, closing the session-fixation window. Default is 'basic'.
    login_manager.session_protection = 'strong'
    limiter.init_app(app)

    # Register user loader
    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @login_manager.request_loader
    def load_single_user(_request):
        """In single-user mode, treat every request as the named user's.

        Only consulted when the session carries no logged-in user. Fails
        closed (anonymous) if that account no longer exists.
        """
        user_id = current_app.config.get('SINGLE_USER_ID')
        if user_id is None:
            return None
        return db.session.get(User, user_id)

    # Register blueprints
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(card_bp)
    app.register_blueprint(practice_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(api_v1_bp)
    app.register_blueprint(docs_bp)
    app.register_blueprint(pairing_bp)
    app.register_blueprint(media_bp)
    csrf.exempt(api_cli_create_card)
    csrf.exempt(api_cli_update_card)
    csrf.exempt(api_v1_bp)

    # Context processors
    @app.context_processor
    def inject_csrf_token():
        """Make CSRF token available in all templates."""
        return dict(csrf_token=str(generate_csrf()))

    # Add security headers and CSRF token
    @app.after_request
    def add_security_headers(response):
        """Add security headers to response."""
        response.headers.set('X-CSRF-Token', generate_csrf())
        response.headers.set('X-Content-Type-Options', 'nosniff')
        response.headers.set('X-Frame-Options', 'SAMEORIGIN')
        response.headers.set('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        response.headers.set('Referrer-Policy', 'strict-origin-when-cross-origin')
        # This is a personal, authenticated application rather than a public
        # website.  Cover every response (including Markdown and API errors),
        # so a route cannot become searchable by accident.
        response.headers.set('X-Robots-Tag', 'noindex, nofollow, noarchive, nosnippet')
        return response

    @app.cli.command('init-db')
    def init_db_command():
        """Create any missing database tables; existing tables are left as is."""
        db.create_all()

    @app.errorhandler(429)
    def handle_rate_limit(_e):
        return render_template('429.html'), 429

    return app
