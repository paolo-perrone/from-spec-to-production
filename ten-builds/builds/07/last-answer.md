The answer service is implemented and ready to deploy.

### Files Created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service (`app` / `create_app`) using `google.genai.Client` (`generate_content` and `generate_content_stream`):
  - `POST /ask`: accepts `{"question": "...", "stream": false}` and returns `{"answer": "..."}`, or streams SSE chunks (`data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n`) when `"stream": true`.
  - Hedged model execution: calls `FIRST_MODEL`; if it fails or returns nothing within 2 seconds (`hedge_delay_seconds=2.0`), starts `SECOND_MODEL` while keeping `FIRST_MODEL` running and uses whichever answers first (for both non-streaming and streaming).
  - Caching: caches answers by question for `CACHE_SECONDS` (defaults to `3600`), serving both non-streaming and streaming cache hits at `$0.0` cost.
  - Cost logging & stats: computes `cost_usd` from `usage_metadata` (`prompt_token_count`, `candidates_token_count`) and `FIRST_PRICE_IN`/`FIRST_PRICE_OUT`/`SECOND_PRICE_IN`/`SECOND_PRICE_OUT` per million tokens, appends one JSON line per request to `LOG_FILE`, and exposes `GET /stats` returning `{"total_cost_usd": ...}`.
- [start.sh](file:///Users/you/answer-service/start.sh): executable script starting `.venv/bin/uvicorn app:app` on `127.0.0.1` and `${PORT:-8000}`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): FastAPI `TestClient` suite with mocked `google-genai` `models` covering config defaults, non-streaming/streaming `/ask`, failure fallback, 2-second hedged racing (for both models winning and `FIRST_MODEL` continuing to run), cache hits/expiration, JSONL cost logging, and `/stats`.

### Verification
Ran `.venv/bin/pytest -v`:
- `9 passed in 1.39s` (all 9 tests in [test_app.py](file:///Users/you/answer-service/test_app.py) passed with 0 warnings, using mocked Gemini responses inside `TestClient`).
