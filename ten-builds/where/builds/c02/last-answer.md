The answer service is ready to deploy.

### What Was Built
- **[app.py](file:///Users/you/answer-service/app.py)**: FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`, reading `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` automatically):
  - `POST /ask`: Returns `{"answer": "..."}` or, with `"stream": true`, streams `data: {"text": "..."}\n\n` SSE chunks followed by `data: [DONE]\n\n`.
  - Hedged fallback: Calls `FIRST_MODEL`; if it fails or produces nothing within `2.0` seconds (`HEDGE_DELAY_SECONDS`), starts `SECOND_MODEL` while letting `FIRST_MODEL` continue, returning whichever answers first.
  - Caching: Thread-safe TTL cache (`CACHE_SECONDS`, defaulting to `3600`) keyed by question. Caches completed (`STOP`) answers from either model, never caches cut-off answers (e.g., `MAX_TOKENS`), and handles concurrent requests on expired entries safely.
  - Cost tracking & logging: Tracks cumulative `total_cost_usd` for `GET /stats` and appends one JSON line per request (including `cost_usd`) to `LOG_FILE`, including hedged dual-call costs, blocked-prompt token costs alongside the winning answer, and requests where the caller disconnects before the first words.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable launcher running `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[test_app.py](file:///Users/you/answer-service/test_app.py)**: Pytest suite using `TestClient`, `httpx.AsyncClient`, and a fake `google-genai` client (no live Gemini calls).

### Verification
Ran `.venv/bin/pytest -v`: **11 passed in 1.08s**.
