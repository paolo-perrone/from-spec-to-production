The service is ready to deploy.

### What was built
- **[app.py](file:///Users/you/answer-service/app.py)**: FastAPI application using `google.genai.Client` (`generate_content` and `generate_content_stream`):
  - `POST /ask`: Accepts `{"question": "...", "stream": false}` and returns `{"answer": "..."}`, or streams SSE (`data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n`) when `"stream": true`.
  - **Hedged model calls**: Calls `FIRST_MODEL` first; if it fails or returns nothing within 2 seconds (`HEDGE_TIMEOUT_SECONDS = 2.0`), starts `SECOND_MODEL` while letting `FIRST_MODEL` keep running and uses whichever responds first (for both non-streaming and streaming).
  - **Caching**: In-memory TTL cache keyed by question for `CACHE_SECONDS` (defaults to `3600`), shared across streaming and non-streaming requests so cached hits incur `0.0` cost.
  - **Cost logging & stats**: Appends one JSON line per request (including `cost_usd`) to `LOG_FILE` using `FIRST_PRICE_IN`/`FIRST_PRICE_OUT` and `SECOND_PRICE_IN`/`SECOND_PRICE_OUT` per million tokens, and serves `GET /stats` returning `{"total_cost_usd": ...}`.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable script that launches `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- **[tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py)** & **[pytest.ini](file:///Users/you/answer-service/pytest.ini)**: FastAPI `TestClient` suite using a fake `google-genai` client covering non-streaming, SSE streaming, hedging on failure and timeout, caching and TTL expiration, JSONL cost logging, `/stats`, and environment variable defaults.

### Verification
- `.venv/bin/pytest -v`: **10 passed** in 1.26s.
- `bash -n start.sh`: exited with code 0.
