---
title: Command line
blurb: Use the local calmcards CLI from the application directory.
---

# Command line

Use the `calmcards` CLI to review, create, update, and fetch cards, and to add images, from your terminal.
It works directly against the SQLite database in the local CalmCards checkout.

## Install

Run it from the deployed CalmCards application directory:

<terminal title="Install">
uv run calmcards --help
</terminal>

## Initialize

On a new deployment, initialize the database and create your login account:

<terminal title="Initialize">
uv run calmcards init
</terminal>

The command creates the database tables and prompts for a username and password. It
creates your account. The CLI does not use an API key; API keys remain
available from Profile for HTTP integrations.

### Serve the app

Run the web app and API on `http://127.0.0.1:5000`:

<terminal title="Serve">
uv run calmcards serve
</terminal>

Use `--host` and `--port` to override the listening interface and port. This
uses Flask's development server; production deployments continue to run the
Gunicorn systemd service created by `make deploy`.

#### Single-user mode

On a private network where only you can reach the server, such as a
Tailscale tailnet, skip the login page entirely:

<terminal title="Serve on a tailnet">
uv run calmcards serve --single-user alice --host 0.0.0.0
</terminal>

Every visitor is signed in as the named user, normally the owner you created
with `calmcards init`. The command refuses to start if no user has that name,
and falls back to the login page if the account is later removed. Plain
`http://` works in this mode because the traffic is already encrypted by
the tailnet. Anyone who can reach the port gets full access to your cards,
so never expose it to the internet or a shared network. API clients still
need an API key.

### Manage your account

Account administration is intentionally local to the machine hosting
CalmCards. It is a single-owner app. Reset your password without placing it in
shell history:

<terminal title="Reset password">
uv run calmcards password
</terminal>

## Command reference

| Command | Required inputs | Optional inputs | Output |
| --- | --- | --- | --- |
| `calmcards --help` | none | none | Show top-level help |
| `calmcards --version` | none | none | Show the installed CLI version |
| `init` | none | none | Initialize the local database and owner account |
| `serve` | none | `--host`, `--port`, `--single-user USERNAME` | Run the local web app and API |
| `review` | none | none | Review due cards in a full-screen terminal interface |
| `password` | none | none | Securely reset the owner's password |
| `add` | `--front TEXT`, `--back TEXT` | `--tags TEXT` | New card ID and tag summary |
| `add-image` | `PATH` | none | Markdown that embeds the image in a card |
| `fetch` | `--tag TEXT` | none | Matching cards as Markdown |
| `update` | `--id INTEGER` and at least one changed field | `--front TEXT`, `--back TEXT`, `--tags TEXT` | Updated card ID and tag summary |
| `list-tags` | none | none | Tags with card counts |
| `db create-tables` | none | none | Create any missing database tables |
| `db export` | `DIR` | none | One `.jsonl` file per database table |
| `stt status` | none | none | Show configured speech-to-text provider and local model status |
| `stt pull` | none | none | Download configured local ONNX speech-to-text models |

## Commands

### Review cards

Open the full-screen terminal reviewer from the deployed application directory:

<terminal title="Review over SSH">
ssh -t your-server 'cd /path/to/calmcards &amp;&amp; uv run calmcards review'
</terminal>

To make `ssh flashcards` open the reviewer directly, add a host to
`~/.ssh/config`. Quitting the reviewer closes the connection; plain `ssh` to
the server still gives you a shell.

```
Host flashcards
  HostName your-server
  RequestTTY yes
  RemoteCommand cd ~/calmcards && exec .venv/bin/calmcards review
```

The first screen shows each deck as a card with its due and new totals. Flip
to all cards or one tag, choose 5, 10, 20, or 50 cards, and decide whether to
include new cards. Each
rating is saved immediately, so leaving an unfinished session does not lose
completed work.

| Control | Action |
| --- | --- |
| `←` / `→` | Flip between decks on the first screen, or move between ratings |
| `↑` / `↓` | Flip between decks, or scroll a long card |
| `l` | Cycle the session length (5, 10, 20, 50) |
| `n` | Turn new cards on or off |
| `Enter` | Start the review, or rate Good once the answer shows |
| `Space` | Reveal the answer |
| `1` / `2` / `3` / `4` | Rate Again / Hard / Good / Easy |
| Mouse | Select controls, reveal, and rate |
| `t` | Switch between the Calm and Calm Night card styles |
| `q` / `Escape` | Leave, with confirmation during an active session |

Each screen is drawn as an index card: paper, ink, and a red header line. The
cards are solid background fills, never vertical box-drawing lines, so they
stay clean in terminals with extra line spacing. The default Calm style is a
yellow card that renders on plain 256-color terminals, so it needs no
truecolor support over SSH. Calm Night is
a warmer cream card for terminals with truecolor.

Cards render terminal-safe Markdown, including headings, lists, tables, and
fenced code. Images appear as labeled placeholders, and links are shown without
opening a browser on the server.

### Add a card

Add one flashcard to the local library.

| Input | Required | Description |
| --- | --- | --- |
| `--front TEXT` | yes | Card front text |
| `--back TEXT` | yes | Card back text |
| `--tags TEXT` | no | Comma-separated tags |

<terminal title="Add a card">
calmcards add \
  --front "What is spaced repetition?" \
  --back "A review schedule that expands over time." \
  --tags "learning,memory"
</terminal>

Tags are comma-separated and normalized to lowercase.

### Add an image

Store a PNG, JPEG, WebP or GIF (up to 5 MB) and print the Markdown that embeds it:

| Input | Required | Description |
| --- | --- | --- |
| `PATH` | yes | Image file to store |

<terminal title="Add an image">
calmcards add-image diagram.png
</terminal>

It prints a line like `![](/media/3f2a…)`. Put that in `--front` or `--back`:

<terminal title="Card with an image">
img=$(calmcards add-image diagram.png)
calmcards add --front "Which organelle is this?

$img" --back "Mitochondrion"
</terminal>

Metadata such as EXIF and GPS is stripped, and adding the same file twice
prints the same Markdown.

### Fetch cards by tag

Fetch cards matching one tag and print them as Markdown.

| Input | Required | Description |
| --- | --- | --- |
| `--tag TEXT` | yes | Tag name to filter cards by |

<terminal title="Fetch cards">
calmcards fetch --tag learning
</terminal>

Cards are printed as Markdown blocks, which makes the output easy to save, pipe, or edit.

### Update a card

Update an existing card by numeric ID. At least one of `--front`, `--back`, or `--tags` must be provided.

| Input | Required | Description |
| --- | --- | --- |
| `--id INTEGER` | yes | Card ID to update |
| `--front TEXT` | no | New card front text; omit to keep the current front |
| `--back TEXT` | no | New card back text; omit to keep the current back |
| `--tags TEXT` | no | New comma-separated tags; pass `""` to clear, omit to keep current tags |

<terminal title="Update a card">
calmcards update \
  --id 42 \
  --front "What is spaced repetition good for?" \
  --back "Remembering information with less repeated effort."
</terminal>

Omit fields you want to keep unchanged. To replace all tags, pass a new comma-separated list:

<terminal title="Replace tags">
calmcards update --id 42 --tags "learning,anki"
</terminal>

To clear tags, pass an empty string:

<terminal title="Clear tags">
calmcards update --id 42 --tags ""
</terminal>

### List tags

List every tag attached to your cards.

| Input | Required | Description |
| --- | --- | --- |
| none | no | This command has no command-specific inputs |

<terminal title="List tags">
calmcards list-tags
</terminal>

This prints every tag attached to your cards, plus the number of cards for each tag.

### Maintain the database

The `db` commands work on the SQLite database as a whole.

`db create-tables` creates any tables the database is missing and leaves
existing tables and rows alone. Every deploy runs it, so you rarely need it
yourself.

<terminal title="Create missing tables">
calmcards db create-tables
</terminal>

`db export` writes every table to its own JSON Lines file, one row per line,
into a new or empty directory:

<terminal title="Export the database">
calmcards db export backups/2026-12-07
</terminal>

The tables and columns are read from the database itself, so the export is
everything that is stored: cards with their scheduling state, tags, review
history, practice sessions, your account (password and API key hashes
included) and paired devices. Dates are ISO 8601 strings. Card images are
files rather than rows; the command prints the media folder to copy along
with the export.

### Manage speech-to-text models

When `[stt]` is configured with `provider = "onnx"` in `instance/config.toml` (see [Text mode](/docs/text-mode)), download the configured ONNX models into `instance/models/` and verify their status:

<terminal title="Download and check STT models">
calmcards stt pull
calmcards stt status
</terminal>

### Check the version

Show the installed CLI version.

| Input | Required | Description |
| --- | --- | --- |
| none | no | This command has no inputs |

<terminal title="Version">
calmcards --version
</terminal>

## See also

- [API v1 reference](/docs/api) — use HTTP directly from scripts or integrations.
- [Import / Export](/docs/import-export) — bulk-load or export your library.
