The service is ready to deploy.

### What Was Built
- **[main.py](file:///Users/you/answer-service/main.py)**:
  - `POST /ask`: Accepts `{"question": "..."}` and returns `{"answer": "..."}` using `google-genai`'s `generate_content`. With `"stream": true`, streams SSE chunks (`data: {"text": "..."}` followed by `data: [DONE]`) using `generate_content_stream`.
  - **Hedged failover**: Calls `FIRST_MODEL`; if it fails, blocks, or produces nothing within 2 seconds, starts `SECOND_MODEL` while keeping `FIRST_MODEL` running and returns whichever answers first.
  - **Caching**: Caches completed (`STOP`) answers—including answers served by `SECOND_MODEL`—for `CACHE_SECONDS` (default `3600`). Cut-off (`MAX_TOKENS`) or errored answers are never cached, and concurrent requests hitting a newly expired entry safely recompute without errors.
  - **Cost tracking & JSONL logging**: Computes per-call `cost_usd` from `usage_metadata` and the configured per-million-token prices (`FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, `SECOND_PRICE_OUT`), including when a hedged or blocked model incurs usage or when a client disconnects early. Writes one JSON line per request with `cost_usd` to `LOG_FILE`, and exposes `GET /stats` returning `{"total_cost_usd": ...}`.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable script that launches `.venv/bin/uvicorn main:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[tests/test_service.py](file:///Users/you/answer-service/tests/test_service.py)** and **[pytest.ini](file:///Users/you/answer-service/pytest.ini)**: Tests using FastAPI's `TestClient` (and `httpx.AsyncClient` for concurrent expiration and client-disconnect cases) with mocked `google-genai` `Client` responses.

### Verification
- Ran `.venv/bin/pytest -v`: **10 passed in 1.48s**.
- Ran `bash -n start.sh`: exited with code 0.
