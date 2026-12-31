The answer service is ready to deploy.

### What was built
- [app.py](file:///Users/you/answer-service/app.py):
  - `POST /ask` accepts `{"question": "...", "stream": false}` and returns `{"answer": "..."}`, or streams SSE chunks (`data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n`) when `"stream": true`.
  - Uses `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`).
  - Hedged model routing in `AnswerService._race_with_hedge`: calls `FIRST_MODEL`, and if it fails or does not respond within 2 seconds (`Settings.hedge_delay_seconds`), starts `SECOND_MODEL` while letting the first request continue, returning whichever answers first (for both non-streaming and streaming).
  - In-memory TTL cache (`CACHE_SECONDS`, defaulting to `3600`) for answers across both non-streaming and streaming requests.
  - Logs one JSON line per request with `cost_usd` to `LOG_FILE`, computed from `FIRST_PRICE_IN`/`FIRST_PRICE_OUT` or `SECOND_PRICE_IN`/`SECOND_PRICE_OUT` ($ per million tokens), and exposes `GET /stats` returning `{"total_cost_usd": ...}` since service start.
- [start.sh](file:///Users/you/answer-service/start.sh): executable script launching `.venv/bin/uvicorn app:app` on `127.0.0.1` and `$PORT`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py): FastAPI `TestClient` tests using a fake `google-genai` client (no live Gemini calls).

### Verification
- Ran `.venv/bin/pytest -v`: **9 passed** in 0.79s, covering non-streaming `POST /ask`, SSE streaming format, cache hits and expiration, immediate fallback on first-model failure, hedged timeout racing (both second-model win and first-model win without cancelling the first task), streaming hedge fallback, `502` when both models fail, JSONL cost logging, `GET /stats`, and environment variable loading.
