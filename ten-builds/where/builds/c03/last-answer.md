The service is ready to deploy.

### Implemented Files
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`generate_content` and `generate_content_stream`) with:
  - `POST /ask` returning `{"answer": "..."}` or streaming SSE (`data: {"text": "..."}\n\n` then `data: [DONE]\n\n`) when `"stream": true`.
  - Hedged fallback: queries `FIRST_MODEL`, and if it fails/blocks or does not respond within 2 seconds, queries `SECOND_MODEL` while letting the first model finish, returning whichever answers first.
  - Thread-safe TTL caching (`CACHE_SECONDS`, defaulting to `3600`), including answers from `SECOND_MODEL`, while never caching cut-off (`MAX_TOKENS` / non-`STOP`) or failed responses.
  - Per-request JSONL cost logging to `LOG_FILE` (with `cost_usd`) and `GET /stats` returning `{"total_cost_usd": ...}`, including costs from hedged/losing/blocked calls and requests where the caller disconnects before the first words.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable launch script running `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): Test suite using FastAPI `TestClient`, `httpx.ASGITransport`, and mocked `google-genai` responses.

### Verification
- `bash -n start.sh` passed.
- `.venv/bin/pytest -v test_app.py` ran all 12 tests and passed (`12 passed in 2.09s`) with mocked `google-genai` client calls.
