#!/usr/bin/env bash
set -euo pipefail

pidfile="${1:-tests/js/.pidfile}"
portfile="${2:-tests/js/.portfile}"

# Start the standalone Flask server in the background using the project's
# managed Python environment.
uv run python tests/js/server.py --pidfile "$pidfile" --portfile "$portfile" &

# Always tear the server down, even if the Deno test run fails or the user
# interrupts the command.
trap 'bash tests/js/stop-server.sh "$pidfile" "$portfile"' EXIT INT TERM

# Wait until the server publishes its chosen port before starting the tests.
until [[ -f "$portfile" ]]; do
  sleep 0.1
done

# Point the Deno tests at the live Flask server. `uvx deno` avoids requiring
# a separately installed global Deno binary.
TEST_BASE_URL="http://127.0.0.1:$(cat "$portfile")" uvx deno task test
