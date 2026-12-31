The service is ready to deploy.

### What Was Built
- **[app.py](file:///Users/you/answer-service/app.py)**: FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`).
  - `POST /ask`: accepts `{"question": "...", "stream": false}`. Returns `{"answer": "..."}` or streams SSE `data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n` when `"stream": true`.
  - **Hedging & fallback**: calls `FIRST_MODEL` first; if it fails, blocks, or produces nothing within 2 seconds, launches `SECOND_MODEL` while keeping `FIRST_MODEL` running, returning whichever answers first.
  - **Caching**: caches complete (`FinishReason.STOP`) answers from either model for `CACHE_SECONDS` (default `3600`). Cut-off answers (e.g. `MAX_TOKENS`) are never cached, and concurrent requests hitting an expired cache entry both receive answers safely.
  - **Cost & logging**: computes `cost_usd` from `usage_metadata` and `FIRST_PRICE_IN`/`OUT` and `SECOND_PRICE_IN`/`OUT` (per million tokens), updates the running `total_cost_usd` exposed by `GET /stats`, and appends one JSON line per request to `LOG_FILE` (including both models' costs when hedged, blocked responses with usage, and requests where the caller disconnects before the first words).
- **[start.sh](file:///Users/you/answer-service/start.sh)**: executable script starting `.venv/bin/uvicorn app:app` on `127.0.0.1` and `${PORT:-8000}`.
- **[tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py)** & **[pytest.ini](file:///Users/you/answer-service/pytest.ini)**: `TestClient`-based test suite with mocked `google-genai` async models.

### Verification
Ran `.venv/bin/pytest -v` — all 9 tests in [test_app.py](file:///Users/you/answer-service/tests/test_app.py) passed.
