---
title: Self-hosting
blurb: Run CalmCards on your own Linux server, behind HTTPS.
---

# Self-hosting

CalmCards is a personal, single-owner app: one Linux server, one SQLite file, no external services (unless you switch on the optional [text mode](/docs/text-mode)). This page is meant to be followable by you or by a coding agent you point at it.

## Try it first

The quickest way to run CalmCards, on your laptop or on a server:

```bash
git clone https://github.com/koaning/calmcards.git && cd calmcards
uv run calmcards init    # create the database and your account
uv run calmcards serve   # http://127.0.0.1:5000
```

`calmcards serve` uses Flask's development server. It is fine for trying things out, or on a private network (`--host 0.0.0.0`). For an install that stays up, follow the rest of this page: it runs the app with Gunicorn under systemd, behind an HTTPS reverse proxy.

## What you need

- A Linux server with systemd, `sudo`, `rsync`, `curl`, `openssl` and [uv](https://docs.astral.sh/uv/) (installed for your user, e.g. in `~/.local/bin`), reachable over SSH.
- A domain name pointing at it, and a reverse proxy that terminates HTTPS. HTTPS is required: session cookies are `Secure`, so logging in over plain HTTP does not work.
- `make`, `uv`, `rsync` and `ssh` on the machine you deploy from, plus a clone of the repository.

## 1. Put a reverse proxy in front

The app listens on `127.0.0.1:8080`. With [Caddy](https://caddyserver.com), which fetches certificates automatically, the whole config is:

```caddyfile
cards.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

nginx, Traefik and similar work just as well.

## 2. Deploy

From your local checkout, tell `make deploy` which server to ship to:

```bash
DEPLOY_HOST=user@cards.example.com make deploy
```

`DEPLOY_HOST` is the SSH destination of your server; there is no default. The command:

1. Copies the working tree to `~/calmcards` on the server (rsync over SSH), never touching `instance/` or `.env`.
2. Installs dependencies with `uv sync`.
3. On the first run, writes a minimal `~/calmcards/.env` with a generated `SECRET_KEY` and installs the `calmcards` systemd service.
4. Stops the service, backs up the database and uploaded images into `instance/backups/<timestamp>/`, creates any missing tables, starts the service again and waits for the health check.

Re-run the same command to update. Other settings (`DEPLOY_DIR`, `DEPLOY_SERVICE`, `DEPLOY_HEALTH_URL`) are listed at the top of `scripts/deploy.sh`.

## 3. Create your account

On the server, from the app directory:

```bash
ssh -t user@cards.example.com 'cd ~/calmcards && uv run calmcards init'
```

You are prompted for a username and a password; neither ends up in your shell history. There is no public sign-up. Reset the password later with `uv run calmcards password`.

## Configuration

Settings live in `~/calmcards/.env` on the server. Restart the service after changing them:

```bash
sudo systemctl restart calmcards
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | generated on first deploy | Signs sessions. Required. |
| `DATABASE_URL` | `instance/prod.db`, written on first deploy | The SQLite file. Required: without it the app falls back to an in-memory database. |
| `TRUSTED_PROXY_COUNT` | `1` from first deploy, else `0` | How many reverse proxies to trust for the client IP, scheme and host (`X-Forwarded-*`). Must match reality: `0` when clients reach the app directly, or they can spoof their IP past rate limits. |
| `CALMCARDS_BIND` | `127.0.0.1:8080` | Where Gunicorn listens. Use `0.0.0.0:8080` only when the proxy runs on another machine. |
| `PUBLIC_BASE_URL` | derived from requests | Origin used in device pairing links, e.g. `https://cards.example.com`. Only needed if the derived URL is wrong. |
| `MEDIA_ROOT` | `instance/media` | Where uploaded card images are stored. |
| `CALMCARDS_CONFIG` | `instance/config.toml` | Optional TOML file for structured settings such as `[judge]`, `[stt]` (voice answers) and per-tag `[stt.tags.<tag>]` overrides. |
| `JUDGE_API_KEY` | unset | Optional. Turns on [text mode](/docs/text-mode): typed or spoken answers checked by the JEV judge model. See that page for `JUDGE_MODEL`, `instance/config.toml` and speech-to-text setup. |

When the proxy lives outside the server (for example a hosting provider's HTTPS proxy that forwards to the VM's port 8080), set `CALMCARDS_BIND=0.0.0.0:8080`, keep `TRUSTED_PROXY_COUNT=1`, and make sure port 8080 is not reachable from the internet any other way.

## Backups

Everything lives in `instance/`: the SQLite database and `instance/media/` with your card images. Every deploy snapshots both into `instance/backups/<timestamp>/` (images as hard links, so it costs almost no space). For a copy off the server, export your library as JSON; see [Import / Export](/docs/import-export).
