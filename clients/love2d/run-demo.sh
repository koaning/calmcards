#!/bin/sh
# Run the LÖVE client against a disposable local demo API.
#
# DEMO_PAIR=1 starts without an API key so the client walks through QR
# pairing; the fake server approves after a few polls. DEMO_PAIR_ARGS passes
# extra demo_server.py flags, e.g. "--pair-outcome deny" or "--pair-outcome
# manual" (approve with: curl http://127.0.0.1:18081/pair/approve).
# The paired key lives in a temporary save directory removed on exit.

set -eu

CLIENT_DIR=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
DEMO_PORT=${DEMO_PORT:-18081}
PYTHON_BIN=${PYTHON_BIN:-python3}
LOVE_BIN=${LOVE_BIN:-love}
DEMO_LOG="${TMPDIR:-/tmp}/calmcards-love-demo.$$.log"
DEMO_PAIR=${DEMO_PAIR:-}
DEMO_PAIR_ARGS=${DEMO_PAIR_ARGS:-}
DEMO_SAVE_DIR=

command -v "$PYTHON_BIN" >/dev/null 2>&1 || {
    echo "CalmCards demo: Python was not found: $PYTHON_BIN" >&2
    exit 1
}
command -v "$LOVE_BIN" >/dev/null 2>&1 || {
    echo "CalmCards demo: LÖVE was not found: $LOVE_BIN" >&2
    exit 1
}

if [ -n "$DEMO_PAIR" ]; then
    DEMO_SAVE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/calmcards-love-pair.XXXXXX")
    # shellcheck disable=SC2086  # DEMO_PAIR_ARGS is a list of flags
    "$PYTHON_BIN" "$CLIENT_DIR/demo_server.py" --port "$DEMO_PORT" --pairing $DEMO_PAIR_ARGS > "$DEMO_LOG" 2>&1 &
else
    "$PYTHON_BIN" "$CLIENT_DIR/demo_server.py" --port "$DEMO_PORT" > "$DEMO_LOG" 2>&1 &
fi
DEMO_PID=$!

cleanup() {
    kill "$DEMO_PID" 2>/dev/null || true
    wait "$DEMO_PID" 2>/dev/null || true
    rm -f "$DEMO_LOG"
    if [ -n "$DEMO_SAVE_DIR" ]; then rm -rf "$DEMO_SAVE_DIR"; fi
}
trap cleanup 0
trap 'exit 130' HUP INT TERM

attempt=0
ready=0
while [ "$attempt" -lt 20 ]; do
    if curl --fail --silent --max-time 1 "http://127.0.0.1:${DEMO_PORT}/health" >/dev/null 2>&1; then
        ready=1
        break
    fi
    kill -0 "$DEMO_PID" 2>/dev/null || {
        cat "$DEMO_LOG" >&2
        exit 1
    }
    attempt=$((attempt + 1))
    sleep 0.1
done

if [ "$ready" -ne 1 ]; then
    echo "CalmCards demo: local API did not become ready" >&2
    cat "$DEMO_LOG" >&2
    exit 1
fi

if [ -n "$DEMO_PAIR" ]; then
    XDG_DATA_HOME="$DEMO_SAVE_DIR" CALMCARDS_URL="http://127.0.0.1:${DEMO_PORT}" \
        CALMCARDS_API_KEY= "$LOVE_BIN" "$CLIENT_DIR/lovegame"
else
    CALMCARDS_DEMO_URL="http://127.0.0.1:${DEMO_PORT}" "$LOVE_BIN" "$CLIENT_DIR/lovegame"
fi
