The answer service is ready to deploy.

### What Was Built
- **[app.py](file:///Users/you/answer-service/app.py)**:
  - `POST /ask`: Accepts `{"question": "..."}` and returns `{"answer": "..."}`, or streams SSE (`data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n`) when `"stream": true`.
  - **Hedged execution**: Calls `FIRST_MODEL` via `google-genai` (`client.aio.models.generate_content` / `generate_content_stream`); if it fails, blocks, or produces nothing within 2 seconds, starts `SECOND_MODEL` while keeping the first running and uses whichever answers first.
  - **Caching**: Caches completed answers for `CACHE_SECONDS` (default `3600`), including fallback answers from `SECOND_MODEL`. Answers cut off (`MAX_TOKENS` or non-`STOP` finish reasons) are not cached, and concurrent requests hitting an expired entry both receive answers safely.
  - **Cost & logging**: Tracks token costs (`FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, `SECOND_PRICE_OUT` per million tokens) for every started model call—including unused hedged calls, blocked prompts, and requests where the client disconnects early—writes one JSON line with `cost_usd` per request to `LOG_FILE`, and exposes `GET /stats` returning `{"total_cost_usd": ...}`.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable script that launches `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py)** & **[pytest.ini](file:///Users/you/answer-service/pytest.ini)**: FastAPI `TestClient` suite with mocked `google-genai` responses covering all endpoints, SSE streaming, 2-second hedging, fallback caching, cut-off non-caching, concurrent cache expiration, early client disconnect, blocked prompts, and cost logging.

### Verification
Ran `.venv/bin/pytest -v`: **12 passed in 1.18s**.
