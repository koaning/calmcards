"""Integration tests for CLI commands against a real Flask server."""

import io

import pytest
from PIL import Image
from typer.testing import CliRunner
from werkzeug.security import check_password_hash

from calmcards_cli import commands, review_tui
from calmcards_cli.commands import _format_card_md, cli, parse_tags
from src.app import SINGLE_USER_SESSION_CONFIG
from src.models import Media, User

runner = CliRunner()


def test_parse_tags():
    """Test the parse_tags utility function."""
    assert parse_tags(None) == []
    assert parse_tags("") == []
    assert parse_tags("python") == ["python"]
    assert parse_tags("Python, ML") == ["python", "ml"]
    assert parse_tags(" a , b , c ") == ["a", "b", "c"]
    assert parse_tags("a,,b,") == ["a", "b"]
    assert parse_tags("  ,  ") == []


def test_version():
    """Show the installed CLI version."""
    result = runner.invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == "calmcards 0.1.0"


def test_init_creates_the_sole_user(monkeypatch, live_server):
    """Init creates the owner directly in the local database."""
    app, _port = live_server
    monkeypatch.setattr(commands.local, "initialize_database", lambda: None)
    passwords = iter(["a-secure-password", "a-secure-password"])
    monkeypatch.setattr(commands, "getpass", lambda _prompt: next(passwords))

    result = runner.invoke(cli, ["init"], input="alice\n")

    assert result.exit_code == 0
    assert "Initialized CalmCards for 'alice'." in result.output
    with app.app_context():
        assert User.query.filter_by(username="alice").count() == 1


def test_init_rejects_a_second_owner(single_user, monkeypatch):
    """Init only bootstraps a new database."""
    monkeypatch.setattr(commands.local, "initialize_database", lambda: None)

    result = runner.invoke(cli, ["init"])

    assert result.exit_code == 2
    assert "already initialized" in result.output


def test_user_administration_commands_are_not_available(single_user):
    result = runner.invoke(cli, ["user", "add"])

    assert result.exit_code == 2
    assert "No such command 'user'" in result.output


def test_password_resets_the_owner_account(single_user, monkeypatch, live_server):
    """The owner can reset their password without putting it on the command line."""
    app, _port = live_server
    passwords = iter(["new-secure-password", "new-secure-password"])
    monkeypatch.setattr(commands, "getpass", lambda _prompt: next(passwords))
    result = runner.invoke(cli, ["password"])

    assert result.exit_code == 0
    assert "Password updated for 'testuser'." in result.output
    with app.app_context():
        assert check_password_hash(User.query.filter_by(username="testuser").one().password_hash, "new-secure-password")


def test_serve_runs_the_local_app(monkeypatch):
    """Serve starts the Flask app with the requested network settings."""
    calls = []

    class FakeApp:
        def run(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(commands.local, "local_app", FakeApp)

    result = runner.invoke(cli, ["serve", "--host", "0.0.0.0", "--port", "8081"])

    assert result.exit_code == 0
    assert calls == [{"host": "0.0.0.0", "port": 8081}]


SINGLE_USER_KEYS = ["SINGLE_USER_ID", *SINGLE_USER_SESSION_CONFIG]


def test_serve_single_user_signs_in_the_named_user(single_user, monkeypatch):
    """--single-user USERNAME turns on passwordless access for that user."""
    app = single_user["app"]
    seen = []
    for key in SINGLE_USER_KEYS:
        monkeypatch.setitem(app.config, key, app.config.get(key))
    monkeypatch.setattr(commands.local, "local_app", lambda: app)
    monkeypatch.setattr(app, "run", lambda **_kwargs: seen.append({key: app.config[key] for key in SINGLE_USER_KEYS}))

    result = runner.invoke(cli, ["serve", "--single-user", "testuser"])

    assert result.exit_code == 0
    assert seen == [{"SINGLE_USER_ID": single_user["user_id"], **SINGLE_USER_SESSION_CONFIG}]
    assert "signed in as 'testuser'" in result.output


def test_serve_single_user_rejects_an_unknown_user(single_user, monkeypatch):
    app = single_user["app"]
    monkeypatch.setitem(app.config, "SINGLE_USER_ID", None)
    monkeypatch.setattr(commands.local, "local_app", lambda: app)
    monkeypatch.setattr(app, "run", lambda **_kwargs: pytest.fail("server should not start"))

    result = runner.invoke(cli, ["serve", "--single-user", "mallory"])

    assert result.exit_code == 2
    assert "No user named 'mallory'" in result.output
    assert app.config["SINGLE_USER_ID"] is None


def test_serve_single_user_needs_a_username():
    result = runner.invoke(cli, ["serve", "--single-user"])

    assert result.exit_code == 2


def test_review_launches_for_the_local_owner(single_user, monkeypatch):
    calls = []
    monkeypatch.setattr(review_tui, "run_review_tui", calls.append)

    result = runner.invoke(cli, ["review"])

    assert result.exit_code == 0
    assert calls == [single_user["user_id"]]


def test_add_card(single_user):
    """Add a card and verify the confirmation message."""
    result = runner.invoke(cli, ["add", "--front", "What is Python?", "--back", "A programming language.", "--tags", "python"])
    assert result.exit_code == 0
    assert "Added card #" in result.output
    assert "python" in result.output


def test_add_card_without_tags(single_user):
    """Add a card with no tags."""
    result = runner.invoke(cli, ["add", "--front", "Q", "--back", "A"])
    assert result.exit_code == 0
    assert "Added card #" in result.output
    assert "none" in result.output


def test_fetch_cards_as_markdown(single_user, seed_cards):
    """Fetch cards for a tag and verify markdown output."""
    result = runner.invoke(cli, ["fetch", "--tag", "python"])
    assert result.exit_code == 0
    assert "## What is a list comprehension?" in result.output
    assert "## What is gradient descent?" in result.output
    assert "Tags:" in result.output


def test_fetch_empty_tag(single_user):
    """Fetch a tag with no cards gives a friendly message."""
    result = runner.invoke(cli, ["fetch", "--tag", "nonexistent"])
    assert result.exit_code == 0
    assert "No cards found" in result.output


def test_update_card(single_user, seed_cards):
    """Update a card's front text."""
    card_id = seed_cards["card1_id"]
    result = runner.invoke(cli, ["update", "--id", str(card_id), "--front", "Updated question?"])
    assert result.exit_code == 0
    assert f"Updated card #{card_id}" in result.output


def test_update_card_tags(single_user, seed_cards):
    """Update a card's tags."""
    card_id = seed_cards["card1_id"]
    result = runner.invoke(cli, ["update", "--id", str(card_id), "--tags", "new-tag"])
    assert result.exit_code == 0
    assert "new-tag" in result.output


def test_update_card_no_fields(single_user, seed_cards):
    """Update with no fields should fail."""
    card_id = seed_cards["card1_id"]
    result = runner.invoke(cli, ["update", "--id", str(card_id)])
    assert result.exit_code == 1


def test_list_tags(single_user, seed_cards):
    """List all tags with card counts."""
    result = runner.invoke(cli, ["list-tags"])
    assert result.exit_code == 0
    assert "python" in result.output
    assert "ml" in result.output
    assert "cards)" in result.output or "card)" in result.output


def test_list_tags_empty(single_user):
    """List tags when none exist."""
    result = runner.invoke(cli, ["list-tags"])
    assert result.exit_code == 0
    assert "No tags found" in result.output


def test_format_card_md_without_tags():
    """Test formatting a card that doesn't have a tags key."""
    card = {"front": "Q", "back": "A"}
    assert _format_card_md(card) == "## Q\n\nA"


def test_format_card_md_with_empty_tags():
    """Test formatting a card that has an empty tags list."""
    card = {"front": "Q", "back": "A", "tags": []}
    assert _format_card_md(card) == "## Q\n\nA"


def test_format_card_md_with_tags():
    """Test formatting a card with tags."""
    card = {"front": "Q", "back": "A", "tags": ["tag1", "tag2"]}
    assert _format_card_md(card) == "## Q\n\nA\n\nTags: tag1, tag2"


def test_uninitialized_database_explains_how_to_continue():
    """The direct CLI should guide a new local installation to init."""
    result = runner.invoke(cli, ["list-tags"])
    assert result.exit_code == 2
    assert "calmcards init" in result.output


def test_api_key_is_ignored_for_local_cli(single_user, monkeypatch):
    """The local CLI does not use HTTP API credentials."""
    monkeypatch.setenv("CALMCARDS_API_KEY", "wrong-key")
    result = runner.invoke(cli, ["list-tags"])
    assert result.exit_code == 0


def test_add_image_prints_markdown_and_records_media(single_user, tmp_path):
    """add-image stores the image for the owner and prints Markdown for a card."""
    buf = io.BytesIO()
    Image.new("RGB", (32, 16), (200, 50, 50)).save(buf, format="PNG")
    image = tmp_path / "red.png"
    image.write_bytes(buf.getvalue())

    result = runner.invoke(cli, ["add-image", str(image)])

    assert result.exit_code == 0, result.output
    markdown = result.output.strip()
    assert markdown.startswith("![](/media/") and markdown.endswith(")")
    sha = markdown[len("![](/media/"):-1]
    with single_user["app"].app_context():
        media = Media.query.filter_by(user_id=single_user["user_id"], hash=sha).one()
        assert (media.width, media.height) == (32, 16)


def test_add_image_rejects_non_images(single_user, tmp_path):
    """add-image refuses files that aren't images."""
    path = tmp_path / "notes.txt"
    path.write_text("hello")

    result = runner.invoke(cli, ["add-image", str(path)])

    assert result.exit_code != 0
    assert "image" in result.output.lower()


def test_add_image_rejects_missing_file(single_user, tmp_path):
    """add-image reports a missing path."""
    result = runner.invoke(cli, ["add-image", str(tmp_path / "nope.png")])
    assert result.exit_code != 0
