The service is built and ready to deploy.

### What was created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service (`app` / `create_app`) using `google.genai.Client` (`generate_content` and `generate_content_stream`) with:
  - `POST /ask` supporting both JSON (`{"answer": "..."}`) and SSE streaming (`stream: true` emitting `data: {"text": "..."}` chunks followed by `data: [DONE]`).
  - 2-second hedging and fallback from `FIRST_MODEL` to `SECOND_MODEL`, keeping both model calls running and returning whichever answers first.
  - In-memory TTL caching (`CACHE_SECONDS`, defaulting to `3600`), skipping cut-off responses (`finish_reason != STOP` / `FINISH_REASON_UNSPECIFIED`), caching `SECOND_MODEL` fallback answers, and safely handling concurrent requests on expired entries.
  - Cost tracking across all started model calls (including unused hedged calls, blocked-prompt responses, and disconnected streaming callers), `GET /stats` returning `{"total_cost_usd": ...}`, and per-request JSONL logging to `LOG_FILE` with `cost_usd`.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py) and [tests/conftest.py](file:///Users/you/answer-service/tests/conftest.py): Unit and integration tests using FastAPI's `TestClient` and a fake `google.genai` client.

### Verification
Ran `.venv/bin/pytest -v`: **10 passed in 1.64s**, covering env configuration, non-streaming and SSE streaming responses, caching, cut-off non-caching, expired-cache concurrency, fallback caching, hedging cost accounting, blocked-prompt cost accounting, and client disconnect logging/cost tracking.
