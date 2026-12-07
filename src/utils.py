"""Small cross-cutting helpers that don't belong to a specific domain."""

from flask import abort

from src.extensions import db


def get_or_404(model, **kwargs):
    """
    Get a model instance by filter criteria or return 404.

    Args:
        model: SQLAlchemy model class
        **kwargs: Filter criteria (e.g., id=1, deck_token='abc')

    Returns:
        Model instance if found

    Raises:
        404 if not found
    """
    # Use primary-key get() for id-only lookups, filter_by() otherwise
    obj = (
        db.session.get(model, kwargs['id'])
        if 'id' in kwargs and len(kwargs) == 1
        else model.query.filter_by(**kwargs).first()
    )

    if obj is None:
        abort(404)
    return obj


def format_duration(start_time, end_time):
    """
    Format the duration between two datetime objects.

    Args:
        start_time: Start datetime
        end_time: End datetime

    Returns:
        Formatted duration string (e.g., "5m 30s" or "45s")
    """
    if not start_time or not end_time:
        return "N/A"

    # Calculate duration in seconds
    duration_seconds = (end_time - start_time).total_seconds()

    # Handle negative or zero duration
    if duration_seconds <= 0:
        return "0s"

    # Format as minutes and seconds
    minutes = int(duration_seconds // 60)
    seconds = int(duration_seconds % 60)

    if minutes > 0:
        return f"{minutes}m {seconds}s"
    else:
        return f"{seconds}s"
