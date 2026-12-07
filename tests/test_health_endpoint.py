import json

from src.extensions import db


def test_health_endpoint(app_context, client):
    """Test that the health endpoint returns a 200 status code and correct data structure."""
    response = client.get('/api/health')

    # Check that the response is successful
    assert response.status_code == 200

    # Parse the JSON response
    data = json.loads(response.data)

    # Check that the response contains the expected fields
    assert 'status' in data
    assert 'database' in data
    assert 'timestamp' in data

    # Check that the status is 'healthy'
    assert data['status'] == 'healthy'
    assert data['database'] == 'connected'

def test_health_endpoint_with_db_error(app_context, client, monkeypatch):
    """Test that the health endpoint returns a 500 status code when the database connection fails."""
    # Mock the database session to raise an exception
    def mock_execute(*args, **kwargs):
        raise Exception("Database connection error")

    # Apply the monkeypatch
    monkeypatch.setattr(db.session, 'execute', mock_execute)

    # Call the health endpoint
    response = client.get('/api/health')

    # Check that the response has a 500 status code
    assert response.status_code == 500

    # Parse the JSON response
    data = json.loads(response.data)

    # Check that the response contains the expected fields
    assert 'status' in data
    assert 'reason' in data
    assert 'timestamp' in data

    # Check that the status is 'unhealthy'
    assert data['status'] == 'unhealthy'
    assert 'Database connection error' in data['reason']
