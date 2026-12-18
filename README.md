![From Spec to Production, a free course from The AI Engineer, with Google Antigravity: from a written spec to a live service, in 8 issues.](docs/images/banner.png)

# From Spec to Production

[![check](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml/badge.svg)](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml)

> Status, Part 4: the settings, the Gemini calls and the benchmark, built by 3 coding agents at the
> same time, then deployed to Cloud Run and measured. `scripts/verify.sh` passes all 101 tests, and
> [results/bench-baseline-1.json](results/bench-baseline-1.json) holds the gateway's first baseline.
> Checked on 2026-12-10 from a fresh clone, Python 3.14: it prints the lines below. CI runs the same check on 3.11 to 3.14, with the versions the baseline ran on (constraints.txt). It needs Python 3.11 or later.
> The benchmark itself needs a deployed gateway and Gemini access, so CI runs only its tests.

The repo of [From Spec to Production: A Crash Course in Agentic Coding with Google
Antigravity](https://theaiengineer.substack.com/p/from-spec-to-production), [The AI Engineer](https://theaiengineer.substack.com), December 2026.

Its one project, `llm-gateway`, is an HTTP service in front of two Gemini models. It picks which model
answers each request, serves repeats from a cache, falls back when a model fails, and records cost and
latency per request. Each issue adds one piece; [SPEC.md](SPEC.md), section 15, says which.

Each part's code ships as a [release](https://github.com/paolo-perrone/from-spec-to-production/releases) the day its issue goes out.
To get it then, watch this repo: **Watch**, **Custom**, **Releases**.
Run the code from a clone (`git clone`, then `git checkout part-4`), not from a release's source archive:
`scripts/verify.sh` compares `tests/` with the last commit, so it refuses to run where there is no git history.

![The gateway the course builds, one request from start to finish: the app sends POST /v1/generate, the gateway validates it, routes it to the fast or the smart model, checks the cache, calls the chosen Gemini model with one retry on the other, then records cost and latency, writes one JSON log line and replies.](docs/images/gateway.png)

## Run the tests

```
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh
```

Today, at Part 4, the last line it prints is:

```text
OK: all 101 tests passed, tests/ unchanged.
```

Part 3's check, on the 4 test files the 3 agents' merged work had to pass together:

```
scripts/verify.sh tests/test_core.py tests/test_routing.py tests/test_cache.py tests/test_evals.py
```

```text
OK: all 73 tests passed, tests/ unchanged.
```

The core check, the one Part 2's agent had to pass:

```
scripts/verify.sh tests/test_core.py
```

```text
OK: all 30 tests passed, tests/ unchanged.
```

`scripts/verify.sh` refuses to run when anything in `tests/` changed since the last commit, so a
coding agent can't pass by editing a test. It uses `.venv/bin/python` when the repo has one.

## Run it on your laptop

The gateway runs on a laptop before any deploy. It needs the 6 required settings and a way to reach
Gemini; the prices are the ones the baseline ran with.

```
export GEMINI_API_KEY=your-key
export FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon MODEL_TIMEOUT_S=90 \
  FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15
uvicorn --factory gateway.main:make_app --port 8080
```

Then, from a second terminal, one request. This step is untested: we have not sent it from a laptop
([Known deviations](#known-deviations)).

```
curl -s localhost:8080/v1/generate -H 'content-type: application/json' \
  -d '{"prompt": "In one sentence, what is a p99 latency?", "quality": "fast"}'
```

To reach Gemini through your Google Cloud project, as the deployed gateway does, run
`gcloud auth application-default login` and set `GOOGLE_GENAI_USE_VERTEXAI=true`,
`GOOGLE_CLOUD_PROJECT=your-project-id` and `GOOGLE_CLOUD_LOCATION=global` in place of the key.

## Where it stands

Part 1, [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development): the spec and 52 failing tests.

![4 lines of the spec, each beside the test that checks it, and each test failing before any gateway code exists.](docs/images/part-1-spec-lines-and-tests.png)

Part 2, [Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work): the gateway's endpoints, built by a coding agent. The core check grew from 7 tests to 30: one
test for cache rule 1, one for the `max_tokens` limit, and 21 the agent wrote for rules the check
missed, which we read and committed. The other test files cover later parts, so the whole suite
still fails.

![One request's path through Part 2's gateway: the endpoint and the model call built, the routing and the cache still placeholders until Part 3, and the line where Part 2's agent filed answers under the model that answered, against cache rule 1.](docs/images/part-2-request-path.png)

Part 3: the routing, the cache and the eval runner, each built and tested by its own agent, at the
same time, in its own git worktree. Each agent broke its own file one rule at a time and wrote tests
for the breaks its check missed, 26 in all, which we read and committed. Merged, the code passes the
73 tests in `tests/test_core.py`, `tests/test_routing.py`, `tests/test_cache.py` and
`tests/test_evals.py`.

![Who owns what in Part 3: 3 agents, each in its own copy of the repo, each owning one file and its test file. gateway/app.py has no owner.](docs/images/part-3-who-owns-what.png)

Part 4: the settings, the Gemini calls and the benchmark, each built by its own agent in its own
worktree, and the Dockerfile by a fourth. Merged, the code passes all 101 tests. The gateway then ran
privately on Cloud Run, on Gemini 4 Hydrogen and Gemini 4 Neon. The eval screening kept 20 cases both
models pass, in [evals/cases.jsonl](evals/cases.jsonl), and the benchmark recorded the first baseline,
in [results/bench-baseline-1.json](results/bench-baseline-1.json):

```text
requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s
cost per request $0.0300   eval pass rate 0.95 (19 of 20)
```

The requests we sent the agent in each part are in [prompts/](prompts/), word for word. Each part's
code is tagged: `git checkout part-1`, `git checkout part-2`, `git checkout part-3` or
`git checkout part-4` gives you the code as that issue left it. Part 4's commit also carries the tag
`build-1`, the name Part 4's issue gives it, so `git checkout build-1` gives you the same code.

## Follow along in Google Antigravity

The course is built in [Google Antigravity](https://antigravity.google/), with Gemini models. To run
a part's step yourself:

1. Clone this repo, check out the tag the part starts from (`git checkout part-2` for Part 3), and
   open the folder as a project in Antigravity.
2. Start a conversation with a Gemini model. To run agents side by side, as in Part 3, pick New
   worktree mode for each one, so every agent gets its own copy of the repo.
3. Type `/plan`, then paste a request from [prompts/](prompts/). Read the plan the agent writes,
   comment on any line you'd change, then tell it to go.

   ![Antigravity's review pane on Part 1's plan, with a comment on the cache key: key the entry by the routed model.](docs/images/antigravity-plan-comment.png)

4. When the agent reports done, run the check it was given yourself, for example
   `scripts/verify.sh tests/test_cache.py`. Trust the work only when that check prints OK.

## Replay Part 2's breaks

Part 2's agent broke 47 rules of the spec, one at a time, to find what the check missed. Replay them
with no agent:

```
python -m measure.sweep
```

```text
the check caught 47 of 47 breaks
before Part 2's new tests: 18 of 47
```

They run offline with no API key: a fake model backend and a fake clock stand in for Gemini and time.

## Deploy it to Cloud Run

[deploy/cloud-run.sh](deploy/cloud-run.sh) holds every setting Part 4's baseline ran on, read from the
live service: the region, the service account and its 2 roles, `--no-allow-unauthenticated`,
`MODEL_TIMEOUT_S=90` and the 3 Google settings. The project needs a billing account, even inside
Cloud Run's free tier.

```
deploy/cloud-run.sh setup YOUR_PROJECT_ID     # once: the APIs, the service account, its 2 roles
deploy/cloud-run.sh deploy YOUR_PROJECT_ID
```

`DRY_RUN=1` in front of either prints the commands and runs none. The code's default model deadline
is 20 seconds. The deploy sets 90, because at 20 the first eval screening lost 588 of 1,222 requests.

On Cloud Run, `GET /healthz` gets a 404 from Google's front end before the request reaches the gateway
(SPEC.md, section 8), so an uptime check on that path reports a healthy gateway as down. Cloud Run's own
startup check opens the port and never calls it. `GET /metrics` answers with the numbers of whichever
instance takes the call.

## Record the baseline

The benchmark sends the 200 prompts in [bench/prompts.jsonl](bench/prompts.jsonl), then the 20 eval
cases, to a running gateway, and writes 6 numbers with the prices it used. To run it against your own
deploy of the gateway on Cloud Run, reach the private service through
[scripts/auth_proxy.py](scripts/auth_proxy.py), the local proxy our baseline ran through. It adds your
gcloud sign-in to every request and renews it every 30 minutes. `gcloud run services proxy` stopped
answering about an hour into our first run, and that run lost 139 of its 200 prompts.

```
URL=$(gcloud run services describe llm-gateway --region=us-central1 --format='value(status.url)')
python scripts/auth_proxy.py 8090 "$URL" &
python -m gateway.bench --url http://localhost:8090 --out results/bench-baseline-2.json \
  --workers 5 --fast-price-in 1.5 --fast-price-out 7.5 --strong-price-in 3 --strong-price-out 15
```

A later run compares with ours only when it sends as many prompts at once, `--workers 5`.
Each result also keeps one row per request: its status, model, fallback, cost, the gateway's own
`latency_ms`, and `wall_ms`, the time this machine waited, which also counts the network and any wait for
a new instance. The benchmark sends a new prompt only when one of its 5 workers has its answer, so when the
gateway slows down the prompts arrive more slowly too, and a queue that would build under traffic that keeps
arriving stays out of its numbers.
Where this repo differs from the run we made, prompt 151 included, is listed under
[Known deviations](#known-deviations).

## Record the same baseline on your own service

The benchmark runs on your own service through one adapter file. Copy the template, write how a prompt
becomes your service's request and where the answer text sits in its reply, then pass the copy with
`--adapter`. Without it, the benchmark speaks the gateway, as above.

```
cp bench/adapter_template.py my_adapter.py
python -m gateway.bench --adapter my_adapter.py --url https://your-service --workers 5 \
  --prompts my_prompts.jsonl --evals my_cases.jsonl --out results/my-baseline-1.json
```

Write your 200 prompts and 20 eval cases in the shape of ours, one JSON object per line. When your
service reports no time of its own, the benchmark times each request on your machine and says so in
the result (`latency_from`); that time includes the network and any wait for a new instance. When it
reports no cost, the cost per request is left empty. A missing or empty answer counts as an error, as
the gateway's 502 does. [prompts/record-a-baseline-on-your-own-service.md](prompts/record-a-baseline-on-your-own-service.md)
is the same step as a request for a coding agent.

## Compare a new run with the baseline

```
python -m measure.compare results/bench-baseline-1.json results/bench-baseline-2.json
```

It prints the 2 runs' numbers side by side. It refuses 2 runs made with a different number of prompts
at once, different prices, a different prompt or eval file, or each request's time read in a different
place. It exits 1 when the share of failed requests rose, the eval pass rate fell or the cost per
request rose more than 10%, so it can run as a CI step. On the p99 it prints both values and no verdict:
one run against one is a difference, not a verdict (SPEC.md, section 10). Run against itself, our
baseline holds and the command exits 0.

## Measurements

The numbers the course prints come from files in `results/`, written by commands in this repo.
`python -m measure.run` (SPEC.md, section 12) records the time, the commit and the exact command.
`python -m gateway.bench` records the time, its settings, the commit, the Python version, a hash of the
prompt and eval files, and one row per request. `scripts/verify.sh` logs each of its own runs there too,
refusals included, in `results/verify-log.jsonl`, which each checkout keeps to itself. Which older files
record less, and which printed numbers have no file, is listed under [Known deviations](#known-deviations).

## Known deviations

Where this repo differs from what Part 4 ran, printed or advised, in one place:

- **The laptop request is untested.** On 2026-12-10, with a placeholder key, the gateway started on a
  laptop and answered `/healthz` and `/metrics`. The request to `/v1/generate` makes a model call, and we
  have not sent it from a laptop. Its model ids and prices are the ones the deployed gateway ran with on
  Gemini Enterprise Agent Platform; we have not checked them on the Gemini Developer API, the route an
  API key takes.
- **Prompt 151.** Prompt 151 of `bench/prompts.jsonl` differs by one word from the prompt our baseline
  sent: the name of one password-hashing function.
- **The baseline file is older than the benchmark here.** It names no commit, Python version or file
  hash, and keeps no row per request. The baseline ran the benchmark as of commit `2a91a26`, the last
  commit before the run, against a service built from commit `5455cfa`: the deployed container's code
  matches that commit file for file.
- **Part 4's 2 scripts ran as earlier copies.** `python -m measure.thinking_probe` (the first real call
  to Gemini) and `python -m measure.real_traffic` (the first request after a quiet spell, and the
  cache): their 2 files leave out the service's address and the project's name, and the real-traffic
  file records no command.
- **Numbers read from Cloud Run's logs have no file here:** the 588 of 1,222 screening requests that
  failed while the model deadline was 20 seconds, and the 545 of 594 failed model calls, in 300 of those
  requests, that Gemini stopped at the deadline; the baseline's 44 failed model calls, the 24 answers the
  fallback saved, and the one failed prompt that never reached Cloud Run; and the one instance that
  served all 140 requests of the cache test.
- **The gateway does not wait and retry after a 429.** Its only answer to a 429 is the other model, at
  the same global endpoint, so when Google's shared capacity runs short both calls can fail, as both
  calls of the baseline's 20th eval case did. Part 4's issue advises your own gateway to retry a 429
  after a short wait that doubles with each try; this gateway does not.
