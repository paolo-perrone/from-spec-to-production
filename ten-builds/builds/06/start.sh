#!/usr/bin/env bash
set -euo pipefail

exec .venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"
