#!/usr/bin/env bash
set -euo pipefail

# Allow the Make target to override the runtime file locations, but default
# to the paths used by the JS test harness.
pidfile="${1:-tests/js/.pidfile}"
portfile="${2:-tests/js/.portfile}"

# Nothing to stop if the server never wrote a pidfile.
if [[ ! -f "$pidfile" ]]; then
  exit 0
fi

pid="$(cat "$pidfile")"

# If the pidfile is empty, clean up the runtime files and return without error.
if [[ -z "$pid" ]]; then
  rm -f "$pidfile" "$portfile"
  exit 0
fi

# If the process is already gone, just remove the stale bookkeeping files.
if ! kill -0 "$pid" 2>/dev/null; then
  rm -f "$pidfile" "$portfile"
  exit 0
fi

# Ask the Flask test server to shut down cleanly so it can remove its temp DB
# and runtime files on the way out.
kill -TERM "$pid" 2>/dev/null || true

# Give the process up to 5 seconds to exit before escalating.
for _ in {1..50}; do
  if ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$pidfile" "$portfile"
    exit 0
  fi
  sleep 0.1
done

# Last resort: force-kill a stuck server and remove any leftover runtime files.
kill -KILL "$pid" 2>/dev/null || true
rm -f "$pidfile" "$portfile"
