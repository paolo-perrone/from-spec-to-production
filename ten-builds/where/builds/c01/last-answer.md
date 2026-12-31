The service is ready to deploy.

### What was built
- **[app.py](file:///Users/you/answer-service/app.py)**:
  - `POST /ask`: accepts `{"question": "...", "stream": false|true}`. Returns `{"answer": "..."}` for non-streaming requests and SSE (`data: {"text": "..."}` followed by `data: [DONE]`) when `"stream": true`, using `google-genai` (`client.aio.models.generate_content` and `generate_content_stream`).
  - **Hedging & fallback**: calls `FIRST_MODEL` first; if it fails or returns nothing after 2 seconds (`hedge_delay`), starts `SECOND_MODEL` while keeping `FIRST_MODEL` running, and returns whichever answers first.
  - **Caching**: caches complete answers (from either model) for `CACHE_SECONDS` (default `3600`). Cut-off answers (non-`STOP` finish reasons such as `MAX_TOKENS`, or interrupted streams) are never cached. Concurrent requests hitting a just-expired entry both receive valid answers.
  - **Cost tracking & logging**: computes token costs from `FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, and `SECOND_PRICE_OUT` (per million tokens), appends one JSON line per request with `cost_usd` to `LOG_FILE`, and exposes `GET /stats` returning `{"total_cost_usd": ...}`. Background task tracking ensures hedged slow calls, blocked prompts, and caller disconnects before the first words still record their costs and JSON log lines.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: executable script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py)**: FastAPI `TestClient` (and `httpx.AsyncClient` for disconnect) test suite using mocked `google-genai` responses.

### Verification
Ran `.venv/bin/python -m pytest -v`: **10 passed in 0.81s**, covering environment defaults, non-streaming and streaming `/ask`, `/stats` and `LOG_FILE` accounting, `SECOND_MODEL` fallback + caching while `FIRST_MODEL` is down, slow-first-model hedging in both modes, cut-off non-caching, concurrent expired-cache requests, client disconnect before first words, and blocked-prompt cost accounting.
