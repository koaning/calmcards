# Sourced by run-demo.sh and blood.sh: finds `blood` and a Clang 16+ for it.
#
# BLOOD_BIN: `blood` on PATH, else ~/.blood/bin/blood.
# BLOOD_CC: kept when set; otherwise `clang`, else the newest of clang-19..clang-16.
# On Linux the compiler runs through tools/clang (see that file for why).

CALMCARDS_BLOOD_DIR=${CALMCARDS_BLOOD_DIR:-$(CDPATH= cd -P "$(dirname "$0")" && pwd)}

if [ -z "${BLOOD_BIN:-}" ]; then
    BLOOD_BIN=$(command -v blood 2>/dev/null || true)
    if [ -z "$BLOOD_BIN" ] && [ -x "${HOME:-}/.blood/bin/blood" ]; then
        BLOOD_BIN="$HOME/.blood/bin/blood"
    fi
fi

if [ -z "${BLOOD_CC:-}" ]; then
    for candidate in clang clang-19 clang-18 clang-17 clang-16; do
        if command -v "$candidate" >/dev/null 2>&1; then
            BLOOD_CC=$candidate
            break
        fi
    done
fi

if [ "$(uname -s)" = "Linux" ] && [ -n "${BLOOD_CC:-}" ] && [ "$BLOOD_CC" != "$CALMCARDS_BLOOD_DIR/tools/clang" ]; then
    BLOOD_REAL_CC=$(command -v "$BLOOD_CC" 2>/dev/null || echo "$BLOOD_CC")
    BLOOD_CC="$CALMCARDS_BLOOD_DIR/tools/clang"
    export BLOOD_REAL_CC
fi

if [ -n "${BLOOD_CC:-}" ]; then export BLOOD_CC; fi
