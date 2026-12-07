"""Tests for the /api/cards search endpoint, including #tag filtering."""
from src.models import Card, Tag


def test_api_cards_hashtag_search_matches_hyphenated_tag(
    app_context, logged_in_client, test_user, db_session
):
    """Searching with `#thank-you` must return cards tagged `thank-you`.

    Regression: the extractor used `\\w+` which does not match hyphens, so
    `#thank-you` was parsed as the tag `thank` and yielded no results.
    """
    tag = Tag(name='thank-you', user_id=test_user.id)
    db_session.add(tag)
    db_session.flush()
    card = Card(front='How do you say thanks?', back='Multumesc', user_id=test_user.id)
    card.tags.append(tag)
    db_session.add(card)
    db_session.commit()

    response = logged_in_client.get('/api/cards?search=%23thank-you')
    assert response.status_code == 200
    card_ids = [c['id'] for c in response.get_json()['cards']]
    assert card.id in card_ids


def test_api_cards_can_sort_by_last_rating(app_context, logged_in_client, test_user, db_session):
    cards = [
        Card(front='again', back='a', user_id=test_user.id, last_rating='Again'),
        Card(front='hard', back='a', user_id=test_user.id, last_rating='Hard'),
        Card(front='good', back='a', user_id=test_user.id, last_rating='Good'),
        Card(front='easy', back='a', user_id=test_user.id, last_rating='Easy'),
        Card(front='new', back='a', user_id=test_user.id, last_rating=None),
    ]
    db_session.add_all(cards)
    db_session.commit()

    asc_response = logged_in_client.get('/api/cards?sort_by=last_rating&sort_order=asc')
    desc_response = logged_in_client.get('/api/cards?sort_by=last_rating&sort_order=desc')

    assert asc_response.status_code == 200
    assert desc_response.status_code == 200
    assert [card['front_raw'] for card in asc_response.get_json()['cards'][:5]] == ['again', 'hard', 'good', 'easy', 'new']
    assert [card['front_raw'] for card in desc_response.get_json()['cards'][:5]] == ['new', 'easy', 'good', 'hard', 'again']
