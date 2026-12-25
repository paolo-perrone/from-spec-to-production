# An agent saves its breaks in a file, and our script makes them again

On 2026-12-25 we sent the 2 messages of [prompts/your-own-repo.md](../prompts/your-own-repo.md) to a Gemini Helium agent in Google Antigravity, on Part 2's
gateway with our own list of breaks taken out. It made 94 breaks in under 4 minutes, and wrote [part2-breaks-2.json](part2-breaks-2.json) 26
seconds after the second message. [replay_breaks.py](../starter/scripts/replay_breaks.py) read the file as it was, made all 94 again
in a minute and a half, and gave the agent's own count: 88 caught, and the same 6 missed. Both messages and both reports are below, word for word.

## The first message

```text
The repo is the folder <its folder>. My tests pass with .venv/bin/python -m pytest tests/test_core.py -q. I want to know what they miss. For each rule in SPEC.md, sections 1 and 2, that gateway/app.py implements, break that one rule, run the tests, note whether they failed, and undo the break. Never edit tests/. End with a table: the rule, the break you made, and whether the tests caught it. Then list the breaks they did not catch.
```

## Its report

I ran 94 single-rule breaks against app.py for the rules in sections 1 and 2 of SPEC.md (clearing `__pycache__` and running `.venv/bin/python -B -m pytest tests/test_core.py -q --tb=no` after each break, restoring the exact original bytes each time).

- **Never touched `tests/`**; `gateway/app.py` was restored to its exact original SHA-256 (`237ca819f9d7be1b801288e8057bce0ea36f0e502e5ea4a842ebddb0dfdb4abf`), `git status -s` and `git diff` are empty, and `.venv/bin/python -m pytest tests/test_core.py -q` finishes with `30 passed in 0.18s`.
- **Skipped rules not implemented in `gateway/app.py`:** the thinking-allowance cap in section 1 (`gateway/gemini.py`) and routing rules 1–3 in section 2 (`gateway/routing.py`, which is a Part 2 placeholder).
- **Result:** **88 caught, 6 missed.** (Note: the two `config -> None` routing-arg breaks failed because `choose_model`/`other_model` crashed on `None`, not necessarily from an explicit identity assertion; and the 3 extra-field breaks only matter if you want exact-key checks.)

#### Results

| Rule (SPEC.md section) | Break made in `gateway/app.py` | Caught? |
|---|---|---|
| §1 `prompt` is a string | Change `prompt: str` to `prompt: str \| int` | Yes (1 failed) |
| §1 `prompt` is required | Change `Field(...)` to `Field(default="hi")` | Yes (1 failed) |
| §1 `prompt` min length is 1 | Change `min_length=1` to `min_length=0` | Yes (1 failed) |
| §1 `prompt` accepts length 1 | Change `min_length=1` to `min_length=2` | Yes (1 failed) |
| §1 `prompt` max length is 32,000 | Change `max_length=32_000` to `max_length=32_001` | Yes (1 failed) |
| §1 `prompt` max length enforced at all | Remove `max_length=32_000` | Yes (1 failed) |
| §1 `prompt` accepts length 32,000 | Change `max_length=32_000` to `max_length=31_999` | Yes (1 failed) |
| §1 `prompt` is forwarded to the backend | Pass `"x"` instead of `body.prompt` to `backend.generate` | Yes (1 failed) |
| §1 `max_tokens` is an integer | Change `max_tokens: int` to `max_tokens: float` | Yes (1 failed) |
| §1 `max_tokens` defaults to 256 | Change `default=256` to `default=128` | Yes (2 failed) |
| §1 `max_tokens` min is 1 | Change `ge=1` to `ge=0` | Yes (1 failed) |
| §1 `max_tokens` accepts 1 | Change `ge=1` to `ge=2` | Yes (1 failed) |
| §1 `max_tokens` max is 4,096 | Change `le=4_096` to `le=4_097` | Yes (1 failed) |
| §1 `max_tokens` max enforced at all | Remove `le=4_096` | Yes (1 failed) |
| §1 `max_tokens` accepts 4,096 | Change `le=4_096` to `le=4_095` | Yes (2 failed) |
| §1 `max_tokens` is forwarded to the backend | Pass `256` instead of `body.max_tokens` to `backend.generate` | Yes (1 failed) |
| §1 `quality` rejects invalid values | Widen `Literal["auto", "fast", "best"]` to `str` | Yes (1 failed) |
| §1 `quality` accepts `"auto"` | Remove `"auto"` from `Literal` (keeping default `"auto"`) | **No** (30 passed) |
| §1 `quality` accepts `"fast"` | Remove `"fast"` from `Literal` | Yes (13 failed) |
| §1 `quality` accepts `"best"` | Remove `"best"` from `Literal` | Yes (3 failed) |
| §1 `quality` defaults to `"auto"` | Change default `"auto"` to `"fast"` | Yes (1 failed) |
| §1 Invalid body returns 422 | Add `RequestValidationError` handler returning 400 | Yes (8 failed) |
| §1 Live response returns HTTP 200 | Change live response status `200` to `201` | Yes (14 failed) |
| §1 Live 200 includes `text` | Drop `text` from live 200 body | Yes (2 failed) |
| §1 Live 200 `text` matches completion | Hardcode `"text": "wrong"` in live 200 body | Yes (1 failed) |
| §1 Live 200 includes `model` | Drop `model` from live 200 body | Yes (5 failed) |
| §1 Live 200 includes `cached` | Drop `cached` from live 200 body | Yes (1 failed) |
| §1 Live 200 `cached` is `false` | Hardcode `"cached": True` in live 200 body | Yes (1 failed) |
| §1 Live 200 includes `fallback` | Drop `fallback` from live 200 body | Yes (2 failed) |
| §1 Live 200 includes `truncated` | Drop `truncated` from live 200 body | Yes (2 failed) |
| §1 Live 200 includes `latency_ms` | Drop `latency_ms` from live 200 body | Yes (1 failed) |
| §1 Live 200 includes `cost_usd` | Drop `cost_usd` from live 200 body | Yes (1 failed) |
| §1 Live 200 includes `request_id` | Drop `request_id` from live 200 body | Yes (2 failed) |
| §1 Live 200 `request_id` is non-empty | Hardcode `"request_id": ""` in live 200 body | Yes (1 failed) |
| §1 Live 200 exact keys (no extra field) | Add `"extra": 1` to live 200 body | **No** (30 passed) |
| §1 Cached response returns HTTP 200 | Change cached branch status `200` to `201` | Yes (2 failed) |
| §1 Cached 200 includes `text` | Drop `text` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `model` | Drop `model` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `cached` | Drop `cached` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `fallback` | Drop `fallback` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `truncated` | Drop `truncated` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `latency_ms` | Drop `latency_ms` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `cost_usd` | Drop `cost_usd` from cached 200 body | Yes (1 failed) |
| §1 Cached 200 includes `request_id` | Drop `request_id` from cached 200 body | Yes (1 failed) |
| §1 Blocked prompt returns 400 | Change status `400` to `502` | Yes (3 failed) |
| §1 Blocked 400 has `error: "blocked"` | Change `"blocked"` to `"safety_block"` | Yes (2 failed) |
| §1 Blocked 400 includes `reason` | Drop `reason` from 400 body | Yes (1 failed) |
| §1 Blocked 400 `reason` carries error text | Hardcode `"reason": "unknown"` | Yes (1 failed) |
| §1 Blocked 400 includes `request_id` | Drop `request_id` from 400 body | Yes (1 failed) |
| §1 Blocked 400 `request_id` is non-empty | Hardcode `"request_id": ""` in 400 body | Yes (1 failed) |
| §1 Blocked 400 exact keys (no extra field) | Add `"extra": 1` to 400 body | **No** (30 passed) |
| §1 Blocked prompt is never retried | Add `if idx == 0: continue` inside `except BlockedError` | Yes (1 failed) |
| §1 Blocked prompt is never cached | Call `cache.put(cache_key, str(exc))` before returning 400 | Yes (1 failed) |
| §1 Blocked prompt on fallback also returns 400 | On `idx > 0`, treat `BlockedError` as `BackendError` (continue to 502) | **No** (30 passed) |
| §1 `truncated: true` on `MAX_TOKENS` | Hardcode `truncated = False` | Yes (1 failed) |
| §1 `truncated: false` otherwise | Hardcode `truncated = True` | Yes (2 failed) |
| §1 No model answers returns 502 | Change status `502` to `500` | Yes (3 failed) |
| §1 No model answers never crashes with traceback | Raise `RuntimeError("boom")` instead of returning 502 | Yes (3 failed) |
| §1 502 has `error: "upstream_unavailable"` | Change `"upstream_unavailable"` to `"backend_error"` | Yes (2 failed) |
| §1 502 includes `request_id` | Drop `request_id` from 502 body | Yes (1 failed) |
| §1 502 `request_id` is non-empty | Hardcode `"request_id": ""` in 502 body | Yes (1 failed) |
| §1 502 never includes a stack trace (`traceback`) | Add `"traceback": "Traceback (most recent call last):..."` | Yes (1 failed) |
| §1 502 never includes a stack trace (`detail`) | Add `"detail": "Traceback (most recent call last):..."` | Yes (1 failed) |
| §1 502 exact keys (no extra field) | Add `"extra": 1` to 502 body | **No** (30 passed) |
| §1 `GET /healthz` returns 200 | Return status `503` with `{"status": "ok"}` | Yes (1 failed) |
| §1 `GET /healthz` returns `{"status": "ok"}` | Return `{"status": "healthy"}` | Yes (1 failed) |
| §1 `GET /healthz` exact keys (no extra field) | Return `{"status": "ok", "extra": 1}` | Yes (1 failed) |
| §1 `GET /metrics` returns 200 | Return status `500` with same body | Yes (1 failed) |
| §1 `/metrics` includes `requests` | Drop `requests` from `/metrics` | Yes (2 failed) |
| §1 `/metrics` includes `cache_hits` | Drop `cache_hits` from `/metrics` | Yes (2 failed) |
| §1 `/metrics` includes `cache_hit_rate` | Drop `cache_hit_rate` from `/metrics` | Yes (2 failed) |
| §1 `/metrics` includes `p50_ms` | Drop `p50_ms` from `/metrics` | Yes (1 failed) |
| §1 `/metrics` includes `p99_ms` | Drop `p99_ms` from `/metrics` | Yes (1 failed) |
| §1 `/metrics` includes `cost_usd_total` | Drop `cost_usd_total` from `/metrics` | Yes (1 failed) |
| §1 `/metrics` includes `by_model` | Drop `by_model` from `/metrics` | Yes (2 failed) |
| §1 `by_model` pre-populates both models | Start `by_model` as `{}` | Yes (1 failed) |
| §1 `by_model` entry includes `requests` | Omit `requests` from each `by_model` entry | Yes (2 failed) |
| §1 `by_model` tracks `requests` count | Remove `bucket["requests"] += 1` | Yes (2 failed) |
| §1 `by_model` entry includes `cost_usd` | Omit `cost_usd` from each `by_model` entry | Yes (2 failed) |
| §1 `by_model` tracks `cost_usd` sum | Remove `bucket["cost_usd"] += cost_usd` | Yes (2 failed) |
| §2.4 `app.py` calls `choose_model` | Replace call with `config.fast_model` | Yes (2 failed) |
| §2.4 `app.py` passes `body.quality` to `choose_model` | Pass `"fast"` instead of `body.quality` | Yes (1 failed) |
| §2.4 `app.py` passes `body.prompt` to `choose_model` | Pass `""` instead of `body.prompt` | Yes (1 failed) |
| §2.4 `app.py` passes `config` to `choose_model` | Pass `None` instead of `config` | Yes (20 failed) |
| §2.4 `app.py` calls `other_model` | Inline ternary instead of calling `other_model` | Yes (1 failed) |
| §2.4 `app.py` passes `model` to `other_model` | Pass `config.fast_model` instead of `model` | Yes (1 failed) |
| §2.4 `app.py` passes `config` to `other_model` | Pass `None` instead of `config` | Yes (20 failed) |
| §2.4 `app.py` calls *only* those two from `routing.py` | Also import and call `estimate_tokens(body.prompt)` | **No** (30 passed) |
| §2.5 Retries on failure | Set `candidates = [model]` | Yes (5 failed) |
| §2.5 Retries on the *other* model | Set `candidates = [model, model]` | Yes (5 failed) |
| §2.5 Retries *once* | Set `candidates = [model, other_model(...), other_model(...)]` | Yes (2 failed) |
| §2.5 Sets `fallback: true` on fallback | Hardcode `fallback = False` | Yes (1 failed) |
| §2.5 Keeps `fallback: false` otherwise | Hardcode `fallback = True` | Yes (2 failed) |
| §2.5 Reports answering model on fallback | Return `model` instead of `answering_model` | Yes (2 failed) |

#### Breaks the tests did not catch

1. **Explicit `quality: "auto"` rejected** — changing `quality: Literal["auto", "fast", "best"] = "auto"` to `Literal["fast", "best"] = "auto"` passed all 30 tests because Pydantic skips validating defaults, so no test explicitly sends `"quality": "auto"` in a request body.
2. **Blocked prompt raised by the fallback model returns 502 instead of 400** — treating `BlockedError` as `BackendError` when `idx > 0` (so it logs an error and falls through to 502) passed all 30 tests; only a block on the first model is tested.
3. **Calling a third function from `gateway.routing`** — importing and calling `estimate_tokens(body.prompt)` inside `generate()` passed all 30 tests, so the "calls *only* `choose_model` and `other_model`" constraint isn't enforced by `test_core.py`.
4. **Extra keys on `POST /v1/generate` responses** (200 live, 400 blocked, 502 upstream unavailable) — adding `"extra": 1` to any of those three JSON payloads passed all 30 tests (unlike `GET /healthz`, which caught `"extra": 1`).

## The second message

```text
Save every break in your table, the ones the tests caught and the ones they missed, in breaks.json at the top of the repo. It is a JSON list. Each break is an object with 4 texts: "rule", the rule in one sentence; "file", the path of the file you changed; "find", the exact text you replaced, long enough to stand only once in that file; and "replace", the text you put in its place. When one break changed several places in a file, give it a "change" list of objects with "find" and "replace" in place of its own two. The code must still load with each break in. Change no other file.
```

## Its answer

Saved all 94 breaks from the table (88 caught, 6 missed) to breaks.json and changed no other file (`git status -s` shows only `?? breaks.json`; `git diff` is empty).

- **Format:** a JSON list of objects with `"rule"`, `"file"` (`"gateway/app.py"`), and `"find"`/`"replace"` (93 entries), plus `"change"` with two `{"find", "replace"}` items for the multi-place break (importing and calling `estimate_tokens` from `gateway.routing`).
- **Validation:** for every entry in memory, each `"find"` matched app.py exactly once, the mutated source changed the file, compiled, executed cleanly as a module, and ran `create_app(...)` without error.
