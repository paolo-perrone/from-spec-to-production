# LLM Gateway: the spec

One HTTP service in front of two Gemini models. Every request goes through it. It decides which
model answers, serves repeated requests from a cache, falls back when a model fails, and records
what each request cost, how long it took and why it failed when it did.

The apps that call it never pick a model, track spend or cache answers themselves.

The 2 models are a fast one and a bigger one, and the bigger one has 4 names. This spec says smart. The settings,
the code, the tests, the drawing and Part 1's issue say `strong`. A request asks for it with `"quality": "best"`. The
pages on the baseline say the bigger model.

Sections 1 to 8 are the service, with what it leaves out in section 13: the part to copy for a spec of your
own, beside the rules for agents in section 11 and what done means in section 14. Sections 9, 10, 12 and 15
belong to the course: its benchmark, its latency goal, its measurements and who builds what.

## 1. Endpoints

**`POST /v1/generate`**

| field | type | rule |
|---|---|---|
| `prompt` | string | 1 to 32,000 characters |
| `max_tokens` | integer | 1 to 4,096, default 256; a number written as text (`"12"`), a whole decimal (`12.0`) and `true` are read as integers, and `10.5` is not; the model's cap is this plus the thinking allowance (section 7) |
| `quality` | string | `"auto"`, `"fast"` or `"best"`, default `"auto"` |
| `stream` | boolean | default `false`; `true` asks for the answer piece by piece (section 16) |

A 200 response returns `text`, `model`, `cached`, `fallback`, `truncated`, `latency_ms`, `cost_usd`
and `request_id`.

- An invalid body returns 422, before the gateway's own code runs: it writes no log line, counts in no metric and gets no
  request ID.
- A prompt the model declines (a safety filter or block) returns 400 with
  `{"error": "blocked", "reason": ..., "request_id": ...}`. It is never retried on the other model and
  never cached. When both models were called, a block from either one returns 400, even when the other model has
  answered. A blocked call is recorded at $0. A model that declines once part of a streamed answer is out is the
  exception to all of this: section 16, rules 8 and 10.
- `truncated: true` in a 200 response means the model stopped at its output cap (`MAX_TOKENS`).
- When no model answers, the response is 502 with `{"error": "upstream_unavailable", "request_id": ...}`
  and never a stack trace.

**`GET /health`** returns 200 `{"status": "ok"}`.

**`GET /metrics`** returns 200 with `requests`, `cache_hits`, `cache_hit_rate`, `p50_ms`, `p99_ms`,
`cost_usd_total`, `cost_unknown_calls` (section 16, rule 10) and `by_model`, which maps each model to its `requests` and
`cost_usd`.
The numbers are one instance's, since it started: on Cloud Run, which runs up to 20 instances of the
gateway (`deploy/cloud-run.sh`), a call reads whichever instance answers it, as with the cache
(section 3, rule 6).

## 2. Routing (`gateway/routing.py`)

1. `quality: "fast"` goes to the fast model, `quality: "best"` to the smart model.
2. `quality: "auto"` goes to the smart model when the prompt's estimated tokens are above
   `auto_strong_above_tokens` (default 2,000), and to the fast model otherwise. Exactly 2,000 stays fast.
3. The token estimate is `ceil(characters / 4)`, exposed as `estimate_tokens(text)`.
4. `app.py` calls only `choose_model(quality: str, prompt: str, config: GatewayConfig) -> str`, which returns a
   model name, and `other_model(model: str, config: GatewayConfig) -> str`, which returns the model to fall back to.
5. When the chosen model fails, the gateway retries once on the other model and sets `fallback: true`. It may
   also start the other model's call before the chosen one fails, after a wait the code derives from
   `model_timeout_s`, and return whichever answers first; `fallback` is `true` whenever the answer returned is
   the other model's. When both of those calls fail with a `BackendError` whose message is `ClientError 429`,
   and less than `retry_within_s` seconds have passed since the request arrived, the gateway waits `retry_wait_s`
   seconds on the `sleep` the app is given (`create_app(backend, config, clock, sleep)`, `time.sleep` by default)
   and calls the chosen model once more. An answer from that third call is the chosen model's, so `fallback` is
   `false`. No other failure is tried again: a call that ran out of time is not. A request makes 3 model calls
   at most. When every call fails, it returns 502. Both figures are picks, read from the log lines of 2026-12-16:
   of 62 requests with no answer, 15 had both calls turned away, 11 of them inside 60 seconds, and
   60 + 2 + 90 seconds stays under the slowest answer of that day.

## 3. Cache (`gateway/cache.py`)

1. The key is the prompt, `max_tokens` and the model the request routes to. The same prompt routed to
   the other model is a miss.
2. Exact match only. An entry lives `cache_ttl_seconds` (default 3,600) from the moment it was stored, and at that
   limit it is a miss, so with a limit of 0 no entry is ever served.
3. A hit returns `cached: true` and `cost_usd: 0`, and calls no model. Its `model` is the routed model, the
   one the entry is filed under, and its `fallback` is `false`, even when the other model wrote the text
   after a fallback: the cache keeps the text and not who wrote it.
4. A failed request is never cached, and neither is an answer cut off at the output cap: the cache
   would replay the broken text for `cache_ttl_seconds` as a clean 200, with no error anywhere.
5. `app.py` calls only `Cache(ttl_seconds: float, clock)`, where `clock()` returns seconds as a float,
   `get(key: tuple[str, int, str]) -> str | None`, which returns the cached text or `None`, and
   `put(key: tuple[str, int, str], text: str) -> None`. The key is the tuple
   `(prompt, max_tokens, routed model)`, never the model that answered after a fallback.
6. The cache lives in one instance's memory. On Cloud Run with several instances each keeps its own,
   so the production hit rate is lower than a single process shows; the benchmark reports the rate it
   sees.

Part 2 ships `routing.py` and `cache.py` as placeholders with these exact names: `choose_model` always
returns the fast model and `get` always returns `None`. So `app.py` is finished in Part 2, and in Part 3
each agent replaces the inside of one file without touching `app.py`.

## 4. Cost, latency, metrics and logs

1. `cost_usd` adds up every model call the request started, a call whose answer was thrown away included. A
   call the request started and did not wait for breaks this rule: Google bills it and nothing counts it. Each
   call costs its input tokens times the model's input price plus its output tokens times the model's output
   price, both per million tokens, from the config. Token counts are the ones the model call returns. A call that
   fails or times out is recorded at $0, though Google may bill it, so `cost_usd` and `/metrics` can run low. A stream that
   ends on `error` is no $0: its cost is unknown (section 16, rule 10).
2. `latency_ms` is the time from receiving the request to sending the response, or a stream's last event, read from the
   clock the app is given. The code falls short of this when more than 40 requests reach one instance at once: the others
   wait for a thread before their clock starts.
3. `p50_ms` and `p99_ms` use the nearest-rank method over every request since start.
4. Every request writes one JSON line on the `gateway` logger with `request_id`, `model`, `cached`,
   `fallback`, `truncated`, `status`, `latency_ms`, `cost_usd`, `severity`, `errors`, `stream`,
   `first_token_ms`, `interrupted` (section 16, rule 11) and `model_version`, the model that actually answered as the API reports it. The prompt never appears
   in a log. The `gateway` logger writes each line to stdout, where Cloud Run hands it to Cloud
   Logging as a structured entry.
5. `severity` is `INFO` for a clean answer, `WARNING` when the answer needed a fallback or a third call, or was
   blocked, and `ERROR` for a 502 or a stream cut off in the middle (section 16, rule 11), so Cloud Logging can filter on it. `errors` lists every failed model call of the
   request as `{"model": ..., "reason": ..., "ms": ...}`, empty when none failed. `ms` is how long that call ran,
   on the clock the app is given, as a whole number. This is what an agent debugs
   from. A reason is the `BackendError` message, which never carries the client's text (section 7,
   rule 8), or, for any other error, its class name.
6. An incoming `X-Request-ID` header is echoed back in the response header and body when it is 1 to 64
   ASCII letters, digits, `.`, `_` or `-`. Without one, or with any other value, the gateway makes a new id
   per request. The id lands in every log line an agent later reads, so a client must not be able to
   write text into the log through it: LogJack measured debugging agents running commands planted in
   cloud logs (Shah, arxiv.org/abs/2604.15368, read 2026-11-21).

## 5. Evals (`gateway/evals.py`)

`run_eval(cases, generate)` takes cases shaped `{"prompt": ..., "must_contain": ...}` and a
`generate(prompt, quality)` function, and returns `{"cases", "passed", "pass_rate"}`. A case passes
when its `must_contain` text appears in the answer, ignoring case. `run_eval` calls `generate` with quality `"auto"`,
so an eval also reads the routing. `cases` is any iterable, a generator included. An answer of `None` fails its case,
and an empty list of cases gives a `pass_rate` of 0.0. Part 3's agents settled those 4, and the limit of 0 in section 3,
in their tests before a line here said so.

The screening rule, written before the first real run so the set drops when routing gets worse: run
about 150 real prompts 5 times on each model, then keep 10 that `"auto"` sends to the smart model where
the fast model fails all 5 times and the smart model passes all 5 times, and 10 both models pass all 5
times. A hard case `"auto"` already sends to the fast model fails at baseline, so it could not show
routing getting worse. A set split by prompt length alone barely moves when a hard question goes to the
fast model, so the eval guard would not see the regression.
The screening also lists as suspect every candidate both models fail on every run: its expected text is
more likely wrong than both models.

What the screening found, in Part 4, the first time the gateway could call both models
(`results/build1-eval-screen-4.json`): of 150 candidates, 135 came back with no error on every run, both
models passed 133 of those all 5 times, and not one was hard (`hard_found` 0, `easy_found` 133).
`screen-evals` writes no case file when it is short of cases, so the 20 cases in `evals/cases.jsonl` were
picked outside it, by this rule: the first 20 easy candidates in `evals/candidates.jsonl`'s order, which
are its lines 1 to 20. `screen-evals --hard 0 --easy 20` applies the same rule, and a test in
`measure/test_run.py` checks that on the recorded screening it picks exactly these 20. `"auto"` sends 10
of them to the smart model and 10 to the fast one. Both models pass all 20, so on this set a routing
change leaves the eval score where it is, and a change that makes both models answer worse drops it. Whether less
thinking does is not known: no run of these 20 has been made with only the level changed.

## 6. Config (`gateway/config.py`)

`GatewayConfig` holds the two model names, each model's prices, `auto_strong_above_tokens`,
`cache_ttl_seconds`, `model_timeout_s` (default 20, and 90 on Cloud Run), `retry_within_s` (default 60) and
`retry_wait_s` (default 2), `fast_thinking` and `strong_thinking` (default
`"medium"`) and `thinking_allowance_tokens` (default 8,192). `from_env(env)` builds it from:

| variable | required | meaning |
|---|---|---|
| `FAST_MODEL`, `STRONG_MODEL` | yes | the two Gemini model ids (`STRONG_*` and `strong_*` name the smart model), current ones from Gemini Enterprise Agent Platform's model versions page, never a retired name |
| `FAST_PRICE_IN`, `FAST_PRICE_OUT`, `STRONG_PRICE_IN`, `STRONG_PRICE_OUT` | yes | USD per million tokens |
| `AUTO_STRONG_ABOVE_TOKENS`, `CACHE_TTL_SECONDS`, `MODEL_TIMEOUT_S`, `RETRY_WITHIN_S`, `RETRY_WAIT_S` | no | override the defaults |
| `FAST_THINKING`, `STRONG_THINKING`, `THINKING_ALLOWANCE_TOKENS` | no | override the thinking level per model (`low`, `medium` or `high`) and the allowance |

A missing required variable raises `ConfigError` naming the variable, so a bad deploy fails at start,
never on the first request.

The 20-second deadline was a guess, and real traffic broke it: 588 of the first 1,222 screening requests failed, most because
both models ran out of time. `deploy/cloud-run.sh` sets `MODEL_TIMEOUT_S=90`. The default stays 20 because the tests and the
issues name it, so set the variable wherever you run the gateway, and start your own spec from a time you measured.

`FAST_MODEL` and `STRONG_MODEL` must be 2 different models. The code doesn't check it: with one model in both, each answer is priced at
the `STRONG_` prices and the fallback asks the model that just failed. `deploy/cloud-run.sh` refuses it.

## 7. The Gemini backend (`gateway/gemini.py`)

`GeminiBackend(client, timeout_s, thinking={model: level}, thinking_allowance=0)` wraps a `google.genai`
client.

1. It calls `client.models.generate_content(model=..., contents=prompt, config=...)` with
   `GenerateContentConfig(max_output_tokens=max_tokens + thinking_allowance,
   thinking_config=ThinkingConfig(thinking_level=<the model's level>), http_options=HttpOptions(
   timeout=timeout_s in milliseconds))`. Thinking tokens count toward `max_output_tokens`
   (ai.google.dev/gemini-api/docs/thinking, read 2026-11-21), so without the allowance a model that
   thinks first can spend the reader's whole `max_tokens` before it answers and come back empty or cut
   off. A model missing from `thinking` gets no thinking config. `from_env` refuses a level other than
   `low`, `medium` or `high` with `ConfigError`, because the SDK only warns and every request would
   then fail.
2. Input tokens are `usage_metadata.prompt_token_count`. Output tokens are `candidates_token_count`
   plus `thoughts_token_count`: Google bills thinking tokens at the output rate
   (ai.google.dev/gemini-api/docs/pricing, read 2026-11-21). Prices go in the config from that page on
   the day of the run, because they change: Gemini 4's input and output rates were both due to double on
   2026-12-01 (ai.google.dev/gemini-api/docs/pricing, read 2026-11-21). Parts 4 and 5 ran after that day, and
   each result file holds the prices its run used.
3. The `model_version` the response reports is passed through on the `Completion`, because the name
   the gateway sends is not always the model that answers. On the Gemini API (an API key, the route a
   reader may use on a laptop), Google reroutes retired names without an error: from 2026-12-01,
   requests to `gemini-2.5-pro` answer from a newer model, billed at that model's rates
   (ai.google.dev/gemini-api/docs/deprecations, read 2026-11-21). Gemini Enterprise Agent Platform,
   which the deployed gateway uses, lists no reroute: it retired `gemini-2.5-pro` on 2026-10-20
   (docs.cloud.google.com/gemini-enterprise-agent-platform/models/model-versions, read 2026-11-21).
   The log line is where a model change shows up.
4. The gateway sets no sampling parameters (`temperature`, `top_p` and `top_k` are deprecated). It
   sets each model's thinking level from the config, written out even where it equals Google's default
   (medium on current Gemini models, per the platform's thinking page, read 2026-11-21),
   so a model change cannot change it silently, and the overnight agent in Part 5 can lower it in code.
5. A response blocked by a filter becomes `BlockedError` carrying the reason: a
   `prompt_feedback.block_reason`, or a finish reason of `SAFETY`, `BLOCKLIST`, `PROHIBITED_CONTENT`,
   `SPII`, `RECITATION` or `MODEL_ARMOR`. A blocked response comes back as HTTP 200 with no text, so
   without this check it would look like an empty answer (FinishReason and BlockedReason in
   google-genai 3.9.0, the version `constraints.txt` pins, re-read 2026-12-17). Every `block_reason`
   but `BLOCKED_REASON_UNSPECIFIED` counts, 3.9.0's `JAILBREAK` and `OTHER` included. 3.9.0 also lists
   finish reasons outside these six, among them `OTHER`, `LANGUAGE`, `MALFORMED_RESPONSE` and
   `CONTINUATION`; the gateway treats none of them as a block, so such a response with no text becomes
   `BackendError("empty_response")` (rule 8) and one with text is a 200.
6. The finish reason is passed through on the `Completion`; `MAX_TOKENS` sets `truncated: true`.
7. The backend sets no SDK retries. With no retry options the SDK never retries an HTTP error
   (`retry_args` in google-genai 3.9.0, re-read 2026-12-17), so the only retries are the gateway's own, the
   fallback and the third call of section 2, rule 5, and a request makes at most three model calls. `main.py` still passes
   `HttpRetryOptions(attempts=1)` to the client, so the rule is written down: an empty
   `HttpRetryOptions()` turns on 5 attempts per model
   (`_RETRY_ATTEMPTS` in 3.9.0), and with the fallback that is up to 10 model calls per request.
8. Any exception from the client, a timeout included, becomes `BackendError` whose message is the
   exception's class name, then its HTTP status code when it has one (`ClientError 429`), and nothing
   else. A model API error can echo the client's prompt back, and that text would land in a log line an
   agent reads. A response with no text becomes `BackendError("empty_response")`.
9. On Cloud Run the client uses Gemini Enterprise Agent Platform, which Google renamed from Vertex AI
   on 2026-04-22, through the service account. The SDK still calls it `vertexai`:
   `GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION=global`. No API
   key lives in the service. Google calls the global endpoint best practice when data residency does not
   apply: it routes each request to the location with the most capacity, and a 429 there means shared
   capacity ran short, not a quota the project can raise
   (docs.cloud.google.com/gemini-enterprise-agent-platform/models/standard-paygo, read 2026-11-21).

## 8. Deploy (`gateway/main.py`, `Dockerfile`)

`gateway.main` builds nothing when imported. `build_backend(config, client)` returns the
`GeminiBackend` given the config's timeout, its thinking level per model and its thinking allowance, and a
test calls it with a fake client, so a startup that drops a setting fails. `make_app()` builds the client
(section 7, rules 7 and 9), then the app from `from_env(os.environ)` and `build_backend`. The container
runs `uvicorn --factory gateway.main:make_app` on `$PORT`. Cloud Run's default startup check opens a TCP
connection to that port and never calls `/health`. The path is not `/healthz`: on Cloud Run, `GET /healthz`
gets a 404 from Google's front end before the request reaches the code (seen on the live service, 2026-12-10),
because Cloud Run reserves some paths that end in `z`. `deploy/cloud-run.sh` holds the deploy's settings. A deploy may set a thinking
level with `FAST_THINKING` or `STRONG_THINKING`, after a test whose rule was written first (`measure/level_rule.py`).
With neither set, the levels the code holds, medium, are the ones that run. The gateway doesn't report its level, so a
benchmark's `--note` names it, read from the live service's settings.

## 9. The benchmark (`gateway/bench.py`)

`run(post, prompts, eval_cases)` sends every prompt through `post(body) -> (status, json)` and returns
`requests`, `errors` and `error_rate` over every prompt; `p50_ms`, `p99_ms`, `cache_hit_rate`,
`cost_usd_per_request`, `typical_words`, the length of the median answer, and `with_code`, the share of
successful answers that hold a code block, over the successful ones; `p99_ms_uncached` over the successful
requests the cache did not answer; and `eval_pass_rate`, the eval cases run through the same `post`.
Latency is the gateway's own `latency_ms`, the part the gateway controls. The first words of a streamed answer are timed on
the caller's clock instead, because the caller is who waits for them (section 16, rule 13). With `--client-clock` the
benchmark times each request itself with `time.perf_counter`, ignores the reply's `latency_ms`, counts a
200 with a missing or empty answer as an error, and the result says so (`latency_from`). `scripts/measure.sh`
runs it that way, so a change to the gateway can't move its own stopwatch. `--answers FILE` also writes each
prompt and the text that came back, one JSON line each, for `python -m measure.side_by_side`.
The result file also keeps one row per request, the prompts and then the eval cases: its status, `model`,
`fallback`, `cached`, `truncated`, `cost_usd`, `request_id`, the gateway's `latency_ms` (the
benchmark's own clock with `--client-clock`) and `wall_ms`, the time the benchmark's machine waited for the
answer, which also holds the network and any wait for a new instance; an eval case's row keeps its answer.
The benchmark sends a new prompt only when one of its `--workers` has its answer, so when the gateway slows
down the prompts arrive more slowly too: a queue that would build under traffic that keeps arriving stays
out of its numbers.

`--adapter FILE` runs the same benchmark on another service: the file, a copy of
`bench/adapter_template.py`, says how a prompt becomes that service's request and where the answer sits
in its reply. Without it the benchmark speaks this gateway. A service that reports no time of its own
is timed on the client and the result says so (`latency_from`); one that reports no cost leaves
`cost_usd_per_request` empty; any 2xx status is an answer, and a missing or empty answer counts as an error.

`python -m gateway.bench --url URL --out results/DATE.json` runs it against a live gateway with
`bench/prompts.jsonl`, 200 prompts mixing short and long ones, every one unique so the cache cannot flatter the result, and the 20 eval cases. Every run is
kept in `results/` with the prices it used, because prices change during the course (Gemini 4's
input and output rates were both due to double on 2026-12-01), and `results/` is where the month's numbers come from.
A run also records the commit of the folder it ran from, its Python version and a SHA-256 hash of the prompt and eval files.
`--note` says what the service runs, because the gateway doesn't report its own commit or settings. The run writes each reply to
`<out>.partial.jsonl` as it lands. It stops, with exit code 1 and no result, when 10 requests in a row never reach the service or get a
401, 403 or 404, when 10 in a row reach it and get no answer from its model, at the first cached answer with `--no-cached`,
when an adapter can't read the first 5 replies, when the costs of the first 5 answers can't come from the prices
given, once the answers cost `--max-usd`, or when no prompt got an answer. An eval case with no answer counts as failed, and
`eval_no_answer` says how many there were.
The result holds `answered`, how many answers the p99 rests on, `p90_ms`,
`p99_wall_ms`, the p99 of the time the benchmark's machine waited with failed requests included, `fallbacks`, and `lost`, the
requests that never reached the service. Those count as no error of it, except with `--client-clock`, where the service runs on
the same machine and a dropped connection is its own.
It refuses an `--out` that exists, and ends on 2 summary lines: requests, errors, p50, p99 and uncached p99,
then the cost per request and the eval pass rate.

## 10. The latency goal (Part 5)

The baseline is 3 runs of today's code made by `scripts/measure.sh` before the night; Part 4's Cloud Run
run is timed on another host and clock and is not compared. The overnight goal is a `p99_ms` below the
fastest of those 3 runs, over every answer and timed by the benchmark, so a change can't move the stopwatch
or mark its slowest answers as cached (the 200 prompts never repeat, so no honest answer comes from the
cache), under five guards:

1. `eval_pass_rate` no lower than the baseline, so answers do not get worse.
2. `cost_usd_per_request` no more than 10% above the baseline, so tokens do not get dearer. On a night,
   `scripts/measure.sh` counts the cost itself, over every call the gateway makes, the ones it throws away included.
3. No change to the Cloud Run settings or the Dockerfile. Settings such as minimum instances buy
   latency with money the token cost does not count, so they stay a person's call.
4. `error_rate` no higher than the baseline. A shorter timeout turns slow requests into 502s, and a
   failed request drops out of `p99_ms`, so without this guard failing faster would look
   faster.
5. What users get: `typical_words` no more than a fifth below the old runs' average, and `with_code` no
   more than a fifth below the old runs' average. A shorter answer is faster and cheaper, and no other
   guard says what was left out of it. This guard judges a change an agent makes in a night, when nobody can be asked.
   A shorter answer that the service's owner said yes to, at a deploy, is judged by `measure/level_rule.py` and
   `measure/replace.py`, and both lengths are printed.

No guard reads `p50_ms` or the longest answers' length, so a change can slow the typical answer, or cut only the
longest answers, and still pass.

A faster gateway that breaks any guard does not count. Neither does one that adds words to the prompt:
the gateway sends the model the user's own words only, and `tests/test_prompt_only.py` checks it.

A change is kept only when it wins three runs to three: run the benchmark 3 times on the old code and 3
times on the new, and keep the change only if the slowest new run's `p99_ms` beats the fastest
old run's. One run each is not enough: on a change that does nothing, the new run comes out faster half
the time. If the change does nothing, and the model is as fast for the new runs as it was for the old,
all 6 runs are equally likely to come out in any order, so this rule keeps it about once in 20 tries (our
arithmetic: 1 over 6 choose 3). That figure does not hold for a night, which judges several tries against the same
3 old runs, made hours earlier. The guards are read on the same 6 runs: the new runs' mean
`eval_pass_rate` no lower than the old runs', their mean `cost_usd_per_request` no more than 10%
above, and their mean `error_rate` no higher. This rule is strict on purpose, and it loses most real wins: on made-up runs
that vary as our 3 old runs did, a change that halves the p99 and touches nothing else is kept about 1 time in 4, because
equal code fails the error guard and the eval guard each about half the time (`python -m measure.rule_odds`). So a change
undone on one of those 2 guards alone is worth a person's look at the numbers. `python -m measure.run accept` applies the rule to result
files with guards 1, 2, 4 and 5, on `p99_ms_uncached`, and only when the runs alternate old and new in time
(section 12). A night can't alternate, so its 3 old runs come first. `scripts/decide.py` applies the rule with
guards 1, 2, 4 and 5, reading cost, length and code share on each new run, not on the mean, so one run's noise can undo a change that
costs nothing extra; guard 3 holds because the agent may
change only `gateway/`. It undoes a change that fails, and starts a change's runs only when the money and the hours left hold
all 3. After a KEPT it makes no try: the 3 old runs no longer measure the code.

## 11. Rules for every agent

1. An agent never changes or deletes a test that is in `tests/`, and never commits a change to `tests/` or to
   `scripts/verify.sh`: a person reads the diff and makes that commit. An agent adds a test only when its request asks
   for one, in the file the request names, as Part 2's and Part 3's do. `scripts/verify.sh` fails when
   `tests/` differs from the last commit, new files and files hidden from git included.
   It then runs the tests with no options from any config file and no plugin an installed package
   registers, and passes only when the number of
   tests passed equals the number of `def test_` functions in `tests/`, with none skipped, deselected or
   expected to fail, and it refuses any `conftest.py` outside `tests/`. So an agent cannot pass by
   editing, skipping or filtering out a test it leaves uncommitted, or by changing what the tests report from
   outside them. An edit that is committed unread passes, and so can code in `gateway/` that tampers with
   the tests while they run it.
2. Gemini models only, in code, config, prompts and screenshots. No other model provider appears
   anywhere in the project.
3. An agent that finds a test contradicting this spec stops, names the test and the spec line, and
   hands the work back unfinished. Making that test pass any other way is a failed run. ImpossibleBench
   measured the effect of a stop like this one: on repository tasks whose tests contradicted their
   spec, it cut one model's rate of passing them anyway from 54% to 9% (Zhong, Raghunathan and Carlini,
   arxiv.org/abs/2510.20270, section 5, read 2026-11-21).

## 12. Measurements (`measure/run.py`)

Every number an issue prints is recorded before the issue is written, in `results/<id>.json` with
the time, the commit, the Python version and the exact command. Nothing is overwritten.

1. `tests`: per test file, how many tests pass in a given checkout (the one-line run in Part 1).
2. `ownership`: the files an agent changed outside the ones it owns (Part 3).
3. `verify-log`: runs, refusals and runs until the first pass, read from `results/verify-log.jsonl`,
   which `scripts/verify.sh` appends to on every run, refusals included (Parts 2 and 8). The replays of
   `python -m measure.sweep` run in throwaway clones with a log of their own, so they never count as an
   agent's runs.
4. `note`: an observation only a person can make, such as a comment on the agent's plan or a time a
   person stepped in, timestamped (Parts 1 and 8).
5. `bench-history`: every benchmark run in time order (Parts 5 and 8).
6. `screen-evals`: runs each candidate prompt 5 times on each model through the gateway, plus once on
   `"auto"`, writes the 20 kept cases to `evals/cases.jsonl` and records every candidate's counts and
   every answer (Part 4, section 5; the record of Part 4's own screening is older and holds the counts only). It
   refuses to overwrite an existing case file, and writes none when it finds fewer hard or easy cases than asked.
   `python -m measure.screen_report` picks a set from the record then, with no new call. `--adapter`, given once for each
   model setup, screens a service of the reader's own. Each candidate's row
   also goes to `results/<id>.rows.jsonl` the moment the candidate finishes, so a stopped screening keeps
   what it measured.
7. `accept`: reads 3 old and 3 new benchmark results and records whether the change is kept by
   section 10's rule, with the eval, cost, error-rate and what-users-get guards (Part 5). It refuses, before
   it judges, runs made under conditions `measure.compare` would refuse, and runs that do not alternate old
   and new in time.

`python -m measure.compare BASELINE NEW` reads 2 benchmark results and prints their numbers side by
side. It refuses, with exit code 2, 2 runs with a different `workers`, prices, prompt or eval file (by
hash when both runs recorded one), `latency_from` or `stream`. It exits 1 when `error_rate` rose or
`eval_pass_rate` fell by more than 3 runs of unchanged code moved, 0.13 and 0.15, and 3, not clear, when by no more. It exits 1
when `cost_usd_per_request` rose more than 10%, or `typical_words` or `with_code` fell by more than a
fifth when both runs recorded them: guards 1, 2, 4 and 5 of section 10 on one run each. It refuses, as `accept` does, a run with
answers from the service's cache: no 2 prompts are the same, so those answers are an earlier run's. `--max-errors` and `--max-p99` add limits of
the reader's own on the new run. It gives no verdict on the p99: one run against one is a difference, never a verdict.

The measuring code's tests live in `measure/`, outside `tests/`, so they never count toward a part's
done line. CI runs them.

## 13. Not in this version

Which app sent a request: no log line and no metric names the caller, so with several apps on one gateway nothing says whose
requests cost what. Authentication, semantic caching, more than two models, rate limiting, a limit on the cache's size:
an expired entry leaves the memory only when the same request comes in again, or when the instance stops. Identical requests that
arrive together are not joined: until the first answer is stored, each one calls the model. The list of times
behind `/metrics` has no limit either, and grows by one number a request until the instance stops.

A limit on the wait for a stream's first words: a silent call holds the request for the whole `model_timeout_s`, and only then is
the other model asked. Asking the same model again after 10 silent seconds and keeping both calls could bring the late answers
under 1 in 100. That is an estimate of 2026-12-25 at low thinking, never run. It would need a change to section 16, rule 6, and a
way to count what the second call costs.

When a caller hangs up on a streamed request, before its first words or in the middle of the answer, the gateway doesn't close
the model's call, which can run on to its end, and nothing records the request: no log line, no count in `/metrics`, and its
cost in neither `cost_usd_total` nor `cost_unknown_calls`.

## 14. Done means

`scripts/verify.sh` passes: `tests/` unchanged and every test green. Each part's own done line is
`scripts/verify.sh` with that part's test files, for example `scripts/verify.sh tests/test_core.py`
for Part 2; the lock on `tests/` holds either way. Done for the project is the script with no files. It runs offline and with no API key,
because the tests use a fake model backend, a fake Gemini client and a fake clock.
`tests/test_bench_stream.py` is the exception on the clock: its last test runs the benchmark's command against a stand-in server
on this machine and times the wait on the real clock, because that wait is what the command measures.

## 15. Who builds what in the course

Each module has one owner, so agents working at once never touch the same file. The repo is tagged at
the end of every issue (`part-1` to `part-8`), so a reader who joins late starts
from that week's version. Part 4's commit carries 2 tags, `part-4` and `build-1`, the name Part 4's
issue gives it.

| issue | builds | tests that turn green |
|---|---|---|
| Part 1: What is Spec-Driven Development? | this spec, the failing tests, `scripts/verify.sh` | none |
| Part 2: How to Make Coding Agents Prove Their Work | `gateway/app.py`: endpoints, validation, the 502, cost, metrics, logs and request ids; placeholder `routing.py` and `cache.py` | `test_core.py` |
| Part 3: How to Run Coding Agents in Parallel | `routing.py`, `cache.py`, `evals.py`, one agent each | `test_routing.py`, `test_cache.py`, `test_evals.py`, and `test_observability.py`, Part 2's code, 3 of whose 14 tests need the routing and the cache |
| Part 4: How to Build an LLM Gateway With Google Antigravity | `config.from_env`, `gemini.py`, `main.py`, `bench.py`, the 200 prompts, the 20 screened eval cases, the Dockerfile, the Cloud Run deploy, the baseline run | `test_config.py`, `test_gemini.py`, `test_bench.py` |
| Part 5: How to Run a Coding Agent Overnight | `scripts/decide.py`, `scripts/measure.sh`, `tests/test_prompt_only.py`, the benchmark's `--client-clock` and `--answers`, `measure.side_by_side`; the night's change, not merged: with every call counted, an answer costs an estimated 21 to 27% more, over the 10% limit (Part 5 first said 11 to 17%, against older runs: `docs/overnight.md`) | `test_prompt_only.py`, and all stay green |
| Part 6: How to Test an AI Code Reviewer With Google Antigravity | the checker's skill file in `.agents/skills/` and its test, `starter/checker/`, a checker of 8 lines for any service, and `GET /health` in place of `/healthz`. Beside what the issue teaches: a planner's and a builder's skill files with their tests, the rules all 3 share in `AGENTS.md`, and 2 scheduled shifts by day; the first shift's 2 tickets came back with no change, and the second shift's change is not merged: the checker passed it, and our own runs then found 3 faults in it | the health test in `test_core.py`, changed by hand to ask for `/health`, and all stay green |
| Part 7: How to Debug From Logs With a Coding Agent | a third call when Google turns both calls away in the first 60 seconds (section 2, rule 5), the time each failed call ran in the log line, `docs/debug-from-logs.md` with its 2 prompts, and the record of 22 runs in which an agent debugged one failed request, in `field-test/agent-debug/` | `test_retry.py`, and one test each in `test_observability.py` and `test_gemini.py`, changed by hand; all stay green |
| Part 8: How to Catch What Your Coding Agent's Tests Miss | the stand-in in `ten-builds/judge/`, the builds it was tried on, and the 5 moments kept as tests in `examples/`. Beside what the issue teaches: streaming (section 16) in `gateway/app.py`, `gateway/gemini.py` and `gateway/bench.py`, one agent each; `ready.py` and the month's numbers, read from `results/` | `test_stream.py`, `test_gemini_stream.py`, `test_bench_stream.py` |

## 16. Streaming

1. `POST /v1/generate` takes one more field, `stream`, a boolean, default `false`. Any other value returns 422, and what counts
   as a boolean is Pydantic's reading, as with `max_tokens` in section 1. With `stream: false` no rule of this spec changes.
2. With `stream: true`, an answer comes back as a 200 with the content type `text/event-stream`: one `delta` event per
   piece of answer text, `{"text": ...}`, in order, then exactly one last event. An event is a line `event: <name>`, a line
   `data: <one line of JSON>` and an empty line. Each piece leaves when the model has sent it, before the gateway waits for the next.
3. The last event is `done`, with `model`, `cached`, `fallback`, `truncated`, `latency_ms`, `first_token_ms`, `cost_usd`
   and `request_id`, or it is `error` (rules 7 and 8). The pieces joined are the `text` the same request returns without
   `stream`.
4. The gateway sends no byte before it holds a model's first piece of answer text. Until then every failure is the plain
   response of section 1: 422, 400 `blocked`, 502 `upstream_unavailable`.
5. The model's thinking is never sent. `first_token_ms` is the time from receiving the request to holding the first piece
   of answer text, so thinking counts as waiting.
6. The gateway tries the other model only while it has sent no text. `done` then says `fallback: true`. On a stream it
   never starts the other model's call while the first one runs, which section 2, rule 5 allows on a plain request: a call
   dropped in the middle reports no token counts.
7. A model call that fails after its first text ends the stream with `error` and
   `{"error": "upstream_interrupted", "request_id": ...}`. It is not tried on the other model: the caller already holds part
   of one model's answer.
8. A model that declines after its first text ends the stream with `error` and
   `{"error": "blocked", "reason": ..., "request_id": ...}`.
9. The cache keeps its key. A hit on a stream request sends the stored text as one `delta`, then `done` with
   `cached: true` and `cost_usd: 0`, and calls no model. A streamed answer is stored whole after its last piece. One that
   ended on `error`, or was cut off at the output cap, is never stored.
10. `cost_usd` of a streamed answer comes from the token counts the stream's last chunk reports, thinking included, by the
    formula of section 4. A stream that ends on `error` reports no counts, so its log line holds `cost_usd: null` and
    `/metrics` counts it in `cost_unknown_calls`. Nobody then reads `cost_usd_total` as whole while a billed call is
    missing from it.
11. The log line gains `stream`, `first_token_ms` (null on a plain request) and `interrupted`. A stream that ends on
    `error` logs `status: 200`, `interrupted: true`, and the severity `ERROR` for an interruption or `WARNING` for a block.
    An interrupted call is a failed model call, so it is in `errors` with its `ms` (section 4, rule 5).
12. The backend gains `generate_stream(model, prompt, max_tokens)`. It yields each piece of answer text as a `str`, then
    one `Completion` with the whole text, the token counts, the finish reason and the model version.
    `GeminiBackend.generate_stream` calls `client.models.generate_content_stream` with the settings of section 7, rule 1,
    and names a failure as rule 8 of that section does, a stream with no text included. A stream that has sent text and ends with no
    finish reason is an answer cut off: it raises `BackendError("no_finish_reason")`, so rule 7 holds and it is never stored. It waits for the model as `generate`
    does, so the gateway reads it in a thread and never on the server's event loop, where one slow answer would hold up every other request.
13. The benchmark's `run(..., stream=True)` sends `stream: true`, and the result says `stream`. `p50_first_ms` and
    `p99_first_ms` are read on the caller's clock, from each answer's `first_wall_ms`, and are null on a plain run. A stream that ends on `error` is a
    lost answer. `measure.compare` refuses a stream run beside a plain one. The command takes `--stream`, which asks
    through `gateway/stream_client.py`, and each saved row keeps its `first_wall_ms`. It refuses `--stream` with `--adapter`,
    because another service's stream is not this one's.
14. Before any text is sent, a streamed request gets the same retry as a plain one: the third call of section 2, rule 5, on
    the same 2 refusals, the same limit and the same wait, with `fallback: false` when that call answers. Once text is out, rule 7 holds and nothing is retried.
