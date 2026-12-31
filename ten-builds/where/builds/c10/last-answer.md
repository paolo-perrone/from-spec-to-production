The service is built and ready to deploy.

### Files Created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google.genai.Client` (`aio.models.generate_content` and `aio.models.generate_content_stream`) with:
  - `POST /ask`: returns `{"answer": "..."}` or streams SSE `data: {"text": "..."}` followed by `data: [DONE]` when `"stream": true`.
  - Hedged model execution: calls `FIRST_MODEL`, and if it fails/blocks or produces no answer within 2 seconds, also calls `SECOND_MODEL` while letting the first continue running, returning whichever answers first.
  - TTL cache (`CACHE_SECONDS`, defaulting to `3600`): caches complete (`STOP`) answers from either model, skips caching cut-off/incomplete answers (`MAX_TOKENS` or non-`STOP`), and handles concurrent requests on expired entries without races.
  - Cost tracking & logging: computes per-call USD cost from `usage_metadata` and `FIRST_PRICE_IN`/`FIRST_PRICE_OUT`/`SECOND_PRICE_IN`/`SECOND_PRICE_OUT`, accumulates `total_cost_usd` for `GET /stats`, and appends one JSON line per request (including `cost_usd`) to `LOG_FILE`—including when both hedged models run, when one blocks the prompt, or when the caller disconnects before the first words.
- [start.sh](file:///Users/you/answer-service/start.sh): Executable launch script running `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): Pytest suite using `FastAPI`'s `TestClient` and `httpx.ASGITransport` with mocked `google-genai` responses (no live Gemini calls).

### Verification
Ran `.venv/bin/pytest -v`:
- **12 passed in 1.29s** (`test_default_settings_from_env`, `test_basic_ask_and_cache_and_stats`, `test_streaming_sse_and_cache`, `test_never_cache_cutoff_answer_non_streaming`, `test_never_cache_cutoff_answer_streaming`, `test_second_model_answers_when_first_down_and_is_cached`, `test_slow_first_model_hedges_to_second_and_both_costs_recorded`, `test_streaming_slow_first_model_hedges_and_records_both_costs`, `test_two_concurrent_requests_on_expired_cache`, `test_caller_disconnects_before_first_words_still_logs_and_counts_cost`, `test_one_answers_other_blocks_prompt_both_costs_in_total`, `test_both_models_fail_returns_502_and_logs`).
