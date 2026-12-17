"""Local, single-owner CLI commands for CalmCards."""
import sys
from getpass import getpass
from pathlib import Path
from typing import Annotated

import typer

from calmcards_cli import __version__, local

cli = typer.Typer(
    help="Manage the local CalmCards library from the terminal.",
    invoke_without_command=True,
    add_completion=False,
    rich_markup_mode=None,
    pretty_exceptions_enable=False,
)
db_cli = typer.Typer(
    help="Maintain the local SQLite database.",
    no_args_is_help=True,
    rich_markup_mode=None,
)
cli.add_typer(db_cli, name="db")
stt_cli = typer.Typer(
    help="Manage speech-to-text models and configuration.",
    no_args_is_help=True,
    rich_markup_mode=None,
)
cli.add_typer(stt_cli, name="stt")


def parse_tags(tags_string):
    if not tags_string:
        return []
    return [tag.strip().lower() for tag in tags_string.split(",") if tag.strip()]


def _format_card_md(card):
    """Format a single card as a markdown block."""
    lines = [f"## {card['front']}", "", card["back"]]
    tags = card.get("tags", [])
    if tags:
        lines.extend(["", f"Tags: {', '.join(tags)}"])
    return "\n".join(lines)


def _card_data(card):
    return {
        "id": card.id,
        "front": card.front,
        "back": card.back,
        "tags": sorted(tag.name for tag in card.tags),
    }


def _prompt_password():
    password = getpass("Password: ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        raise typer.BadParameter("Passwords do not match.")
    return password


@cli.command()
def init():
    """Initialize the local database and create CalmCards' owner account."""
    with local.local_app_context():
        local.initialize_database()
        if local.is_initialized():
            raise typer.BadParameter("CalmCards is already initialized.")
        username = typer.prompt("Username").strip()
        if not username:
            raise typer.BadParameter("Username cannot be empty.")
        local.create_user(username, _prompt_password())
    print(f"Initialized CalmCards for '{username}'.")


@cli.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Interface to listen on"),
    port: int = typer.Option(5000, min=1, max=65535, help="Port to listen on"),
    single_user: str | None = typer.Option(
        None,
        "--single-user",
        metavar="USERNAME",
        help="Skip the login page and sign every visitor in as USERNAME. "
        "Only use on a private network such as a tailnet.",
    ),
):
    """Run the local web app and API with Flask's development server."""
    app = local.local_app()
    if single_user is not None:
        with app.app_context():
            user = local.user_named(single_user.strip())
            user_id, username = user.id, user.username
        local.enable_single_user_mode(app, user_id)
        print(
            f"Single-user mode: every visitor is signed in as '{username}'. "
            "Only expose this server on a network you trust.",
            file=sys.stderr,
        )
    app.run(host=host, port=port)


@cli.command()
def review():
    """Review due flashcards in a full-screen terminal interface."""
    with local.local_app_context():
        owner = local.sole_user()
        from calmcards_cli.review_tui import run_review_tui  # noqa: PLC0415

        run_review_tui(owner.id)


@cli.command("password")
def set_password():
    """Securely reset the local owner's password."""
    with local.local_app_context():
        user = local.sole_user()
        updated_username = user.username
        local.set_user_password(user, _prompt_password())
    print(f"Password updated for '{updated_username}'.")


@cli.command()
def add(
    front: str = typer.Option(..., help="Card front text"),
    back: str = typer.Option(..., help="Card back text"),
    tags: str = typer.Option("", help="Comma-separated tags"),
):
    """Add a flashcard to the local library."""
    with local.local_app_context():
        card = local.add_card_for_owner(local.sole_user(), front, back, parse_tags(tags))
        card_data = _card_data(card)
    tag_list = ", ".join(card_data["tags"]) if card_data["tags"] else "none"
    print(f"Added card #{card_data['id']} (tags: {tag_list})")


@cli.command("add-image")
def add_image(
    path: Annotated[Path, typer.Argument(help="PNG, JPEG, WebP or GIF file to upload")],
):
    """Store an image and print the Markdown that embeds it in a card."""
    with local.local_app_context():
        media = local.add_image_for_owner(local.sole_user(), path)
        markdown = f"![](/media/{media.hash})"
    print(markdown)


@cli.command()
def fetch(
    tag: str = typer.Option(..., help="Tag name to filter cards by"),
):
    """Fetch local cards for a tag and print them as markdown."""
    with local.local_app_context():
        cards = [_card_data(card) for card in local.cards_for_tag(local.sole_user(), tag.strip().lower())]
    if not cards:
        print(f"No cards found for tag '{tag}'.")
        raise typer.Exit()
    print("\n\n".join(_format_card_md(card) for card in cards))


@cli.command()
def update(
    id: int = typer.Option(..., help="Card ID to update"),
    front: str = typer.Option(None, help="New card front text (omit to keep)"),
    back: str = typer.Option(None, help="New card back text (omit to keep)"),
    tags: str = typer.Option(None, help='New comma-separated tags (pass "" to clear, omit to keep)'),
):
    """Update a card in the local library."""
    payload = {}
    if front is not None:
        payload["front"] = front
    if back is not None:
        payload["back"] = back
    if tags is not None:
        payload["tags"] = parse_tags(tags)
    if not payload:
        print("Error: Provide at least one of --front, --back, --tags", file=sys.stderr)
        raise typer.Exit(code=1)

    with local.local_app_context():
        card = local.update_card_for_owner(
            local.sole_user(),
            id,
            front=payload.get("front"),
            back=payload.get("back"),
            tag_names=payload.get("tags"),
        )
        card_data = _card_data(card)
    tag_list = ", ".join(card_data["tags"]) if card_data["tags"] else "none"
    print(f"Updated card #{card_data['id']} (tags: {tag_list})")


@cli.command()
def list_tags():
    """List all tags in the local library."""
    with local.local_app_context():
        tags = local.tag_counts_for_owner(local.sole_user())
    if not tags:
        print("No tags found.")
        raise typer.Exit()
    for tag in tags:
        count = tag.card_count
        noun = "card" if count == 1 else "cards"
        print(f"{tag.name} ({count} {noun})")


@db_cli.command("create-tables")
def create_tables():
    """Create any missing tables; existing tables and rows are left as is."""
    with local.local_app_context():
        local.initialize_database()
    print("Created any missing tables.")


@db_cli.command("export")
def export(
    out_dir: Annotated[Path, typer.Argument(help="New or empty directory to write the .jsonl files to")],
):
    """Export every table to one JSON Lines file per table."""
    with local.local_app_context() as app:
        counts = local.export_database(out_dir)
        media_root = app.config["MEDIA_ROOT"]
    for table, count in counts.items():
        print(f"{table}.jsonl: {count} {'row' if count == 1 else 'rows'}")
    print(f"Exported {len(counts)} tables to {out_dir}.")
    print(f"Card images are files, not rows: copy {media_root} as well.")


@stt_cli.command("status")
def stt_status():
    """Show the configured speech-to-text provider and local model status."""
    from src.settings import SettingsError, effective_stt_settings  # noqa: PLC0415
    from src.stt import stt_model_statuses  # noqa: PLC0415

    with local.local_app_context() as app:
        try:
            settings = effective_stt_settings(app.config)
        except SettingsError as exc:
            raise typer.BadParameter(str(exc)) from exc

    provider = settings.provider or "disabled"
    print(f"Provider: {provider}")
    print(f"Default language: {settings.language}")
    if settings.tags:
        print(f"Tag overrides: {', '.join(settings.tags)}")
    if settings.provider != "onnx":
        return

    statuses = stt_model_statuses(settings)
    missing = False
    for item in statuses:
        variant = f" ({item.quantization})" if item.quantization else ""
        state = "ready" if item.ready else "missing"
        if not item.ready:
            missing = True
        print(f"Model: {item.model}{variant} [{state}] -> {item.path}")
    if missing:
        print("Run 'uv run calmcards stt pull' to download missing models.")


@stt_cli.command("pull")
def stt_pull():
    """Download configured local ONNX speech-to-text models into instance/models."""
    from src.settings import SettingsError, effective_stt_settings  # noqa: PLC0415
    from src.stt import STTError, pull_stt_models  # noqa: PLC0415

    with local.local_app_context() as app:
        try:
            settings = effective_stt_settings(app.config)
        except SettingsError as exc:
            raise typer.BadParameter(str(exc)) from exc

    if settings.provider != "onnx":
        current = settings.provider or "disabled"
        print(f"STT provider is '{current}'; set provider = \"onnx\" under [stt] in instance/config.toml first.")
        raise typer.Exit(code=1)

    try:
        pulled = pull_stt_models(settings)
    except STTError as exc:
        raise typer.BadParameter(str(exc)) from exc

    for item in pulled:
        variant = f" ({item.quantization})" if item.quantization else ""
        print(f"Ready: {item.model}{variant} -> {item.path}")


@cli.callback()
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", help="Show the version and exit.", is_eager=True),
):
    if version:
        print(f"calmcards {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        print(ctx.get_help())
