from bs4 import BeautifulSoup

from tests.config import isolated_environment


def test_csrf_token_in_login_form(app):
    """Test that the login form contains a CSRF token."""
    with isolated_environment(), app.test_client() as client:
        response = client.get('/login')
        assert response.status_code == 200

        # Parse the HTML response
        soup = BeautifulSoup(response.data, 'html.parser')

        # Find the CSRF token input field
        csrf_input = soup.find('input', {'name': 'csrf_token'})
        assert csrf_input is not None
        assert csrf_input.get('value') is not None
        assert len(csrf_input.get('value')) > 0

def test_csrf_token_in_forms(app):
    """Test that various forms in the application contain CSRF tokens."""
    with isolated_environment(), app.test_client() as client:
        # Check login form
        response = client.get('/login')
        assert response.status_code == 200
        soup = BeautifulSoup(response.data, 'html.parser')
        forms = soup.find_all('form')
        assert len(forms) > 0
        for form in forms:
            csrf_input = form.find('input', {'name': 'csrf_token'})
            assert csrf_input is not None, f"Form {form.get('action', 'unknown')} is missing CSRF token"
            assert csrf_input.get('value') is not None
            assert len(csrf_input.get('value')) > 0

        # Try to login to check other pages
        response = client.post('/login', data={
            'username': 'testuser',
            'password': 'password',
            'csrf_token': csrf_input.get('value')  # Use token from login form
        }, follow_redirects=True)

        # If login successful, check forms on the landing page
        if response.status_code == 200 and b'Profile' in response.data:
            soup = BeautifulSoup(response.data, 'html.parser')
            forms = soup.find_all('form')
            for form in forms:
                csrf_input = form.find('input', {'name': 'csrf_token'})
                assert csrf_input is not None, f"Form {form.get('action', 'unknown')} is missing CSRF token"
                assert csrf_input.get('value') is not None
                assert len(csrf_input.get('value')) > 0

def test_csrf_headers_in_htmx(app):
    """Test that HTMX elements have CSRF token in headers attribute."""
    with isolated_environment(), app.test_client() as client:
        # Check login page for HTMX elements
        response = client.get('/login')
        soup = BeautifulSoup(response.data, 'html.parser')

        # Find all elements with hx-headers attribute
        htmx_elements = []
        for tag in soup.find_all():
            if tag.has_attr('hx-headers'):
                htmx_elements.append(tag)

        # If we find HTMX elements, check for CSRF token
        if htmx_elements:
            csrf_in_headers = False
            for element in htmx_elements:
                if 'X-CSRFToken' in element['hx-headers']:
                    csrf_in_headers = True
                    break

            if htmx_elements:
                assert csrf_in_headers, "HTMX elements found but missing CSRF token in headers"
