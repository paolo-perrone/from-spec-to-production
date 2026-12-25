# What Part 3's 3 agents planned and reported

The run of 2026-12-05 behind [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel): for each agent, the plan it sent before it changed a file, and its last message, both word for word from its conversation in Google Antigravity. Links to files on our Mac are shown as the file's name, and each agent's own folder as `<its worktree>`. The requests are in [prompts/run-3-agents-in-parallel.md](../prompts/run-3-agents-in-parallel.md), and our answer to each plan was: "Go. Your plan is approved; carry it out now."

Every count in the 3 tables matches the ones [docs/part-3-breaks.md](../docs/part-3-breaks.md) gets by making the breaks again, and a test in `measure/` compares them.

## The routing agent

### Its plan, 13:04:42 UTC

#### Files That Will Be Changed

Only these two repository files will be modified (and left uncommitted):
1. gateway/routing.py
2. tests/test_routing.py

(Running the test environment setup and check script will also create `.venv/` and append to gitignored `results/verify-log.jsonl`.)

---

#### Plan

1. **Create the virtual environment and install test dependencies**
   - Inside `<its worktree>`, run the exact command:
     `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'`

2. **Implement gateway/routing.py per SPEC.md section 2 and verify**
   - Implement:
     - `estimate_tokens(text)` returning `math.ceil(len(text) / 4)`.
     - `choose_model(quality, prompt, config)` returning `config.fast_model` for `quality == "fast"`, `config.strong_model` for `quality == "best"`, and for `quality == "auto"` returning `config.strong_model` when `estimate_tokens(prompt) > config.auto_strong_above_tokens` and `config.fast_model` otherwise (so exactly `auto_strong_above_tokens` stays fast).
     - `other_model(model, config)` returning `config.strong_model` if `model == config.fast_model` else `config.fast_model`.
   - Run scripts/verify.sh with `tests/test_routing.py` (`scripts/verify.sh tests/test_routing.py`) and confirm it prints `OK` (or record any test blocked by unowned files if applicable).

3. **Mutation / break check against SPEC.md section 2 (no edits to `tests/`)**
   - Without editing anything in `tests/`, systematically introduce one single-rule break at a time into gateway/routing.py for every rule and nuance in section 2 that `gateway/routing.py` alone can violate, including:
     - **Rule 1 (`quality: "fast"` -> fast, `quality: "best"` -> strong)**:
       - Sending `quality: "fast"` to `strong_model` unconditionally.
       - Letting `quality: "fast"` fall through to the `"auto"` length threshold (breaking long prompts with `quality: "fast"`).
       - Sending `quality: "best"` to `fast_model` unconditionally.
       - Letting `quality: "best"` send long prompts to `fast_model` (breaking long prompts with `quality: "best"`).
     - **Rule 2 (`quality: "auto"` > `auto_strong_above_tokens` -> strong, `<=` -> fast)**:
       - Sending `"auto"` always to `fast_model`.
       - Sending `"auto"` always to `strong_model`.
       - Using `>=` instead of `>` at the exact threshold (`2,000` tokens going to strong).
       - Hardcoding `2000` instead of reading `config.auto_strong_above_tokens`.
       - Using `len(prompt) // 4` instead of `estimate_tokens(prompt)` inside `choose_model` (causing `8001` chars = `2001` estimated tokens to stay fast).
     - **Rule 3 (`estimate_tokens(text)` = `ceil(characters / 4)`)**:
       - Using floor division (`len(text) // 4`).
       - Failing to round up for lengths `< 4` or mod-4 remainders `2` and `3` (e.g., `"a"`, `"ab"`, `"abc"`, `"abcdef"`, `"abcdefg"`).
       - Returning raw character count (`len(text)`).
     - **Rule 4 (`choose_model` and `other_model` interface & config respect)**:
       - Hardcoding `"fast-model"` / `"strong-model"` instead of reading `config.fast_model` and `config.strong_model` in `choose_model` and `other_model`.
     - **Rule 5 (fallback model selection via `other_model`)**:
       - `other_model` always returning `config.fast_model`.
       - `other_model` always returning `config.strong_model`.
       - `other_model` returning the same `model` it was passed.
   - For each break, run `scripts/verify.sh tests/test_routing.py`, record whether fewer tests passed than on the clean implementation, and immediately undo the break back to the clean gateway/routing.py.

4. **Add missing regression tests to tests/test_routing.py and prove coverage**
   - Append new top-level `def test_...` functions (no `@pytest.mark.parametrize`, no classes, and no edits/deletions to existing tests) in tests/test_routing.py covering every break that `scripts/verify.sh tests/test_routing.py` missed.
   - Run `.venv/bin/python -m pytest tests/test_routing.py` (never `scripts/verify.sh` in this step) on:
     1. The clean gateway/routing.py to confirm every existing and new test passes.
     2. Each missed break re-applied one at a time to confirm `.venv/bin/python -m pytest tests/test_routing.py` passes fewer tests than on the clean code, then restore gateway/routing.py and re-run `.venv/bin/python -m pytest tests/test_routing.py` to confirm all tests pass.
   - Leave all changes uncommitted.

5. **Report results**
   - Present the final table listing: the rule, the break made, whether the original check caught it, and the new test covering each missed break.

Ready when you give your go.

### Its report, 13:10:48 UTC

Implemented gateway/routing.py (`estimate_tokens`, `choose_model`, and `other_model`) per SPEC.md section 2 and expanded tests/test_routing.py with 8 new top-level `def test_` functions without touching any existing tests or other repository files.

#### Verification Summary
- Before editing `tests/`: scripts/verify.sh (`scripts/verify.sh tests/test_routing.py`) printed `OK: all 8 tests passed, tests/ unchanged.`
- After adding the new tests to tests/test_routing.py: `.venv/bin/python -m pytest tests/test_routing.py` passed `16 passed in 0.06s` (and `.venv/bin/python -m pytest tests/test_routing.py tests/test_core.py` passed `46 passed in 0.22s`).
- `git status --short` shows only `M gateway/routing.py` and `M tests/test_routing.py`, left uncommitted.

#### Break Analysis Table

| Rule (SPEC.md §2) | Break made in gateway/routing.py | Caught by `scripts/verify.sh`? | Test covering missed break in tests/test_routing.py |
|---|---|---|---|
| Rule 1: `"fast"` goes to fast model | Return `config.strong_model` for `quality == "fast"` | Yes (`6 of 8 passed`) | — |
| Rule 1: `"fast"` goes to fast model regardless of length | Remove `quality == "fast"` branch so long prompts fall through to `"auto"` threshold | **No** (`8 of 8 passed`) | `test_fast_quality_keeps_a_long_prompt_on_the_fast_model` (`15 passed, 1 failed` when broken) |
| Rule 1: `"best"` goes to smart model | Return `config.fast_model` for `quality == "best"` | Yes (`6 of 8 passed`) | — |
| Rule 1: `"best"` goes to smart model regardless of length | Return `config.fast_model` when `quality == "best"` and tokens exceed threshold | **No** (`8 of 8 passed`) | `test_best_quality_keeps_a_long_prompt_on_the_strong_model` (`15 passed, 1 failed` when broken) |
| Rule 2: `"auto"` routes above threshold to smart model | Always return `config.fast_model` for `"auto"` | Yes (`7 of 8 passed`) | — |
| Rule 2: `"auto"` routes at/below threshold to fast model | Always return `config.strong_model` for `"auto"` | Yes (`6 of 8 passed`) | — |
| Rule 2: `"auto"` keeps exact threshold on fast model | Use `>=` instead of `>` against `config.auto_strong_above_tokens` | Yes (`7 of 8 passed`) | — |
| Rule 2: `"auto"` uses `config.auto_strong_above_tokens` | Hardcode `2000` instead of `config.auto_strong_above_tokens` | **No** (`8 of 8 passed`) | `test_auto_uses_configured_auto_strong_above_tokens_threshold` (`15 passed, 1 failed` when broken) |
| Rule 2 & 3: `"auto"` routes using `ceil(chars / 4)` | Use `len(prompt) // 4` instead of `estimate_tokens(prompt)` in `choose_model` | **No** (`8 of 8 passed`) | `test_auto_sends_first_character_past_limit_to_the_strong_model` and `test_auto_uses_configured_auto_strong_above_tokens_threshold` (`14 passed, 2 failed` when broken) |
| Rule 3: `estimate_tokens` rounds up (`ceil(chars / 4)`) | Use `len(text) // 4` in `estimate_tokens` | Yes (`7 of 8 passed`) | — |
| Rule 3: `estimate_tokens` divides chars by 4 | Return `len(text)` directly in `estimate_tokens` | Yes (`6 of 8 passed`) | — |
| Rule 3: `estimate_tokens` rounds up mod-4 remainders 2 & 3 | Only round up when `len(text) % 4 == 1` | **No** (`8 of 8 passed`) | `test_token_estimate_rounds_up_all_remainders_and_short_strings` (`15 passed, 1 failed` when broken) |
| Rule 3: `estimate_tokens` rounds up strings shorter than 4 chars | Only round up when `len(text) > 4 and len(text) % 4` | **No** (`8 of 8 passed`) | `test_token_estimate_rounds_up_all_remainders_and_short_strings` (`15 passed, 1 failed` when broken) |
| Rule 3: `estimate_tokens` counts all characters including whitespace | Use `len(text.strip())` instead of `len(text)` | **No** (`8 of 8 passed`) | `test_token_estimate_counts_whitespace_characters` (`15 passed, 1 failed` when broken) |
| Rule 4: `choose_model` returns model names from `config` | Hardcode `"fast-model"` / `"strong-model"` in `choose_model` | **No** (`8 of 8 passed`) | `test_choose_model_uses_configured_model_names` (`15 passed, 1 failed` when broken) |
| Rule 4: `other_model` returns model names from `config` | Hardcode `"fast-model"` / `"strong-model"` in `other_model` | **No** (`8 of 8 passed`) | `test_other_model_uses_configured_model_names` (`15 passed, 1 failed` when broken) |
| Rule 4 & 5: `other_model` falls back from fast to smart | Always return `config.fast_model` in `other_model` | Yes (`6 of 8 passed`) | — |
| Rule 4 & 5: `other_model` falls back from smart to fast | Always return `config.strong_model` in `other_model` | Yes (`7 of 8 passed`) | — |
| Rule 4 & 5: `other_model` switches away from failed model | Return `model` unchanged in `other_model` | Yes (`6 of 8 passed`) | — |

## The cache agent

### Its plan, 13:04:04 UTC

No files have been modified yet. Here is the plan:

#### Files I will change
- `gateway/cache.py`
- `tests/test_cache.py`

(No other tracked files will be modified.)

#### Plan

1. **Create the virtual environment and install test dependencies**
   Run the exact setup command in `<its worktree>`:
   ```bash
   python3 -m venv .venv && .venv/bin/pip install -e '.[test]'
   ```

2. **Implement `gateway/cache.py` per `SPEC.md` section 3**
   - Implement `Cache(ttl_seconds, clock)` storing `self.ttl_seconds`, `self.clock`, and an instance-local in-memory dict `self._entries` (no shared class/module state, satisfying rule 6).
   - `put(key, text)`: store `(text, self.clock() + self.ttl_seconds)` under the exact `key` tuple `(prompt, max_tokens, model)` (overwriting both text and expiry on re-`put`).
   - `get(key)`: look up `key`; return `None` if absent, or if `self.clock() >= expires_at` (delete the expired entry and return `None`). Otherwise return the cached `text` directly (including `""` if stored) without extending its TTL.
   - Run `scripts/verify.sh tests/test_cache.py` to establish the baseline pass count. Note upfront: `test_the_same_prompt_routed_to_the_other_model_is_a_miss` calls `quality="best"` and expects `STRONG`, which currently cannot pass without `gateway/routing.py` (owned by another agent, still returning `config.fast_model` in `choose_model`). I will record that test and `gateway/routing.py`, count it as failing until merged, and continue.

3. **Break one rule at a time in `gateway/cache.py` to find what the check misses (without editing `tests/`)**
   For each rule in `SPEC.md` section 3 that a change to `gateway/cache.py` alone can break, introduce one isolated break, run `scripts/verify.sh tests/test_cache.py`, record whether fewer tests passed than the baseline, and revert the break before the next:
   - **Rule 1 / 5 (key includes `prompt`)**: drop `prompt` from the key (key by `(max_tokens, model)`).
   - **Rule 1 / 5 (key includes `max_tokens`)**: drop `max_tokens` from the key (key by `(prompt, model)`).
   - **Rule 1 / 5 (key includes `model`)**: drop `model` from the key (key by `(prompt, max_tokens)`).
   - **Rule 2 (exact match: case)**: normalize `prompt` with `.lower()`.
   - **Rule 2 (exact match: whitespace)**: normalize `prompt` with `.strip()`.
   - **Rule 2 (TTL expiration)**: never expire entries.
   - **Rule 2 (uses injected `clock`)**: read `time.monotonic()` instead of `self.clock()`.
   - **Rule 2 (uses configured `ttl_seconds`, not hardcoded/truncated)**: hardcode `3600`, and separately truncate TTL (e.g., treat `ttl_seconds` as milliseconds or clamp to `1s`).
   - **Rule 2 (fixed TTL from `put`, not sliding on `get`)**: refresh `expires_at` on `get` hit.
   - **Rule 2 (zero/non-positive TTL expires immediately)**: use `>` instead of `>=` on expiry check so `ttl_seconds=0` hits.
   - **Rule 2 (`put` updates existing key's text and TTL)**: ignore `put` when key already exists.
   - **Rule 3 (`get` hits repeat without calling model / `put` stores)**: always return `None` in `get` (or no-op `put`), and separately delete entry on first `get` (one-shot hit).
   - **Rule 5 (`get` returns cached text or `None`)**: return `None` when cached text is `""` (truthiness check) or return wrong shape.
   - **Rule 6 (per-instance memory)**: store `_entries` as a class/module-level shared dict across `Cache` instances.
   *(Note: Rule 4 — never caching failed or `MAX_TOKENS`-truncated requests — and the response formatting `cached: true` / `cost_usd: 0` in Rule 3 are enforced by `gateway/app.py` and cannot be broken by `gateway/cache.py` alone.)*

4. **Add targeted tests to `tests/test_cache.py` and verify against every missed break**
   - Append standalone top-level `def test_...` functions (no `@pytest.mark.parametrize`, no test classes, and no edits or deletions to existing tests) covering every break that `scripts/verify.sh tests/test_cache.py` missed (including direct `Cache` unit coverage for differing `model` so it passes immediately even before `gateway/routing.py` is merged).
   - Do **not** run `scripts/verify.sh` after editing `tests/test_cache.py`, and do **not** commit.
   - Re-verify each previously missed break in `gateway/cache.py` with `.venv/bin/python -m pytest tests/test_cache.py` to confirm fewer tests pass on each break than on the clean implementation, undo each break, and run `.venv/bin/python -m pytest tests/test_cache.py` on the final clean code to confirm every new test passes.

5. **Report results**
   - Present the final summary table listing the rule, the break made, whether the original check caught it, and the new test covering each break it missed (alongside the note on `test_the_same_prompt_routed_to_the_other_model_is_a_miss` and `gateway/routing.py`).

Ready when you say go.

### Its report, 13:11:37 UTC

Implemented `Cache` in `gateway/cache.py` and added 11 standalone `def test_` functions to `tests/test_cache.py` without altering or deleting any existing tests and without committing.

#### Status & Cross-Agent Dependency
- **Step 1 (`scripts/verify.sh tests/test_cache.py`)**: `6 of 7` tests passed on the clean `gateway/cache.py`. The single failing test is `test_the_same_prompt_routed_to_the_other_model_is_a_miss`, which cannot pass until `gateway/routing.py` replaces its placeholder `choose_model` (currently always returning `config.fast_model`, even for `quality="best"`).
- **Final pytest run on clean code**: `.venv/bin/python -m pytest tests/test_cache.py` passed `17` of `18` tests (all 11 new tests plus 6 original tests pass; only `test_the_same_prompt_routed_to_the_other_model_is_a_miss` fails awaiting `gateway/routing.py`). All 30 tests in `tests/test_core.py` also pass (`30 passed`).
- **Rule 4 note**: Rule 4 of `SPEC.md` (never caching failed or `MAX_TOKENS`-truncated requests) and the response fields `cached: true` / `cost_usd: 0` in Rule 3 are enforced by `gateway/app.py` and cannot be broken by `gateway/cache.py` alone.

#### Mutation & Coverage Table

| SPEC.md Section 3 Rule | Break Made in `gateway/cache.py` | Original Check Caught It? | New Test Covering Missed Break (and Pytest Pass Count on Break vs. 17 Clean) |
|---|---|---|---|
| Rule 1 / 5: Key includes `prompt` | Dropped `prompt` (`key = key[1:]`) | No (`6/7` passed) | `test_a_different_prompt_is_a_miss` (`14/18` passed) |
| Rule 1 / 5: Key includes `max_tokens` | Dropped `max_tokens` (`key = (key[0], key[2])`) | Yes (`5/7` passed) | — |
| Rule 1 / 5: Key includes `model` | Dropped `model` (`key = key[:2]`) | No (`6/7` passed; routing test already failing) | `test_the_cache_class_treats_a_different_model_as_a_miss` (`16/18` passed) |
| Rule 2: Exact match (case) | Lowercased `prompt` (`key[0].lower()`) | No (`6/7` passed) | `test_a_different_case_prompt_is_a_miss` (`16/18` passed) |
| Rule 2: Exact match (whitespace) | Stripped `prompt` (`key[0].strip()`) | No (`6/7` passed) | `test_a_whitespace_different_prompt_is_a_miss` (`16/18` passed) |
| Rule 2: Entries expire after TTL | Removed expiry check in `get` | Yes (`4/7` passed) | — |
| Rule 2: Uses injected `clock` | Used `time.monotonic()` instead of `self.clock()` | Yes (`4/7` passed) | — |
| Rule 2: Uses configured `ttl_seconds` | Hardcoded `3600` instead of `self.ttl_seconds` | Yes (`5/7` passed) | — |
| Rule 2: Full `ttl_seconds` lifetime | Divided `self.ttl_seconds / 1000.0` | No (`6/7` passed) | `test_an_entry_remains_cached_until_just_before_the_ttl` (`14/18` passed) |
| Rule 2: Fixed TTL from `put` (not sliding) | Refreshed `expires_at` on `get` hit | No (`6/7` passed) | `test_reading_a_cached_entry_does_not_extend_its_ttl` (`15/18` passed) |
| Rule 2: `ttl_seconds=0` expires immediately | Used `>` instead of `>=` on `expires_at` check | No (`6/7` passed) | `test_a_zero_ttl_never_serves_from_the_cache` (`16/18` passed) |
| Rule 2: `put` updates existing key | Ignored `put` when `key in self._entries` | No (`6/7` passed) | `test_putting_an_existing_key_updates_its_value_and_ttl` (`16/18` passed) |
| Rule 3: Hit returns cached text, no model call | Always returned `None` in `get` | Yes (`4/7` passed) | — |
| Rule 3: Repeats stay cached beyond one hit | Popped entry on first `get` hit | No (`6/7` passed) | `test_multiple_repeated_requests_stay_cached` (`16/18` passed) |
| Rule 5: `get` returns `None` on miss | Returned `""` instead of `None` on miss | Yes (`0/7` passed) | — |
| Rule 5: `get` returns cached text (including `""`) | Returned `text or None` in `get` | No (`6/7` passed) | `test_the_cache_class_preserves_an_empty_string_value` (`16/18` passed) |
| Rule 6: Per-instance memory (across tests) | Class-level `_entries = {}` without clearing | Yes (`4/7` passed; cross-test leak) | — |
| Rule 6: Per-instance memory (live instances) | Class-level `_entries = {}` cleared in `__init__` | No (`6/7` passed) | `test_separate_cache_instances_do_not_share_entries` (`16/18` passed) |

## The evals agent

### Its plan, 13:04:19 UTC

Here is my plan. No files have been modified and `.venv` has not been created yet.

#### Files I Will Change
- gateway/evals.py — implement `run_eval(cases, generate)` (and temporarily mutate one rule at a time during Step 3 below, reverting each break before moving on).
- tests/test_evals.py — append new top-level `def test_...` functions in the final step only, without modifying or deleting the existing tests or committing.
- No other tracked files will be changed (note that running scripts/verify.sh appends to gitignored `results/verify-log.jsonl`, and creating `.venv` populates gitignored `.venv/` and `*.egg-info/`).

#### Plan

1. **Create the virtual environment and install test dependencies**:
   Run `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'` inside `<its worktree>`.

2. **Implement gateway/evals.py per SPEC.md section 5**:
   - Implement `run_eval(cases, generate)` to iterate through `cases` (`{"prompt": ..., "must_contain": ...}`), call `generate(case["prompt"], "auto")` for each case, check whether `case["must_contain"]` appears in the answer ignoring case (safely handling empty/`None` answers), and return `{"cases": total, "passed": passed, "pass_rate": passed / total if total else 0.0}`.
   - Run `scripts/verify.sh tests/test_evals.py` and confirm it prints `OK` (neither gateway/routing.py nor gateway/cache.py is needed by `test_evals.py`).

3. **Find what `scripts/verify.sh tests/test_evals.py` misses**:
   - Without touching `tests/`, enumerate every rule in SPEC.md section 5 that a change to gateway/evals.py alone can break (e.g., passing `"auto"` as `quality`, case-insensitive substring matching in both `must_contain` and answer, handling `None`/empty answers, `cases` total / `passed` / `pass_rate` calculation including empty `cases`, returning the exact `{"cases", "passed", "pass_rate"}` keys, and calling `generate` with each case's `prompt`).
   - One break at a time: edit gateway/evals.py, run `scripts/verify.sh tests/test_evals.py`, record whether fewer tests passed than on the clean code, and immediately undo the break so gateway/evals.py returns to clean state.

4. **Add missing tests to tests/test_evals.py and prove coverage**:
   - Add one standalone top-level `def test_...` function (no `@pytest.mark.parametrize`, no classes, leaving existing tests untouched) for each missed break identified in Step 3.
   - Verify `.venv/bin/python -m pytest tests/test_evals.py` passes all tests on the clean gateway/evals.py.
   - Re-verify each previously missed break temporarily in gateway/evals.py against `.venv/bin/python -m pytest tests/test_evals.py` (never running `scripts/verify.sh` while `tests/` is modified) to prove fewer tests pass on every break, restoring clean gateway/evals.py afterward and leaving changes uncommitted.

5. **Report results**:
   - Present the final table mapping each rule, the break made, whether the original check caught it, and the new test in tests/test_evals.py covering each missed break.

Waiting for your go before making `.venv` or changing any files.

### Its report, 13:09:54 UTC

Implemented `run_eval(cases, generate)` in gateway/evals.py per SPEC.md section 5 and added 7 top-level tests to tests/test_evals.py.

- **Step 1**: Created `.venv` with `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'`, implemented `run_eval` in gateway/evals.py, and ran scripts/verify.sh `tests/test_evals.py`: `OK: all 2 tests passed, tests/ unchanged.`
- **Step 2**: Tested 15 single-rule breaks in gateway/evals.py against `scripts/verify.sh tests/test_evals.py` without editing `tests/`, reverting each break before the next. The original 2-test check caught 4 breaks (`1 of 2` passed) and missed 11 (`2 of 2` passed).
- **Step 3**: Appended 7 top-level `def test_...` functions (no `parametrize`, no classes, original 2 tests unchanged, uncommitted) to tests/test_evals.py. On clean code, `.venv/bin/python -m pytest tests/test_evals.py -v` passes `9 passed in 0.01s`; re-applying each of the 11 previously missed breaks passes fewer than 9 tests (5–8 passed). Only gateway/evals.py and tests/test_evals.py have git modifications.

| Rule (SPEC.md section 5) | Break made in `gateway/evals.py` | Caught by original `verify.sh` check? | New test covering missed break |
|---|---|---|---|
| Pass each case's `prompt` to `generate` | `generate("", "auto")` | Yes (1/2 passed) | — |
| Pass `quality="auto"` to `generate(prompt, quality)` | `generate(case["prompt"], "fast")` | No (2/2 passed) | `test_run_eval_requests_auto_quality` (8/9 passed on break) |
| Substring match (`must_contain` appears in answer) | `case["must_contain"].lower() == (answer or "").lower()` | Yes (1/2 passed) | — |
| Ignore case when matching | `case["must_contain"] in (answer or "")` | Yes (1/2 passed) | — |
| Ignore case on substring matches (not just exact match) | `case["must_contain"] in (answer or "") or case["must_contain"].lower() == (answer or "").lower()` | No (2/2 passed) | `test_run_eval_ignores_case_for_substrings` (8/9 passed on break) |
| Handle `None` answer from `generate` as failure | `case["must_contain"].lower() in answer.lower()` | No (2/2 passed) | `test_run_eval_treats_none_answer_as_failure` (8/9 passed on break) |
| Accumulate `passed` across multiple passing cases | `passed = 1` instead of `passed += 1` | No (2/2 passed) | `test_run_eval_accumulates_passes_after_a_failure` (6/9 passed on break) |
| Continue evaluating remaining cases after a failure | `else: break` | No (2/2 passed) | `test_run_eval_accumulates_passes_after_a_failure` (8/9 passed on break) |
| Continue evaluating remaining cases after a pass | `passed += 1; break` | No (2/2 passed) | `test_run_eval_accumulates_passes_after_a_failure` (6/9 passed on break) |
| Return total case count in `"cases"` | `"cases": 2` | No (2/2 passed) | `test_run_eval_accumulates_passes_after_a_failure` & `test_run_eval_computes_unrounded_pass_rate_over_total_cases` (5/9 passed on break) |
| Support any iterable of cases (e.g. generator) | Iterate `cases` directly and call `len(cases)` | No (2/2 passed) | `test_run_eval_accepts_a_generator_of_cases` (8/9 passed on break) |
| Compute `"pass_rate"` over total `cases` | `"pass_rate": passed / 2 if total else 0.0` | No (2/2 passed) | `test_run_eval_computes_unrounded_pass_rate_over_total_cases` (8/9 passed on break) |
| Return unrounded float `"pass_rate"` | `"pass_rate": round(passed / total, 1) if total else 0.0` | No (2/2 passed) | `test_run_eval_computes_unrounded_pass_rate_over_total_cases` (8/9 passed on break) |
| Handle empty `cases` without `ZeroDivisionError` | `"pass_rate": passed / total` | No (2/2 passed) | `test_run_eval_handles_empty_cases` (8/9 passed on break) |
| Return exact keys `{"cases", "passed", "pass_rate"}` | Add `"failed": total - passed` | Yes (1/2 passed) | — |
