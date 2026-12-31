The answer service is built, tested, and ready to deploy.

### What was created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `generate_content_stream`), with:
  - `POST /ask`: returns `{"answer": "..."}` by default, or SSE (`data: {"text": "..."}` per chunk followed by `data: [DONE]`) when `"stream": true`.
  - Hedged fallback: queries `FIRST_MODEL` first; if it fails or hasn't returned anything after 2 seconds, launches `SECOND_MODEL` while keeping `FIRST_MODEL` running and uses whichever responds first.
  - Shared TTL cache (`CACHE_SECONDS`, default `3600`) across both streaming and non-streaming requests.
  - Per-request JSONL cost logging to `LOG_FILE` (with `cost_usd` calculated from the winning model's `FIRST_PRICE_*` / `SECOND_PRICE_*` per million tokens) and `GET /stats` returning `{"total_cost_usd": ...}` since startup.
  - Lazily initializes `genai.Client()` with no arguments so `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` are read automatically by `google-genai`.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable launcher running `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): 13 `pytest` tests using FastAPI's `TestClient` covering non-streaming, SSE streaming, immediate error fallback, 2s hedging (both models winning and partial failures), cache hits/expiration across modes, cost/stats/JSONL logging, env configuration, and an end-to-end test against the real `google-genai` SDK via `httpx.MockTransport`.

### Verification
- `.venv/bin/pytest -v`: **13 passed** in 1.79s.
- `bash -n start.sh`: syntax OK, executable bit set.
