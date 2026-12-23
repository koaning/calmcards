# Development Guidelines

## Tech Stack

- **Backend**: Flask 3.1 with Flask-SQLAlchemy
- **Database**: SQLite in every environment
- **Auth**: Flask-Login (username/password)
- **Template Engine**: Jinja2
- **Frontend**: mohtml (server-rendered HTML)
- **Testing**: pytest + Playwright (e2e)
- **Deployment**: VM with persistent local storage

## Package Management

This project uses [uv](https://github.com/astral-sh/uv) for Python package management.

Use `uv` for all script related operations. Be aware that installation should be taken care of by the `Makefile`.

## Project Structure

- `src/` - Main application code
- `templates/` - Jinja2 templates
- `static/` - Static assets (CSS, JS, images)
- `tests/` - Test suite (pytest + Playwright for e2e)
- `instance/` - Local SQLite database (gitignored)

## Clients: desktop app vs handheld app

These are two different apps; don't conflate them:

- **Desktop app** = `clients/blood/`, written in [Blood](https://github.com/anomalyco/blood) with
  `pkg/ui` (`make blood`, `make blood-demo`, `make test-blood`). When a task says "desktop app" or
  "desktop client", this is the one to change.
- **Handheld app** = `clients/love2d/`, the LÖVE game for PortMaster handhelds (`make love`,
  `make love-demo`). It also runs on a desktop, but that does not make it the desktop app. Leave
  it alone unless the task names LÖVE, the handheld or PortMaster.

## Code Style

- Use `pathlib.Path` instead of `os.path` for all file path operations.

## External services

The only one is the optional text-mode judge (`src/judge.py`, configured by
`JUDGE_*` env vars, documented in `docs/resources/text-mode.md`). Tests must
never call it: use `JUDGE_PROVIDER=fake` (the e2e server does) or stub the HTTP
session / monkeypatch `get_judge`.

## Schema Changes

There are no migrations. Tables are created from the models with
`db.create_all()` (by `calmcards init`, and by `calmcards db create-tables` on
every deploy). That only creates missing tables: new models just work, but
adding, changing or removing a column on an existing table does not. For that,
dump the old database with `calmcards db export DIR` (one JSONL file per
table, read straight from the database) and rebuild a fresh database from it.

## Deployment

**IMPORTANT: Never run deployment or production database commands automatically.**

Always ask before running:
- `make deploy` (deploys to the production VM via `scripts/deploy.sh`)
- any command against the production SQLite database (`ALTER TABLE`, seeding, `calmcards db create-tables`, `calmcards db export`)
- `uv run calmcards init` (sets up the first production user in SQLite)

These operations must be handled manually by the developer.
