#!/usr/bin/env bash
# Start CCode web UI + local lab target.
# Usage: ./scripts/start.sh [web_port]
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${CCODE_PYTHON:-${CYBERFOX_PYTHON:-$ROOT/.venv/bin/python}}"
WEB_PORT="${1:-8765}"
if [ ! -x "$PY" ]; then
  echo "Python environment missing. Run 'uv sync --locked' in $ROOT first." >&2
  exit 1
fi

pids=()
cleanup() {
  trap - INT TERM EXIT
  echo ""
  echo "Shutting down... (${pids[*]})"
  for p in "${pids[@]}"; do kill "$p" 2>/dev/null; done
  wait "${pids[@]}" 2>/dev/null
  echo "Stopped."
  exit 0
}
trap cleanup INT TERM EXIT

echo "Starting lab target  -> http://127.0.0.1:8080"
( cd "$ROOT" && exec "$PY" lab/target.py ) &
pids+=($!)

echo "Starting CCode    -> http://127.0.0.1:${WEB_PORT}"
( cd "$ROOT" && exec env PYTHONPATH=src "$PY" -m ccode.web --port "$WEB_PORT" ) &
pids+=($!)

# Wait for the web port to accept connections.
for _ in $(seq 1 40); do
  if curl -s -o /dev/null "http://127.0.0.1:${WEB_PORT}/"; then
    echo ""
    echo "Ready: http://127.0.0.1:${WEB_PORT}"
    break
  fi
  sleep 0.5
done

wait
