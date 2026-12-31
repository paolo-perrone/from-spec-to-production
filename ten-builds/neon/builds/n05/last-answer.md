The service is built, tested, and ready to deploy.

### What was created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`, reading `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` automatically):
  - `POST /ask`: returns `{"answer": "..."}` by default, or streams SSE (`data: {"text": "..."}\n\n` per chunk followed by `data: [DONE]\n\n`) when `"stream": true`.
  - Hedged model calls (`hedged_race`): queries `FIRST_MODEL` first; if it fails or hasn't responded after 2 seconds, starts `SECOND_MODEL` while keeping `FIRST_MODEL` running and uses whichever responds first (for both non-streaming and streaming).
  - In-memory TTL cache (`AnswerCache`): caches answers for `CACHE_SECONDS` (default `3600`), shared across streaming and non-streaming requests.
  - Cost tracking & logging (`CostTracker`): calculates `cost_usd` from token usage and `FIRST_PRICE_IN`/`FIRST_PRICE_OUT` or `SECOND_PRICE_IN`/`SECOND_PRICE_OUT`, appends one JSON line per request to `LOG_FILE` (with `cost_usd: 0.0` on cache hits), and exposes `GET /stats` returning `{"total_cost_usd": ...}`.
- [start.sh](file:///Users/you/answer-service/start.sh): executable script starting `.venv/bin/uvicorn app:app` on `127.0.0.1:${PORT}`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py) and [pytest.ini](file:///Users/you/answer-service/pytest.ini): 14 tests using FastAPI's `TestClient` covering non-streaming, SSE streaming, real `google.genai.types` responses, failure fallback, 2-second hedging (both models winning), caching & expiry, cost calculation, JSONL logging, `/stats`, env config, and `start.sh`.

### Verification
- `bash -n start.sh`: passed
- `.venv/bin/python -c "import app; assert app.app is not None"`: passed
- `.venv/bin/pytest -v`: **14 passed** in 0.93s
