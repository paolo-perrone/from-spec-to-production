The service is ready to deploy.

### What Was Built
- **[app.py](file:///Users/you/answer-service/app.py)**: FastAPI service using `google.genai.Client` (`aio.models.generate_content` and `aio.models.generate_content_stream`) with:
  - `POST /ask`: returns `{"answer": "..."}` or SSE `data: {"text": "..."}` chunks followed by `data: [DONE]` when `"stream": true`.
  - **2-second hedged fallback**: queries `FIRST_MODEL`, and if it fails/blocks or does not respond within 2 seconds, queries `SECOND_MODEL` while letting `FIRST_MODEL` keep running and using whichever answers first.
  - **TTL cache** (`CACHE_SECONDS`, default `3600`): caches complete answers (including answers from `SECOND_MODEL`) and skips caching cut-off (`MAX_TOKENS` / non-`STOP`) or blocked responses.
  - **Cost accounting & JSONL logging**: tracks `total_cost_usd` on `GET /stats` and writes one JSON line per request with `cost_usd` to `LOG_FILE`, including hedged slow-model calls, blocked-model calls, and requests where the caller disconnects before the first words.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: executable script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"` (validated with `bash -n start.sh`).
- **[tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py)**: pytest suite using FastAPI's `TestClient` and `httpx.ASGITransport` with a fake `google-genai` client (no network or API key used).

### Verification
Ran `.venv/bin/python -m pytest -v`: **10 passed in 1.06s**.
