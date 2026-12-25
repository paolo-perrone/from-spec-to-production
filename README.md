![From Spec to Production, a free course from The AI Engineer, with Google Antigravity: from a written spec to a live service, in 8 issues.](docs/images/banner.png)

# From Spec to Production, Part 4: the gateway, deployed and measured

The repo as [Building an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google)
left it: one HTTP service in front of two Gemini models, the script that deployed it to Cloud Run, and the benchmark. Run its 101
tests first, with no API key:

```
git clone https://github.com/paolo-perrone/from-spec-to-production && cd from-spec-to-production
git checkout build-1
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh
```

```text
OK: all 101 tests passed, tests/ unchanged.
```

You need Python 3.11 or later: `python3 --version` says which you have, and the one Apple ships is older, so name a newer one in the
third line, such as `python3.13`. You also need bash: on Windows, use WSL. `build-1` and `part-4` are 2 names of the same commit.

On real traffic, on 2026-12-10, the gateway recorded this baseline, in
[results/bench-baseline-1.json](results/bench-baseline-1.json):

```text
requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s
cost per request $0.0300   eval pass rate 0.95 (19 of 20)
```

## What you can do here

- [Talk to the gateway for $0](#talk-to-the-gateway-for-0), then
  [rehearse a baseline and 4 later runs](#rehearse-the-baseline-for-0), in under a minute.
- [Watch a guess pass its test](#watch-a-guess-pass-its-test), the issue's demo, offline.
- [Deploy the gateway and record its baseline](docs/baseline.md), with your own Google Cloud project. A run costs about $7 and takes
  about 45 minutes.
- [Record the same baseline on your own service](docs/baseline.md#record-the-same-baseline-on-your-own-service).
- [Send our requests to your own agents](#send-the-requests-to-your-own-agents), and read
  [our agents' plans, their walkthroughs and the 10 times we stepped in](results/part4-agents.md).
- [Find the guesses in your own spec](prompts/find-the-guesses-in-your-spec.md) with a request to your agent. Then read
  [the 4 of ours that real traffic checked](docs/part-4-guesses.md), the ones we haven't checked, and how to check yours. The count of
  what the 2 models passed is one command here: `python -m measure.screen_report results/build1-eval-screen-4.json`.

Before you build on this code, read [what is wrong with it](#what-is-wrong-with-this-version).

![The gateway the course builds, one request from start to finish: the app sends POST /v1/generate, the gateway validates it, routes it to the fast or the smart model, checks the cache, calls the chosen Gemini model with one retry on the other, then records cost and latency, writes one JSON log line and replies.](docs/images/gateway.png)

The drawing's `GET /healthz -> ok` holds on a laptop only: on Cloud Run that path gets a 404.

3 coding agents wrote the settings, the Gemini calls and the benchmark at the same time, and a fourth wrote the Dockerfile, on top of
[Part 3](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel). In
[Part 5](https://theaiengineer.substack.com/p/how-to-run-a-coding-agent-overnight) an agent works on it overnight.

`scripts/verify.sh` refuses to run when anything in `tests/` changed since the last commit. Make the commits yourself, and read the
diff of `tests/`, `SPEC.md` and the script first: once an agent commits its own edit, the check sees nothing. To change code
here, start a branch first: `git switch -c mine`.

## Talk to the gateway for $0

The same gateway, with [a stand-in](examples/fake_gemini.py) in Gemini's place. No API key and no Google Cloud account:

```
python3 examples/fake_gemini.py 8399 & fake=$!
GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8399 GOOGLE_GENAI_USE_VERTEXAI=false MODEL_TIMEOUT_S=90 \
  FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15 \
  uvicorn --factory gateway.main:make_app --port 8080 --log-level warning & gateway=$!
sleep 3
for n in 1 2; do curl -s localhost:8080/v1/generate -H 'content-type: application/json' -d '{"prompt": "What is a p99 latency?"}'; echo; done
kill $gateway $fake
```

Each request prints 2 lines: the gateway's log line, then the reply. The reply's text is filler, a line of SQL and the word `word` over
and over, because no model wrote it. The second request's say `"cached": true` and a cost of 0,
because the cache answered it. This is the second log line, and the prompt is not in it:

```text
{"request_id": "15dd720ad05b447b89675e7b1d59a44b", "model": "gemini-4-hydrogen", "cached": true, "fallback": false, "truncated": false, "status": 200, "latency_ms": 0.019083265215158463, "cost_usd": 0.0, "severity": "INFO", "errors": [], "model_version": null}
```

## Rehearse the baseline for $0

These numbers measure nothing about Gemini. They show you the commands, the result file and what fails a later run, with no
API key and no Google Cloud account:

```
examples/rehearse-baseline.sh
```

It puts [a stand-in](examples/fake_gemini.py) in Gemini's place and records a baseline on 20 prompts, of which 5 take 2 seconds.
Then it compares 4 later runs with it. The same code holds. The other 3 each break one guard: a model that gets the eval cases wrong, a
model that uses 3 times the tokens, and a deadline of 1 second, the kind of guess that cost Part 4 almost half of its first screening.
The last run ends on:

```text
WORSE: errors rose: 0 to 5 of 20
the comparison exits 1
requests 23: 18 with status 200, 5 with status 502
failed model calls 10
      5  gemini-4-hydrogen ReadTimeout
      5  gemini-4-neon ReadTimeout
requests the fallback saved 0
requests whose 2 calls both ran out of time 5
The answers took 0.0 s in the middle and 0.0 s at most.
How long does that kind of question usually take? If it is near your deadline or over it, raise MODEL_TIMEOUT_S. If it is far
under, the calls stalled, and a longer deadline only makes the wait longer.
```

The baseline answers that question here: those 5 prompts take 2 seconds. Read that run's p99 too: it fell from 2.0 to 0.0 seconds, because the 5 slow requests failed and dropped out of it. A p99 on its own
would have called this run faster.

The real thing, on Cloud Run or on a service of your own, is in [docs/baseline.md](docs/baseline.md).

## Watch a guess pass its test

A test holds what the code does with a guess, and never the guess itself. See it on the 20-second deadline, offline and for $0:

```
grep -n "\* 1000" gateway/gemini.py
perl -pi -e 's/ \* 1000//' gateway/gemini.py
python -m pytest -q tests/test_gemini.py -k timeout_in_ms
git checkout -- gateway/gemini.py
scripts/verify.sh
```

With the `* 1000` gone the deadline goes out in seconds, and the test fails with `assert 20 == 20000`. With it back, the check ends on
`OK: all 101 tests passed, tests/ unchanged.` The 20 seconds that proved too short for Gemini pass every test.

## Run it on your laptop

The same on the real Gemini. It needs 6 settings and a way to reach Gemini, and each request costs money. This
is the way we have run it, through a Google Cloud project, as the deployed gateway does:

```
gcloud auth application-default login
export GOOGLE_GENAI_USE_VERTEXAI=true GOOGLE_CLOUD_PROJECT=your-project-id GOOGLE_CLOUD_LOCATION=global
export FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon MODEL_TIMEOUT_S=90 \
  FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15
uvicorn --factory gateway.main:make_app --port 8080
```

Then, from a second terminal, one request. It prints nothing until the answer is whole: allow 30 seconds, and up to 3 minutes when
the first model runs out of time.

```
curl -s localhost:8080/v1/generate -H 'content-type: application/json' \
  -d '{"prompt": "In one sentence, what is a p99 latency?", "quality": "fast"}'
```

With an API key in place of the project, set `GEMINI_API_KEY=your-key` and leave the 3 `GOOGLE_` settings out. We have not tried
that way, nor checked that it takes the same model names and prices ([Known deviations](#known-deviations)).

A request's `max_tokens` (default 256) does not bound the answer you get or what it costs: the model's cap is
`max_tokens` plus a thinking allowance of 8,192, and in our benchmark, which sends 256, the typical answer was about
520 words, counted in Part 5's 3 runs of this same code. So one request for 256 tokens can be billed for up to 8,448.

## Send the requests to your own agents

[prompts/build-a-gateway-with-4-agents.md](prompts/build-a-gateway-with-4-agents.md) holds the requests we sent the 4 agents. They
start from `part-3`, where their files don't exist yet, and where that page doesn't either: read it from here, and make the clone
it describes, which holds nothing later than Part 3. In this clone an agent can read the finished files.
[prompts/ask-about-the-live-gateway.md](prompts/ask-about-the-live-gateway.md) holds the 3 requests we sent once the gateway was live,
and [prompts/record-a-baseline-on-your-own-service.md](prompts/record-a-baseline-on-your-own-service.md) is the issue's last step as
a request for your own service.

## What is wrong with this version

The serving code is what the agents left on 2026-12-11, because it is what the baseline measured. We know of these faults:

- **2 threads can break the cache.** When 2 requests ask for the same expired entry at once, the second can get a 500, from a
  `KeyError` in `gateway/cache.py`. The counters behind `/metrics` are added to without a lock, so they can run low. Both are fixed on
  the main page: `git show origin/main:gateway/cache.py` and `git show origin/main:gateway/app.py`.
- **No health path works on Cloud Run.** `/healthz` gets a 404 there from Google's front end, though SPEC.md, section 1, promises
  a 200. Our agent's plan for `/health` is in [results/part4-agents.md](results/part4-agents.md), and a later part of the course builds it.
- **The default deadline is still 20 seconds**, in the code and in SPEC.md, section 6. That guess broke. `deploy/cloud-run.sh` sets
  90, so set `MODEL_TIMEOUT_S` wherever else you run the gateway.
- **Its memory grows.** The cache has no size limit and drops an expired entry only when the same request comes again, and the list
  of times behind `/metrics` grows by one number a request. SPEC.md, section 13, doesn't list either.
- **One model in both places doubles the cost it reports.** With `FAST_MODEL` and `STRONG_MODEL` the same, it prices every answer at the
  `STRONG_` prices, and its fallback asks the model that just failed. `deploy/cloud-run.sh` refuses that; on a laptop nothing does.
- **Its routing pays for the bigger model and may get nothing for it.** `auto` sent 71 of our 135 questions there, for no better answer.
  `export AUTO_STRONG_ABOVE_TOKENS=8000` sends every `auto` request to the fast model;
  [docs/baseline.md](docs/baseline.md#2-deploy-it) says when to.
- **The gateway does not wait and retry after a 429.** Its only answer to a 429 is the other model, at
  the same global endpoint, so when Google's shared capacity runs short both calls can fail, as both
  calls of the baseline's 20th eval case did. Part 4's issue advises your own gateway to retry a 429
  after a short wait that doubles with each try; this gateway does not.
  [examples/wait_and_retry.py](examples/wait_and_retry.py) is that advice as a file to copy.
- **2 leftovers in how it starts.** `gateway/main.py` looks for `from_env` in 3 places, from when 3 agents worked apart; the first
  always answers. The container also holds `measure/`, which the service never uses.
- **The gateway's clock misses a queue.** An instance takes up to 80 requests at once and works on 40 at a time, and
  `latency_ms` starts when the work does. With 80 at once, half of them wait for a whole model call that `latency_ms` never shows.
  The baseline sent 5 at once, so it met no queue. SPEC.md, section 4, asks for the time since the request arrived.
- **The log says which calls failed, and not how long each call took or how many tokens it used.** So the log alone can't give the
  time a model needs, or split a cost into thinking and answer.
- **No log line names the app that called.** With several apps on one gateway, nothing says whose requests cost what.

## Measurements

The numbers the course prints come from files in `results/`, written by commands in this repo.
`python -m measure.run` (SPEC.md, section 12) records the time, the commit and the exact command.
`python -m gateway.bench` records the time, its settings, the commit, the Python version, a hash of the
prompt and eval files, and one row per request. `scripts/verify.sh` logs each of its own runs there too,
refusals included, in `results/verify-log.jsonl`, which each checkout keeps to itself. Which older files
record less, and which printed numbers have no file, is listed under [Known deviations](#known-deviations).

## Known deviations

Where this repo differs from what Part 4 ran, printed or advised, in one place:

- **The laptop request is untested with an API key.** On 2026-12-10, with a placeholder key, the gateway
  started on a laptop and answered `/healthz` and `/metrics`. On 2026-12-16 it answered real requests on
  our Mac, signed in to a Google Cloud project, never with a key. Its model ids and prices are the ones the deployed gateway ran with on
  Gemini Enterprise Agent Platform; we have not checked them on the Gemini Developer API, the route an
  API key takes.
- **An agent wrote the 200 prompts and the 150 candidate questions.** Its request is in
  [prompts/build-a-gateway-with-4-agents.md](prompts/build-a-gateway-with-4-agents.md). 20 of the 40 long prompts open the same 2
  ways, and are filled with made-up logs and code, so the p99 is that mix's and no real team's.
- **The baseline's cost leaves out failed calls.** The $0.0300 is the average of the 177 answers. The gateway recorded $0 for the
  44 calls that failed, which Google may have billed.
- **The second screening's record holds counts and no answers.** SPEC.md, section 12, says a screening keeps every answer. The
  script has done so since; [results/build1-eval-screen-4.json](results/build1-eval-screen-4.json) is older, so nobody can grade
  its answers again.
- **Prompt 151.** Prompt 151 of `bench/prompts.jsonl` differs by one word from the prompt our baseline
  sent: the name of one password-hashing function.
- **The baseline file is older than the benchmark here.** It names no commit, Python version or file
  hash, and keeps no row per request, so nobody can compute its p99 again. The baseline ran the benchmark as of commit `2a91a26`, the last
  commit before the run, against a service built from commit `5455cfa`: the deployed container's code
  matches that commit file for file.
- **Part 4's 2 scripts ran as earlier copies.** `python -m measure.thinking_probe` (the first real call
  to Gemini) and `python -m measure.real_traffic` (the first request after a quiet spell, and the
  cache): their 2 files leave out the service's address and the project's name, and the real-traffic
  file records no command.
- **The first screening has its counts here and not its logs.** The 588 of 1,222 requests that failed while the model
  deadline was 20 seconds, the 545 of 594 failed model calls, in 300 of those requests, that Gemini stopped at the
  deadline, and the one question that took 21.5 and 33.7 seconds after the fix are in
  [results/build1-screening-1-timeouts.json](results/build1-screening-1-timeouts.json), read from Cloud Run's logs.
- **Numbers read from Cloud Run's logs that have no file here:** the baseline's 44 failed model calls, the 24 answers the
  fallback saved, and the one failed prompt that never reached Cloud Run; and the one instance that
  served all 140 requests of the cache test.
- **2 numbers on these pages come from Part 5.** The typical answer of about 520 words, and the costs of $0.0282, $0.0291 and $0.0354 for the
  same code, are from its 3 runs of this version: `results/part5-old-1.json` to `part5-old-3.json`, [on
  `main`](https://github.com/paolo-perrone/from-spec-to-production/tree/main/results). Part 4's baseline counted no words.

## What is in each folder

| Folder | What it holds |
|---|---|
| [gateway/](gateway/) | The service, and its benchmark `bench.py` |
| [tests/](tests/) | The 101 tests that hold the spec's rules. Only a person changes them |
| [scripts/](scripts/) | The check, and the sign-in proxy to Cloud Run |
| [prompts/](prompts/) | The requests we sent our agents, and the ones for your own repo |
| [docs/](docs/) | The manual of the deploy and the baseline, and the guesses in the spec |
| [examples/](examples/) | The stand-in for Gemini, the rehearsal, a made-up service, and a retry to copy |
| [bench/](bench/), [evals/](evals/) | What the benchmark sends: 200 prompts, 20 eval cases, and the template for your own service |
| [measure/](measure/) | The commands that measure, compare and replay, with their own tests. `sweep` and its breaks are Part 2's |
| [results/](results/) | What those commands recorded, and our agents' own words. Every file here is Part 4's |
| [deploy/](deploy/) | The script that puts the gateway on Cloud Run |

## When a step fails

[Open an issue](https://github.com/paolo-perrone/from-spec-to-production/issues) with the command, its last lines and "Part 4". Your own
baseline is welcome there too, or in [the comments of the
issue](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google/comments).

## About this version

Checked on 2026-12-25 from a fresh clone, on macOS with Python 3.13: the commands above that need no Google account print what is
shown. CI runs the same checks on Python 3.11 to 3.14. The deploy and the baseline ran on 2026-12-10 and were not run again.

The serving code, the tests and the baseline are as Part 4 left them on 2026-12-11. This README, the check script, the benchmark, the
sign-in proxy, the deploy script and the requests had fixes on 2026-12-18, 2026-12-24 and 2026-12-25. `examples/` was
added, and the 2 pages in `docs/`. If you cloned on 2026-12-25 or earlier, refresh your clone:
`git switch main && git pull && git fetch --tags --force && git checkout build-1`.
