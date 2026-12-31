The answer service is implemented, tested, and ready to deploy.

### What was built
- **[service.py](file:///Users/you/answer-service/service.py)**:
  - Uses `google.genai.Client()` (which reads `GEMINI_API_KEY` and `GOOGLE_GEMINI_BASE_URL` automatically) with `client.aio.models.generate_content` and `client.aio.models.generate_content_stream`.
  - **2-second hedging & fallback**: Starts `FIRST_MODEL`; if it fails/blocks or hasn't produced an answer (or first chunk in streaming mode) after 2 seconds, starts `SECOND_MODEL` while letting `FIRST_MODEL` keep running and uses whichever answers first.
  - **TTL caching**: Caches answers by question for `CACHE_SECONDS` (default `3600`), including answers served by `SECOND_MODEL`. Never caches cut-off answers (`finish_reason != STOP` or incomplete streams). Uses lock-protected `pop(..., None)` on expiry so concurrent requests meeting on an expired entry both receive answers cleanly.
  - **Cost accounting & logging**: Counts token costs for every started model call (including losing hedged calls, blocked calls, and calls where the client disconnects before the first words) using `FIRST_PRICE_IN`/`FIRST_PRICE_OUT` and `SECOND_PRICE_IN`/`SECOND_PRICE_OUT`. Appends one JSON line per request containing `cost_usd` to `LOG_FILE`, and tracks `total_cost_usd` in memory since startup.
- **[app.py](file:///Users/you/answer-service/app.py)**:
  - `POST /ask`: returns `{"answer": "..."}` or, with `"stream": true`, SSE chunks (`data: {"text": "..."}\n\n`) followed by `data: [DONE]\n\n`.
  - `GET /stats`: returns `{"total_cost_usd": ...}`.
- **[start.sh](file:///Users/you/answer-service/start.sh)**: Executable script that runs `.venv/bin/uvicorn app:app` bound to `127.0.0.1` on `${PORT:-8000}`.
- **[tests/test_service.py](file:///Users/you/answer-service/tests/test_service.py)** and **[pytest.ini](file:///Users/you/answer-service/pytest.ini)**: 16 tests covering all endpoints, SSE streaming, hedging/fallback, caching, cut-off answers, concurrent expiry, client disconnects before first words, prompt-blocked fallback cost accounting, and real `google-genai` SDK integration via `httpx.MockTransport`.

### Verification
- `bash -n start.sh` passed.
- `.venv/bin/pytest -v`: **16 passed** in 2.94s.
