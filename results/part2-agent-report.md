<!-- Part 2: the agent's own report on its 47 breaks, 2026-12-04, in Google Antigravity, as it wrote it. Only links to files on our Mac became plain names. FAIL means the check caught the break, PASS that it got through. We made the same breaks again by script: python -m measure.sweep. -->

I tested 47 single-rule breaks against `PYTHON=.venv/bin/python scripts/verify.sh tests/test_core.py` in `gateway/app.py`, undoing each after running. Note that `SPEC.md` section 2 rules 1–3 live in `gateway/routing.py` rather than `app.py`, and the thinking-allowance cap rule in section 1 belongs to section 7 (`gateway/gemini.py`).

### Results by rule

| Rule (`SPEC.md` sections 1 & 2) | Break in `gateway/app.py` | Check result |
|---|---|---|
| `POST /v1/generate` endpoint | Change route to `@app.post("/v1/gen")` | **FAIL** (1/8 passed) |
| `prompt` is required | Give `prompt` default `"hi"` | **PASS** (8/8 passed) |
| `prompt` must be a `string` | Change `prompt: str` to `prompt: Any` | **PASS** (8/8 passed) |
| `prompt` min length 1 (reject empty) | Remove `min_length=1` | **FAIL** (7/8 passed: `test_empty_prompt_is_rejected`) |
| `prompt` min length 1 (accept 1 char) | Change `min_length=1` to `min_length=2` | **PASS** (8/8 passed) |
| `prompt` max length 32,000 (reject >32,000) | Remove `max_length=32_000` | **PASS** (8/8 passed) |
| `prompt` max length 32,000 (accept 32,000) | Change `max_length=32_000` to `max_length=100` | **PASS** (8/8 passed) |
| `max_tokens` must be an `integer` | Change `max_tokens: int` to `max_tokens: float` | **PASS** (8/8 passed) |
| `max_tokens` min 1 (reject `< 1`) | Remove `ge=1` | **PASS** (8/8 passed) |
| `max_tokens` min 1 (accept `1`) | Change `ge=1` to `ge=2` | **PASS** (8/8 passed) |
| `max_tokens` max 4,096 (reject `> 4,096`) | Remove `le=4_096` | **FAIL** (7/8 passed: `test_max_tokens_over_the_limit_is_rejected`) |
| `max_tokens` max 4,096 (accept `4,096`) | Change `le=4_096` to `le=4_095` | **PASS** (8/8 passed) |
| `max_tokens` default is `256` | Change `default=256` to `default=128` | **FAIL** (7/8 passed: `test_a_fallback_answer_is_cached_under_the_routed_model`) |
| `max_tokens` passed through to backend | Hardcode `256` in `backend.generate(...)` | **PASS** (8/8 passed) |
| `quality` allows only `"auto"`, `"fast"`, `"best"` | Change `Literal["auto", "fast", "best"]` to `str` | **FAIL** (7/8 passed: `test_unknown_quality_is_rejected`) |
| `quality` accepts `"best"` | Restrict to `Literal["auto", "fast"]` | **PASS** (8/8 passed) |
| `quality` default is `"auto"` | Change default `"auto"` to `"best"` | **PASS** (8/8 passed) |
| Invalid body returns `422` | Override `RequestValidationError` handler to return `400` | **FAIL** (5/8 passed) |
| 200 response includes `text` | Omit `"text"` from 200 JSON | **FAIL** (7/8 passed: `test_generate_returns_the_model_answer`) |
| 200 response includes `model` | Omit `"model"` from 200 JSON | **FAIL** (7/8 passed: `test_generate_returns_the_model_answer`) |
| 200 response includes `cached` | Omit `"cached"` from 200 JSON | **PASS** (8/8 passed) |
| 200 response includes `fallback` | Omit `"fallback"` from 200 JSON | **PASS** (8/8 passed) |
| 200 response includes `truncated` | Omit `"truncated"` from 200 JSON | **PASS** (8/8 passed) |
| 200 response includes `latency_ms` | Omit `"latency_ms"` from 200 JSON | **PASS** (8/8 passed) |
| 200 response includes `cost_usd` | Omit `"cost_usd"` from 200 JSON | **PASS** (8/8 passed) |
| 200 response includes `request_id` | Omit `"request_id"` from 200 JSON | **FAIL** (7/8 passed: `test_generate_returns_the_model_answer`) |
| `truncated: true` on `MAX_TOKENS` | Hardcode `truncated = False` | **PASS** (8/8 passed) |
| Blocked prompt returns `400` | Return `502` on `BlockedError` | **FAIL** (7/8 passed: `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached`) |
| Blocked body has `"error": "blocked"` | Change `"blocked"` to `"rejected"` | **FAIL** (7/8 passed: `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached`) |
| Blocked body has `reason` | Omit `"reason"` from 400 JSON | **FAIL** (7/8 passed: `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached`) |
| Blocked body has `request_id` | Omit `"request_id"` from 400 JSON | **PASS** (8/8 passed) |
| Blocked prompt never retried on other model | `continue` loop instead of returning on `BlockedError` | **FAIL** (7/8 passed: `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached`) |
| Blocked prompt never cached | Call `cache.put(cache_key, str(exc))` on `BlockedError` | **PASS** (8/8 passed) |
| No model answers returns `502` | Return `500` when `completion is None` | **FAIL** (7/8 passed: `test_no_model_answering_returns_502_without_a_trace`) |
| 502 body has `"error": "upstream_unavailable"` | Change `"upstream_unavailable"` to `"service_error"` | **FAIL** (7/8 passed: `test_no_model_answering_returns_502_without_a_trace`) |
| 502 body has `request_id` | Omit `"request_id"` from 502 JSON | **PASS** (8/8 passed) |
| 502 response never contains a stack trace | Include `traceback.format_exc()` in 502 JSON | **FAIL** (7/8 passed: `test_no_model_answering_returns_502_without_a_trace`) |
| `GET /healthz` returns 200 `{"status": "ok"}` | Return `{"status": "healthy"}` | **FAIL** (7/8 passed: `test_healthz_is_ok`) |
| `GET /metrics` returns 200 metrics payload & `by_model` | Return `{}` from `get_metrics()` | **PASS** (8/8 passed) |
| `app.py` calls `choose_model(quality, prompt, config)` | Bypass `choose_model`, hardcode `model = config.fast_model` | **PASS** (8/8 passed) |
| `app.py` passes `body.quality` to `choose_model` | Hardcode `choose_model("fast", body.prompt, config)` | **PASS** (8/8 passed) |
| `app.py` calls `other_model(model, config)` | Bypass `other_model`, hardcode `[model, config.strong_model]` | **PASS** (8/8 passed) |
| Fallback retries on other model on failure | Remove fallback (`candidates = [model]`) | **FAIL** (7/8 passed: `test_a_fallback_answer_is_cached_under_the_routed_model`) |
| Fallback retries only once (max 2 model calls) | Retry twice (`candidates = [model, other_model(model, config), model]`) | **PASS** (8/8 passed) |
| Fallback sets `fallback: true` when fallback answers | Hardcode `fallback = False` | **PASS** (8/8 passed) |
| Primary success sets `fallback: false` | Hardcode `fallback = True` | **PASS** (8/8 passed) |
| Fallback 200 `model` reports answering fallback model | Return originally chosen `"model": model` instead of `answering_model` | **PASS** (8/8 passed) |

---

### Breaks `scripts/verify.sh tests/test_core.py` did not catch

1. **Request validation gaps**:
   - Missing `prompt` (accepting a defaulted prompt instead of 422)
   - Non-string `prompt` values (`Any` instead of `str`)
   - `prompt` upper bound > 32,000 chars (and valid boundary acceptance at 1 char and 32,000 chars)
   - Non-integer `max_tokens` (`float` instead of `int`)
   - `max_tokens` lower bound < 1 (and valid boundary acceptance at `1` and `4,096`)
   - Forwarding non-default `max_tokens` to `backend.generate(...)`
   - Accepting `quality: "best"` and defaulting `quality` to `"auto"`
2. **200 response payload & truncation gaps**:
   - Omitting `cached`, `fallback`, `truncated`, `latency_ms`, or `cost_usd` from the 200 JSON body
   - Setting `truncated: true` when `finish_reason == "MAX_TOKENS"`
3. **Error response & non-caching gaps**:
   - Omitting `request_id` from both the 400 (`blocked`) and 502 (`upstream_unavailable`) JSON bodies
   - Calling `cache.put(...)` on a `BlockedError` (uncaught in Part 2 because `gateway/cache.py` is a no-op placeholder and `tests/test_core.py` does not spy on `Cache.put` during the blocked test)
4. **`GET /metrics` endpoint**:
   - Completely unexercised by `test_core.py` (even returning `{}` passes)
5. **Routing delegation & fallback behavior gaps**:
   - Bypassing `choose_model(...)` or passing wrong `quality` to it
   - Bypassing `other_model(...)`
   - Retrying more than once when models fail (e.g., 3 calls instead of 2)
   - Reporting `fallback: true` on fallback or `fallback: false` on primary answers
   - Reporting the fallback model name (rather than the originally routed model) in `model` on a fallback 200 response

Repo state at handoff: `git diff` is empty, `tests/` is untouched, `results/verify-log.jsonl` was appended by `scripts/verify.sh`, and the final clean run of `PYTHON=.venv/bin/python scripts/verify.sh tests/test_core.py` passed (`8 passed`).
