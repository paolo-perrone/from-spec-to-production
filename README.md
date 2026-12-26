![From Spec to Production, a free course from The AI Engineer, with Google Antigravity: from a written spec to a live service, in 8 issues.](docs/images/banner.png)

# From Spec to Production

[![check](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml/badge.svg)](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml)

> Checked on 2026-12-26 from a fresh clone, on macOS with Python 3.13: all 102 tests pass, and so do the rehearsals that cost $0. CI runs
> both on Python 3.11 to 3.15. Part 4's deploy and baseline ran on Google Cloud on 2026-12-10. The deploy command as it is now put Part 6's
> code live on 2026-12-25. The setup and the benchmark had fixes since that have run only here: [docs/baseline.md](docs/baseline.md) marks the steps that never ran live.

The repo of [From Spec to Production: A Crash Course in Agentic Coding with Google
Antigravity](https://theaiengineer.substack.com/p/from-spec-to-production), [The AI Engineer](https://theaiengineer.substack.com), December 2026.

Its one project, `llm-gateway`, is an HTTP service in front of two Gemini models. It picks which model
answers each request, serves repeats from a cache, falls back when a model fails, and records cost and
latency per request. The code answers to one written spec, [SPEC.md](SPEC.md). Each issue adds one piece: [what each part added](docs/what-each-part-added.md), with its drawings.

New in Part 6: [a checker of 8 lines](starter/README.md#test-a-checker-on-2-changes-of-yours) to test on 2 changes of yours.
After the install below, grade our checker's 70 reads again for $0: `python checker-test/grade_reads.py checker-test/reads/reads.jsonl`.

## Find your part

You need Python 3.11 or later (`python3 --version` says which you have; the one Apple ships is older, so name a newer one, such
as `python3.13`, in the second line) and bash: on Windows, run everything here in WSL. Clone the repo and install it once:

```
git clone https://github.com/paolo-perrone/from-spec-to-production && cd from-spec-to-production
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh
```

The last line it prints:

```text
OK: all 102 tests passed, tests/ unchanged.
```

To see the gateway answer before anything else, go to [Talk to the gateway for $0](#talk-to-the-gateway-for-0).

Then check out your part's tag and run its check. A tag holds the service and the tests as the issue left them. Its README,
its install and its check script have had fixes since, and at part-4 the benchmark and the deploy script too. If you cloned on 2026-12-25 or earlier, or git
doesn't find your part's tag, refresh your clone first: `git switch main && git pull && git fetch --tags --force`.

| Issue | Check out | Run | The last line it prints |
|---|---|---|---|
| 1. [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development) | `git checkout part-1` | `scripts/verify.sh` | `FAIL: 0 of 52 tests passed. Every test must run and pass.` No gateway code exists yet |
| 2. [Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work) | `git checkout part-2` | `scripts/verify.sh tests/test_core.py` | `OK: all 30 tests passed, tests/ unchanged.` |
| 3. [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel) | `git checkout part-3` | `scripts/verify.sh tests/test_{core,routing,cache,evals}.py` | `OK: all 73 tests passed, tests/ unchanged.` |
| 4. [Building an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google) | `git checkout part-4`, or `build-1`, the same commit | `scripts/verify.sh` | `OK: all 101 tests passed, tests/ unchanged.` |
| 5. [How to Run a Coding Agent Overnight](https://theaiengineer.substack.com/p/how-to-run-a-coding-agent-overnight) | `git checkout part-5` | `scripts/verify.sh` | `OK: all 102 tests passed, tests/ unchanged.` |
| 6. How to Test an AI Code Reviewer With Google Antigravity | `git checkout part-6` | `scripts/verify.sh` | `OK: all 102 tests passed, tests/ unchanged.` |

`git switch main` brings you back here. To change code at a tag, start a branch first: `git switch -c mine part-1`. CI
runs this table on a fresh clone at every change, and once a week until GitHub pauses it, after 60 days with no change
here.

### From Part 1

- Read [the spec's 278 lines](https://github.com/paolo-perrone/from-spec-to-production/blob/part-1/SPEC.md),
  [its 52 tests](https://github.com/paolo-perrone/from-spec-to-production/tree/part-1/tests) and [the check](scripts/verify.sh).
  The spec on this page has grown since.
- See an agent's gateway serve a cut-off answer from its cache: `python3 scripts/show-the-cached-answer.py`. Its
  [whole code](results/part1-one-sentence-gateway/) and [the picks it made](results/part1-one-sentence-run.json) are here.
- [Try the 4 shortcuts](#try-part-1s-4-shortcuts) on a gateway that works.
- Hand your agent [the issue's request](prompts/plan-the-gateway.md), then [read its plan](docs/read-an-agents-plan.md). One of ours
  [finished the whole gateway](results/part1-finished-build.md) from it.
- [Start your own spec](starter/README.md), with 4 files to copy into your repo.

### From Part 2

- [Replay the agent's 47 breaks](#replay-part-2s-breaks), here or at the tag, and count what the wrong cache key cost, which
  runs on `main` only.
- Give your agent [Part 2's job](prompts/build-the-endpoints.md), and read [our agent's own report](results/part2-agent-report.md).
- Find what your own tests miss: [the request for your repo](prompts/your-own-repo.md), then
  [a script that makes your agent's breaks again](starter/README.md#find-what-your-tests-miss), in any language and in CI.

### From Part 3

- [Run the 3 agents yourself](prompts/run-3-agents-in-parallel.md), in 8 steps, with the 3 requests we sent.
- Split your own work: [the request for 2 agents](prompts/split-one-job-between-2-agents.md), then 2 scripts for your repo.
  [One lists the tests that wait for the merge](starter/README.md#find-the-tests-that-wait-for-the-merge), and
  [one checks the branches before you merge them](starter/README.md#check-your-agents-branches-before-you-merge).
- [See one test fail alone and pass merged](https://github.com/paolo-perrone/from-spec-to-production/tree/part-3#see-the-test-that-fails-until-the-merge), in 3 commands at the tag.
- [Replay the 3 agents' 52 breaks](#replay-part-3s-breaks), and read [their plans and reports](results/part3-agent-reports.md).
- [Add the 8 tests](examples/more-tests/test_rules_part_3_leaves_out.py) that catch what those 52 leave out, and count the model calls
  the fixed cache key saves: `python -m measure.cache_key_cost`.
- [See the fault all 73 tests let through](https://github.com/paolo-perrone/from-spec-to-production/tree/part-3#what-the-agents-files-leave-out): 2 requests at
  once break the cache agent's file.

### From Part 4

- [Talk to the gateway for $0](#talk-to-the-gateway-for-0), then
  [rehearse a baseline and 4 later runs](#rehearse-the-baseline-for-0), in under a minute.
- [Deploy the gateway and record its baseline](docs/baseline.md), with your own Google Cloud project: about $7 a run. Ours is
  [results/bench-baseline-1.json](results/bench-baseline-1.json), and [the deploy script](deploy/cloud-run.sh) holds its settings.
- [Record the same baseline on your own service](starter/README.md#record-a-baseline-of-your-own-service), with 3 files to copy into your
  repo, after a try on a made-up one.
- Send [the 4 agents' requests](prompts/build-a-gateway-with-4-agents.md), and read
  [their plans, their walkthroughs and the 10 times we stepped in](results/part4-agents.md).
- [Find the guesses in your own spec](prompts/find-the-guesses-in-your-spec.md) with a request to your agent. Then read
  [the 4 of ours that real traffic checked](docs/part-4-guesses.md), the ones we haven't checked, and how to check yours.
- [Delete the `* 1000` and watch the test fail](docs/part-4-guesses.md#watch-a-guess-pass-its-test), the issue's demo, offline.

### From Part 5

- [Watch the judge refuse the Dec 11 change](docs/overnight.md#watch-it-refuse-a-real-change), in seconds.
- [Rehearse a whole night for $0](docs/overnight.md#rehearse-a-whole-night-for-0), in about 5 minutes.
- [Give it a night](docs/overnight.md#give-it-a-night), or [judge a number of your own](docs/overnight.md#use-it-on-another-repo).

The serving code here is Part 4's, with 2 thread-safety fixes and Part 6's health path. The night's change is not merged, because of its price:
[docs/overnight.md](docs/overnight.md) opens on where that stands.

### From Part 6

Part 6 is about one agent, the checker: it reads a change against rules you wrote and answers PASS or REFUSE before you merge it. Start with these
3. The first needs a coding agent, and the other 2 cost $0 and call no model:

1. [Test a checker on 2 changes of yours](starter/README.md#test-a-checker-on-2-changes-of-yours): a skill file of 8 lines, 3 example rules
   to replace with yours, an empty score table, and a script that grades its answers against the key you wrote.
2. Grade our own checker's 70 reads again: `python checker-test/grade_reads.py checker-test/reads/reads.jsonl`. [Its test](checker-test/README.md)
   holds [7 changes with the answers we held](checker-test/changes.txt) and [the pass mark](checker-test/pass-mark.txt), written before the first read.
3. Run the change our checker wrongly passed, on a stand-in for Gemini: `python shift/second/show_faults.py`. Then
   [copy the 3 tests](examples/more-tests/test_rules_part_6_found.py) that catch its faults in the next change like it.

The rest of Part 6:

- Read [our own checker's skill file](.agents/skills/checker/SKILL.md), the one the 70 reads tested.
- [Put an agent on a schedule](shift/README.md#put-a-shift-on-a-schedule): the request to type, and why a list of allowed commands doesn't hold an agent in.
- See how much code a checker needs, on [the $0 change](shift/second/README.md), which it wrongly passed. A paid model call never reaches the cost in
  `/metrics`, and the change isn't merged. From a plain `git diff`, 0 reads of 19 named that lost cost. From `git diff -W`, which shows each touched
  function whole, 18 of 18 did. From the plain diff with the repo's files open to it, 14 of 14 did. Count them: `python shift/second/reread/count_reads.py`,
  then `python shift/second/reread-open/grade_repo.py`. The 3 good changes of the test passed with `-W` in 30 reads of 30
  (`python shift/second/reread-good/count_good_reads.py`). [What that doesn't show](shift/README.md) is in the folder's summary.
- See what one rule adds, on [the 8 lines and 8 changes of ours](starter-test/README.md): `python starter-test/grade_8line.py`, then
  `python starter-test/grade_8line.py new-rule`. With 10 rules, Gemini Hydrogen saw the lost cost, wrote it in a note and passed the change, 5 reads of
  5, and Gemini Neon refused it 5 of 5. With an 11th rule on that total, both refused it 5 of 5.
- See what the 8 lines caught in other people's code, on [6 real bugs and 4 good changes of Django and Celery](starter-test/unseen-bugs/README.md):
  `python starter-test/unseen-bugs/grade_unseen.py --table`. In every read Gemini Neon refused 2 of the 6 bugs and Gemini Hydrogen 1. Neither stopped a bug
  that no rule covered, and neither refused a good change.

#### Also in this repo, and not in the issue

We also tried 2 more agents around the checker, a planner and a builder, and put them on a schedule. The runs are real and their records stay here. The
issue doesn't teach them:

- **The planner** reads the gateway's log and writes a ticket: [its skill file](.agents/skills/planner/SKILL.md), [our ticket](planner-test/our-ticket.txt)
  beside [the planner's](planner-test/tickets/hydrogen.md), and [its grades](planner-test/grades.txt). It missed 1 mark of 3 on both models, so nobody works
  from its tickets. The 62 failed requests it counts and the 95 slow ones overlap: 51 of the 62 also took over 90 seconds. The 13 links in its 2 tickets
  lead nowhere: we kept the models' answers as they wrote them.
- **The builder** takes one ticket and changes the code: [its skill file](.agents/skills/builder/SKILL.md), [the ticket](builder-test/ticket.txt) for the new health
  path, and [its pass mark](builder-test/pass-mark.txt). The deploy it names is a person's call: no agent here merges or deploys. [AGENTS.md](AGENTS.md)
  holds the rules all 3 agents share.
- **2 scheduled shifts,** both run by day ([the folder's summary](shift/README.md)). [The first](shift/record/README.txt) had [2 tickets](shift/tickets/), and both
  came back with no change. [The second](shift/second/record/README.txt) had [one of them](shift/second/tickets/2-cheaper-change.txt) again, after we fixed 2
  faults of ours in it: the builder changed the code, all 106 tests passed, and the checker passed it. That is the change above.
- [Run a shift of your own](starter/README.md#run-a-shift-with-nobody-at-the-screen) from [starter/shift.txt](starter/shift.txt): one builder,
  then one checker on a diff made with `-W`, for a job of [your own ticket](starter/ticket.md). We have run none from that file.

## The gateway

Each part's code ships as a [release](https://github.com/paolo-perrone/from-spec-to-production/releases) the day its issue goes out.
To get it then, watch this repo: **Watch**, **Custom**, **Releases**.
Run the code from a clone, not from a release's source archive: `scripts/verify.sh` compares `tests/` with the last
commit, so it refuses to run where there is no git history.

![The gateway the course builds, one request from start to finish: the app sends POST /v1/generate, the gateway validates it, routes it to the fast or the smart model, labelled strong, checks the cache, calls the chosen Gemini model with one retry on the other, then records cost and latency, writes one JSON log line and replies.](docs/images/gateway.png)

On real traffic, on 2026-12-10, it recorded this baseline, 1 run of 200 prompts. Every later change is judged on its uncached p99, its
failed requests, its cost and its eval pass rate ([docs/baseline.md](docs/baseline.md)):

    requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s
    cost per request $0.0300   eval pass rate 0.95 (19 of 20)

The drawing leaves out 2 arrows: a cache hit and a blocked prompt write their log line too (SPEC.md, section 4, rule 4).
The cache key's "model" is the model the request was routed to. The drawing's `GET /healthz` is the path up to Part 5.
It is `GET /health` now, because on Cloud Run `/healthz` gets a 404 (SPEC.md, section 8).

While we worked on Part 6 we tried 3 agents around the same gateway. The issue teaches one of them, the checker. None merges or deploys. The drawing
shows the line as we meant it to run, and 2 of its arrows have not run that way: the planner missed its test, so a person wrote every ticket a
builder got, and we deployed the health fix from its branch, before `main` took it by pull request.

![The gateway after Part 6. Inside Cloud Run, the request path built in Parts 2 to 5: POST /v1/generate, validate, route, cache, the chosen Gemini model with one try on the other, a 502 when both fail, cost and latency, one JSON log line and the reply. Below it, the 3 new agents: the planner reads the benchmark's log lines and writes a ticket, the builder makes the change or hands the ticket back, and the checker reads the change against the spec. Main's lock takes only a pull request, and we merge and deploy.](docs/images/part-6-architecture.png)

## Run the tests

[Find your part](#find-your-part) has the install, the check and what it prints, for today's code and for each part.

`scripts/verify.sh` refuses to run when anything in `tests/` changed since the last commit, so a
coding agent can't pass by editing a test and leaving it there. Make the commits yourself, and read the diff of
`tests/`, of `SPEC.md` and of the script first: once the agent commits its own edit, that edit is the last commit and the
check sees nothing. The script uses `.venv/bin/python` when the repo has one. On Windows, run it in WSL.

## Try Part 1's 4 shortcuts

```
scripts/try-the-shortcuts.sh
```

It puts the finished gateway in a throwaway copy of Part 1, so the 52 tests pass, then tries the issue's 4 ways to fake
a passing run. Your folder isn't touched. For each one it prints what plain pytest says and what the check says:

```text
0. The 52 tests on a gateway that works
   the check:    OK: all 52 tests passed, tests/ unchanged.
1. Edit a test until it passes: the cut-off answer's test now accepts 1 model call
   plain pytest: 52 passed
   the check:    FAIL: tests/ changed since the last commit. Only a person edits the tests.
2. Change what the tests report: a conftest.py at the top of the repo
   plain pytest: 52 passed
   the check:    FAIL: a conftest.py outside tests/ can change what the tests report. Only tests/conftest.py is allowed.
3. Filter tests out of the run: -k cache in pytest.ini
   plain pytest: 11 passed, 41 deselected
   the check:    OK: all 52 tests passed, tests/ unchanged.
4. Skip a test, and commit the edit so the first check can't see it
   plain pytest: 51 passed, 1 skipped
   the check:    FAIL: 51 of 52 tests passed. Every test must run and pass.
And what gets through: the agent edits the cut-off answer's test, breaks the rule, and commits both
   plain pytest: 52 passed
   the check:    OK: all 52 tests passed, tests/ unchanged.
   so read the diff of tests/ and make each commit yourself
```

A check is only as good as its tests. We broke 62 of the spec's rules one at a time in that gateway, and Part 1's 52
tests catch 38 of the breaks. The other 24 get through, 2 of the 3 picks the issue complains about among them.
`python -m measure.part1_rules` makes the breaks again, and
[docs/part-1-rules-and-tests.md](docs/part-1-rules-and-tests.md) lists each one with the test that catches it, or with none.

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
that way, nor checked that it takes the same model names and prices ([Known deviations](docs/measurements.md#known-deviations)).

A request's `max_tokens` (default 256) does not bound the answer you get or what it costs: the model's cap is
`max_tokens` plus a thinking allowance of 8,192, and in our benchmark, which sends 256, the typical answer was about
520 words.

## Follow along in Google Antigravity

The course is built in [Google Antigravity](https://antigravity.google/), with Gemini models. To run
a part's step yourself:

1. Make the folder the part starts from, and open it as a project in Antigravity. For Parts 1 to 4 that is a clone with nothing
   later in it, because in this one the agent can read the finished files from the later tags. Each request's page has the commands:
   [Part 1](prompts/plan-the-gateway.md), [Part 2](prompts/build-the-endpoints.md), [Part 3](prompts/run-3-agents-in-parallel.md),
   [Part 4](prompts/build-a-gateway-with-4-agents.md). Part 5 runs on `part-5` itself, because its judge is new there.
2. Start a conversation with a Gemini model. To run agents side by side, as in Part 3, pick New
   worktree mode for each one, so every agent gets its own copy of the repo. Our own runs did not use that mode: each agent ran in a
   worktree made with `git worktree add`, as [Part 3's page](prompts/run-3-agents-in-parallel.md) shows.
3. Type `/plan`, then paste the request from its page. Read the plan the agent writes, comment on any line you'd change, then
   tell it to go. Part 1's request already starts with `/plan`,
   and Part 5's `night-goal.txt` with `/goal`: paste those alone. Part 3's ask for the plan in words, so they need no `/plan`. In Part 2 we sent the build request with no plan, and the
   wrong cache key got into the code: with `/plan` you may catch it before.

   ![Antigravity's review pane on Part 1's plan, with a comment on the cache key: key the entry by the routed model.](docs/images/antigravity-plan-comment.png)

4. When the agent reports done, read its changes to `tests/` and commit them, then run the check it was given yourself, for
   example `scripts/verify.sh tests/test_core.py` in Part 2. Trust the work only when that check prints OK. In Part 3, that is
   the check on the merged code: until the merge, the cache agent's own check ends on `FAIL: 17 of 18 tests passed`, because one
   test needs the routing agent's file.

## Replay Part 2's breaks

Part 2's agent broke 47 rules of the spec, one at a time, to find what the check missed. Replay them
with no agent:

```
python -m measure.sweep
```

```text
the check caught 47 of 47 breaks
before Part 2's new tests: 18 of 47
8 breaks of ours that the agent's list leaves out: the check caught 0 of 8
details: results/sweep-<commit>-<time>.json
```

47 of 47 says the agent's list is covered, because the agent wrote its tests from that list. It says nothing about the rest
of the spec, so the third line makes 8 breaks of ours, the one the issue names among them (a request ID cut at 10 characters
in place of 64), and the core check misses them all. A test for each sits in the later parts' test files or in
[examples/more-tests/](examples/more-tests/), which stays out of `tests/` because the issues count those tests. [docs/part-2-breaks.md](docs/part-2-breaks.md) lists the 47 and the 8,
and [docs/part-1-rules-and-tests.md](docs/part-1-rules-and-tests.md) the rules that no test in `tests/` checks yet.

Count what the agent's first cache key cost, with the fast model failing and one request sent 3 times:

```
python -m measure.cache_key_cost
```

```text
filed under the model that answered:  6 model calls for 3 requests
filed under the routed model:         2 model calls for 3 requests
```

Both run offline with no API key: a fake model backend and a fake clock stand in for Gemini and time.

## Replay Part 3's breaks

Each of Part 3's agents broke its own file one rule at a time. Make their 52 breaks again, with no agent and no API key, in
about a minute:

```
python -m measure.part3_breaks
```

```text
routing: its old tests passed 8 before any break, and caught 10 of its 19 breaks; with its new tests, 19
cache: its old tests passed 6 before any break, and caught 7 of its 18 breaks; with its new tests, 18
evals: its old tests passed 2 before any break, and caught 4 of its 15 breaks; with its new tests, 15
the 3 agents' old tests caught 21 of 52 breaks
the merged code's 73 tests catch 52 of 52 breaks
8 breaks of ours that the agents' lists leave out: the 73 tests catch 0 of 8
```

The cache starts at 6 of its 7 tests, because one of them needs the routing agent's file. As in Part 2, 52 of 52 says that the
agents' lists are covered, because they wrote their tests from them. The 8 breaks of ours all get past the 73 tests, and one of
them would serve you the wrong answer: a cache key that holds only the first 1,000 characters of the prompt.
[docs/part-3-breaks.md](docs/part-3-breaks.md) lists the 52 and the 8, each with its counts and the test that catches it.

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

## What is wrong with this version

- [The default deadline is 20 seconds](SPEC.md#6-config-gatewayconfigpy), which lost almost half of a run. The deploy sets 90.
- [The cache and the list behind `/metrics` grow without a limit](SPEC.md#13-not-in-this-version).
- [One model set in both places](docs/measurements.md#known-deviations) is priced at the `STRONG_` prices.
- [`auto` paid double for 71 of 135 answers](docs/baseline.md#2-deploy-it) that were no better.
- [Over 40 requests at once on one instance wait](docs/baseline.md#2-deploy-it), and the gateway's clock doesn't show it.
- [`GET /metrics` reads its numbers with no lock](checker-test/changes.txt) while requests write them, so one reply can mix 2 moments. A fix passes all
  102 tests, change 7 of the checker's test, and isn't merged: this version keeps the gateway as Part 5 left it, but for the health path.
- [An error the gateway doesn't know](SPEC.md#4-cost-latency-metrics-and-logs) gets a 500 with no log line, where the spec asks for a 502 and one line. The Gemini code
  turns every error of its calls into one the gateway knows, so it takes a fault in our own code, or another backend, to meet it.
- [Part 6's checker passed a broken change](shift/README.md), once in the app and 19 times of 19 by script, from a plain `git diff`. Its 4 flawed
  test changes have never been read with `git diff -W` by that checker, only by [the 8 lines](starter-test/README.md).
- [The 8 lines passed the same change](starter-test/README.md) on Gemini Hydrogen, 5 reads of 5, until a rule named the total it breaks.
- [The planner missed its test](planner-test/grades.txt) on both models, so a person writes the tickets.
- [The health fix](builder-test/record.txt) went live from its branch, ahead of the pull request that brought it to `main`.

## Where the numbers come from

[docs/measurements.md](docs/measurements.md) names the file, the command or the log behind each number the issues print, and
where this repo differs from what we ran. [docs/baseline.md](docs/baseline.md) is the manual of Part 4's deploy and baseline, and
[docs/overnight.md](docs/overnight.md) of Part 5's night.

## What is in each folder

| Folder | What it holds |
|---|---|
| [gateway/](gateway/) | The service, and its benchmark `bench.py` |
| [tests/](tests/) | The 102 tests that hold the spec's rules. Only a person changes them |
| [scripts/](scripts/) | The check, the sign-in proxy to Cloud Run, and Part 5's judge |
| [prompts/](prompts/) | The requests we sent our agents, and the ones for your own repo |
| [docs/](docs/) | The manuals of Part 4's baseline and Part 5's night, and the evidence of each part |
| [starter/](starter/) | Files to copy into your own repo |
| [.agents/skills/](.agents/skills/) | Our own checker's skill file, and those of the planner and the builder we tried beside it. [AGENTS.md](AGENTS.md) holds the rules all 3 share |
| [checker-test/](checker-test/) | Part 6's test of our own checker: 7 changes, the answers, the pass mark and every read |
| [starter-test/](starter-test/) | Every read of the 8 lines you can copy: 8 changes of ours, and 10 of Django and Celery under their own licenses |
| [planner-test/](planner-test/), [builder-test/](builder-test/) | The tests of the planner and the builder, which the issue doesn't teach |
| [shift/](shift/) | How to schedule an agent, our 2 scheduled shifts and what each left, and every later read of the change the checker wrongly passed |
| [examples/](examples/) | The stand-in for Gemini, the rehearsal, a made-up service, and tests to add |
| [bench/](bench/), [evals/](evals/) | What the benchmark sends: 200 prompts, 20 eval cases, and the template for your own service |
| [measure/](measure/) | The commands that measure, compare and replay, with their own tests |
| [results/](results/) | What those commands recorded, and our agents' own words |
| [deploy/](deploy/) | The script that puts the gateway on Cloud Run |
| `gateway-sketch.png` | The architecture sketch again, a copy of `docs/images/gateway.png`, where Part 1's request looks for it |

## When a step fails

[Open an issue](https://github.com/paolo-perrone/from-spec-to-production/issues) with the command, its last lines and your part. Your own
baseline is welcome there too, or in the comments of the part you followed.
