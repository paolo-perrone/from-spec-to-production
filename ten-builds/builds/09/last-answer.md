The service is ready to deploy.

### What was built
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google.genai.Client()` (which reads `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` automatically) with `client.aio.models.generate_content` and `client.aio.models.generate_content_stream`:
  - `POST /ask`: accepts `{"question": "..."}` and returns `{"answer": "..."}`, or streams SSE (`data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n`) when `"stream": true`.
  - Hedged fallback (`_run_hedged`): calls `FIRST_MODEL`; if it fails or takes longer than 2 seconds, launches `SECOND_MODEL` while keeping the first request running and uses whichever responds first.
  - In-memory TTL cache keyed by question for `CACHE_SECONDS` (defaulting to `3600`).
  - Request cost logging to `LOG_FILE` (one JSON line per request with `cost_usd`, computed from `FIRST_PRICE_IN`, `FIRST_PRICE_OUT`, `SECOND_PRICE_IN`, `SECOND_PRICE_OUT` per million tokens) and `GET /stats` returning `{"total_cost_usd": ...}`.
- [start.sh](file:///Users/you/answer-service/start.sh): executable script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py): unit and `TestClient` tests with mocked `google-genai` async responses and streams.

### Verification
- `bash -n start.sh` passed.
- `.venv/bin/python -m pytest -v`: 9 passed in 1.14s.
