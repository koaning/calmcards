"""Tests for the Data / Export link on the profile page."""
import json


def test_profile_shows_export_link(logged_in_client):
    response = logged_in_client.get('/profile')

    assert response.status_code == 200
    body = response.data.decode('utf-8')
    assert '>Data<' in body
    assert 'href="/cards/export"' in body
    assert 'Export as JSON' in body


def test_profile_export_link_downloads_user_cards(app_context, logged_in_client, test_cards):
    profile = logged_in_client.get('/profile')
    assert profile.status_code == 200
    assert 'href="/cards/export"' in profile.data.decode('utf-8')

    export = logged_in_client.get('/cards/export')

    assert export.status_code == 200
    assert export.mimetype == 'application/json'
    assert 'cards.json' in export.headers.get('Content-Disposition', '')

    payload = json.loads(export.data)
    assert len(payload['cards']) == len(test_cards)

    sample = next(c for c in payload['cards'] if c['front'] == 'Test Front 0')
    assert sample['back'] == 'Test Back 0'
    assert sample['tags'] == []
    assert len(sample['card_uuid']) == 36
