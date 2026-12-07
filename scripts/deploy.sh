#!/usr/bin/env bash
# Deploy CalmCards to the production VM over SSH.
#
# Ships the working tree with rsync, syncs dependencies, backs up the SQLite
# database and snapshots uploaded card images (instance/media), runs
# creates any missing tables while the service is stopped, then restarts the systemd service
# and waits for the health check.
#
# Configuration (environment variables):
#   DEPLOY_HOST        SSH destination, e.g. user@cards.example.com (required)
#   DEPLOY_DIR         App directory on the VM      (default: ~/calmcards)
#   DEPLOY_SERVICE     systemd unit name            (default: calmcards)
#   DEPLOY_HEALTH_URL  Health check URL on the VM   (default: http://127.0.0.1:8080/health)
#
# First deploy on a fresh VM also creates a minimal .env (generating
# SECRET_KEY) and installs/enables the systemd unit from
# scripts/calmcards.service.
set -euo pipefail

DEPLOY_HOST="${DEPLOY_HOST:?set DEPLOY_HOST to the SSH destination of your server, e.g. user@cards.example.com}"
DEPLOY_DIR="${DEPLOY_DIR:-calmcards}"
DEPLOY_SERVICE="${DEPLOY_SERVICE:-calmcards}"
DEPLOY_HEALTH_URL="${DEPLOY_HEALTH_URL:-http://127.0.0.1:8080/health}"

cd "$(dirname "$0")/.." # repo root

echo "==> Rsyncing working tree to $DEPLOY_HOST:$DEPLOY_DIR"
# Never touch instance/ (the live SQLite database and uploaded images in
# instance/media) or .env* on the VM. The exclude keeps rsync from copying a
# local instance/ up; the protect filter guarantees --delete can never remove
# anything under the remote instance/, even if the exclude is edited later.
rsync -az --delete \
  --filter 'protect /instance/' \
  --filter 'protect /instance/**' \
  --exclude '.git/' \
  --exclude '.venv/' \
  --exclude 'instance/' \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude '.pytest_cache/' \
  --exclude '.ruff_cache/' \
  --exclude 'dist/' \
  --exclude 'site/' \
  --exclude 'node_modules/' \
  ./ "$DEPLOY_HOST:$DEPLOY_DIR/"

echo "==> Deploying on $DEPLOY_HOST"
ssh "$DEPLOY_HOST" \
  DEPLOY_DIR="$DEPLOY_DIR" \
  DEPLOY_SERVICE="$DEPLOY_SERVICE" \
  DEPLOY_HEALTH_URL="$DEPLOY_HEALTH_URL" \
  'bash -s' <<'REMOTE'
set -euo pipefail
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
cd "$DEPLOY_DIR"

echo "==> Installing dependencies"
uv sync --frozen --no-dev

# First deploy on a fresh VM: create a minimal .env so the app can boot.
if [ ! -f .env ] && [ ! -f .env.production ]; then
  echo "==> No .env found; creating a minimal one"
  umask 077
  {
    echo "DATABASE_URL=sqlite:///$PWD/instance/prod.db"
    echo "SECRET_KEY=$(openssl rand -hex 32)"
    echo "PREFERRED_URL_SCHEME=https"
    echo "# One reverse proxy (Caddy, nginx, ...) terminates HTTPS in front of the app."
    echo "TRUSTED_PROXY_COUNT=1"
  } > .env
fi

# Install (or update) the systemd unit from the repo template.
unit_tmp="$(mktemp)"
sed -e "s|{{DEPLOY_USER}}|$(id -un)|g" -e "s|{{DEPLOY_DIR}}|$PWD|g" \
  scripts/calmcards.service > "$unit_tmp"
if ! sudo cmp -s "$unit_tmp" "/etc/systemd/system/$DEPLOY_SERVICE.service"; then
  echo "==> Installing systemd unit $DEPLOY_SERVICE"
  sudo cp "$unit_tmp" "/etc/systemd/system/$DEPLOY_SERVICE.service"
  sudo systemctl daemon-reload
  sudo systemctl enable "$DEPLOY_SERVICE" > /dev/null
fi
rm -f "$unit_tmp"

# Stop the service before touching the database: the backup copy is
# guaranteed consistent and table creation can't hit a locked database.
echo "==> Stopping $DEPLOY_SERVICE"
sudo systemctl stop "$DEPLOY_SERVICE"

if compgen -G "instance/*.db" > /dev/null; then
  backup_dir="instance/backups/$(date +%Y%m%d-%H%M%S)"
  echo "==> Backing up SQLite database to $backup_dir"
  mkdir -p "$backup_dir"
  cp instance/*.db* "$backup_dir/"
fi

# Uploaded card images are content-addressed and never modified in place
# (new files appear via atomic rename), so a hard-link snapshot is a complete,
# nearly free backup: it survives deletion of the live files.
if [ -d instance/media ]; then
  backup_dir="${backup_dir:-instance/backups/$(date +%Y%m%d-%H%M%S)}"
  echo "==> Snapshotting instance/media to $backup_dir/media"
  mkdir -p "$backup_dir"
  cp -al instance/media "$backup_dir/media"
fi

echo "==> Creating any missing database tables"
if [ -f .env ]; then
  set -a; . ./.env; set +a
elif [ -f .env.production ]; then
  set -a; . ./.env.production; set +a
fi
.venv/bin/calmcards db create-tables

echo "==> Starting $DEPLOY_SERVICE"
sudo systemctl start "$DEPLOY_SERVICE"

echo "==> Checking health at $DEPLOY_HEALTH_URL"
for attempt in $(seq 1 10); do
  if curl --fail --silent --connect-timeout 1 "$DEPLOY_HEALTH_URL" > /dev/null 2>&1; then
    echo "==> Deploy OK"
    exit 0
  fi
  echo "    Waiting for service to become healthy ($attempt/10)"
  sleep 2
done

echo "ERROR: health check failed; service status:" >&2
sudo systemctl status "$DEPLOY_SERVICE" --no-pager >&2 || true
exit 1
REMOTE
