#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

exec "$DIR/.venv/bin/uvicorn" app:app --host 127.0.0.1 --port "${PORT:-8000}"
