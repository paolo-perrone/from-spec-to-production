The service is built, tested, and ready to deploy.

### What was added
- [app.py](file:///Users/you/answer-service/app.py): FastAPI service using `google-genai` (`client.aio.models.generate_content` and `client.aio.models.generate_content_stream`) with:
  - `POST /ask` returning `{"answer": "..."}` or, when `"stream": true`, SSE events (`data: {"text": "..."}` per chunk followed by `data: [DONE]`).
  - Hedged fallback: queries `FIRST_MODEL`, and if it fails, blocks the prompt, or produces nothing within 2 seconds, launches `SECOND_MODEL` while letting `FIRST_MODEL` keep running and uses whichever answers first.
  - Caching by question for `CACHE_SECONDS` (default `3600`), including answers produced by `SECOND_MODEL`, never caching cut-off answers (e.g. `MAX_TOKENS` / non-`STOP` finish reasons), and safely handling concurrent requests meeting on a just-expired cache entry.
  - Cost accounting and JSONL logging to `LOG_FILE` (one JSON line per request with `cost_usd`) plus `GET /stats` returning `{"total_cost_usd": ...}`: counts every model call started (including unused hedge losers, blocked-prompt calls, and requests where the caller disconnects before the first words).
- [start.sh](file:///Users/you/answer-service/start.sh): Executable startup script launching `.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}"`.
- [tests/test_app.py](file:///Users/you/answer-service/tests/test_app.py) and [pyproject.toml](file:///Users/you/answer-service/pyproject.toml): Pytest suite covering all endpoints, streaming, hedging, caching, cut-off answers, expired-cache races, early caller disconnects, blocked prompts, cost totals, and JSONL logging.

### Verification
- `bash -n start.sh` passed.
- `.venv/bin/pytest -v` passed (`12 passed in 1.65s`).
