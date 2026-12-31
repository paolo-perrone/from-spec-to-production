The service is implemented, tested, and ready to deploy.

### What was built
- **[app.py](file:///Users/you/answer-service/app.py)**: FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`) with:
  - `POST /ask`: returns `{"answer": "..."}` or, with `"stream": true`, SSE chunks `data: {"text": "..."}` followed by `data: [DONE]`.
  - Hedged fallback: queries `FIRST_MODEL` first; on error/blocked prompt or after 2 seconds with no answer/first text, starts `SECOND_MODEL` while letting `FIRST_MODEL` keep running and returning whichever answers first.
  - Race-safe TTL cache (`CACHE_SECONDS`, default `3600`) keyed by question: caches complete (`STOP`) answers from either model (including when `SECOND_MODEL` answers while `FIRST_MODEL` is down), never caches cut-off/errored responses (`MAX_TOKENS`, mid-stream failures, etc.), and safely handles concurrent requests on just-expired entries.
  - Detached model-call accounting & logging: every started model call finishes in the background even if it loses a race or the caller disconnects before the first words, adding its token cost to `GET /stats` (`{"total_cost_usd": ...}`) and writing one JSON line per request with `cost_usd` to `LOG_FILE` once all started calls for that request settle.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable startup script launching `.venv/bin/uvicorn app:app` on `127.0.0.1` and `$PORT`.
- **[test_app.py](file:///Users/you/answer-service/test_app.py)**: 16 tests covering streaming/non-streaming, hedging, background loser cost accounting, cache hits/expiry races, cut-off non-caching, fallback caching, early client disconnect, blocked prompts, and env configuration.

### Verification
- `bash -n start.sh`: passed
- `.venv/bin/pytest -v`: **16 passed** in 4.98s (no packages installed, no network calls made)
