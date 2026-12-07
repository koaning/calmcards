
def test_logout_post(client, auth):
    """
    Test that logout works with POST request.

    Security considerations:
    - Using POST for logout prevents CSRF attacks via GET requests
    - GET requests can be triggered by malicious image tags or links
    - POST requests require explicit form submission and can include CSRF tokens

    This test verifies:
    1. The logout route accepts POST requests
    2. The user session is properly terminated
    3. The user is redirected to the login page
    """
    # Log in first to create a valid user session
    auth.login()

    # Then log out using POST - this is the secure way to handle logout
    # Using follow_redirects=True to follow the redirect to the index page
    response = client.post('/logout', follow_redirects=True)

    # Check that the response is successful (200 OK)
    assert response.status_code == 200

    # Check that the user is logged out by verifying the session no longer contains user ID
    # This confirms the logout_user() function properly cleared the Flask-Login session
    with client.session_transaction() as sess:
        assert '_user_id' not in sess

    # Check that we're redirected to a page that has the login form
    # This verifies the post-logout flow works correctly
    assert b'<form' in response.data
    assert b'Login' in response.data


def test_logout_get_is_not_allowed(client, auth, test_user):
    """Logout must not be triggerable by a cross-site GET request."""
    auth.login()

    response = client.get('/logout')

    assert response.status_code == 405
    with client.session_transaction() as sess:
        assert '_user_id' in sess

def test_logout_button_in_ui(client, logged_in_client):
    """
    Test that the logout button in the UI is a form that submits a POST request.

    Security considerations:
    - Logout links should be implemented as POST forms, not GET links
    - This prevents CSRF attacks where a user could be logged out by visiting a malicious site
    - The form should include a CSRF token to prevent cross-site request forgery

    UI considerations:
    - The form should be styled to look like a button/link for better UX
    - The form should be submitted via JavaScript or have minimal styling to blend with navigation

    This test verifies:
    1. An authenticated page contains a properly configured logout form
    2. The form uses POST method for secure logout
    3. The form contains a submit button with appropriate text
    """
    # Get the cards page which should contain the logout button
    # Using a logged_in_client fixture ensures we see authenticated UI elements
    response = logged_in_client.get('/cards/')

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the logout form exists and is set up for POST
    # This is critical for security - logout must use POST, not GET
    assert b'<form action="/logout" method="post"' in response.data

    # Verify the form has a submit button (not just a link)
    assert b'<button type="submit"' in response.data

    # Verify the button has the correct text
    assert b'Logout</button>' in response.data

    # Note: In a real application, this form should also include a CSRF token
    # Our implementation adds this via the hidden input with csrf_token
