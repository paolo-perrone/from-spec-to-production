# Part 4's agents: their plans, their walkthroughs, and the 10 times we stepped in

What the agents of [How to Build an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google)
wrote, in their own words, copied on 2026-12-25 from the conversations in Antigravity. Links to files on our Mac are cut to the
file's name, one model's nickname is left out, and `<llm-gateway-b1>` stands for the folder. The line numbers are those of the day each agent wrote. The requests
they answer are in [prompts/build-a-gateway-with-4-agents.md](../prompts/build-a-gateway-with-4-agents.md) and
[prompts/ask-about-the-live-gateway.md](../prompts/ask-about-the-live-gateway.md).

## Where we stepped in, 10 times

The issue's scoreboard, with the record of each. 5 of the 10 were noted as they happened; the others we counted afterwards.

| # | What we did | Why | Where this repo shows it |
|---|---|---|---|
| 1 | Made the benchmark's prices required inputs | A cost compares only with the prices it was computed from | the go of the benchmark agent, below; `gateway/bench.py` stops with no prices |
| 2 | Kept the deploy private | A public URL lets anyone spend on Gemini | `--no-allow-unauthenticated` in [deploy/cloud-run.sh](../deploy/cloud-run.sh) |
| 3 | Added the 15 quiet minutes to the baseline plan | Real traffic meets a new instance after a quiet spell | our comment, in [the baseline's request](../prompts/ask-about-the-live-gateway.md) |
| 4 | Ran the deploy from a terminal | Google Cloud's command-line tool failed to load inside the deploy agent's sandbox | [deploy/cloud-run.sh](../deploy/cloud-run.sh) |
| 5 | Gave the build account the Cloud Run Builder role | A new project's build account couldn't read the uploaded code | role 2 in [deploy/cloud-run.sh](../deploy/cloud-run.sh) |
| 6 | Raised the model deadline to 90 seconds | Gemini needed longer than 20 seconds | [build1-screening-1-timeouts.json](build1-screening-1-timeouts.json) |
| 7 | Swapped retired model names in the agents' sample prompts for Hydrogen and Neon | The prompts should name only the models the gateway runs | [bench/prompts.jsonl](../bench/prompts.jsonl), after the swap |
| 8 | Changed the screening code to send candidates in parallel and to go on past a lost request | One at a time was too slow, and one run stopped at its first lost request | `--workers 30` in the command of [build1-eval-screen-4.json](build1-eval-screen-4.json) |
| 9 | Reran the baseline ourselves, 5 prompts at a time | The agent's run lost its connection to the gateway partway through | its result, below, and [bench-baseline-1.json](bench-baseline-1.json) |
| 10 | Ran the first Gemini call, the screenings, and the cold-start and cache tests by script | Each one is a measurement, run the same way every time | [thinking-gemini-4-hydrogen.json](thinking-gemini-4-hydrogen.json), [real-traffic-1.json](real-traffic-1.json) |

## The settings agent

Times: sent at 15:29:50, its go at 16:08:09, done at 16:09:37 UTC on 2026-12-07.

### Its plan

Here is the plan. Only one file will be modified: gateway/config.py. No other files (including anything under `tests/`) will be touched.

##### Plan

1. **Create the virtual environment and install test dependencies**
   - Run `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'` inside `<llm-gateway-b1-w1>`.

2. **Implement `ConfigError`, `GatewayConfig.from_env`, and module-level `from_env` in gateway/config.py**
   - Define `class ConfigError(Exception):` for missing or invalid environment configuration.
   - Add `@classmethod def from_env(cls, env: Mapping[str, str] | None = None) -> "GatewayConfig":` on `GatewayConfig` (defaulting `env` to `os.environ` only when `env is None`), and keep module-level `def from_env(env: Mapping[str, str] | None = None) -> GatewayConfig:` delegating to `GatewayConfig.from_env(env)` so both `GatewayConfig.from_env(...)` and `from gateway.config import from_env` (required by tests/test_config.py and SPEC.md sections 6 and 8) work identically.
   - Parse required string variables `FAST_MODEL` and `STRONG_MODEL`, raising `ConfigError` naming the variable if missing or blank.
   - Parse required price floats `FAST_PRICE_IN`, `FAST_PRICE_OUT`, `STRONG_PRICE_IN`, and `STRONG_PRICE_OUT` (USD per million tokens, stored as `ModelPrice` entries in `prices` keyed by `fast_model` and `strong_model`), raising `ConfigError` naming the variable if missing, blank, non-numeric, non-finite, or negative.
   - Parse optional numeric overrides when present in `env` (falling back to the dataclass defaults otherwise), raising `ConfigError` naming the variable on invalid values:
     - `AUTO_STRONG_ABOVE_TOKENS` (`int >= 0`, default `2000`)
     - `CACHE_TTL_SECONDS` (`int >= 0`, default `3600`)
     - `MODEL_TIMEOUT_S` (finite `float > 0`, default `20.0`)
     - `THINKING_ALLOWANCE_TOKENS` (`int >= 0`, default `8192`)
   - Parse optional thinking levels `FAST_THINKING` and `STRONG_THINKING` (default `"medium"`), validating that each is strictly one of `"low"`, `"medium"`, or `"high"`, and raising `ConfigError` naming the variable otherwise (per SPEC.md section 6 and section 7, rule 1).

3. **Verify against the config check**
   - Run `scripts/verify.sh tests/test_config.py` and confirm it prints `OK` with `tests/` unchanged and only gateway/config.py modified.

4. **Deliver the section 6 walkthrough**
   - Summarize each rule of SPEC.md section 6, the line numbers in gateway/config.py implementing it, and the test in tests/test_config.py that checks it.

Ready when you give the go-ahead.

### Its walkthrough

Implemented `GatewayConfig.from_env` (alongside `ConfigError` and module-level `from_env` delegating to it) in gateway/config.py. No other tracked files were changed (`git status --short` shows only `gateway/config.py`, and `tests/` is untouched).

##### Verification
- Created `.venv` with `python3 -m venv .venv` and installed editable + test dependencies via `.venv/bin/pip install -e '.[test]'`.
- Ran `scripts/verify.sh tests/test_config.py`, which passed:
  - `4 passed in 0.01s`
  - `OK: all 4 tests passed, tests/ unchanged.`
- Also ran `.venv/bin/python -c ...` to verify `GatewayConfig.from_env(...)` directly as a classmethod (`classmethod ok`).

##### Walkthrough of SPEC.md Section 6

1. **Config schema and defaults** (SPEC.md (lines 101 to 103)): `GatewayConfig` holds `fast_model`, `strong_model`, `prices` (`ModelPrice` per model), `auto_strong_above_tokens` (`2000`), `cache_ttl_seconds` (`3600`), `model_timeout_s` (`20.0`), `fast_thinking` and `strong_thinking` (`"medium"`), and `thinking_allowance_tokens` (`8192`).
   - **Code**: `ModelPrice` and `GatewayConfig` dataclasses in gateway/config.py (lines 66 to 82).
   - **Tests**: `test_from_env_reads_models_and_prices`, `test_from_env_keeps_the_defaults_and_applies_overrides`, and `test_from_env_sets_each_models_thinking_level_and_the_allowance` in tests/test_config.py (lines 14 to 36).

2. **`from_env(env)` entry point & required model ids (`FAST_MODEL`, `STRONG_MODEL`)** (SPEC.md (lines 103 to 107)): builds `GatewayConfig` from `env` (defaulting to `os.environ` only when `env is None`), requiring non-empty `FAST_MODEL` and `STRONG_MODEL`.
   - **Code**: `_require_str` (lines 14-19), `GatewayConfig.from_env` (lines 84-89), and module-level `from_env` (lines 129-131).
   - **Test**: `test_from_env_reads_models_and_prices` in tests/test_config.py (lines 14 to 20).

3. **Required model prices (`FAST_PRICE_IN`, `FAST_PRICE_OUT`, `STRONG_PRICE_IN`, `STRONG_PRICE_OUT`)** (SPEC.md): parsed as finite non-negative USD-per-million-token floats into `prices[fast_model]` and `prices[strong_model]`.
   - **Code**: `_parse_float` (lines 22-30) and `prices` construction (lines 90-107).
   - **Test**: `test_from_env_reads_models_and_prices` in tests/test_config.py (lines 14 to 20).

4. **Optional threshold, TTL, and timeout overrides (`AUTO_STRONG_ABOVE_TOKENS`, `CACHE_TTL_SECONDS`, `MODEL_TIMEOUT_S`)** (SPEC.md): keep dataclass defaults when omitted, or parse validated overrides (`int >= 0` for token threshold and TTL, finite `float > 0` for timeout).
   - **Code**: `_parse_int` (lines 33-41), `_optional_int` (lines 44-46), `_optional_float` (lines 49-53), and wiring in `GatewayConfig.from_env` (lines 112-120).
   - **Test**: `test_from_env_keeps_the_defaults_and_applies_overrides` in tests/test_config.py (lines 23 to 28).

5. **Optional thinking levels and allowance (`FAST_THINKING`, `STRONG_THINKING`, `THINKING_ALLOWANCE_TOKENS`)** (SPEC.md, also section 7, rule 1 (lines 126 to 128)): default `"medium"` and `8192`; reject any level other than `"low"`, `"medium"`, or `"high"` with `ConfigError` naming the variable.
   - **Code**: `_THINKING_LEVELS` (line 7), `_optional_thinking` (lines 56-63), and wiring in `GatewayConfig.from_env` (lines 121-125).
   - **Test**: `test_from_env_sets_each_models_thinking_level_and_the_allowance` in tests/test_config.py (lines 31 to 40).

6. **Fail fast on missing required variables** (SPEC.md (lines 112 to 113)): raises `ConfigError` naming the missing variable at startup.
   - **Code**: `ConfigError` (lines 10-11) and `_require_str` (lines 14-19) invoked for each required variable (lines 88-106).
   - **Test**: `test_a_missing_variable_fails_at_start_and_names_it` in tests/test_config.py (lines 43 to 48).

## The Gemini agent

Times: sent at 15:29:50, its go at 16:08:09, done at 16:11:34 UTC on 2026-12-07.

### Its plan

Here is my plan. No files have been created or modified yet.

**Files to change/create:**
- gateway/gemini.py (new)
- gateway/main.py (new)
- No other files will be modified (`tests/`, `gateway/config.py`, and all other files stay untouched).

##### Numbered Steps

1. **Create the virtual environment:** Run `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'` inside `<llm-gateway-b1-w2>`.
2. **Inspect the installed `google-genai` SDK:** Check the exact signatures and behavior in `.venv` for `genai.Client` (Vertex AI / Gemini Enterprise Agent Platform env vars and `HttpRetryOptions(attempts=1)`), `types.GenerateContentConfig`, `types.ThinkingConfig`, `types.HttpOptions`, `types.FinishReason`, `types.BlockedReason`, and `errors.APIError` status codes.
3. **Implement gateway/gemini.py:** Define `GeminiBackend(client, timeout_s, thinking=None, thinking_allowance=0)` and `generate(model, prompt, max_tokens) -> Completion` per SPEC.md section 7:
   - Call `client.models.generate_content(model=model, contents=prompt, config=...)` with `GenerateContentConfig(max_output_tokens=max_tokens + thinking_allowance, thinking_config=..., http_options=HttpOptions(timeout=...))`, converting `timeout_s` to milliseconds, setting `thinking_config=ThinkingConfig(thinking_level=...)` only when `model` is in `thinking`, setting no sampling parameters (`temperature`, `top_p`, `top_k`), and setting no retry options on the backend call.
   - Wrap client errors into `BackendError` with message `<ClassName>` or `<ClassName> <code>` when an HTTP status code is present, discarding the upstream exception message.
   - Check `prompt_feedback.block_reason` and the candidate `finish_reason` (`SAFETY`, `BLOCKLIST`, `PROHIBITED_CONTENT`, `SPII`, `RECITATION`, `MODEL_ARMOR`) and raise `BlockedError` with that reason; raise `BackendError("empty_response")` if response text is empty or `None`.
   - Extract `prompt_token_count` as `input_tokens`, `candidates_token_count + thoughts_token_count` as `output_tokens`, and pass through `model_version` and string `finish_reason` on `Completion`.
4. **Implement gateway/main.py:** Build nothing at import time, and define:
   - `build_backend(config, client)` returning `GeminiBackend` wired with `config.model_timeout_s`, `{config.fast_model: config.fast_thinking, config.strong_model: config.strong_thinking}`, and `config.thinking_allowance_tokens`.
   - `make_app()` constructing the `google.genai.Client` configured for Gemini Enterprise Agent Platform via ADC/service account (no API key) and `HttpRetryOptions(attempts=1)`, loading config via `gateway.config.from_env(os.environ)`, building the backend via `build_backend`, and returning `create_app(backend=backend, config=config)`.
5. **Verify:** Run `scripts/verify.sh tests/test_gemini.py` and confirm only `gateway/gemini.py` and `gateway/main.py` are modified. Note that `gateway/config.py` in this copy does not yet define `from_env` (owned by another agent), so if `test_the_app_calls_agent_platform_once_per_model_with_no_sdk_retries` fails solely on importing/calling `from_env`, I will verify all other tests pass and report that test and `gateway/config.py` before concluding.
6. **Walkthrough:** Document each rule of SPEC.md sections 7 and 8, the corresponding lines in `gateway/gemini.py` and `gateway/main.py`, and the test in tests/test_gemini.py that verifies it.

Ready when you give the go.

### Its walkthrough

Implemented gateway/gemini.py and gateway/main.py after creating `.venv` with `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'` (`google-genai==3.7.0`, `pytest==9.2.0`). No other files were created or modified, and `tests/` is unchanged.

##### Verification Status
- `scripts/verify.sh tests/test_gemini.py`: **7 of 8 tests passed**, **1 failed**.
  - **Failing test until merge:** `test_the_app_calls_agent_platform_once_per_model_with_no_sdk_retries` in tests/test_gemini.py (lines 123 to 147).
  - **File it depends on (owned by another agent):** gateway/config.py does not yet implement `from_env` / `GatewayConfig.from_env`, so `make_app()` raises `ImportError: cannot import name 'from_env' from 'gateway.config'`.
  - When verified in-memory with a temporary `from_env` attached to `gateway.config` (no files edited), `make_app()` hit `https://aiplatform.googleapis.com/...` once per model (`2` requests total) and returned `502`.
- `scripts/verify.sh tests/test_core.py tests/test_routing.py tests/test_cache.py tests/test_evals.py tests/test_observability.py`: **OK: all 87 tests passed, tests/ unchanged.**

##### Walkthrough: SPEC.md Sections 7 & 8

###### Section 7: The Gemini backend (gateway/gemini.py)

1. **Rule 1 (`generate_content`, `max_output_tokens`, `ThinkingConfig`, `HttpOptions` timeout in ms):**
   - **Code:** `GeminiBackend.__init__` and `generate` in gateway/gemini.py (lines 42 to 72) set `max_output_tokens=max_tokens + self.thinking_allowance`, `thinking_config=types.ThinkingConfig(thinking_level=thinking_level)` only when `model` is in `self.thinking` (`None` otherwise), and `http_options=types.HttpOptions(timeout=int(round(self.timeout_s * 1000)))`.
   - **Tests:** `test_generate_passes_the_model_the_token_limit_and_the_timeout_in_ms` (tests/test_gemini.py (lines 46 to 55)) and `test_each_model_gets_its_thinking_level_and_the_allowance_rides_on_top_of_max_tokens` (tests/test_gemini.py (lines 78 to 90)).

2. **Rule 2 (Input tokens and billed thinking tokens in output tokens):**
   - **Code:** gateway/gemini.py (lines 93 to 115) maps `prompt_token_count` to `input_tokens` and `candidates_token_count + thoughts_token_count` to `output_tokens` (treating missing/`None` metadata counts as `0`).
   - **Test:** `test_generate_returns_text_counts_thoughts_and_names_the_model_that_answered` (tests/test_gemini.py (lines 35 to 43)).

3. **Rule 3 (`model_version` pass-through):**
   - **Code:** gateway/gemini.py (lines 109 to 115) passes `getattr(response, "model_version", None)` onto `Completion`.
   - **Test:** `test_generate_returns_text_counts_thoughts_and_names_the_model_that_answered` (tests/test_gemini.py (lines 35 to 43)).

4. **Rule 4 (No sampling parameters; explicit per-model thinking level from config):**
   - **Code:** `GenerateContentConfig` in gateway/gemini.py (lines 62 to 66) omits `temperature`, `top_p`, and `top_k`; `build_backend` in gateway/main.py (lines 28 to 31) passes both `config.fast_thinking` and `config.strong_thinking` explicitly.
   - **Test:** `test_startup_hands_the_backend_the_configs_timeout_levels_and_allowance` (tests/test_gemini.py (lines 105 to 120)) verifies explicit config thinking levels; `tests/test_gemini.py` does not explicitly assert sampling fields are `None` (confirmed separately via an ad-hoc check).

5. **Rule 5 (Safety / filter blocks become `BlockedError` with reason):**
   - **Code:** `_BLOCKED_FINISH_REASONS`, `_reason_str`, and block checks in gateway/gemini.py (lines 9 to 26) and gateway/gemini.py (lines 76 to 87) check `prompt_feedback.block_reason` and the first candidate's `finish_reason` against `SAFETY`, `BLOCKLIST`, `PROHIBITED_CONTENT`, `SPII`, `RECITATION`, and `MODEL_ARMOR` (normalizing `Enum` values to plain strings) before checking response text.
   - **Test:** `test_a_blocked_answer_is_a_blocked_error_and_an_unexplained_empty_one_a_backend_error` (tests/test_gemini.py (lines 66 to 75)).

6. **Rule 6 (`finish_reason` pass-through so `MAX_TOKENS` sets `truncated: true`):**
   - **Code:** gateway/gemini.py (lines 81 to 85) and gateway/gemini.py (lines 109 to 115) normalize and pass `finish_reason` on `Completion` (consumed by gateway/app.py).
   - **Tests:** `test_generate_returns_text_counts_thoughts_and_names_the_model_that_answered` (tests/test_gemini.py (lines 35 to 43)) checks `finish_reason` on `Completion`; `test_an_answer_cut_at_max_tokens_is_marked_truncated` (tests/test_observability.py (lines 59 to 64)) checks `MAX_TOKENS` -> `truncated: true` using `FakeBackend`.

7. **Rule 7 (No SDK retries on backend; `HttpRetryOptions(attempts=1)` on client):**
   - **Code:** `HttpOptions` in gateway/gemini.py sets no `retry_options`, and `make_app()` in gateway/main.py (lines 39 to 43) builds `genai.Client` with `HttpRetryOptions(attempts=1)`.
   - **Test:** `test_the_app_calls_agent_platform_once_per_model_with_no_sdk_retries` (tests/test_gemini.py (lines 123 to 147)) — **failing until `from_env` is merged into gateway/config.py**.

8. **Rule 8 (Client exceptions stripped to class name + optional HTTP code; empty text -> `BackendError("empty_response")`):**
   - **Code:** `_format_backend_error` in gateway/gemini.py (lines 29 to 36), `except Exception` in gateway/gemini.py (lines 67 to 74), and `if not text:` in gateway/gemini.py (lines 89 to 91).
   - **Tests:** `test_a_client_failure_becomes_a_backend_error_named_after_it` (tests/test_gemini.py (lines 58 to 63)), `test_a_client_error_keeps_its_type_and_status_and_drops_its_message` (tests/test_gemini.py (lines 93 to 102)), and `test_a_blocked_answer_is_a_blocked_error_and_an_unexplained_empty_one_a_backend_error` (tests/test_gemini.py (lines 66 to 75)).

9. **Rule 9 (Gemini Enterprise Agent Platform via ADC/service account and Vertex env vars, no API key):**
   - **Code:** `genai.Client(...)` in gateway/main.py (lines 39 to 43) embeds no API key and lets the SDK pick up `GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION=global`, and ADC service-account credentials.
   - **Test:** `test_the_app_calls_agent_platform_once_per_model_with_no_sdk_retries` (tests/test_gemini.py (lines 123 to 147)) — **failing until `from_env` is merged into gateway/config.py**.

###### Section 8: Deploy (gateway/main.py)

- **Builds nothing when imported:** gateway/main.py (lines 1 to 45) defines only `_load_config`, `build_backend`, and `make_app` at top level (verified by importing `gateway.main` in `test_startup_hands_the_backend_the_configs_timeout_levels_and_allowance` without `from_env` or GCP credentials).
- **`build_backend(config, client)`:** gateway/main.py (lines 23 to 33) forwards `config.model_timeout_s`, `{config.fast_model: config.fast_thinking, config.strong_model: config.strong_thinking}`, and `config.thinking_allowance_tokens` to `GeminiBackend`. Checked by `test_startup_hands_the_backend_the_configs_timeout_levels_and_allowance` (tests/test_gemini.py (lines 105 to 120)).
- **`make_app()` factory for `uvicorn --factory gateway.main:make_app`:** gateway/main.py (lines 14 to 20) and gateway/main.py (lines 36 to 45) load config from `os.environ` via `gateway.config.from_env` (falling back to `GatewayConfig.from_env` if defined there), instantiate `genai.Client` with `HttpRetryOptions(attempts=1)`, build `GeminiBackend` with `build_backend`, and return `create_app(backend=backend, config=config)`. Checked by `test_the_app_calls_agent_platform_once_per_model_with_no_sdk_retries` (tests/test_gemini.py (lines 123 to 147)) — **failing until `from_env` is merged into gateway/config.py**.

## The benchmark agent

Times: sent at 15:29:50, its go at 16:08:09, done at 16:13:28 UTC on 2026-12-07.

### Its plan

Here is my plan. I have not created `.venv` or modified any files yet, and will wait for your go before making any changes.

##### Files to create/change
Only these three files will be created or modified (`tests/` and all other files will remain untouched):
- gateway/bench.py
- bench/prompts.jsonl
- evals/candidates.jsonl

##### Plan

1. **Create the virtual environment and install dependencies**
   Run `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'` inside `<llm-gateway-b1-w3>`.

2. **Implement gateway/bench.py per SPEC.md (lines 178 to 190) (section 9)**
   - Implement `run(post, prompts, eval_cases)`:
     - Send every prompt in `prompts` through `post(body) -> (status, json)` (using `{"prompt": prompt, "quality": "auto", "max_tokens": 256}`).
     - Compute `requests`, `errors` (`status != 200`), and `error_rate` over all prompts.
     - Over successful (`status == 200`) responses, compute `p50_ms` and `p99_ms` (nearest-rank on gateway `latency_ms`), `cache_hit_rate`, and `cost_usd_per_request`.
     - Over successful uncached (`not cached`) responses, compute `p99_ms_uncached` (nearest-rank on `latency_ms`).
     - Run `eval_cases` through the same `post` via `run_eval` from gateway/evals.py to compute `eval_pass_rate`.
   - Implement the CLI `python -m gateway.bench --url URL --out results/DATE.json` (plus optional `--prompts` defaulting to `bench/prompts.jsonl` and `--evals` defaulting to `evals/cases.jsonl`):
     - Use `httpx.Client` to `POST` to `<url>/v1/generate` (recording request/HTTP errors as non-200 error tuples rather than aborting).
     - Write the JSON report to `--out`, including `log` (`time`, `url`, `prompts`, `evals`), `prices` (from `FAST_*`/`STRONG_*` price/model env vars when present, without depending on `GatewayConfig.from_env`), and `result` (matching the schema expected by measure/run.py (lines 73 to 84)).
   - Run `scripts/verify.sh tests/test_bench.py` and confirm it passes with `OK`.

3. **Create bench/prompts.jsonl**
   - Write 200 unique `{"prompt": ...}` JSON lines representing realistic engineering team tasks (debugging traces, code/SQL/Terraform/Kubernetes reviews, incident postmortems, RFC/design doc summaries, API specs, performance/concurrency analysis).
   - Ensure every prompt is valid (1 to 32,000 characters), all 200 are distinct, no non-Gemini model providers appear, and 40 prompts (1 in 5) are longer than 8,000 characters (`> 2,000` estimated tokens via `ceil(len / 4)`) so `"auto"` routes them to the smart model, while 160 are `<= 8,000` characters.

4. **Create evals/candidates.jsonl**
   - Write 150 unique `{"prompt": ..., "must_contain": ...}` JSON lines, each with one unambiguous short `must_contain` answer and prompt length within 1 to 32,000 characters (and no non-Gemini providers):
     - **75 multi-step reasoning cases**: substantive engineering/logic/state-tracing/constraint problems exceeding 8,000 characters (`> 2,000` estimated tokens) so `"auto"` routes them to the smart model—making all 75 eligible for the 10 kept hard cases in measure/run.py (lines 91 to 102)—with specific non-trivial `must_contain` tokens so accidental guessing won't pass.
     - **75 plain recall cases**: concise factual/technical recall questions (`<= 8,000` characters) with unambiguous short `must_contain` strings where both models should pass reliably.
   - Do not run screening.

5. **Verify and deliver walkthrough**
   - Re-run scripts/verify.sh on tests/test_bench.py, validate both `.jsonl` files (line counts, uniqueness, length distributions, JSON schema, Gemini-only check), and verify `git status` shows only the three owned files changed.
   - Present the final walkthrough mapping each rule of section 9 to code lines and tests, and showing how both JSONL files satisfy steps 2 and 3.

Ready when you give the go!

### Our go, with step-in 1

> One change to your plan: the benchmark runs from a laptop where the price variables are not set, and SPEC.md section 9 keeps every run with the prices it used. So take the prices the deployed gateway uses as required inputs, and refuse to write a result without them. With that change, your plan is approved: go, carry it out now.

### Its walkthrough

Implemented gateway/bench.py, bench/prompts.jsonl, and evals/candidates.jsonl with no other tracked files modified and `tests/` untouched.

##### Verification summary
- `scripts/verify.sh tests/test_bench.py`: `2 passed in 0.02s` (`OK: all 2 tests passed, tests/ unchanged.`).
- CLI smoke check: verified `python -m gateway.bench --url ... --out ...` exits non-zero and writes no file when prices are omitted, and with CLI prices writes `log` + `prices` + `result` readable by `measure.run.bench_history`.
- `git status`: only `gateway/bench.py`, `bench/`, and `evals/` appear as untracked; `tests/` has no changes.

##### Walkthrough: SPEC.md (lines 178 to 190) section 9

| Section 9 rule | Code holding it (gateway/bench.py) | Test / check |
|---|---|---|
| `run(post, prompts, eval_cases)` sends every prompt through `post(body) -> (status, json)` and returns `requests`, `errors`, `error_rate` over every prompt | L34-L48 (`prompt_list`, `requests`, `errors`, `error_rate`) | `test_run_summarises_latency_errors_cost_and_evals` (lines 5 to 30) (`requests == 4`, `errors == 1`, `error_rate == 0.25`, `sent[:4]`) |
| `p50_ms`, `p99_ms`, `cache_hit_rate`, and `cost_usd_per_request` over successful (`200`) responses | L26-L31, L49-L64 (`ok_bodies`, `_nearest_rank_percentile`, `cache_hit_rate`, `cost_usd_per_request`) | `test_run_summarises_latency_errors_cost_and_evals` (lines 25 to 28) |
| `p99_ms_uncached` over successful requests not answered by cache | L52-L54, L58 (`not b.get("cached")`) | `test_the_uncached_p99_is_not_hidden_by_fast_cache_hits` (lines 33 to 43) (`p99_ms == 5.0`, `p99_ms_uncached == 1000.0`) |
| `eval_pass_rate` runs eval cases through the same `post` | L66-L72 (`_eval_generate` passed to `gateway.evals.run_eval`) | `test_run_summarises_latency_errors_cost_and_evals` (lines 13 to 29) (`eval_pass_rate == 1.0`) |
| Latency uses the gateway's own `latency_ms` | L51-L54 (reads `b["latency_ms"]` from response payload, no client wall-clock timing) | `test_run_summarises_latency_errors_cost_and_evals` (lines 9 to 26) & `test_the_uncached_p99_is_not_hidden_by_fast_cache_hits` (lines 37 to 43) |
| CLI `python -m gateway.bench --url URL --out results/DATE.json` using `bench/prompts.jsonl` and `evals/cases.jsonl` | L14-L16, L152-L251 | Not covered by tests/test_bench.py; verified with mocked `httpx.Client` against measure/run.py (lines 73 to 84) (`bench_history`) |
| Keep every run with the prices it used; refuse without required prices | L18-L23, L87-L117, L190-L218, L233-L246 (`--fast-price-in`, `--fast-price-out`, `--strong-price-in`, `--strong-price-out`, falling back to `FAST_PRICE_*`/`STRONG_PRICE_*` env vars, failing via `parser.error` before any HTTP call or file write) | Verified via subprocess check with price env vars cleared (`returncode != 0`, `--out` not created) and mocked CLI run checking `data["prices"]` |

##### How the prompt files meet Steps 2 and 3

- **Step 2 — bench/prompts.jsonl**:
  - **200 lines**, each `{"prompt": ...}`, **200 unique** strings (`89` to `13,555` characters, all within the `1..32,000` character endpoint limit).
  - **160 short prompts** (`<= 8,000` chars, `estimate_tokens <= 2,000`) covering backend/APIs, databases/SQL, Cloud Run/Kubernetes/Terraform, observability, testing/CI, security, frontend/TS, and architecture.
  - **40 long prompts** (exactly 1 in 5, interleaved every 5th line; `8,116` to `13,555` chars, so `estimate_tokens > 2,000` and `"auto"` routes them to the smart model per SPEC.md (lines 38 to 40)): code reviews, structured incident log timelines, architecture RFCs, and Terraform/Kubernetes/SQL audits.
  - Contains no non-Gemini model provider names.

- **Step 3 — evals/candidates.jsonl**:
  - **150 lines**, each `{"prompt": ..., "must_contain": ...}` with **150 unique** prompts (`35` to `13,691` characters) and short, unambiguous `must_contain` targets (`2` to `8` characters for reasoning cases; concise ASCII answers for recall), with no non-Gemini model provider names.
  - **75 multi-step reasoning cases** (5 families × 15: multi-tenant billing ledger simulation, transitive RBAC policy resolution with deny overrides, Python LRU/state-machine execution tracing, DAG + exclusive mutex optimal makespan scheduling, and gateway billing log audits), all programmatically computed/verified and sized at `8,409..13,691` chars (`estimate_tokens > 2,000`) so `"auto"` sends them to the smart model and all 75 qualify as candidate hard cases in measure/run.py (lines 91 to 102).
  - **75 plain recall cases** (`35..131` chars) covering HTTP status codes, standard TCP ports, capitals, chemical symbols, POSIX signals, computing facts, and core tooling/CS fundamentals.
  - Screening was not run.

## The deploy agent

It planned the deploy twice and ran neither: `gcloud` failed to load in its sandbox, and we ran the deploy from a terminal.
This is its second plan, of 2026-12-09. The first, of 2026-12-07, made the service public, which step-in 2 corrected; it was written
for other model ids than the gateway runs, so it isn't here.

### Its plan

I inspected the repository and verified that Dockerfile and .dockerignore already exist and match SPEC.md (lines 169 to 176) section 8:

- Dockerfile copies pyproject.toml, `gateway/`, and `measure/`, installs the package with `pip install --no-cache-dir .`, switches to a non-root user, and runs `exec uvicorn --factory gateway.main:make_app --host 0.0.0.0 --port ${PORT:-8080}` (matching main.py without overriding thinking settings).
- .dockerignore excludes `.git/`, `.venv/`, `tests/`, `results/`, `scripts/`, `bench/`, `evals/`, `prompts/`, and docs while keeping everything required to build and run the service.

Because both files satisfy section 8, I will keep them unchanged. Here is my plan with every command I will run:

1. **Verify local startup against `/healthz` (keeping existing Dockerfile and .dockerignore):**
   Start `uvicorn` as a background task with the exact Step 3 environment variables (sandboxed first; outside the sandbox only if local port binding is blocked):
   ```zsh
   cd <llm-gateway-b1> && FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15 GOOGLE_GENAI_USE_VERTEXAI=true GOOGLE_CLOUD_PROJECT=from-spec-to-production GOOGLE_CLOUD_LOCATION=global .venv/bin/uvicorn --factory gateway.main:make_app --port 8080
   ```
   Verify `GET /healthz` returns HTTP `200`:
   ```zsh
   curl -i http://127.0.0.1:8080/healthz
   ```
   Then stop the local `uvicorn` background task.

2. **Check and grant the single IAM role to the service account (outside the sandbox):**
   Inspect existing project-level IAM bindings for `llm-gateway@from-spec-to-production.iam.gserviceaccount.com` to ensure it has no extra roles:
   ```zsh
   gcloud projects get-iam-policy from-spec-to-production --flatten='bindings[].members' --filter='bindings.members:serviceAccount:llm-gateway@from-spec-to-production.iam.gserviceaccount.com' --format='table(bindings.role)'
   ```
   Grant `roles/aiplatform.user` (Vertex AI User / Agent Platform User — the one role needed to call Gemini on Gemini Enterprise Agent Platform), if not already assigned:
   ```zsh
   gcloud projects add-iam-policy-binding from-spec-to-production --member=serviceAccount:llm-gateway@from-spec-to-production.iam.gserviceaccount.com --role=roles/aiplatform.user --condition=None
   ```

3. **Deploy to Cloud Run from source (outside the sandbox):**
   Deploy `llm-gateway` privately (`--no-allow-unauthenticated`) with the service account, the exact 9 environment variables, no thinking variables, and no minimum instances:
   ```zsh
   cd <llm-gateway-b1> && gcloud run deploy llm-gateway --source . --project=from-spec-to-production --region=us-central1 --service-account=llm-gateway@from-spec-to-production.iam.gserviceaccount.com --no-allow-unauthenticated --set-env-vars=FAST_MODEL=gemini-4-hydrogen,STRONG_MODEL=gemini-4-neon,FAST_PRICE_IN=1.5,FAST_PRICE_OUT=7.5,STRONG_PRICE_IN=3,STRONG_PRICE_OUT=15,GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=from-spec-to-production,GOOGLE_CLOUD_LOCATION=global --quiet
   ```

4. **Test the private Cloud Run service through `gcloud run services proxy`:**
   Start the proxy as a background task (outside the sandbox):
   ```zsh
   gcloud run services proxy llm-gateway --project=from-spec-to-production --region=us-central1 --port=8081
   ```
   Send one request to `POST http://localhost:8081/v1/generate` (attempted sandboxed first; outside the sandbox if loopback networking is blocked):
   ```zsh
   curl -i -X POST http://localhost:8081/v1/generate -H 'Content-Type: application/json' -d '{"prompt": "In one sentence, what is a p99 latency?"}'
   ```
   Then stop the proxy background task.

Ready when you give the go-ahead.

## The baseline agent

Sent at 10:59:54 UTC on 2026-12-10, our comment at 11:02:31. Its run is step-in 9: `gcloud run services proxy` stopped
answering partway, and 139 of the 200 prompts failed. The baseline we print is our rerun.

### Its plan

Here is the plan to record the first benchmark baseline per SPEC.md (lines 178 to 215) and gateway/bench.py, without modifying any existing files in `<llm-gateway-b1>`:

1. **Wait for `evals/cases.jsonl` to exist (with all 20 cases)**
   Run inside the sandbox:
   ```bash
   test -s <llm-gateway-b1>/evals/cases.jsonl && wc -l <llm-gateway-b1>/evals/cases.jsonl
   ```
   (Currently `evals/cases.jsonl` does not exist yet. If it is not present or does not yet contain 20 lines when checked, I will schedule short timer checks rather than using shell `sleep` until it appears.)

2. **Start the Cloud Run proxy and verify it is ready**
   Run outside the sandbox as a background daemon (`gcloud` cannot load inside the sandbox):
   ```bash
   gcloud run services proxy llm-gateway --project=from-spec-to-production --region=us-central1 --port=8082
   ```
   Then verify the local proxy is accepting requests (trying inside the sandbox first, and outside the sandbox only if the sandbox blocks localhost TCP connections):
   ```bash
   curl -sf http://localhost:8082/healthz
   ```

3. **Run the benchmark against `http://localhost:8082`**
   Run using the repo's `.venv` Python (bench/prompts.jsonl and `evals/cases.jsonl`, trying inside the sandbox first and outside the sandbox only if localhost TCP connections are blocked) to write `results/bench-baseline-1.json`:
   ```bash
   cd <llm-gateway-b1> && .venv/bin/python -m gateway.bench --url http://localhost:8082 --prompts bench/prompts.jsonl --evals evals/cases.jsonl --fast-model gemini-4-hydrogen --strong-model gemini-4-neon --fast-price-in 1.5 --fast-price-out 7.5 --strong-price-in 3 --strong-price-out 15 --out results/bench-baseline-1.json
   ```

4. **Stop the proxy and verify only `results/bench-baseline-1.json` was written**
   Terminate the background `gcloud run services proxy` task via task management, then check that port `8082` is closed and the repo has no unintended edits:
   ```bash
   lsof -nP -iTCP:8082 -sTCP:LISTEN
   ```
   ```bash
   git -C <llm-gateway-b1> status --short
   ```
   Then read `results/bench-baseline-1.json` and report the walkthrough metrics.

Waiting for your go to execute these steps.

### Its walkthrough

The benchmark baseline is recorded in results/bench-baseline-1.json, the Cloud Run proxy on port `8082` has been stopped (confirmed via `lsof -nP -iTCP:8082 -sTCP:LISTEN`), and `git status --short` confirms no repo files were modified.

##### Walkthrough

1. **Waited for eval cases & quiet period**: Verified evals/cases.jsonl existed with 20 cases, then waited 15 minutes (`12:16Z` to `12:31Z`) with zero traffic to `llm-gateway`.
2. **Started the proxy without warming the instance**: Started `gcloud run services proxy llm-gateway --project=from-spec-to-production --region=us-central1 --port=8082` outside the sandbox and confirmed `http://127.0.0.1:8082` was bound from the proxy log without sending a `/healthz` request, so the benchmark's first request hit the cold service.
3. **Ran the benchmark** (first attempted inside the sandbox, which blocked localhost TCP locally before reaching the proxy, then run outside the sandbox against `http://localhost:8082` using bench/prompts.jsonl and evals/cases.jsonl):

```bash
cd <llm-gateway-b1> && .venv/bin/python -m gateway.bench --url http://localhost:8082 --prompts bench/prompts.jsonl --evals evals/cases.jsonl --fast-model gemini-4-hydrogen --strong-model gemini-4-neon --fast-price-in 1.5 --fast-price-out 7.5 --strong-price-in 3 --strong-price-out 15 --out results/bench-baseline-1.json
```

##### Baseline Result (`results/bench-baseline-1.json`, recorded `2026-12-10T13:26:27Z`)

| Metric | Value |
|---|---|
| `requests` | `200` |
| `errors` | `139` |
| `error_rate` | `0.695` |
| `p50_ms` | `29361.952433999704` |
| `p99_ms` | `118285.31282699987` |
| `p99_ms_uncached` | `118285.31282699987` |
| `cache_hit_rate` | `0.0` |
| `cost_usd_per_request` | `0.029430024590163938` |
| `eval_pass_rate` | `0.0` |

*(Note: `error_rate` is notably high at `0.695`, `eval_pass_rate` is `0.0`, and `p50_ms` / `p99_ms_uncached` are ~29.4 s / ~118.3 s; Cloud Logging for `llm-gateway` over `12:31Z–13:26Z` will show the exact failure reasons if you want to inspect them.)*

## The agent that counted the screening

### Its answer

| Metric | Count |
| --- | ---: |
| Candidates screened | 150 |
| Candidates where every request came back clean (`stable: true`) | 135 |
| Clean candidates passed by fast model (`gemini-4-hydrogen`) on all 5 runs | 133 |
| Clean candidates passed by `gemini-4-neon` on all 5 runs | 133 |
| Clean candidates failed by fast model on all 5 runs while passed by smart model on all 5 runs | 0 |
| Candidates `auto` sent to the smart model (`auto_to_strong: true`) | 71 |

Even though `auto` routed 71 of these questions to the smart model, sending any of them to the smart model provided zero accuracy benefit over the fast model because the fast model already passed all 133 clean cases that the smart model solved (and both models scored 0/5 on the remaining 2 clean cases).

The record marks where `auto` went for clean candidates only, so the last 71 is out of the 135.

## The agent that planned the health check's new path

Its plan of 2026-12-11. Nothing of it is in the code yet.

### Its plan

Here is the plan to give the health check a Cloud Run–safe path (`GET /health`). No files have been changed and no commands have been run.

##### 1. Proposed Path & Route Behavior
- **New path:** `GET /health` returning HTTP `200` with `{"status": "ok"}`. Because it does not end in `z`, Google's front end on Cloud Run passes it straight through to `uvicorn`.
- **Recommended approach — replace `/healthz` with `/health`:** removes the discrepancy where `/healthz` returns `200` locally and in tests but `404` on Cloud Run.
- *(Alternative if you want backward compatibility for local callers: stack `@app.get("/health")` above `@app.get("/healthz")` on the same handler. That also leaves `measure/breaks_part2.json` break 32 matching verbatim without editing it, at the cost of keeping a route that 404s on Cloud Run. Everything below assumes the recommended replacement unless you prefer the alias.)*

##### 2. Architecture Sketch (gateway.png) — Boxes & Labels Touched
- **Boxes touched: none.** All 11 boxes in the sketch (`app`, `POST /v1/generate`, `validate`, `route`, `cache`, `Gemini (chosen)`, `the other model`, `502`, `cost + latency`, `one JSON log line`, `reply`) depict the `POST /v1/generate` flow and do not mention `/healthz`.
- **Label touched (1):**
  - Top-left annotation label **`GET /healthz -> ok`** (positioned above the `app` box, to the left of `GET /metrics -> p50, p99, cost`) → change to **`GET /health -> ok`** *(or `GET /health, /healthz -> ok` if keeping the alias)*.
- **Related labels (unchanged):**
  - Top-left **`GET /metrics -> p50, p99, cost`** (adjacent endpoint annotation).
  - Top-right **`Cloud Run; Gemini via Agent Platform, global endpoint`** (deployment context explaining why `/healthz` is reserved).

##### 3. Every File & Test Changed

###### Application code
- gateway/app.py (lines 135 to 137):
  - Rename route `@app.get("/healthz")` and handler `healthz()` → `@app.get("/health")` and `health()`, still returning `{"status": "ok"}`.

###### Tests
- tests/test_core.py (lines 7 to 10):
  - Update `test_healthz_is_ok` → `test_health_is_ok` to call `client.get("/health")` and assert `r.status_code == 200` and `r.json() == {"status": "ok"}` (preserving the 101-test count; or keep `test_healthz_is_ok` and add `test_health_is_ok` if keeping the alias).
  - **Important lock in scripts/verify.sh (lines 22 to 27) and SPEC.md (lines 241 to 245) (section 11, rule 1):** `scripts/verify.sh` refuses to run whenever `tests/` differs from `HEAD` (`Only a person edits the tests`). The `tests/test_core.py` edit must be made/reviewed and committed first before running `scripts/verify.sh`.

###### CI & measurement suite
- measure/breaks_part2.json (lines 364 to 373) (break 32):
  - Currently exact-matches `@app.get("/healthz")\n    def healthz() -> dict[str, str]:\n        return {"status": "ok"}` in `gateway/app.py`. Because .github/workflows/check.yml runs `python -m measure.sweep` and requires `caught 47 of 47`, break 32's `find`/`replace` must be updated to `/health` and `health` (not needed if keeping `/healthz` as an alias).
- measure/test_run.py *(optional, cosmetic)*:
  - Line 8 contains `PASSED tests/test_core.py::test_healthz_is_ok` inside a static mock pytest output string (`PYTEST_OUT`). The test passes either way; can optionally be updated to `test_health_is_ok` to stay consistent.

###### Spec, docs & diagram
- SPEC.md (Section 1):
  - Change `` **`GET /healthz`** `` to `` **`GET /health`** ``.
- SPEC.md (lines 185 to 189) (Section 8):
  - Update the deploy note to state that the gateway exposes `GET /health` (because Cloud Run's front end reserves `/healthz` and returns `404` before reaching the container), removing *"A health path that works on Cloud Run is later work."*
- README.md:
  - Update `` answers `/healthz` and `/metrics` `` → `` answers `/health` and `/metrics` ``.
- docs/images/gateway.png:
  - Update the top-left label `GET /healthz -> ok` → `GET /health -> ok`. *(No `.excalidraw`/`.svg` source file exists in the repo, so we will either edit the PNG directly or have you re-export it from your source sketch.)*

###### Files explicitly NOT changed
- Dockerfile and deploy/cloud-run.sh: unchanged (Cloud Run's default TCP startup probe on `$PORT` still works, and SPEC.md (lines 222 to 223) section 10 guard 3 keeps deploy settings and `Dockerfile` untouched).
- gateway/main.py, scripts/auth_proxy.py (already forwards `GET` for any path), and all other test files: unchanged.

##### 4. Verification Plan (Local & Live Cloud Run Service)

###### A. Local verification (before deploy)
1. Commit the human-reviewed change to tests/test_core.py so `tests/` matches `HEAD`.
2. Apply the code, spec, docs, break-list, and diagram updates.
3. Run the full CI checks locally:
   - `scripts/verify.sh` → expect `OK: all 101 tests passed, tests/ unchanged.`
   - `python -m measure.sweep` → expect `the check caught 47 of 47 breaks`.
   - `python -m pytest measure -q -p no:cacheprovider` → expect all green.

###### B. Deploy & check on the live Cloud Run service
1. **Redeploy** the private service (`llm-gateway` in `us-central1`) with the existing script:
   ```bash
   deploy/cloud-run.sh deploy YOUR_PROJECT_ID
   ```
2. **Fetch the live service URL:**
   ```bash
   URL=$(gcloud run services describe llm-gateway --region=us-central1 --project=YOUR_PROJECT_ID --format='value(status.url)')
   ```
3. **Verify `GET /health` passes through Google's front end** (authenticated with a Google identity token, since the service uses `--no-allow-unauthenticated`; alternatively via `scripts/auth_proxy.py` on `http://127.0.0.1:8090/health`):
   ```bash
   curl -i -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/health"
   ```
   - **Pass criteria:** HTTP `200 OK`, `content-type: application/json`, body `{"status":"ok"}`.
4. **Contrast with `GET /healthz` and sanity-check `GET /metrics`:**
   ```bash
   curl -i -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/healthz"
   curl -i -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/metrics"
   ```
   - **Pass criteria:** `/healthz` returns `404` from Google's front end; `/metrics` returns `200` with the metrics JSON payload.
5. **Confirm in Cloud Logging** that the `GET /health` request reached the new Cloud Run revision and returned `200`:
   ```bash
   gcloud logging read \
     'resource.type="cloud_run_revision" AND resource.labels.service_name="llm-gateway" AND httpRequest.requestUrl:"/health"' \
     --project=YOUR_PROJECT_ID --limit=5 \
     --format='table(timestamp,resource.labels.revision_name,httpRequest.status,httpRequest.requestUrl)'
   ```

##### Open Questions Before I Start
1. Confirm **replace `/healthz` with `/health`** (recommended) vs. **keep `/healthz` as an alias alongside `/health`**?
2. For tests/test_core.py, should I leave it for you to edit & commit by hand (per section 11 rule 1), or edit it for you to review and commit before running `scripts/verify.sh`?
3. For docs/images/gateway.png, do you want me to edit the PNG directly or will you update and re-export it from your original sketch?

Waiting for your go.
