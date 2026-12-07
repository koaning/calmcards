#!/bin/sh
# Regenerate the Geyser store art in clients/love2d/screenshots/:
#   cover.png     the square cartridge cover (rendered by coverart/main.lua)
#   question.png  answer.png  tags.png  pair.png
#                 640x480 captures of the game against the demo server, used
#                 as the store page's rotating backdrops.
# Runs headless through xvfb-run when there is no display.

set -eu

CLIENT_DIR=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
OUT_DIR="$CLIENT_DIR/screenshots"
DEMO_PORT=${DEMO_PORT:-18085}
PAIR_PORT=${PAIR_PORT:-18086}
PYTHON_BIN=${PYTHON_BIN:-python3}
LOVE_BIN=${LOVE_BIN:-love}

if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
    LOVE_BIN="xvfb-run -a $LOVE_BIN"
fi

WORK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/calmcards-shots.XXXXXX")
PIDS=

cleanup() {
    for pid in $PIDS; do kill "$pid" 2>/dev/null || true; done
    rm -rf "$WORK_DIR"
}
trap cleanup 0
trap 'exit 130' HUP INT TERM

start_server() {
    port=$1
    shift
    "$PYTHON_BIN" "$CLIENT_DIR/demo_server.py" --port "$port" "$@" > "$WORK_DIR/server-$port.log" 2>&1 &
    PIDS="$PIDS $!"
    attempt=0
    until curl --fail --silent --max-time 1 "http://127.0.0.1:$port/health" >/dev/null 2>&1; do
        attempt=$((attempt + 1))
        if [ "$attempt" -ge 30 ]; then
            echo "screenshots: demo server on port $port did not start" >&2
            cat "$WORK_DIR/server-$port.log" >&2
            exit 1
        fi
        sleep 0.2
    done
}

# shot NAME MODE [VAR=value ...]: capture the game once it reaches MODE.
shot() {
    name=$1
    mode=$2
    shift 2
    save_dir=$(mktemp -d "$WORK_DIR/save.XXXXXX")
    rm -f "$OUT_DIR/$name.png"
    # shellcheck disable=SC2086  # LOVE_BIN may be "xvfb-run -a love"
    env XDG_DATA_HOME="$save_dir" CALMCARDS_SCREENSHOT="$OUT_DIR/$name.png" \
        CALMCARDS_SCREENSHOT_MODE="$mode" CALMCARDS_SCREENSHOT_AFTER=1.5 "$@" \
        timeout 30 $LOVE_BIN "$CLIENT_DIR/lovegame" >/dev/null 2>&1 || true
    [ -s "$OUT_DIR/$name.png" ] || { echo "screenshots: no $name.png" >&2; exit 1; }
    echo "wrote $OUT_DIR/$name.png"
}

mkdir -p "$OUT_DIR"
# shellcheck disable=SC2086
$LOVE_BIN "$CLIENT_DIR/coverart" "$OUT_DIR/cover.png" 512 2>/dev/null | grep wrote

start_server "$DEMO_PORT"
start_server "$PAIR_PORT" --pairing --pair-outcome manual
DEMO_URL="http://127.0.0.1:$DEMO_PORT"

shot tags tag_select CALMCARDS_DEMO_URL="$DEMO_URL"
shot question front CALMCARDS_DEMO_URL="$DEMO_URL" CALMCARDS_AUTO_START=1
shot answer back CALMCARDS_DEMO_URL="$DEMO_URL" CALMCARDS_AUTO_START=1 CALMCARDS_AUTO_REVEAL=1
shot pair waiting CALMCARDS_URL="http://127.0.0.1:$PAIR_PORT" CALMCARDS_API_KEY=
