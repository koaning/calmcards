from bs4 import BeautifulSoup


def _links_by_text(response):
    soup = BeautifulSoup(response.data, 'html.parser')
    return {
        link.get_text(' ', strip=True): link.get('href')
        for link in soup.find_all('a')
    }


def test_session_completion_shows_well_done_page(logged_in_client, test_session, db_session, app_context):
    """Test that completing a practice session shows the 'Well Done' page."""
    # Mark the session as completed
    test_session.completed = True
    test_session.cards_completed = test_session.total_cards
    db_session.commit()

    # Access the practice session
    response = logged_in_client.get(f'/practice/session?token={test_session.session_token}')

    # Check that the response is a redirect to the end_session route
    assert response.status_code == 302
    assert f'/api/session/end?token={test_session.session_token}' in response.location

    # Follow the redirect to the end_session route
    response = logged_in_client.get(response.location)

    # Check that the response contains the 'Well Done' message
    assert response.status_code == 200
    assert b'Well Done!' in response.data

    links = _links_by_text(response)
    assert links['Back to practice'].rstrip('/') == '/practice'


def test_session_completion_via_end_session_route(logged_in_client, test_session, db_session, app_context):
    """Test that the end_session route shows the 'Well Done' page with statistics."""
    # Access the end_session route directly
    response = logged_in_client.get(f'/api/session/end?token={test_session.session_token}')

    # Check that the response contains the 'Well Done' message
    assert response.status_code == 200
    assert b'Well Done!' in response.data

    # Check that the response contains session statistics
    assert b'>Cards<' in response.data
    assert b'Time spent' in response.data

    links = _links_by_text(response)
    assert links['Back to practice'].rstrip('/') == '/practice'
