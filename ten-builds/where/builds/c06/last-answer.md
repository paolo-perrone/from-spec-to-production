The service is ready to deploy.

### What Was Built
- **[app.py](file:///Users/you/answer-service/app.py)**: FastAPI application using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`) with:
  - `POST /ask`: returns `{"answer": "..."}` or streams SSE `data: {"text": "..."}` chunks followed by `data: [DONE]` when `"stream": true`.
  - **Dual-model hedging & fallback**: calls `FIRST_MODEL`, and if it fails or produces nothing within 2 seconds, launches `SECOND_MODEL` while letting the first keep running and returning whichever answers first.
  - **Caching**: caches completed (`STOP`) answers for `CACHE_SECONDS` (default `3600`), including fallback answers from `SECOND_MODEL`, while skipping cut-off (`MAX_TOKENS`) or blocked responses and safely handling concurrent requests on expired entries.
  - **Cost tracking & logging**: calculates per-call token costs using `FIRST_PRICE_IN`/`FIRST_PRICE_OUT` and `SECOND_PRICE_IN`/`SECOND_PRICE_OUT` (including both hedged calls, prompt-blocked responses, and requests where the streaming client disconnects before the first words), writes one JSON line per request with `cost_usd` to `LOG_FILE`, and exposes `GET /stats` returning `{"total_cost_usd": ...}`.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: executable script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[test_app.py](file:///Users/you/answer-service/test_app.py)**: pytest suite using `TestClient` and `httpx.AsyncClient` with a mocked `google-genai` client.

### Verification
Ran `.venv/bin/pytest -v`: **10 passed** in 1.73s, covering non-streaming/streaming `/ask`, `/stats`, JSONL logging, `MAX_TOKENS` non-caching, fallback caching, concurrent expired-cache requests, slow-model hedging cost accounting, client disconnect before first words, prompt-block cost accounting, and environment variable configuration.
