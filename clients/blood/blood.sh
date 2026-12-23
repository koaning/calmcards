#!/bin/sh
# Run a `blood` command inside clients/blood with BLOOD_BIN/BLOOD_CC detected:
#   clients/blood/blood.sh test
#   clients/blood/blood.sh run    (builds and opens the client)
set -eu

CALMCARDS_BLOOD_DIR=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
. "$CALMCARDS_BLOOD_DIR/blood-env.sh"

if [ -z "${BLOOD_BIN:-}" ] || ! command -v "$BLOOD_BIN" >/dev/null 2>&1; then
    echo "CalmCards Blood client: blood was not found (install Blood 0.0.19+ or set BLOOD_BIN)" >&2
    exit 1
fi
if [ -z "${BLOOD_CC:-}" ]; then
    echo "CalmCards Blood client: no Clang 16+ found (install clang or set BLOOD_CC)" >&2
    exit 1
fi

cd "$CALMCARDS_BLOOD_DIR"
if [ "${1:-}" = "run" ]; then
    shift
    "$BLOOD_BIN" build calmcards_blood.main -o "$CALMCARDS_BLOOD_DIR/calmcards-blood"
    exec "$CALMCARDS_BLOOD_DIR/calmcards-blood" "$@"
fi
exec "$BLOOD_BIN" "$@"
