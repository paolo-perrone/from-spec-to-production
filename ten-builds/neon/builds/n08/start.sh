#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$DIR/.venv/bin/uvicorn" app:app --host 127.0.0.1 --port "${PORT:-8000}" --app-dir "$DIR"
