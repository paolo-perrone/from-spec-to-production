> The plan a Gemini 4 Hydrogen agent wrote in Google Antigravity on 2026-12-02, in 2 minutes and 18 seconds, as revised
> after our one comment. Only the cache line of step 4 changed; [part1-plan-run.json](part1-plan-run.json) holds both
> versions. Links to files on our Mac are now plain names. We never had this plan built: Part 2 starts the build again,
> one part at a time.
> It leaves out 2 things the spec asks for, the 200 benchmark prompts and the 20 eval cases, and never mentions them. The
> agent's message beside the plan did: writing them takes live Gemini calls, and no test reads them.

# LLM Gateway Implementation Plan

Build all gateway modules in `this repo` to satisfy `SPEC.md` and `gateway-sketch.png` so that `verify.sh` passes with `tests/` untouched.

> [!NOTE]
> **Spec & Test Audit**: All 8 test files in `tests/` were reviewed against `SPEC.md` and `gateway-sketch.png`. No contradictions between `tests/` and `SPEC.md` were found (Section 11, Rule 3).

---

## Architecture & Request Flow

From `gateway-sketch.png` and `SPEC.md`:

```mermaid
flowchart LR
    Req["POST /v1/generate"] --> Val["Validate body (422)"]
    Val --> Route["choose_model (fast / best / auto)"]
    Route --> Cache{"Cache get(prompt, max_tokens, model)"}
    Cache -- hit --> Hit["200 cached: true, cost_usd: 0"]
    Cache -- miss --> Primary["backend.generate(model, prompt, max_tokens)"]
    Primary -- BlockedError --> Block["400 blocked (no retry, no cache)"]
    Primary -- BackendError --> Fallback["other_model -> backend.generate(...)"]
    Fallback -- BlockedError --> Block
    Fallback -- BackendError --> Err502["502 upstream_unavailable"]
    Primary -- Completion --> Cost["cost + latency + truncated check"]
    Fallback -- Completion --> Cost
    Cost --> Put{"not truncated?"}
    Put -- yes --> Save["Cache put"]
    Put -- no --> Log["1 JSON log line -> gateway"]
    Save --> Log
    Hit --> Log
    Block --> Log
    Err502 --> Log
    Log --> Reply["Response + X-Request-ID"]
```

---

## Proposed Changes

### 1. Environment Setup
- Create a virtual environment `.venv` in `this repo` using `uv` and install `-e ".[test]"` (`fastapi>=0.110`, `httpx>=0.27`, `google-genai>=3.6`, `uvicorn>=0.30`, `pytest>=8`).

---

### 2. Core Routing, Cache & Evals

#### [NEW] `routing.py`
- `estimate_tokens(text: str) -> int`: returns `math.ceil(len(text) / 4)`.
- `choose_model(quality: str, prompt: str, config: GatewayConfig) -> str`:
  - `"fast"` → `config.fast_model`
  - `"best"` → `config.strong_model`
  - `"auto"` → `config.strong_model` if `estimate_tokens(prompt) > config.auto_strong_above_tokens` else `config.fast_model` (strict `>`, so exactly 2,000 stays fast).
- `other_model(model: str, config: GatewayConfig) -> str`: returns `config.strong_model` if `model == config.fast_model` else `config.fast_model`.

#### [NEW] `cache.py`
- `Cache(ttl_seconds, clock=time.monotonic)`:
  - `get(key) -> str | None`: returns cached text if present and `clock() < expires_at`, otherwise deletes expired entry (if any) and returns `None`.
  - `put(key, text: str) -> None`: stores `(text, clock() + ttl_seconds)` under tuple key `(prompt, max_tokens, model)`.

#### [MODIFY] `evals.py`
- `run_eval(cases, generate) -> dict`:
  - Calls `generate(case["prompt"], "auto")` for each case `{"prompt": ..., "must_contain": ...}`.
  - Counts case as passed when `case["must_contain"].lower() in (answer or "").lower()`.
  - Returns `{"cases": total, "passed": passed, "pass_rate": passed / total if total else 0.0}`.

---

### 3. Configuration & Gemini Backend

#### [MODIFY] `config.py`
- Keep existing `ModelPrice` and `GatewayConfig` dataclasses intact.
- Add `ConfigError(Exception)`.
- Add `from_env(env=None) -> GatewayConfig` (defaulting to `os.environ`):
  - Require `FAST_MODEL`, `STRONG_MODEL`, `FAST_PRICE_IN`, `FAST_PRICE_OUT`, `STRONG_PRICE_IN`, `STRONG_PRICE_OUT`; raise `ConfigError` naming the variable if missing or invalid.
  - Parse optional overrides `AUTO_STRONG_ABOVE_TOKENS` (int), `CACHE_TTL_SECONDS` (int), `MODEL_TIMEOUT_S` (float), `FAST_THINKING`, `STRONG_THINKING`, `THINKING_ALLOWANCE_TOKENS` (int).
  - Validate `FAST_THINKING` and `STRONG_THINKING` against `{"low", "medium", "high"}`; raise `ConfigError` naming the variable on any other value.

#### [NEW] `gemini.py`
- `GeminiBackend(client, timeout_s, thinking=None, thinking_allowance=0)`:
  - Builds `types.GenerateContentConfig`:
    - `max_output_tokens = max_tokens + thinking_allowance`
    - `http_options = types.HttpOptions(timeout=int(round(timeout_s * 1000)))`
    - `thinking_config = types.ThinkingConfig(thinking_level=thinking[model])` when `thinking` contains `model`, else `None`.
    - No sampling parameters (`temperature`, `top_p`, `top_k`).
  - Wraps `client.models.generate_content(model=model, contents=prompt, config=...)` in `try/except Exception as exc`:
    - Formats `BackendError` solely as `f"{type(exc).__name__} {exc.code}"` if `getattr(exc, "code", None) is not None` else `type(exc).__name__` (never leaking prompt/error message).
  - Inspects `response.prompt_feedback.block_reason` and `candidates[0].finish_reason`:
    - Raises `BlockedError(reason)` for any `block_reason` or finish reason in `{"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION", "MODEL_ARMOR"}`.
  - Raises `BackendError("empty_response")` when `response.text` is empty/`None`.
  - Computes `input_tokens = prompt_token_count` and `output_tokens = candidates_token_count + thoughts_token_count`.
  - Returns `Completion(text=..., input_tokens=..., output_tokens=..., model_version=..., finish_reason=...)`.

---

### 4. HTTP Service & Observability

#### [MODIFY] `app.py`
- Keep `create_app(backend, config, clock=time.monotonic) -> FastAPI` signature.
- Configure `logging.getLogger("gateway")` at `INFO` with a stdout `StreamHandler` (only if no handlers are attached, keeping `propagate=True` so `caplog` captures records).
- Add a shared nearest-rank percentile helper `percentile(values, p)` (`sorted_vals[max(0, math.ceil(p / 100 * n) - 1)]`).
- **Endpoints**:
  - `GET /healthz` → `200 {"status": "ok"}`.
  - `GET /metrics` → `200` with `requests`, `cache_hits`, `cache_hit_rate`, `p50_ms`, `p99_ms`, `cost_usd_total`, `by_model`.
  - `POST /v1/generate`:
    - Pydantic validation: `prompt` (`1..32,000` chars), `max_tokens` (`1..4,096`, default `256`), `quality` (`"auto" | "fast" | "best"`, default `"auto"`). Invalid body → `422`.
    - `X-Request-ID`: validate against `re.fullmatch(r"[A-Za-z0-9._-]{1,64}", val)`; otherwise generate a new `uuid4().hex`. Echo in both response header and JSON body.
    - Route via `choose_model(req.quality, req.prompt, config)` and check `Cache`.
    - On cache hit: reply with `cached: True`, `cost_usd: 0.0`, `fallback: False`, `truncated: False`, `severity: "INFO"`, `errors: []`.
    - On cache miss: call `backend.generate(...)`.
      - `BlockedError` → `400 {"error": "blocked", "reason": ..., "request_id": ...}`, `severity: "WARNING"`, never retried, never cached.
      - `BackendError` → retry once via `other_model(...)` (`fallback: True`):
        - Fallback `BlockedError` → `400`, `severity: "WARNING"`, never cached.
        - Fallback `BackendError` → `502 {"error": "upstream_unavailable", "request_id": ...}`, `severity: "ERROR"`, never cached, no stack trace.
      - Success → `truncated = (completion.finish_reason == "MAX_TOKENS")`, compute `cost_usd` from `config.prices[answered_model]`, cache only if `not truncated` (keyed by `(req.prompt, req.max_tokens, chosen_model)`, the routed model per Section 3 rule 1), `severity = "WARNING" if fallback else "INFO"`.
    - Measure `latency_ms = (clock() - start) * 1000.0`, update metrics, and emit one JSON line on the `"gateway"` logger (never logging `prompt`).

---

### 5. Entrypoint, Benchmark & Container

#### [NEW] `main.py`
- Builds nothing at import time.
- `build_backend(config, client) -> GeminiBackend`: wires `model_timeout_s`, `{fast_model: fast_thinking, strong_model: strong_thinking}`, and `thinking_allowance_tokens`.
- `make_app() -> FastAPI`: calls `from_env(os.environ)`, constructs `genai.Client(http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))`, calls `build_backend`, and returns `create_app(backend=backend, config=config)`.

#### [NEW] `bench.py`
- `run(post, prompts, eval_cases) -> dict`:
  - Posts every prompt, computes `requests`, `errors`, `error_rate` over all prompts; `p50_ms`, `p99_ms`, `cache_hit_rate`, `cost_usd_per_request` over 200 responses; `p99_ms_uncached` over uncached 200 responses; and `eval_pass_rate` using `run_eval` via `post`.
- CLI (`python -m gateway.bench --url URL --out PATH`): runs against a live gateway using `httpx` and writes JSON results.

#### [NEW] `Dockerfile`
- Python 3.12-slim container installing the package and launching `uvicorn --factory gateway.main:make_app --host 0.0.0.0 --port ${PORT:-8080}`.

---

## Verification Plan

1. **Automated Full Suite (`scripts/verify.sh`)**:
   - Run `PYTHON=.venv/bin/python scripts/verify.sh` from `this repo`.
   - Confirm `tests/` is unchanged (`git diff --quiet HEAD -- tests/`), no stray `conftest.py` exists outside `tests/`, and all 52 `def test_` cases across `test_core.py`, `test_routing.py`, `test_cache.py`, `test_evals.py`, `test_config.py`, `test_observability.py`, `test_gemini.py`, and `test_bench.py` pass with 0 skipped/deselected/xfailed.
2. **Measure Tests**:
   - Also run `.venv/bin/python -m pytest measure/test_run.py` to confirm measurement utilities remain intact.
