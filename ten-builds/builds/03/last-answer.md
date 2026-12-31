The service is ready to deploy.

### Implemented Files
- [app.py](file:///Users/you/answer-service/app.py):
  - `POST /ask`: Accepts `{"question": "..."}` and returns `{"answer": "..."}`. When `"stream": true` is passed, streams SSE chunks as `data: {"text": "..."}` followed by `data: [DONE]`.
  - **Model hedging (`_race_hedge`)**: Calls `FIRST_MODEL` via `google-genai` (`generate_content` / `generate_content_stream`). If it fails or does not respond within 2 seconds, launches `SECOND_MODEL` while keeping the first request running, and uses whichever succeeds first.
  - **Caching**: Caches answers in memory for `CACHE_SECONDS` (defaulting to `3600`) so repeated questions do not call Gemini again (including when requested with `"stream": true`).
  - **Cost logging & `GET /stats`**: Computes `cost_usd` from token usage and `FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, `SECOND_PRICE_OUT` (per million tokens), appends one JSON line per request to `LOG_FILE` (with `cost_usd`), and serves cumulative `{"total_cost_usd": ...}` on `GET /stats`.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable script starting `uvicorn app:app` on `127.0.0.1` and `$PORT`.
- [test_app.py](file:///Users/you/answer-service/tests/test_app.py): FastAPI `TestClient` suite with a mocked `google-genai` client covering non-streaming, SSE streaming, fallback on error, 2-second hedging (both first-wins and second-wins), cache hits/expiration, JSONL cost logging, `/stats`, and `start.sh`.

### Verification
Ran `.venv/bin/pytest -v`: **10 passed** in 2.09s.
