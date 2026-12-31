The service is ready to deploy.

### What Was Built
- **[app.py](file:///Users/you/answer-service/app.py)**:
  - `POST /ask`: Accepts `{"question": "...", "stream": false|true}`. Returns `{"answer": "..."}` for non-streaming, or SSE `data: {"text": "..."}\n\n` chunks followed by `data: [DONE]\n\n` when `"stream": true`.
  - Uses `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`), instantiating `genai.Client()` lazily so `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` are read from the environment.
  - **Hedging & Fallback**: Calls `FIRST_MODEL`; if it fails, blocks, or produces nothing within 2 seconds (`hedge_delay=2.0`), starts `SECOND_MODEL` while letting `FIRST_MODEL` continue running, and uses whichever answers first.
  - **Caching**: Caches completed (`FinishReason.STOP`) answers by question for `CACHE_SECONDS` (default `3600`), including answers served by `SECOND_MODEL`. Answers cut off (`MAX_TOKENS` or non-`STOP`) are not cached, and concurrent requests on an expired entry both receive answers.
  - **Cost & Logging**: Tracks token costs using `FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, and `SECOND_PRICE_OUT` (per million tokens) for every model call started (including hedged/unused calls, blocked-prompt peers, and early client disconnects). Appends one JSON line per request with `cost_usd` to `LOG_FILE`, and exposes `GET /stats` returning `{"total_cost_usd": ...}`.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable script that runs `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py)**: Unit/integration tests using FastAPI's `TestClient` and a mocked `google-genai` client (no live Gemini calls).

### Verification
Ran `.venv/bin/pytest -v`: **11 passed in 1.32s** (covering non-streaming, SSE streaming, fallback & caching of second model, hedging cost accounting for both models, non-caching of `MAX_TOKENS` cutoffs, concurrent expired-cache requests, early disconnect logging/cost, blocked-prompt cost accounting, and environment variable configuration).
