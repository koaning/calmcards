"""Infrastructure endpoints — unauthenticated, used for monitoring/health checks."""
from datetime import UTC, datetime

from flask import jsonify

from src.extensions import db
from src.models import PracticeSession
from src.routes.api import api_bp


@api_bp.route('/ping')
def latest_session():
    """
    API endpoint to get the most recent PracticeSession added to the database.
    Returns the session details in JSON format.
    """
    try:
        # Query the most recent session by start_time
        latest = PracticeSession.query.order_by(PracticeSession.start_time.desc()).first()

        if not latest:
            return jsonify({
                'status': 'error',
                'message': 'No practice sessions found'
            }), 404

        response = {
            'status': 'success',
            'time': latest.start_time.isoformat(),
        }

        return jsonify(response)

    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': 'An error occurred while fetching the latest session',
            'error': str(e)
        }), 500


@api_bp.route('/health')
def health_check():
    """Health check endpoint for monitoring."""
    try:
        # Check database connection
        db.session.execute(db.text('SELECT 1'))
        return jsonify({
            "status": "healthy",
            "database": "connected",
            "timestamp": datetime.now(UTC).isoformat()
        }), 200
    except Exception as e:
        return jsonify({
            "status": "unhealthy",
            "reason": str(e),
            "timestamp": datetime.now(UTC).isoformat()
        }), 500
