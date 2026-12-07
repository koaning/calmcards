import pytest

from src.api_keys import create_api_key


def _issue_api_key(user, db_session):
    _, key = create_api_key(user, "Test")
    db_session.commit()
    return key


def _headers(api_key):
    return {"Authorization": f"Bearer {api_key}"}


@pytest.fixture
def cli_api_key(test_user, db_session):
    return _issue_api_key(test_user, db_session)


@pytest.fixture
def auth_headers(cli_api_key):
    return _headers(cli_api_key)


def test_cli_tags_endpoint_counts_conftest_card(client, auth_headers, test_card_with_tags):
    """Protects `list-tags`: it must return tag counts for the API-key user."""
    response = client.get("/api/cli/tags", headers=auth_headers)

    assert response.status_code == 200
    assert response.get_json() == {
        "success": True,
        "tags": [{"name": "test-tag", "card_count": 1}],
    }


def test_cli_tags_endpoint_rejects_invalid_api_key(client):
    """Protects private card metadata from unauthenticated CLI requests."""
    response = client.get(
        "/api/cli/tags",
        headers=_headers("wrong-key"),
    )

    assert response.status_code == 401
    assert response.get_json()["error"] == "Invalid or missing API key"


def test_cli_card_endpoints_create_and_fetch_by_tag(client, auth_headers):
    """Covers the CLI add/fetch loop used by editor and shell workflows."""
    response = client.post(
        "/api/cli/cards",
        json={"front": "Question", "back": "Answer", "tags": ["python"]},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.get_json()["card"]["tags"] == ["python"]

    response = client.get(
        "/api/cli/cards?tag=python",
        headers=auth_headers,
    )
    assert response.status_code == 200
    cards = response.get_json()["cards"]
    assert len(cards) == 1
    assert cards[0]["front"] == "Question"
    assert cards[0]["back"] == "Answer"
    assert cards[0]["card_uuid"]
    assert cards[0]["tags"] == ["python"]


def test_cli_card_endpoint_updates_existing_card(client, auth_headers, test_card_with_tags):
    """Keeps the unified CLI update command on the same user API-key path."""
    response = client.patch(
        f"/api/cli/cards/{test_card_with_tags.id}",
        json={"front": "Updated question", "tags": ["cli"]},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.get_json()["card"]["front_raw"] == "Updated question"
    assert response.get_json()["card"]["back_raw"] == "Tagged Back"
    assert response.get_json()["card"]["tags"] == ["cli"]
