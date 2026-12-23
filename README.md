# CalmCards

A spaced repetition flashcard application built with Flask.

Review in the browser, over SSH (`calmcards review`), on a
[handheld](#handheld-client), or in the experimental native
[desktop app](#desktop-app-experimental) for macOS, Windows and Linux.

## Local Development

The `Makefile` takes care of local development setup. See `AGENTS.md` for development guidelines.

```bash
# Install dependencies
make install

# Run local development server (SQLite database)
make serve-local

# Run tests
make test
```

## Self-hosting

CalmCards is a personal, single-owner app: one Linux server, one SQLite file,
no external services (the optional text mode below is the one exception, and
it is off unless you configure it). Everything below is meant to be followable by you or by
a coding agent you point at this repository.

### What you need

- A Linux server with systemd, `sudo`, `rsync`, `curl`, `openssl` and
  [uv](https://docs.astral.sh/uv/) (installed for the deploy user, e.g. in
  `~/.local/bin`), reachable over SSH.
- A domain name pointing at it, and a reverse proxy that terminates HTTPS.
  HTTPS is required: production session cookies are `Secure`, so logging in
  over plain HTTP does not work.
- `uv`, `rsync` and `ssh` on the machine you deploy from.

### 1. Put a reverse proxy in front

The app listens on `127.0.0.1:8080`. With [Caddy](https://caddyserver.com),
which fetches certificates automatically, the whole config is:

```caddyfile
cards.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

nginx, Traefik and similar work just as well.

### 2. Deploy

```bash
DEPLOY_HOST=user@cards.example.com make deploy
```

This ships the working tree to `~/calmcards` on the server over SSH (rsync),
installs dependencies, backs up the SQLite database and uploaded images,
creates any missing tables with the service stopped, then restarts the systemd service
and waits for the health check. The first run also installs the unit from
`scripts/calmcards.service` and writes a minimal `~/calmcards/.env` with a
generated `SECRET_KEY`. Re-run the same command to update.

Other knobs (`DEPLOY_DIR`, `DEPLOY_SERVICE`, `DEPLOY_HEALTH_URL`) are listed
at the top of `scripts/deploy.sh`.

### 3. Create your account

On the server, from the app directory:

```bash
cd ~/calmcards && uv run calmcards init
```

You will be prompted for a username and twice for a password. Neither secret is
displayed nor passed on the command line. The command creates the database
tables, then creates your account. Reset its password with
`uv run calmcards password`. There is no public registration flow.

### Configuration

Settings live in `~/calmcards/.env` on the server; restart the service
(`sudo systemctl restart calmcards`) after changing them.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | generated on first deploy | Signs sessions. Required. |
| `DATABASE_URL` | `instance/prod.db`, written on first deploy | SQLite file (SQLite is the only backend). Required: without it the app falls back to an in-memory database. |
| `TRUSTED_PROXY_COUNT` | `1` from first deploy, else `0` | How many reverse proxies to trust for the client IP, scheme and host (`X-Forwarded-*`). Must match reality: `0` when clients can reach the app directly, or they can spoof their IP past rate limits. |
| `CALMCARDS_BIND` | `127.0.0.1:8080` | Where gunicorn listens. Use `0.0.0.0:8080` only when the proxy runs on another machine. |
| `PUBLIC_BASE_URL` | derived from requests | Origin used in device pairing links, e.g. `https://cards.example.com`. Only needed if the derived URL is wrong. |
| `MEDIA_ROOT` | `instance/media` | Where uploaded card images are stored. |
| `JUDGE_API_KEY` | unset | Optional. Turns on text mode (see below). |

When the proxy lives outside the server (for example a hosting provider's
HTTPS proxy that forwards to the VM's port 8080), set
`CALMCARDS_BIND=0.0.0.0:8080` and keep `TRUSTED_PROXY_COUNT=1`, and make
sure port 8080 is not reachable from the internet any other way.

## Text mode (optional)

Instead of flipping a card and grading yourself, you can type the answer and let
a judge model check it: tick **Type your answers** on the practice page. The
judge is [JEV](https://arxiv.org/abs/2609.26550) from TypeSafe, a cheap,
decision-only model (a verdict plus its probability, no rationale). The
verdict grades the card: correct counts as Good and moves on by itself, wrong
shows the real answer and counts as Again (an "I was right" button, or `R`,
overrides the judge).

This is the only feature that calls an external service, so it is off by
default and the checkbox only appears once it is configured. Add to `.env`:

```bash
JUDGE_API_KEY=...            # your TypeSafe API key; text mode is hidden without it
JUDGE_MODEL=jev-1.14.0       # optional; pin a version
JUDGE_BASE_URL=https://api.typesafe.ai   # optional
JUDGE_TIMEOUT=5              # optional, seconds
```

`JUDGE_PROVIDER=fake` swaps in an offline string-matching judge for local demos
(no key needed). Every verdict, and the grade you gave afterwards, is appended
to `instance/judge_log.jsonl` on the server (never sent anywhere), so you can
measure how often you agree with the judge. See `docs/resources/text-mode.md`
for the log format.

## Card images

Drop a PNG, JPEG, WebP or GIF (up to 5 MB) onto the Front or Back field of
any card editor. CalmCards strips its metadata, stores it under
`instance/media/` (override with `MEDIA_ROOT`), and inserts
`![](/media/<sha256>)` into the card. Images are private to their owner.
`make deploy` never deletes `instance/` and snapshots `instance/media` into
the same `instance/backups/<timestamp>/` directory as the database backup
(hard links, so it costs almost no space).

## CalmCards CLI

Full CLI docs live at `/docs/cli`. Run the CLI from the deployed app
directory; it reads the local SQLite database directly and needs no API key:

```bash
uv run calmcards serve
uv run calmcards serve --single-user alice --host 0.0.0.0  # no login, private networks (e.g. a tailnet) only
uv run calmcards review
uv run calmcards add --front "Question" --back "Answer" --tags "python"
uv run calmcards fetch --tag "python"
uv run calmcards update --id 42 --front "Better question"
uv run calmcards list-tags
uv run calmcards password
```

`calmcards review` opens a full-screen terminal reviewer against the local
SQLite library. It is designed to run in the deployed checkout over SSH and
does not need an API key. Flip between decks with the arrow keys, cycle the
session length with `l`, reveal with Space, then rate with 1–4. Every screen is drawn
as a yellow index card that renders on plain 256-color terminals, so it looks
right over SSH without truecolor; press `t` for the warmer truecolor Calm Night card.

## Handheld client

The LÖVE game in [`clients/love2d`](clients/love2d) reviews cards on a
handheld (PortMaster on MustardOS) or a desktop. It talks HTTPS to your
server and queues ratings locally while Wi-Fi is unavailable. See the
[client guide](clients/love2d/README.md) for details and controls.

Setup happens on the device: on first start it shows a QR code and PIN; scan
it with a phone on the same Wi-Fi, enter your server URL, and the game
restarts into QR pairing (scan, log in, approve). Change it later under
**Settings → Change server**.

To install the port, copy `CalmCards.sh` and `lovegame/` onto the device's SD
card as described in the [client guide](clients/love2d/README.md#install-or-update).

With `CALMCARDS_URL=https://cards.example.com` in the gitignored `.env` (see
`.env.example`), `make love` runs the desktop client against your server.

A self-contained demo with three sample cards needs no server at all:

```bash
make love-demo
```

## Desktop app (experimental)

Besides the web app, CalmCards has a native desktop app for reviewing:
[`clients/blood`](clients/blood), written in
[Blood](https://github.com/anomalyco/blood). Pick a tag, flip cards (with
**bold** text and card images), rate them and flag them, all from the keyboard.
It needs Blood 0.0.19+ and Clang 16+.

```bash
make blood         # first start asks for your server URL and API key
make blood-demo    # or try it against sample cards, no server needed
```

The first start shows a small settings screen: enter your server URL and an API
key from your profile page, press Enter, and the app remembers them; press `S`
later to change them. Blood's TLS is pre-alpha and unaudited, so don't rely on
it for production HTTPS. See the [desktop app guide](clients/blood/README.md)
for platform requirements, keys and where settings are stored.
