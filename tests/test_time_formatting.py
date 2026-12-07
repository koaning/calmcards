from datetime import UTC, datetime, timedelta

from src.utils import format_duration


def test_format_duration_seconds_only():
    """Test that durations less than a minute are formatted as seconds only."""
    start_time = datetime.now(UTC)

    # Test various short durations
    assert format_duration(start_time, start_time + timedelta(seconds=1)) == "1s"
    assert format_duration(start_time, start_time + timedelta(seconds=5)) == "5s"
    assert format_duration(start_time, start_time + timedelta(seconds=59)) == "59s"

def test_format_duration_minutes_and_seconds():
    """Test that durations of a minute or more show both minutes and seconds."""
    start_time = datetime.now(UTC)

    # Test durations with minutes
    assert format_duration(start_time, start_time + timedelta(seconds=60)) == "1m 0s"
    assert format_duration(start_time, start_time + timedelta(seconds=65)) == "1m 5s"
    assert format_duration(start_time, start_time + timedelta(minutes=5, seconds=30)) == "5m 30s"
    assert format_duration(start_time, start_time + timedelta(hours=1, minutes=30, seconds=45)) == "90m 45s"

def test_format_duration_edge_cases():
    """Test edge cases for the format_duration function."""
    start_time = datetime.now(UTC)

    # Test with None values
    assert format_duration(None, start_time) == "N/A"
    assert format_duration(start_time, None) == "N/A"
    assert format_duration(None, None) == "N/A"

    # Test with zero duration
    assert format_duration(start_time, start_time) == "0s"

    # Test with negative duration (should be handled gracefully)
    assert format_duration(start_time + timedelta(seconds=10), start_time) == "0s"
