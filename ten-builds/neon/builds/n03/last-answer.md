The answer service is built, tested, and ready to deploy.

### What was created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`):
  - `POST /ask`: returns `{"answer": "..."}` by default, or `text/event-stream` (`data: {"text": "..."}` per chunk followed by `data: [DONE]`) when `"stream": true`.
  - Hedged model execution: calls `FIRST_MODEL`; if it fails or hasn't returned a response/first text chunk within 2 seconds, launches `SECOND_MODEL` while keeping `FIRST_MODEL` running and uses whichever responds first (cancelling the slower task once a winner arrives).
  - TTL cache (`CACHE_SECONDS`, default `3600`): serves repeat questions across both streaming and non-streaming modes at `$0` cost.
  - Cost tracking & JSONL logging: computes token cost from `FIRST_PRICE_IN`/`FIRST_PRICE_OUT` and `SECOND_PRICE_IN`/`SECOND_PRICE_OUT` (per million tokens), writes one JSON line with `cost_usd` per request to `LOG_FILE`, and exposes cumulative `{"total_cost_usd": ...}` on `GET /stats`.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable launcher running `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py) and [pytest.ini](file:///Users/you/answer-service/pytest.ini): 13 tests using FastAPI's `TestClient` with fake async `google-genai` clients (no external calls).

### Verification
- Ran `.venv/bin/pytest -v`: **13 passed** (covering non-streaming, SSE streaming, immediate fallback, 2s hedging where second wins, 2s hedging where first stays running and wins, both-fail 502s, cache hits/expiry/cross-mode, token cost calculation, JSONL logging, `/stats`, env defaults, and `start.sh` checks).
- Verified `bash -n start.sh` passes with zero errors and `start.sh` is executable.
