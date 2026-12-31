The answer service is built, tested, and ready to deploy.

### What Was Built
- [app.py](file:///Users/you/answer-service/app.py): FastAPI application exposing `POST /ask` (JSON `{"answer": "..."}` or SSE `data: {"text": "..."}` + `data: [DONE]` when `"stream": true`) and `GET /stats` (`{"total_cost_usd": ...}`), with lifespan shutdown that drains in-flight background cost/logging tasks.
- [service.py](file:///Users/you/answer-service/service.py): Core `AnswerService` using `google-genai`'s `client.aio.models.generate_content` and `generate_content_stream`:
  - Hedges from `FIRST_MODEL` to `SECOND_MODEL` on failure or after 2 seconds without an answer/first text chunk, keeping the first call running and returning whichever answers first.
  - Detaches model calls so losing hedged calls and requests where the caller disconnects before the first words still finish, count their token cost in `total_cost_usd`, and write their JSONL log line (`cost_usd`) to `LOG_FILE`.
  - Only caches answers that finish cleanly with `FinishReason.STOP` (never cut-off `MAX_TOKENS` or interrupted responses), caching answers from either model by question key so cache hits never pay again even if the first model is down.
  - Handles blocked prompts (`prompt_feedback.block_reason` / empty candidates) without losing the cost of the answering model or any billed prompt tokens.
- [cache.py](file:///Users/you/answer-service/cache.py): Monotonic-clock `TTLCache` using safe `pop(key, None)` on expiry so concurrent requests hitting a just-expired entry both succeed.
- [config.py](file:///Users/you/answer-service/config.py): Loads `FIRST_MODEL`, `SECOND_MODEL`, `FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, `SECOND_PRICE_OUT`, `CACHE_SECONDS` (default `3600`), and `LOG_FILE` from the environment (while `google-genai` reads `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` directly).
- [start.sh](file:///Users/you/answer-service/start.sh): Executable script launching `.venv/bin/uvicorn app:app` on `127.0.0.1` and `$PORT`.

### Verification
- Ran `bash -n start.sh` and `.venv/bin/pytest -v` against [test_answer_service.py](file:///Users/you/answer-service/tests/test_answer_service.py): **17 passed** covering non-streaming, SSE streaming, TTL caching and expiry, cut-off non-caching, fallback caching, hedged dual-cost accounting, concurrent expired-cache hits, early client disconnects, blocked prompts, and total failure handling.
