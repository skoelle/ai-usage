#!/usr/bin/env bash
# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.
#
# Start the API/web dashboard locally for development.
#   ./start-dev.sh              -> http://<HOST>:8091 (default HOST=0.0.0.0)
#   HOST=127.0.0.1 ./start-dev.sh -> loopback only
#   ./start-dev.sh --reload     -> extra args are passed to uvicorn
set -euo pipefail

cd "$(dirname "$0")"
PORT="${PORT:-8091}"
HOST="${HOST:-0.0.0.0}"

if [ ! -x .venv/bin/python ]; then
  echo "==> creating .venv"
  python3 -m venv .venv
fi

if [ ! -x .venv/bin/uvicorn ]; then
  echo "==> installing dependencies (.[dev])"
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -e ".[dev]"
fi

if [ ! -f .env ]; then
  echo "==> no .env found - copying .env.example"
  cp .env.example .env
  echo "    edit .env (provider keys), then run this script again"
  exit 1
fi

# Load .env without executing it as shell code.
eval "$(.venv/bin/python - <<'PY'
from pathlib import Path
import shlex

for raw in Path(".env").read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, _, value = line.partition("=")
    key = key.strip()
    if key.isidentifier():
        print(f"export {key}={shlex.quote(value.strip())}")
PY
)"

LOCAL_HOST="${HOST}"
if [ "${HOST}" = "0.0.0.0" ] || [ "${HOST}" = "::" ]; then
  LOCAL_HOST="127.0.0.1"
fi

echo "==> UI:      http://${LOCAL_HOST}:${PORT}/"
echo "==> usage:   curl http://${LOCAL_HOST}:${PORT}/api/usage"
echo "==> health:  curl http://${LOCAL_HOST}:${PORT}/api/health"
echo "==> starting on ${HOST}:${PORT} (Ctrl-C to stop)"

exec .venv/bin/uvicorn app.main:app_factory --factory \
  --host "${HOST}" --port "${PORT}" "$@"
