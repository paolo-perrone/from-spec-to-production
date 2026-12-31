The service is built, tested, and ready to deploy.

### What was created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`).
  - **`POST /ask`**: Accepts `{"question": "...", "stream": false}` and returns `{"answer": "..."}`. With `"stream": true`, streams SSE chunks as `data: {"text": "..."}` followed by `data: [DONE]`.
  - **Hedged model requests**: Calls `FIRST_MODEL` first. If it fails or has not responded within 2 seconds, starts `SECOND_MODEL` while keeping `FIRST_MODEL` running, uses whichever answers first, and cancels the losing task.
  - **Caching**: In-memory TTL cache keyed by question (`CACHE_SECONDS`, defaulting to `3600`), shared across streaming and non-streaming requests. Cache hits return without calling Gemini and log `cost_usd: 0.0`.
  - **Cost tracking & logging**: Computes request cost from `usage_metadata` tokens and the winning model's per-million token prices (`FIRST_PRICE_IN`/`OUT`, `SECOND_PRICE_IN`/`OUT`), appends one JSON line per `/ask` request (including `cost_usd`) to `LOG_FILE`, and serves the running total at **`GET /stats`** (`{"total_cost_usd": ...}`).
  - **Client config**: Lazily initializes `genai.Client()` so `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` are read automatically by `google-genai`.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable script that launches `uvicorn app:app` from `.venv` on `127.0.0.1` and `${PORT:-8000}`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): 13 pytest tests using FastAPI's `TestClient` covering non-streaming, SSE streaming, immediate failover, 2-second hedging (both second-model wins and first-model-still-wins), failure handling, cross-mode caching and TTL expiration, cost logging/`GET /stats`, environment config defaults, and real `google.genai.Client` integration via `httpx.MockTransport`.

### Verification
- `bash -n start.sh` passed and `start.sh` is executable (`-rwxr-xr-x`).
- `.venv/bin/pytest -v`: **13 passed**.
