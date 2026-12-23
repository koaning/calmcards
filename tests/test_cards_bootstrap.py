"""Tests for server-bootstrapped #initial-cards-data on /cards and /cards?view=table."""
import json

from bs4 import BeautifulSoup

from src.models import Card, Tag


def _extract_bootstrap(response):
    assert response.status_code == 200
    soup = BeautifulSoup(response.data, 'html.parser')
    script = soup.find('script', id='initial-cards-data')
    assert script is not None, 'Missing #initial-cards-data script tag'
    assert script.get('type') == 'application/json'
    return json.loads(script.string)


def test_cards_deck_view_bootstraps_matching_api_payload_and_tags(
    app_context, logged_in_client, test_user, db_session
):
    t_py = Tag(name='python', user_id=test_user.id)
    t_git = Tag(name='git', user_id=test_user.id)
    t_orphan = Tag(name='orphan-tag', user_id=test_user.id)
    db_session.add_all([t_py, t_git, t_orphan])
    db_session.flush()

    c1 = Card(front='First card', back='Back 1', user_id=test_user.id, flagged=False)
    c1.tags = [t_py]
    c2 = Card(front='Second card', back='Back 2', user_id=test_user.id, flagged=True)
    c2.tags = [t_git]
    db_session.add_all([c1, c2])
    db_session.commit()

    page_resp = logged_in_client.get('/cards/')
    api_cards_resp = logged_in_client.get('/api/cards?per_page=50&sort_by=id&sort_order=desc')
    api_tags_resp = logged_in_client.get('/api/tags')

    boot = _extract_bootstrap(page_resp)
    expected = {**api_cards_resp.get_json(), 'tags': api_tags_resp.get_json()['tags']}
    assert boot == expected
    assert [c['id'] for c in boot['cards']] == [c2.id, c1.id]
    assert boot['tags'] == ['git', 'python']


def test_cards_table_view_bootstraps_matching_api_payload_and_filters(
    app_context, logged_in_client, test_user, db_session
):
    t_py = Tag(name='python', user_id=test_user.id)
    t_sql = Tag(name='sql', user_id=test_user.id)
    db_session.add_all([t_py, t_sql])
    db_session.flush()

    c1 = Card(front='Alpha', back='A', user_id=test_user.id, difficulty=7.5, flagged=True)
    c1.tags = [t_py]
    c2 = Card(front='Beta', back='B', user_id=test_user.id, difficulty=2.5, flagged=True)
    c2.tags = [t_py]
    c3 = Card(front='Gamma', back='C', user_id=test_user.id, difficulty=5.0, flagged=False)
    c3.tags = [t_sql]
    db_session.add_all([c1, c2, c3])
    db_session.commit()

    # Default table view: id asc, per_page 15
    table_resp = logged_in_client.get('/cards/?view=table')
    api_table_resp = logged_in_client.get('/api/cards?per_page=15&sort_by=id&sort_order=asc')
    api_tags_resp = logged_in_client.get('/api/tags')

    table_boot = _extract_bootstrap(table_resp)
    assert table_boot == {**api_table_resp.get_json(), 'tags': api_tags_resp.get_json()['tags']}
    assert [c['id'] for c in table_boot['cards']] == [c1.id, c2.id, c3.id]

    # Filtered + sorted table view
    filtered_resp = logged_in_client.get(
        '/cards/?view=table&search=%23python&flagged=1&sort_by=difficulty&sort_order=asc'
    )
    api_filtered_resp = logged_in_client.get(
        '/api/cards?per_page=15&search=%23python&flagged=1&sort_by=difficulty&sort_order=asc'
    )
    filtered_boot = _extract_bootstrap(filtered_resp)
    assert filtered_boot == {
        **api_filtered_resp.get_json(),
        'tags': api_tags_resp.get_json()['tags'],
    }
    assert [c['id'] for c in filtered_boot['cards']] == [c2.id, c1.id]


def test_cards_bootstrap_escapes_closing_script_tags(
    app_context, logged_in_client, test_user, db_session
):
    card = Card(
        front='Use `</script>` carefully',
        back='Yes, escape `</script>` in inline JSON',
        user_id=test_user.id,
    )
    db_session.add(card)
    db_session.commit()

    response = logged_in_client.get('/cards/')
    html = response.get_data(as_text=True)
    assert '<\\/script>' in html
    boot = _extract_bootstrap(response)
    assert boot['cards'][0]['front_raw'] == 'Use `</script>` carefully'
