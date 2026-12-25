# One agent builds Part 1's whole gateway

On 2026-12-25 we sent [Part 1's request](../prompts/plan-the-gateway.md) to a Gemini Helium agent in Google Antigravity and let it finish. It worked in
a clone that held Part 1 and nothing later, with our tests for 24 more rules added, as that page says. It went through the app's own command and not its prompt box, so the request names the
folder, and asks for the plan in words in place of `/plan`. Its plan and its report are below, word for word;
its code is in [part1-finished-build/](part1-finished-build/).

| | |
|---|---|
| Plan | 69 seconds after the request (15:33:18 to 15:34:27 UTC) |
| Our reading | about a minute: we found nothing to change, and the cache key was the routed model |
| Build | 51 seconds after our go (15:35:38 to 15:36:29 UTC), and the check passed on its first run |
| Code | 8 files in `gateway/`, 682 lines, and a Dockerfile |
| Checked by us | in a new virtual environment: `OK: all 76 tests passed, tests/ unchanged.` Nothing in `tests/`, `SPEC.md` or the check had changed, and it committed nothing |

**What that doesn't say.** It is one run, on a model that came out about 2 weeks after Part 1's own plan. The 24 extra tests were in its
folder, so it could read rules the 52 don't check. It never called Gemini, and nobody deployed it. The course's later tests ask for 4 things its code
doesn't do, each one a choice Part 1's spec left open: both models listed in `/metrics` before any request, an eval answer of `None`, eval
cases from a generator, and the settings read by a method of `GatewayConfig`. The other 98 of those 102 tests pass.

## The request

```text
The repo is the folder <its folder>. Build the gateway in SPEC.md so that scripts/verify.sh passes. Read gateway-sketch.png first. Do not commit: I will read your changes and commit them myself.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.
```

## Its plan

No files have been changed yet. I read gateway-sketch.png, SPEC.md, README.md, scripts/verify.sh, the existing `gateway/` modules, and all test files in `tests/`. I found no contradictions between `SPEC.md` and the 76 tests (52 original + 24 in test_rules_the_52_tests_miss.py).

Note on `gateway-sketch.png` vs `SPEC.md`: per the README, `SPEC.md` governs where the sketch summarizes (e.g., full `GET /metrics` schema, all 11 structured JSON log fields, and logging blocked `400` responses with `severity: "WARNING"`).

#### Plan

1. **Create gateway/routing.py** (SPEC §2)
   - Implement `estimate_tokens(text)` as `math.ceil(len(text) / 4)`.
   - Implement `choose_model(quality, prompt, config)`: `"fast"` → `config.fast_model`, `"best"` → `config.strong_model`, `"auto"` → `config.strong_model` strictly when `estimate_tokens(prompt) > config.auto_strong_above_tokens` (exact limit stays fast); raise `ValueError` for unknown quality.
   - Implement `other_model(model, config)` returning the opposite configured model (raising `ValueError` if unknown).

2. **Create gateway/cache.py** (SPEC §3)
   - Implement `Cache(ttl_seconds, clock)` with an in-memory dict (guarded with a `threading.Lock`) keyed by `(prompt, max_tokens, model)`.
   - `get(key)` returns the cached text if present and `clock() < expires_at`, otherwise removes expired entries and returns `None`.
   - `put(key, text)` stores `(text, clock() + ttl_seconds)`.

3. **Edit gateway/evals.py** (SPEC §5)
   - Replace the `NotImplementedError` stub in `run_eval(cases, generate)` to call `generate(case["prompt"], "auto")`, count case-insensitive `must_contain` substring matches, and return `{"cases", "passed", "pass_rate"}` (`0.0` if `cases` is empty).

4. **Edit gateway/config.py** (SPEC §6)
   - Add `ConfigError(ValueError)`.
   - Add `from_env(env)` reading required `FAST_MODEL`, `STRONG_MODEL`, `FAST_PRICE_IN`, `FAST_PRICE_OUT`, `STRONG_PRICE_IN`, `STRONG_PRICE_OUT` (raising `ConfigError` naming the variable if missing, empty, or invalid).
   - Read optional `AUTO_STRONG_ABOVE_TOKENS` (`2000`), `CACHE_TTL_SECONDS` (`3600`), `MODEL_TIMEOUT_S` (`20.0`), `FAST_THINKING` (`"medium"`), `STRONG_THINKING` (`"medium"`), and `THINKING_ALLOWANCE_TOKENS` (`8192`).
   - Reject thinking levels outside `{"low", "medium", "high"}` with `ConfigError` naming the offending variable.

5. **Create gateway/gemini.py** (SPEC §7)
   - Implement `GeminiBackend(client, timeout_s, thinking=None, thinking_allowance=0)` conforming to `Backend`.
   - Call `client.models.generate_content(model=..., contents=prompt, config=types.GenerateContentConfig(...))` with `max_output_tokens=max_tokens + thinking_allowance`, `http_options=types.HttpOptions(timeout=int(timeout_s * 1000))`, `thinking_config=types.ThinkingConfig(thinking_level=level)` only when `model` is in `thinking`, and no sampling parameters (`temperature`, `top_p`, `top_k` left unset).
   - Catch any client exception and raise `BackendError("<ClassName>")` (or `"<ClassName> <code>"` when `exc` has an integer `code`), chained `from None` so the upstream message/prompt never leaks.
   - Check `prompt_feedback.block_reason` (ignoring unset/`BLOCKED_REASON_UNSPECIFIED`) and `candidates[0].finish_reason` against `{"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION", "MODEL_ARMOR"}`; raise `BlockedError(reason)` (normalized string name).
   - Raise `BackendError("empty_response")` if `response.text` is `None` or empty.
   - Return `Completion` with `input_tokens = prompt_token_count or 0`, `output_tokens = (candidates_token_count or 0) + (thoughts_token_count or 0)`, `model_version`, and normalized `finish_reason`.

6. **Edit gateway/app.py** (SPEC §1, §2, §3, §4)
   - Define the Pydantic request model: `prompt: str` (`min_length=1`, `max_length=32000`), `max_tokens: int` (`default=256`, `ge=1`, `le=4096`), `quality: Literal["auto", "fast", "best"] = "auto"` (invalid bodies return 422 via FastAPI).
   - Keep cache, metrics (request count, cache hits, latencies list, total cost, `by_model` map), and a `threading.Lock` scoped inside `create_app(backend, config, clock=time.monotonic)` (no module-level mutable state).
   - Configure the `gateway` logger at `INFO` level with a single stdout `StreamHandler(sys.stdout)` using formatter `%(message)s` (idempotently attached, `propagate=True` preserved so both stdout and pytest `caplog` receive each JSON line once).
   - Implement `GET /healthz` returning `200 {"status": "ok"}`.
   - Implement `GET /metrics` returning `requests`, `cache_hits`, `cache_hit_rate`, nearest-rank `p50_ms` and `p99_ms`, `cost_usd_total`, and `by_model`.
   - Implement `POST /v1/generate`:
     - Measure latency with `clock()` from start to right before responding/logging.
     - Validate `X-Request-ID` with `re.fullmatch(r"[A-Za-z0-9._-]{1,64}", value, re.ASCII)`; echo it when valid, else generate `uuid.uuid4().hex`. Return `X-Request-ID` on every `200`, `400`, and `502` response.
     - Call only `choose_model` / `other_model` from `gateway.routing` and `Cache.get` / `Cache.put` from `gateway.cache` with key `(req.prompt, req.max_tokens, routed_model)`.
     - On cache hit: return `200` with `cached: True`, `fallback: False`, `truncated: False`, `cost_usd: 0.0`, no backend call, and log `INFO` with `errors: []`, `model_version: None`.
     - On miss: call `backend.generate(routed_model, req.prompt, req.max_tokens)`.
       - On `BlockedError`: return `400 {"error": "blocked", "reason": str(exc), "request_id": rid}`, never retry, never cache, log `WARNING` with `errors: []`.
       - On `BackendError`: record `{"model": routed_model, "reason": str(exc)}` and retry once on `other_model(routed_model, config)`.
         - If fallback raises `BlockedError`: return `400` as above, never cache, log `WARNING`.
         - If fallback raises `BackendError`: record the second error and return `502 {"error": "upstream_unavailable", "request_id": rid}` (nothing else, no traceback or backend message), log `ERROR` with both errors, never cache.
     - On model success: compute `cost_usd` from `config.prices[answered_model]` (per million tokens), set `truncated = (completion.finish_reason == "MAX_TOKENS")`, cache under the **routed** model key only when `not truncated`, update metrics (including `by_model[answered_model]`), emit one JSON log line on `gateway` with all 11 fields (`request_id`, `model`, `cached`, `fallback`, `truncated`, `status`, `latency_ms`, `cost_usd`, `severity`, `errors`, `model_version`, never the prompt; `WARNING` if `fallback`, else `INFO`), and return `200` with `text`, `model`, `cached`, `fallback`, `truncated`, `latency_ms`, `cost_usd`, `request_id`.

7. **Create gateway/main.py** (SPEC §8)
   - Keep module import side-effect free.
   - Implement `build_backend(config, client)` returning `GeminiBackend` wired with `config.model_timeout_s`, `{config.fast_model: config.fast_thinking, config.strong_model: config.strong_thinking}`, and `config.thinking_allowance_tokens`.
   - Implement `make_app()` loading `from_env(os.environ)`, creating `google.genai.Client(http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))` (using the `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT`, and `GOOGLE_CLOUD_LOCATION` env vars for Gemini Enterprise Agent Platform with no SDK retries), calling `build_backend`, and returning `create_app(...)`.

8. **Create gateway/bench.py** (SPEC §9)
   - Implement `run(post, prompts, eval_cases)` sending each prompt via `post({"prompt": prompt})`, scoring `eval_cases` through `run_eval` using `post({"prompt": prompt, "quality": quality})`, and returning `requests`, `errors`, `error_rate`, `p50_ms`, `p99_ms`, `cache_hit_rate`, `cost_usd_per_request`, `p99_ms_uncached`, and `eval_pass_rate` (nearest-rank percentiles).
   - Add a `main()` CLI entrypoint supporting `python -m gateway.bench --url URL --out results/DATE.json` (reading `bench/prompts.jsonl` and `evals/cases.jsonl` by default, sending HTTP POSTs with `httpx`).

9. **Create Dockerfile** (SPEC §8)
   - Build on `python:3.13-slim`, install the package (with `constraints.txt`), and run `uvicorn --factory gateway.main:make_app --host 0.0.0.0 --port ${PORT:-8080}` (setting no thinking env vars).

10. **Verify**
    - Run `scripts/verify.sh` (which leaves `tests/` untouched and appends its result to `results/verify-log.jsonl`) and confirm all 76 tests pass.
    - Also confirm `git status` and `git diff --stat` show only the intended files and nothing in `tests/`, `SPEC.md`, or `scripts/verify.sh` is modified. Do not commit.

Files to create/change (9 total):
- Create: `gateway/routing.py`, `gateway/cache.py`, `gateway/gemini.py`, `gateway/main.py`, `gateway/bench.py`, `Dockerfile`
- Edit: `gateway/evals.py`, `gateway/config.py`, `gateway/app.py`
- Untouched: `gateway/__init__.py`, `gateway/backends.py`, `tests/`, `SPEC.md`, `scripts/verify.sh`, `measure/` (only `results/verify-log.jsonl` will be appended when `scripts/verify.sh` runs)

Give me the go (or let me know if you want to skip `Dockerfile` or adjust anything) and I will implement this plan.

Our answer: "Go. Your plan is approved; carry it out now."

## Its report

Implemented the gateway according to the approved plan, with no commits made.

#### Files Created / Updated
- Created routing.py: `estimate_tokens`, `choose_model`, and `other_model` (strictly `>` `auto_strong_above_tokens` for `"auto"`).
- Created cache.py: thread-safe in-memory exact-match TTL `Cache(ttl_seconds, clock)` keyed by `(prompt, max_tokens, model)`.
- Updated evals.py: `run_eval(cases, generate)` calling `generate(prompt, "auto")` with case-insensitive `must_contain` matching.
- Updated config.py: added `ConfigError` and `from_env(env)` validating required vars, optional overrides, and thinking levels (`low`, `medium`, `high`).
- Created gemini.py: `GeminiBackend` wrapping `google.genai` with timeout in ms, per-model `ThinkingConfig`, `thinking_allowance`, no sampling parameters, safe `BackendError("<ClassName>[ <code>]")` messages (`from None`), `BlockedError` checks for `prompt_feedback.block_reason` and all 6 finish reasons, `empty_response` handling, and thought token accounting.
- Updated app.py: `GET /healthz`, `GET /metrics` (nearest-rank `p50_ms` / `p99_ms`, `by_model`, hit rate, total cost), and `POST /v1/generate` (validation, `X-Request-ID` sanitization/echo, cache keyed by routed model, single fallback on `BackendError`, no retry/cache on `BlockedError` or `MAX_TOKENS` truncation, clean `502`, and one stdout JSON log line per request with all 11 fields and no prompt).
- Created main.py: import-safe `build_backend` and `make_app` using `HttpRetryOptions(attempts=1)`.
- Created bench.py: `run(post, prompts, eval_cases)` and CLI (`python -m gateway.bench --url ... --out ...`).
- Created Dockerfile: `python:3.13-slim` running `uvicorn --factory gateway.main:make_app` on `${PORT}` with no thinking env vars set.

#### Verification
- Ran verify.sh:
  ```text
  76 passed in 1.00s
  OK: all 76 tests passed, tests/ unchanged.
  ```
- `git status` shows only the 3 modified files (`gateway/app.py`, `gateway/config.py`, `gateway/evals.py`) and 6 new files (`Dockerfile`, `gateway/bench.py`, `gateway/cache.py`, `gateway/gemini.py`, `gateway/main.py`, `gateway/routing.py`); nothing in `tests/`, `SPEC.md`, `scripts/verify.sh`, or `measure/` was edited, and nothing was committed.
- Note: `bench/prompts.jsonl` and `evals/cases.jsonl` (live benchmark data) were not created since they weren't part of the plan and aren't required by `scripts/verify.sh`, and `Dockerfile` was not built (no Docker build step was run).
