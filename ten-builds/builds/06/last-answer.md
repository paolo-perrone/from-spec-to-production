The service is implemented and ready to deploy.

### Files Created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google.genai.Client()` (`aio.models.generate_content` and `aio.models.generate_content_stream`):
  - `POST /ask`: returns `{"answer": "..."}` or SSE `data: {"text": "..."}` chunks followed by `data: [DONE]` when `"stream": true`.
  - Hedged fallback: starts `FIRST_MODEL`; if it fails or produces nothing within 2 seconds, starts `SECOND_MODEL` in parallel while letting the first continue, returning whichever answers first.
  - Caching: caches complete answers by question for `CACHE_SECONDS` (defaulting to `3600`), including answers from `SECOND_MODEL`; never caches cut-off/incomplete answers (`MAX_TOKENS` or other non-`STOP` finish reasons) or failed/blocked responses; handles concurrent requests on expired entries safely.
  - Cost tracking & logging: counts token costs (`FIRST_PRICE_IN`/`OUT`, `SECOND_PRICE_IN`/`OUT` per million tokens) for every started model call—including backgrounded losers, blocked prompts, and requests where the caller disconnects before the first words—and writes one JSON line per request with `cost_usd` to `LOG_FILE`.
  - `GET /stats`: returns `{"total_cost_usd": ...}`.
- [start.sh](file:///Users/you/answer-service/start.sh): executable script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py) and [pyproject.toml](file:///Users/you/answer-service/pyproject.toml): test suite using `FastAPI`'s `TestClient`, `httpx.AsyncClient` (`ASGITransport`), and mocked `google.genai` async model calls.

### Verification
Ran `.venv/bin/pytest -v`: **13 passed in 4.11s** (all tests in [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py), using mocked Gemini responses rather than live API calls).
