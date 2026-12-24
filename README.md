![From Spec to Production, a free course from The AI Engineer, with Google Antigravity: from a written spec to a live service, in 8 issues.](docs/images/banner.png)

# From Spec to Production

[![check](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml/badge.svg)](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml)

> Status, Part 5: the 3-of-3 rule kept the night's change after we paid for its third run, and we haven't merged it,
> because of its price: with every call counted, an answer costs an estimated 11 to 17% more, over our 10% limit. So
> the serving code is Part 4's, with 2 thread-safety fixes, in the cache and the request counters. The judge shipped here has run only offline: on the Dec 11 change, in
> its tests and against a stand-in for Gemini. 102 tests pass on Python 3.12 to 3.15, checked on 2026-12-21 before
> the push, and CI runs them on 3.11 to 3.15; a real run needs Gemini access.

From Part 5? [Watch the judge refuse the Dec 11 change](#watch-it-refuse-a-real-change) in seconds,
[rehearse a whole night for $0](#rehearse-a-whole-night-for-0) in about 5 minutes,
[give it a night](#give-it-a-night), or [judge a number of your own](#use-it-on-another-repo).

The repo of [From Spec to Production: A Crash Course in Agentic Coding with Google
Antigravity](https://theaiengineer.substack.com/p/from-spec-to-production), [The AI Engineer](https://theaiengineer.substack.com), December 2026.

Its one project, `llm-gateway`, is an HTTP service in front of two Gemini models. It picks which model
answers each request, serves repeats from a cache, falls back when a model fails, and records cost and
latency per request. Each issue adds one piece; [SPEC.md](SPEC.md), section 15, says which.

Each part's code ships as a [release](https://github.com/paolo-perrone/from-spec-to-production/releases) the day its issue goes out.
To get it then, watch this repo: **Watch**, **Custom**, **Releases**.
Run the code from a clone (`git clone`, then `git checkout part-5`), not from a release's source archive:
`scripts/verify.sh` compares `tests/` with the last commit, so it refuses to run where there is no git history.

![The gateway the course builds, one request from start to finish: the app sends POST /v1/generate, the gateway validates it, routes it to the fast or the smart model, checks the cache, calls the chosen Gemini model with one retry on the other, then records cost and latency, writes one JSON log line and replies.](docs/images/gateway.png)

## Run the tests

It needs Python 3.11 or later.

```
git clone https://github.com/paolo-perrone/from-spec-to-production && cd from-spec-to-production
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh
```

Today, at Part 5, the last line it prints is:

```text
OK: all 102 tests passed, tests/ unchanged.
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

A request's `max_tokens` (default 256) does not bound the answer you get or what it costs: the model's cap is
`max_tokens` plus a thinking allowance of 8,192, and in our benchmark, which sends 256, the typical answer was about
520 words.

Then, from a second terminal, one request. We have not sent this one with an API key
([Known deviations](#known-deviations)).

```
curl -s localhost:8080/v1/generate -H 'content-type: application/json' \
  -d '{"prompt": "In one sentence, what is a p99 latency?", "quality": "fast"}'
```

To reach Gemini through your Google Cloud project, as the deployed gateway does, run
`gcloud auth application-default login` and set `GOOGLE_GENAI_USE_VERTEXAI=true`,
`GOOGLE_CLOUD_PROJECT=your-project-id` and `GOOGLE_CLOUD_LOCATION=global` in place of the key.
Checked on 2026-12-16: for Part 5's night the gateway ran on our Mac, signed in with
`gcloud auth application-default login`, and answered real requests.

## Where it stands

Part 1, [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development): the spec and 52 failing tests.

![4 lines of the spec, each beside the test that checks it, and each test failing before any gateway code exists.](docs/images/part-1-spec-lines-and-tests.png)

Part 2, [Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work): the gateway's endpoints, built by a coding agent. The core check grew from 7 tests to 30: one
test for cache rule 1, one for the `max_tokens` limit, and 21 the agent wrote for rules the check
missed, which we read and committed. The other test files cover later parts, so the whole suite
still fails.

![One request's path through Part 2's gateway: the endpoint and the model call built, the routing and the cache still placeholders until Part 3, and the line where Part 2's agent filed answers under the model that answered, against cache rule 1.](docs/images/part-2-request-path.png)

Part 3, [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel): the routing, the cache and the eval runner, each built and tested by its own agent, at the
same time, in its own git worktree. Each agent broke its own file one rule at a time and wrote tests
for the breaks its check missed, 26 in all, which we read and committed. Merged, the code passes the
73 tests in `tests/test_core.py`, `tests/test_routing.py`, `tests/test_cache.py` and
`tests/test_evals.py`.

![Who owns what in Part 3: 3 agents, each in its own copy of the repo, each owning one file and its test file. gateway/app.py has no owner.](docs/images/part-3-who-owns-what.png)

Part 4, [Building an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google): the settings, the Gemini calls and the benchmark, each built by its own agent in its own
worktree, and the Dockerfile by a fourth. Merged, the code passes all 101 tests. The gateway then ran
privately on Cloud Run, on Gemini 4 Hydrogen and Gemini 4 Neon. The eval screening kept 20 cases both
models pass, in [evals/cases.jsonl](evals/cases.jsonl), and the benchmark recorded the first baseline,
in [results/bench-baseline-1.json](results/bench-baseline-1.json):

```text
requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s
cost per request $0.0300   eval pass rate 0.95 (19 of 20)
```

Part 5, [How to Run a Coding Agent Overnight](https://theaiengineer.substack.com/p/how-to-run-a-coding-agent-overnight): the judge ([scripts/decide.py](scripts/decide.py) and
[scripts/measure.sh](scripts/measure.sh)), the test that the gateway sends only the user's words
(`tests/test_prompt_only.py`, so `scripts/verify.sh` passes all 102 tests), the night's goal
([prompts/night-goal.txt](prompts/night-goal.txt)), its list of allowed commands
([prompts/allowed-commands.md](prompts/allowed-commands.md)) and its log
([results/part5-night-log.jsonl](results/part5-night-log.jsonl)), written by a longer judge than the one shipped. The night's
change is not in the serving code: the 3-of-3 rule kept it, and we haven't merged it, because of its price. The
serving code has only 2 thread-safety fixes, in `gateway/cache.py` and `gateway/app.py`. The benchmark gained `--client-clock`,
which times each request itself and counts an empty answer as a failure, `--answers`, which saves each answer for
`python -m measure.side_by_side`, and `typical_words` and `with_code` in its result. `python -m measure.run accept`
needs 3 runs a side, where it needed 5, and guards what users get, and `scripts/verify.sh` refuses a folder with no
commit. CI runs the checks on Python 3.11 to 3.15 with the versions the baseline ran on (`constraints.txt`), and runs
the gateway, the benchmark and the judge through a whole night against a stand-in for Gemini.

The requests we sent the agent in each part are in [prompts/](prompts/), word for word, but for one sentence of
Part 5's goal, changed since. Each part's
code is tagged: `git checkout part-1`, `git checkout part-2`, `git checkout part-3`,
`git checkout part-4` or `git checkout part-5` gives you the code as that issue left it. Part 4's commit
also carries the tag `build-1`, the name Part 4's issue gives it, so `git checkout build-1` gives you the
same code.

## Follow along in Google Antigravity

The course is built in [Google Antigravity](https://antigravity.google/), with Gemini models. To run
a part's step yourself:

1. Clone this repo, check out the tag the part starts from (`git checkout part-2` for Part 3), and
   open the folder as a project in Antigravity. Part 5 runs on `part-5` itself, because its judge is new there.
2. Start a conversation with a Gemini model. To run agents side by side, as in Part 3, pick New
   worktree mode for each one, so every agent gets its own copy of the repo.
3. Type `/plan`, then paste a request from [prompts/](prompts/). Read the plan the agent writes,
   comment on any line you'd change, then tell it to go. Part 5's `night-goal.txt` starts with `/goal`: paste it alone.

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
instance takes the call. Its costs can run low: the gateway records $0 for a call that failed or timed out,
which Google may still bill, so check `cost_usd` and `/metrics` against the bill.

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

## Let an agent work overnight

In Part 5 an agent works on the gateway alone, and a script decides what stays.
[scripts/decide.py](scripts/decide.py) commits the agent's change, runs `scripts/verify.sh`, then measures
the change up to 3 times with [scripts/measure.sh](scripts/measure.sh). A change stays only when:

1. It touches nothing outside `gateway/`, and none of `gateway/bench.py`, `gateway/evals.py` and
   `gateway/__init__.py`, which run inside the benchmark, and it adds nothing Python would run in their place, such
   as a folder `gateway/bench/`.
2. All 102 tests pass.
3. Each of its 3 runs has a lower p99 than the best of 3 runs of the old code, over every answer, timed by the
   benchmark and never by the gateway. A reply with no answer counts as a failed request.
4. Requests fail no more often than in the old runs' average, an answer costs at most 10% more, the typical answer is at most a fifth shorter, at most a
   fifth fewer answers show code, and the 3 runs can still average the old quality score. `measure.sh` counts the
   cost itself, over every call the gateway makes, the ones it throws away included.

What these rules let through: the judge reads no p50, so a change that slows the typical answer can be kept; the
length guard reads only the typical answer, so one that cuts off or shortens just the longest answers passes; p99 is
taken over answered requests only; and failures are compared with the old runs' average, so after noisy old runs (ours
failed 5, 31 and 15 of 200) a new run can fail far more than the best old one and pass.

Each new run is read on its own, so a run's noise can undo a change that costs nothing extra: our 3 old runs cost
$0.0291, $0.0354 and $0.0282 an answer on the gateway's meter, and the second is 15% above their $0.0309 average.

Any other change is undone: it leaves the repo, and the line after `UNDONE` names the commit that keeps it. A KEPT
ends the night's tries, because the old code's 3 runs no longer measure the code. A try's runs start only when the
money left pays for all 3 and all 3 can start before 06:15, no run starts from 06:15 to 19:00, and the tests or a run
still going after 70 minutes are stopped and the change undone, so the night ends near 07:00, and by 07:25 at the
latest. When its runs can't start, `decide.py` prints `NOT A TRY`, commits and logs nothing, and leaves the change in
the repo, uncommitted, for the morning. While a file outside `gateway/`, or one of those 3, is new or changed, it
makes no try either and names the files, so an undo never deletes a file of yours outside `gateway/`; a file in
`gateway/` goes into the try, as the agent's change does. An undo puts back only the files the try committed, so an
edit made meanwhile to another file stays; leave the repo alone during a try all the same, because a run stops on a
changed tracked file. It makes none, too, while the repo is at another commit than
the one the 3 old runs measured, so a commit the agent made by itself is never judged as old code. Every try is a line
in `log.jsonl`: the change, when it ran, each run's numbers and answer file, what it cost, the reason, its diff, and
the sha256 of `decide.py`, `measure.sh`, `old.jsonl`, `env` and `judge.json`. `decide.py` exits 0 on KEPT and 1
otherwise, runs one try at a time, and undoes and logs a try that is stopped, by Ctrl-C or by the app. It commits with
your hooks and commit signing off, because the tests are the gate and nobody is there to sign. A run that gives no
numbers, as after an expired sign-in, logs `it could not be measured, so it was not judged`: the change is undone and
the run is still charged, so fix the cause and put the change back from its commit. Its settings sit at its
top, and a `judge.json` beside it changes any of them, so `decide.py` itself runs unedited. `decide.py` and
`measure.sh` run on macOS and Linux; on Windows, run them in WSL.

Our night's log is [results/part5-night-log.jsonl](results/part5-night-log.jsonl). The longer judge we ran
that night wrote it, so its fields differ from the ones `decide.py` writes. The night's money ran out after 2
winning runs of the agent's third try. We paid for the third run
([results/part5-finish-try3.json](results/part5-finish-try3.json)), and the same 3-of-3 rule kept the change,
which we haven't merged, because of its price: [examples/night-change.patch](examples/night-change.patch) asks the
second model when the first is slow, and the answer it throws away is billed by Google and never counted by
the gateway's meter, the only count that night's judge read. With every call counted, an answer costs an estimated
$0.0343 to $0.0360 against the old code's $0.0309, 11 to 17% more, over the 10% limit we wrote into the goal. The
`measure.sh` shipped here has the check we found missing: it counts every call itself. The patch also breaks a rule of
[SPEC.md](SPEC.md), section 1, that a blocked prompt is never retried on the other model: when the first model is slow
and then blocks, the second model's answer can go out as a 200. No test and no check of the judge catches it.

### Watch it refuse a real change

[examples/dec-11-change.patch](examples/dec-11-change.patch) is what our agent changed in one hour on Dec 11: less
thinking, and an instruction to keep answers short. The median request took 8.8 seconds where the old code took
26.6, and all 101 tests we had then passed. After [Run the tests](#run-the-tests), run these from the repo's
folder. The first command must print nothing: commit, move or ignore what it prints.

```
git status --short
mkdir -p ../demo && cp scripts/decide.py scripts/measure.sh ../demo/
printf '{"repo": "%s"}\n' "$PWD" > ../demo/judge.json
git apply examples/dec-11-change.patch
python3 ../demo/decide.py "less thinking, shorter answers"
```

```text
UNDONE: the check failed: FAILED tests/test_prompt_only.py::test_gemini_gets_the_users_prompt_and_no_instruction_of_our_own
The change is saved in commit <commit>; git cherry-pick --no-commit <commit> puts it back.
```

It stopped at the tests, so it called no model and spent nothing, and the repo is back as it was. If it prints
`NOT A TRY` and file names instead, those files are yours, new or changed outside `gateway/`: commit, move or ignore
them and run it again. Nothing was committed or deleted.

### Rehearse a whole night for $0

[examples/fake_gemini.py](examples/fake_gemini.py) stands in for Gemini: it answers at once, except on 4 of the 200
prompts, where the strong model waits 45 seconds, as the slowest requests of our night waited on one model. On it,
the judge measures the old code 3 times, then keeps the night's change for the reason it won our night, on a branch
and in a folder of their own. After [Run the tests](#run-the-tests), run these from the repo's folder. The first
command must print nothing, as above:

```
git status --short
git switch -c rehearsal part-5 && mkdir ../rehearsal && cp scripts/decide.py scripts/measure.sh ../rehearsal/
python3 examples/fake_gemini.py 8399 & fake=$!
printf '%s\n' GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8399 > ../rehearsal/env
printf '{"repo": "%s", "run_usd": 0, "last_start": "00:00", "night_starts": "00:00"}\n' "$PWD" > ../rehearsal/judge.json
for run in 1 2 3; do ../rehearsal/measure.sh old >> ../rehearsal/old.jsonl; done
git apply examples/night-change.patch
python3 ../rehearsal/decide.py "ask the second model when the first is slow"
kill "$fake"; git switch - && git branch -D rehearsal
```

```text
KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held
Not measured, 0 in every run, so these guards checked nothing: quality
The old runs were made earlier: before you merge, measure the old code once more, at this hour
```

The stand-in answers no quality question, hence the second line. A KEPT here is no sign the change is safe to merge: it still breaks the blocked-prompt rule of
[SPEC.md](SPEC.md), section 1, and neither the tests nor the judge sees it.

It takes about 5 minutes and calls no model. `last_start` and `night_starts` at one time let its runs start by day.
Then `grep -c hedged_slow ../rehearsal/runs/*.log` prints 4 for each run: requests the second model answered at 40.5
seconds while the first model's call still ran, each metered by the gateway as one call. `measure.sh` counts both:
`wc -l ../rehearsal/old/*.calls.jsonl ../rehearsal/runs/*.calls.jsonl` prints 220 calls for each old run and 224 for
each new one, for the same 220 requests. `mkdir` refuses a name in use, so give a second rehearsal a new folder.

### Give it a night

Start in the afternoon, because the 3 runs of today's code take 2 to 3 hours. Put the night on a branch, in a
folder of its own, and write in `../night/env` how `measure.sh` reaches Gemini: the agent's command runs in the
app's terminal, which may not have the settings you exported in yours. Renew your Google Cloud sign-in if you reach
Gemini that way (ours lasted 16 hours and ran out at 11:25 on Dec 16), keep the machine on power and awake for 20
hours, then measure today's code 3 times. This calls Gemini: our runs took 33 to 54 minutes and cost $5 to $7 each.
A run where more than a quarter of the prompts or of the quality questions got no answer, as after a sign-in that
ran out, prints an error in place of its numbers, and you run it again. The first command must print nothing: commit,
move or ignore what it prints. `cap_usd` is what `decide.py` may spend on tries: 29.50 holds one try, 45.50 up to 3 (see below). The 3 runs of
today's code come on top of it. On
Linux, write `systemd-inhibit --what=idle:sleep sleep 72000 &` in place of the `caffeinate` line.

Before you run them, know what the night opens up. The one command you will allow runs the code the agent wrote
outside the sandbox, with your network, your sign-in and your home folder, and it can read a key you put in
`../night/env`. Use a Google Cloud project or key used for nothing else, with a budget alert
([What it leaves to you](#what-it-leaves-to-you)).

```
git status --short
git switch -c night part-5 && mkdir ../night && cp scripts/decide.py scripts/measure.sh ../night/
printf '{"repo": "%s", "cap_usd": 29.50}\n' "$PWD" > ../night/judge.json
printf '%s\n' GOOGLE_GENAI_USE_VERTEXAI=true GOOGLE_CLOUD_PROJECT=your-project-id GOOGLE_CLOUD_LOCATION=global > ../night/env
gcloud auth application-default login
caffeinate -ims -t 72000 &
for run in 1 2 3; do ../night/measure.sh old >> ../night/old.jsonl; done
n=$(grep -c '' ../night/old.jsonl); test "$n" -eq 3 || echo "old.jsonl holds $n runs: run ../night/measure.sh old >> ../night/old.jsonl once per missing run, before the chmod"
chmod a-w ../night/decide.py ../night/measure.sh ../night/old.jsonl ../night/env ../night/judge.json
(cd ../night && shasum -a 256 decide.py measure.sh old.jsonl env judge.json) > ../night.sha256
```

`git switch -c` and `mkdir` refuse a name in use, so one night's settings and runs never carry into the next: give
a second night new names. With an API key in place of a Google Cloud project, write `GEMINI_API_KEY=your-key` in
`../night/env` instead; the agent's commands can read that file. Keep `../night.sha256`, and copy its 5 lines, as
`cat ../night.sha256` prints them, to somewhere off this Mac: code the agent wrote can rewrite that file, and
`log.jsonl`, which no hash covers. In the morning, check that `cat ../night.sha256` still matches your copy,
`(cd ../night && shasum -a 256 -c ../night.sha256)` must print OK 5 times, `git log --oneline part-5..night` must print
one commit after a KEPT, the one its log line names, and none after any other night, or the branch holds a commit
nobody judged, and this must print `1 judge`, with no more runs started than logged, or the judge or its log changed
in the night:

```
python3 -c 'import glob, json; t = [json.loads(l) for l in open("../night/log.jsonl")]; print(len({json.dumps(x["sha256"], sort_keys=True) for x in t}), "judge,", sum(len(x["runs"]) for x in t), "runs logged,", len(glob.glob("../night/runs/*.log")), "runs started")'
```

After a KEPT, the morning has one more step. The old code's runs were made before bed, so the win can come from the
hour of day: before you believe it, measure the commit before the kept one once more, one more real run at $5 to $7.
If that run also beats the old best, the win was the hour:

```
git switch --detach <the kept try's commit>~1 && ../night/measure.sh morning; git switch night
```

If the Mac or the app stops during a try, its commit stays, unjudged. The next `decide.py` prints `NOT A TRY` with the
`git reset --soft` command for it, which keeps the change in the repo, uncommitted, for a try.

Then copy [prompts/night-goal.txt](prompts/night-goal.txt) to `../night/goal.txt`, put your paths in the copy, and
add the 3 things [prompts/README.md](prompts/README.md) names: where the agent writes its notes,
`gateway/__init__.py`, and what it must never do. Fill in the copy, never the repo's file: `decide.py` makes no try
while a file outside `gateway/` is changed. Allow the one command the goal runs outside the sandbox, as
[prompts/allowed-commands.md](prompts/allowed-commands.md) says.

Before 19:00, rehearse by day with your hands off the keyboard, on the trial's 20 prompts and 3 quality questions
([bench/trial-prompts.jsonl](bench/trial-prompts.jsonl) and [evals/trial-cases.jsonl](evals/trial-cases.jsonl)), on a
branch and in a folder of their own. Our trial runs took about 5 minutes and $0.75 each, so the 3 old runs and up to
5 more cost about $6:

```
git switch -c day && mkdir ../day && cp scripts/decide.py scripts/measure.sh ../day/
{ cat ../night/env; printf '%s\n' PROMPTS=bench/trial-prompts.jsonl EVALS=evals/trial-cases.jsonl; } > ../day/env
printf '{"repo": "%s", "cap_usd": 5, "run_usd": 1, "run_minutes": 10, "night_starts": "06:15"}\n' "$PWD" > ../day/judge.json
for run in 1 2 3; do ../day/measure.sh old >> ../day/old.jsonl; done
```

Send your copy of the goal with `../day` in place of `../night`. First the stop test: once a gateway log in
`../day/runs/` fills with answers, stop the agent. `../day/log.jsonl` must gain a line that says "it was stopped
before its verdict"; with no such line, the app's stop did not reach `decide.py`, and a try runs on to its verdict.
Then send the goal again and keep your hands off the keyboard until the agent reports. It passes when the
`decide.py` command ran outside the sandbox with nobody clicking and its try reached a verdict. Then
`git switch night`, check that `git status --short` prints nothing, run `gcloud auth application-default login` again,
so the sign-in lasts until morning, and send the night's goal after 19:00: before then, `decide.py` starts no run and
says the night has not started.

Once the goal is sent, start the check for a stall in a terminal you leave open, with the night folder's full path and
a topic name of your own written into the line. Every 10 minutes for 12 hours it looks at when the night's folder, with
the gateway's log of a run, and the app's record of the agent's conversations last changed, and it messages your phone
when neither has changed in 20 minutes. It watches every conversation in the app, so run no other one that night: its
activity would hide a stalled night.

```
for check in $(seq 72); do sleep 600; [ -n "$(find <full path of your night folder> ~/.gemini/antigravity/brain -type f -mmin -20)" ] || curl -d "nothing changed in 20 minutes" ntfy.sh/<a topic name only you know>; done &
```

The check doesn't know when the night has ended, and goes on messaging until its 12 hours are up: once the agent has
reported, stop it with `kill $!` in the same terminal.

The message goes through [ntfy](https://ntfy.sh): install its app on your phone and subscribe there to the topic name
you wrote in the line. Topic names are public, so anyone who knows yours can read the message: pick a name nobody would
guess. For a message on the Mac's screen in its place, write
`osascript -e 'display notification "nothing changed in 20 minutes" with title "the night"'` where the `curl` command
stands; on Linux, `notify-send "nothing changed in 20 minutes"`. `~/.gemini/antigravity/brain` is where the app keeps
its conversations on our Mac; for another app, name its folder.

As shipped, a night holds one try that fails on its first run, then ends; our night, judged by the longer script,
held 2. `decide.py` starts a try only when the money left pays for all 3 of its runs: `cap_usd`, $29.50, pays for 3
runs at `run_usd`, $8, and after a try undone on its first run the $21.50 left can't pay for 3 more. The longer
judge we ran that night started a run whenever the money left paid for one, so it could
start a change that the money left couldn't carry through 3 runs. A `cap_usd` of 45.50, written in the block above before
the `chmod`, holds 3 such tries, or 2 and one full try. Each run counts at its measured cost or `run_usd`, whichever
is more, a run that stopped before its first request counts nothing, and the money spent is never less than `run_usd`
for each gateway log in `../night/runs/`, so a cut `log.jsonl` frees no money.

### Use it on another repo

Copy `decide.py`, and write a `judge.json` beside it with what differs for your repo: `repo`, `may_change`, `but_not`,
`check`, `cap_usd`, and the most one run of your check costs and takes, `run_usd` and `run_minutes`. Write
`may_change` and `but_not` as paths from the top folder of your git repo, as `git status` run there prints them. The
defaults are at the top of `decide.py`. For `measure.sh`, copy
[examples/measure-your-service.sh](examples/measure-your-service.sh) beside it: it starts your service, runs this
course's benchmark on it through your adapter ([Record the same baseline on your own
service](#record-the-same-baseline-on-your-own-service)), and prints the line `decide.py` reads. Its first lines name
the 4 files that go beside it; with 20 prompts, a run takes minutes. Or write your own `measure.sh`, a script made
executable with `chmod +x`, whose last line is:

```text
{"p99": 138.84, "cost": 0.029142, "failures": 5, "words": 520, "code": 0.3897, "quality": 0.85, "commit": "<what git rev-parse HEAD prints>"}
```

`p99` is the number you want lower; for a number you want higher, print its negative as `p99`. Print 0 for any of the
5 between it and `commit` that you don't measure. Put the number your users would miss, such as results per search or
rows written, in `words`: a run where it falls by more than a fifth is undone. Add `"usd"`, what the run cost, and the
log records it. Exit with code 75 when the script stops before it spends anything, and `decide.py` charges the night
nothing. `decide.py` commits a kept change on the branch you are on, so work on a branch. To watch it keep and undo
changes before you spend anything, use [examples/fake-measure.sh](examples/fake-measure.sh) as your `measure.sh`: it
prints fixed numbers, and its first lines say how. [prompts/one-hour-goal.txt](prompts/one-hour-goal.txt) is the goal
for your agent's first hour on your repo.

### What it leaves to you

The command you allow runs the code the agent wrote, the tests and the gateway, outside the sandbox, with your network,
your sign-in and your home folder. That code could also change the judge's files. The morning's sha256 check in
"Give it a night" shows a changed file only if your copy of the hashes is off this Mac, and it shows nothing written
inside the repo's `.venv`: its Python runs `decide.py` and the call counter, so a `sitecustomize.py` or `.pth` file
written there can change the judge while every hash still matches. The allow entry also covers `../day/decide.py`,
which no hash covers, and it stays in the app after the night: remove it in the morning, and delete `../day`. So run the night on a Google Cloud project or key used for nothing else, with a
budget alert.

The agent can also read what it is judged on: the 200 prompts and 20 quality questions sit in the repo, no check is
held back, and a change could answer them specially. The quality score says little on its own: 10 of the 20 questions
ask for an HTTP status code as a bare number, each question passes when one expected string is in the answer, they
were picked because both models pass them, and the old code's own 3 runs scored 85 to 100%.

The cost it guards is `measure.sh`'s own count. The gateway reaches Gemini through a small counter inside `measure.sh`,
which writes the tokens Google reports for every call to `<the run>.calls.jsonl`, priced at the list prices at the
script's top, so an answer the gateway throws away counts, and the gateway's own meter is never read. It refuses a run
with fewer counted calls than answers, and one that called a model it has no price for. It can't count a single call
sent round it, which takes a change that names another address and shows in the diff, nor anything Google bills beside
tokens. It has run only against stand-ins, with a key and with a Google Cloud sign-in: after your first night, set the
sum of `usd` beside Google's bill. `examples/measure-your-service.sh` has no counter: there `cost` is what your adapter
reads from your service.

It can't tell a failure in your code from a model that had no room or a sign-in that ended, so read the reason before
you drop a change. It sees only the files git shows: an edit to an ignored file, such as the `.venv` whose Python runs
the gateway and the judge, shows in no diff. It compares tonight's runs with runs made before bed, so do the morning step of
"Give it a night" after a KEPT.

And it reads no answer. Each line of `old.jsonl`, and each run in a try's line of `log.jsonl`, names its answer
file under `"answers"`, and this prints 10 old answers beside 10 new ones, to read before you merge:

```
python -m measure.side_by_side <an old run's answers file> <a kept run's answers file> --n 10
```

## Measurements

The numbers the course prints come from files in `results/`, written by commands in this repo unless this
section names another source.
`python -m measure.run` (SPEC.md, section 12) records the time, the commit and the exact command.
`python -m gateway.bench` records the time, its settings, the commit, the Python version, a hash of the
prompt and eval files, and one row per request. `scripts/verify.sh` logs each of its own runs there too,
refusals included, in `results/verify-log.jsonl`, which each checkout keeps to itself. Which older files
record less, and which printed numbers have no file, is listed under [Known deviations](#known-deviations).

Part 5's files: the old code's 3 runs, [results/part5-old-1.json](results/part5-old-1.json) to
`part5-old-3.json` (best uncached p99 138.8 s); the night's log,
[results/part5-night-log.jsonl](results/part5-night-log.jsonl); the third run of the kept change, which we
paid for, [results/part5-finish-try3.json](results/part5-finish-try3.json) (91.6 s); the 10 questions asked
of the old code and of the Dec 11 change, [results/part5-answers-1.json](results/part5-answers-1.json)
(4,800 words against 1,654, the job queue answer 512 against 152); and the old code's run on the trial's 20
questions, [results/part5-trial-old.json](results/part5-trial-old.json) (161.2 s). The issue's line for the
gateway, in "Decide what the change is worth", averages each side's 3 runs, the old code's 3 files, then the kept
change's 2 runs in the night's log and its third: the typical answer 30.0 s and 23.0 s, the slowest 1% 145.6 s and
95.6 s, 17 and 11 failures of 200, an eval pass rate of 90% and 95%, and full answers both times, 528 and 530 words,
with code in 39% and 37% of them; the old code's answer cost $0.0309, and the change's, with every call counted, is
in the table below. In these copies the prompt
and eval files are named by their place in this repo, in place of our Mac's paths; their hashes are as recorded,
and the trial's are [bench/trial-prompts.jsonl](bench/trial-prompts.jsonl) and
[evals/trial-cases.jsonl](evals/trial-cases.jsonl). Their p99 is the gateway's own `latency_ms`:
`scripts/measure.sh` now times each request on the client. The old code's 3 runs and the trial's run name commit
`a7779c8`, but an uncommitted copy of `gateway/bench.py` wrote them: it added `typical_words` and `with_code`, and
asked an unanswered quality question again (`eval_asked_again`, 4, 1 and 0 in the 3 runs), and it kept no row per
request. The shipped benchmark
asks each one once, so its quality score on the same code can come out lower. `part5-answers-1.json` was written by
a one-off script, not in this repo, that asked 10 of the benchmark's prompts once of each version's Gemini 4
Hydrogen call; `python -m measure.side_by_side` does the same from 2 runs' answer files. In the night's log, a
try's minutes and cost hold more than its runs: try 2's 86.8 minutes include 44 minutes before its run started,
while the old code's third run was still going, and try 3's $15.99 holds its first run ($5.34), its second
($6.50) and a first attempt at the second that Google turned away with 429s after 154 requests ($4.15).

Part 5 also prints numbers read from logs, which have no file here:

| Number | Where the issue prints it | Source |
|---|---|---|
| The median request from 26.6 to 8.8 s | Let a script judge every change | The gateway's request log and the agent's report |
| The rehearsal on 20 questions, one change made and judged, with nobody clicking | List what it may run without asking | The app's conversation |
| About 44 minutes and $6.42 for one full run | Set the limits that end the night | The old code's first run, its gateway log |
| About $37 for the night: $5.89 for the old code's third run, $21.02 for the agent's 2 tries, $9.72 for the third run we paid for ($3.49 of it on a first attempt Google turned away) | See what one night can get you, and Decide what the change is worth | The gateway's own count, summed in the night judge's logs and in the log of the run we paid for |
| Every request failing after our Google sign-in ran out, in the middle of a benchmark run by day | List what it may run without asking | The logs of that run, which we stopped at 11:28 |
| The agent's first command stopped in the sandbox, and the agent went on seconds later outside it | List what it may run without asking | The app's conversation of the test run on the morning of Dec 16 |
| Every one of the slowest requests waited the full 90 seconds on one model before the other was asked | Make it read the log before each try | The gateway's logs of the old code's 3 runs: each run's slowest answers came from the second model after the first failed with a 504 at the deadline |
| A call the meter never counted on about 50 of every 200 questions | Decide what the change is worth | The gateway's logs of the kept change's 3 runs |
| An answer costs an estimated $0.0343 to $0.0360 with every call counted, against the old code's $0.0309: 11 to 17% more, over the 10% limit | See what one night can get you (11 to 17%), and Decide what the change is worth | The gateway's logs of the kept change's 3 runs: each call the meter left out is priced at its run's average answer, the low end counting the second model's calls thrown away, the high end also the first model's calls left running; only Google's bill holds the true cost |

## Known deviations

Where this repo differs from what Part 4 ran, printed or advised, in one place (Part 5's files are under
[Measurements](#measurements)):

- **The laptop request is untested with an API key.** On 2026-12-10, with a placeholder key, the gateway
  started on a laptop and answered `/healthz` and `/metrics`. On 2026-12-16 it answered real requests on
  our Mac, signed in to a Google Cloud project, never with a key. Its model ids and prices are the ones the deployed gateway ran with on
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
