The answer service is built and ready to deploy.

### Created Files
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `generate_content_stream`).
  - `POST /ask`: accepts `{"question": "..."}` (and optional `"stream": true`), returning `{"answer": "..."}` or SSE `data: {"text": "..."}\n\n` chunks followed by `data: [DONE]\n\n`.
  - Hedging: calls `FIRST_MODEL` first; if it fails, blocks, or takes longer than 2 seconds, starts `SECOND_MODEL` in parallel while letting the first continue, returning whichever answers first.
  - Caching: caches complete answers (excluding cut-off `MAX_TOKENS` and blocked responses) for `CACHE_SECONDS` (default `3600`), including answers served by `SECOND_MODEL`, and handles concurrent requests on expired entries safely.
  - Cost & Logging: computes per-call USD costs from `usage_metadata` and `FIRST_PRICE_IN`/`OUT` & `SECOND_PRICE_IN`/`OUT` (including slower hedged calls, blocked calls, and disconnected callers), adds them to the running total exposed by `GET /stats` (`{"total_cost_usd": ...}`), and appends one JSON line with `cost_usd` per request to `LOG_FILE`.
- [start.sh](file:///Users/you/answer-service/start.sh): executable launcher running `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [pyproject.toml](file:///Users/you/answer-service/pyproject.toml): configures pytest `pythonpath`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py): 12 unit/integration tests using mocked Gemini clients, FastAPI `TestClient`, and `httpx.AsyncClient`.

### Verification
- `.venv/bin/pytest -v`: **12 passed in 1.26s**
- `bash -n start.sh`: exited with code 0
