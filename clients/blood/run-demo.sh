#!/bin/sh
# Run the Blood desktop client against a disposable local demo API
# (clients/love2d/demo_server.py, the same sample cards as `make love-demo`).
#
# DEMO_PORT defaults to 18082 so it can run next to `make love-demo` (18081).
# BLOOD_BIN and BLOOD_CC are detected when unset; see blood-env.sh.

set -eu

CALMCARDS_BLOOD_DIR=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
DEMO_SERVER="$CALMCARDS_BLOOD_DIR/../love2d/demo_server.py"
DEMO_PORT=${DEMO_PORT:-18082}
PYTHON_BIN=${PYTHON_BIN:-python3}
DEMO_LOG="${TMPDIR:-/tmp}/calmcards-blood-demo.$$.log"

. "$CALMCARDS_BLOOD_DIR/blood-env.sh"

command -v "$PYTHON_BIN" >/dev/null 2>&1 || {
    echo "CalmCards demo: Python was not found: $PYTHON_BIN" >&2
    exit 1
}
if [ -z "${BLOOD_BIN:-}" ] || ! command -v "$BLOOD_BIN" >/dev/null 2>&1; then
    echo "CalmCards demo: Blood was not found: ${BLOOD_BIN:-blood} (install Blood 0.0.19+ or set BLOOD_BIN)" >&2
    exit 1
fi
if [ -z "${BLOOD_CC:-}" ]; then
    echo "CalmCards demo: no Clang 16+ found (install clang or set BLOOD_CC)" >&2
    exit 1
fi

"$PYTHON_BIN" "$DEMO_SERVER" --port "$DEMO_PORT" > "$DEMO_LOG" 2>&1 &
DEMO_PID=$!

cleanup() {
    kill "$DEMO_PID" 2>/dev/null || true
    wait "$DEMO_PID" 2>/dev/null || true
    rm -f "$DEMO_LOG"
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

cd "$CALMCARDS_BLOOD_DIR"
"$BLOOD_BIN" build calmcards_blood.main -o "$CALMCARDS_BLOOD_DIR/calmcards-blood"
CALMCARDS_DEMO_URL="http://127.0.0.1:${DEMO_PORT}" "$CALMCARDS_BLOOD_DIR/calmcards-blood"
