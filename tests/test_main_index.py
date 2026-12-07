"""Tests for the application's entry route."""


def test_index_redirects_anonymous_visitors_to_login(client):
    response = client.get("/")

    assert response.status_code == 302
    assert response.location.endswith("/login")


def test_index_redirects_authenticated_visitors_to_practice(client, auth, test_user):
    auth.login()

    response = client.get("/")

    assert response.status_code == 302
    assert response.location.endswith("/practice")


def test_personal_app_is_not_indexable(client):
    response = client.get('/login')

    assert response.headers['X-Robots-Tag'] == 'noindex, nofollow, noarchive, nosnippet'
    assert b'<meta name="robots" content="noindex, nofollow, noarchive, nosnippet">' in response.data


def test_seo_endpoints_are_not_exposed(client):
    assert client.get('/robots.txt').status_code == 404
    assert client.get('/sitemap.xml').status_code == 404
    assert client.get('/about').status_code == 404


def test_authenticated_navigation_links_to_docs_not_about(logged_in_client):
    response = logged_in_client.get('/practice')

    assert response.status_code == 200
    assert b'>Cards View<' in response.data
    assert b'>Table View<' in response.data
    assert b'href="/docs"' in response.data
    assert b'>Docs<' in response.data
    assert b'href="/about"' not in response.data
