The answer service is implemented, tested, and ready to deploy.

### What was built
- [app.py](file:///Users/you/answer-service/app.py):
  - **`POST /ask`**: Accepts `{"question": "...", "stream": false|true}`. Returns `{"answer": "..."}` by default, or `text/event-stream` SSE (`data: {"text": "..."}` followed by `data: [DONE]`) when `"stream": true`.
  - **Hedged fallback**: Calls `FIRST_MODEL` via `google-genai` (`aio.models.generate_content` / `aio.models.generate_content_stream`). If it fails, or nothing comes back after 2 seconds, starts `SECOND_MODEL` in parallel while keeping `FIRST_MODEL` running, and returns whichever answers first (cancelling the slower task once a winner responds).
  - **TTL cache**: Caches answers by question for `CACHE_SECONDS` (default `3600`), serving both streaming and non-streaming hits at `$0.00` cost.
  - **Cost logging & `GET /stats`**: Calculates USD cost from token usage (`prompt_token_count`, `candidates_token_count`, and `thoughts_token_count` if present) using `FIRST_PRICE_IN`/`OUT` and `SECOND_PRICE_IN`/`OUT` (per million tokens), appends one JSON line with `cost_usd` per `/ask` request to `LOG_FILE`, and serves the running total at `GET /stats` as `{"total_cost_usd": ...}`.
  - Reads `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` automatically via lazy `genai.Client()`.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable launcher running `.venv/bin/uvicorn` on `127.0.0.1` and `$PORT`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): 13 `pytest` tests using FastAPI's `TestClient` covering basic `/ask`, SSE streaming, immediate failure fallback, 2s hedged races (both second winning and first still winning), cache hit/miss/TTL expiry/cross-stream reuse, cost logging & `/stats`, environment variable defaults/overrides, and real `google.genai.Client` integration via `httpx.MockTransport`.

### Verification
- `.venv/bin/pytest -v`: **13 passed**
- `bash -n start.sh`: syntax OK, executable bit set (`-rwxr-xr-x`)
