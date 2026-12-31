#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8000}"

exec "$SCRIPT_DIR/.venv/bin/uvicorn" app:app --app-dir "$SCRIPT_DIR" --host 127.0.0.1 --port "$PORT"
