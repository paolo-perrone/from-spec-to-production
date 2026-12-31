The service is implemented, tested, and ready to deploy.

### Files Created
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`).
  - `POST /ask`: returns `{"answer": "..."}` or, with `"stream": true`, SSE chunks `data: {"text": "..."}\n\n` followed by `data: [DONE]\n\n`.
  - Hedged fallback: queries `FIRST_MODEL` first; if it fails/blocks or does not respond within 2 seconds, starts `SECOND_MODEL` while letting `FIRST_MODEL` keep running and uses whichever answers first.
  - Caching: caches complete (`STOP`) answers by question for `CACHE_SECONDS` (default `3600`), including answers served by `SECOND_MODEL`; never caches cut-off (`MAX_TOKENS` / non-`STOP`) answers; handles concurrent requests on an expired entry safely.
  - Cost accounting & logging: counts the token cost of every started model call (including losing calls, blocked prompts, and requests where the caller disconnects before the first words), exposes `GET /stats` (`{"total_cost_usd": ...}`), and writes one JSON line with `cost_usd` per request to `LOG_FILE`.
- [start.sh](file:///Users/you/answer-service/start.sh): executable launcher that runs `.venv/bin/uvicorn app:app` on `127.0.0.1:$PORT`.
- [test_app.py](file:///Users/you/answer-service/test_app.py): 13 tests using FastAPI's `TestClient` and `httpx.AsyncClient` (`ASGITransport`) covering streaming, caching, cut-off answers, fallback caching while first model is down, hedged dual-cost accounting, concurrent expired-cache hits, early caller disconnects, and blocked prompts.

### Verification
- Ran `.venv/bin/pytest -v`: **13 passed in 2.48s**.
- Verified `bash -n start.sh` and executable permissions (`chmod +x start.sh`).
