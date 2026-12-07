"""Tests that Tag rows are cleaned up when their last linked card is removed."""
from src.models import Card, Tag
from src.routes.card import sweep_orphan_tags


def test_deleting_last_card_with_tag_removes_tag(
    app_context, logged_in_client, test_user, db_session
):
    card = Card(front='Q', back='A', user_id=test_user.id)
    card.tags.append(Tag(name='solo', user_id=test_user.id))
    db_session.add(card)
    db_session.commit()
    card_id = card.id

    response = logged_in_client.post(f'/api/cards/{card_id}/delete')
    assert response.status_code == 200
    assert Tag.query.filter_by(user_id=test_user.id, name='solo').first() is None


def test_quick_edit_removing_tag_cleans_up_orphan(
    app_context, logged_in_client, test_user, db_session
):
    card = Card(front='Q', back='A', user_id=test_user.id)
    card.tags.append(Tag(name='going-away', user_id=test_user.id))
    db_session.add(card)
    db_session.commit()

    response = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}',
        data={'front': 'Q', 'back': 'A', 'tags': ''},
    )
    assert response.status_code == 200
    assert Tag.query.filter_by(user_id=test_user.id, name='going-away').first() is None


def test_quick_edit_preserves_tag_still_used_by_another_card(
    app_context, logged_in_client, test_user, db_session
):
    shared = Tag(name='shared', user_id=test_user.id)
    a = Card(front='A', back='A', user_id=test_user.id)
    a.tags.append(shared)
    b = Card(front='B', back='B', user_id=test_user.id)
    b.tags.append(shared)
    db_session.add_all([a, b])
    db_session.commit()

    response = logged_in_client.post(
        f'/api/quick_edit_card/{a.id}',
        data={'front': 'A', 'back': 'A', 'tags': ''},
    )
    assert response.status_code == 200
    assert Tag.query.filter_by(user_id=test_user.id, name='shared').first() is not None


def test_sweep_orphan_tags_directly(
    app_context, test_user, db_session
):
    # Create an orphan tag
    orphan_tag = Tag(name='orphan', user_id=test_user.id)
    db_session.add(orphan_tag)

    # Create a non-orphan tag
    non_orphan_tag = Tag(name='non-orphan', user_id=test_user.id)
    card = Card(front='Q', back='A', user_id=test_user.id)
    card.tags.append(non_orphan_tag)
    db_session.add(non_orphan_tag)
    db_session.add(card)

    db_session.commit()

    # Call sweep_orphan_tags directly
    sweep_orphan_tags(test_user.id)

    # Verify the results
    assert Tag.query.filter_by(user_id=test_user.id, name='orphan').first() is None
    assert Tag.query.filter_by(user_id=test_user.id, name='non-orphan').first() is not None

def test_sweep_orphan_tags_different_user(
    app_context, test_user, db_session
):
    # Create another user's orphan tag
    # Assuming user_id=999 doesn't exist but testing for isolation
    other_orphan = Tag(name='other-orphan', user_id=999)
    db_session.add(other_orphan)
    db_session.commit()

    # Call sweep_orphan_tags for test_user
    sweep_orphan_tags(test_user.id)

    # Verify the other user's orphan tag is untouched
    assert Tag.query.filter_by(user_id=999, name='other-orphan').first() is not None
