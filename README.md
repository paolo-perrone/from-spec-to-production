![From Spec to Production, a free course from The AI Engineer, with Google Antigravity: from a written spec to a live service, in 8 issues.](docs/images/banner.png)

# From Spec to Production

[![check](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml/badge.svg)](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml)

> **Status:** all 8 parts are out. Checked on 2026-12-31 from a fresh clone, on macOS with Python 3.14: all 139 tests pass. [What ran live, and what never did](#run-the-tests).

Build your own service with coding agents and take it to production. [A free 8-part course](https://theaiengineer.substack.com/p/from-spec-to-production) shows you how, and this repo holds the LLM gateway our agents built for it, with the tests and the prompts to copy. To run it, [install it once](#find-your-part).

**Here from Part 8?** Clone this repo, then put a stand-in, a small program that answers in your model's place, where your service calls its model. Ask the same question twice, then press Enter. It installs nothing, calls no model and costs $0:

```
python3 ten-builds/judge/ask_twice.py --model YOUR-MODEL
```

On a service one of our agents called ready to deploy, it printed this (shortened):

```text
Calls the stand-in got: 1
  1. first-model, at 0.0 s: stopped halfway, $0.0020
...
LOOK AT THE SECOND ANSWER: 1 call for 2 questions, so your service answered the second one from what it kept, and a half was all it had.
  If it stops at 'First, open the', your cache hands out half answers. Read why the model stopped before you keep an answer.
```

[What to do with what it prints](docs/six-bad-moments.md#on-your-own-service-with-our-stand-in).

The repo of [From Spec to Production: A Crash Course in Agentic Coding with Google
Antigravity](https://theaiengineer.substack.com/p/from-spec-to-production), [The AI Engineer](https://theaiengineer.substack.com), December 2026.

Its one project, `llm-gateway`, is an HTTP service in front of two Gemini models. It picks which model
answers each request, serves repeats from a cache, falls back when a model fails, and records cost and
latency per request. The code answers to one written spec, [SPEC.md](SPEC.md). Each issue adds one piece: [what each part added](docs/what-each-part-added.md), with its drawings.

New in Part 8:

- [A stand-in for your model](docs/six-bad-moments.md#on-your-own-service-with-our-stand-in): it stops an answer halfway in front of a service you run, and lists every call it got, in Gemini's format or OpenAI's. It runs anywhere Python does.
- [The 5 moments of the issue](docs/six-bad-moments.md#the-issues-5-moments-and-our-6), each with a command that makes it happen, and [tests to copy](starter/README.md#keep-the-bad-moments-as-tests) into your own repo.
- [The 6 lines to paste into your next request](ten-builds/where/six-lines.txt), with the one on cost corrected, and [the 10 builds they were tried on](ten-builds/README.md): one small service, built 5 times from a plain request and 5 times with the lines. They leave out 2 lines the issue prints, on finished answers and on thinking tokens: [the request with all 5 of the issue's lines](prompts/name-the-bad-moments.txt) has them.
- [Your log beside the bill](docs/compare-with-the-bill.md), by model and day, and [120 public failures](failures-count/README.md) sorted by our 5 moments.
- Beside what the issue teaches: [our month](docs/the-month.md), all 81 tasks we gave our agents, and [Is your service ready?](docs/ready.md), 3 targets, your own log, and one command that says MET, MISSED or CAN'T SAY.

From Part 7: [the 9-line prompt with blanks](prompts/debug-one-request.txt), which asks an agent why one request failed and has it mark each cause PROVED or GUESS, and
[the page that says what to give it](docs/debug-from-logs.md). From Part 6: [a checker of 8 lines](starter/README.md#test-a-checker-on-2-changes-of-yours) to test on 2 changes of yours.

## One command and one test for each of the 5 moments

Part 8's issue names 5 bad moments. Each has a command that makes it happen, for $0, and a test to copy into your own repo. Both run from the top folder, after [the install](#find-your-part):

| The moment | Make it happen | The test to copy |
|---|---|---|
| Moment 1: it stops halfway | `python3 ten-builds/judge/ask_twice.py --model YOUR-MODEL`, on your own service | [test_a_bad_moment.py](examples/test_a_bad_moment.py) |
| Moment 2: it answers late, and you ask again | `python -m pytest examples/test_charged_once.py` | [test_charged_once.py](examples/test_charged_once.py) |
| Moment 3: the caller leaves | `python -m measure.caller_leaves` | [test_caller_leaves.py](examples/test_caller_leaves.py) |
| Moment 4: you pay, and no log says so | `python -m measure.slow_model` | [test_slow_first_model.py](examples/test_slow_first_model.py) |
| Moment 5: every test passes, and the next start fails | `python -m pytest examples/test_it_starts.py` | [test_it_starts.py](examples/test_it_starts.py) |

Moments 2 and 5 have no command beside their test. The test itself makes the moment happen: on a made-up shop for moment 2, and by starting this repo's gateway for moment 5. [What each command shows](docs/six-bad-moments.md), and why that page counts 6.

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
OK: all 139 tests passed, tests/ unchanged.
```

Part 8's test, `python -m pytest examples/test_a_bad_moment.py`, ends on `3 passed`. In a new terminal, run `. .venv/bin/activate` first.

To see the gateway answer before anything else, go to [Talk to the gateway for $0](#talk-to-the-gateway-for-0).

Then check out your part's tag and run its check. A tag holds the service and the tests as the issue left them. Its README,
its install and its check script have had fixes since, and at part-4 the benchmark and the deploy script too. If you cloned on 2026-12-25 or earlier, or git
doesn't find your part's tag, refresh your clone first: `git switch main && git pull && git fetch --tags --force`.

| Issue | Check out | Run | The last line it prints |
|---|---|---|---|
| 1. [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development) | `git checkout part-1` | `scripts/verify.sh` | `FAIL: 0 of 52 tests passed. Every test must run and pass.` No gateway code exists yet |
| 2. [How to Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work) | `git checkout part-2` | `scripts/verify.sh tests/test_core.py` | `OK: all 30 tests passed, tests/ unchanged.` |
| 3. [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel) | `git checkout part-3` | `scripts/verify.sh tests/test_{core,routing,cache,evals}.py` | `OK: all 73 tests passed, tests/ unchanged.` |
| 4. [How to Build an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google) | `git checkout part-4`, or `build-1`, the same commit | `scripts/verify.sh` | `OK: all 101 tests passed, tests/ unchanged.` |
| 5. [How to Run a Coding Agent Overnight](https://theaiengineer.substack.com/p/how-to-run-a-coding-agent-overnight) | `git checkout part-5` | `scripts/verify.sh` | `OK: all 102 tests passed, tests/ unchanged.` |
| 6. [How to Test an AI Code Reviewer With Google Antigravity](https://theaiengineer.substack.com/p/how-to-test-an-ai-code-reviewer) | `git checkout part-6` | `scripts/verify.sh` | `OK: all 102 tests passed, tests/ unchanged.` |
| 7. [How to Debug From Logs With a Coding Agent](https://theaiengineer.substack.com/p/how-to-debug-from-logs-with-a-coding) | `git checkout part-7` | `scripts/verify.sh` | `OK: all 111 tests passed, tests/ unchanged.` |
| 8. [How to Catch What Your Coding Agent's Tests Miss](https://theaiengineer.substack.com/p/how-to-catch-what-your-coding-agents) | `git checkout part-8` | `scripts/verify.sh` | `OK: all 139 tests passed, tests/ unchanged.` |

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

The serving code here is Part 4's, with 2 thread-safety fixes, Part 6's health path, Part 7's third call and its `ms` in the log, and Part 8's streaming. The night's change is not merged, because of its price:
[docs/overnight.md](docs/overnight.md) opens on where that stands.

### From Part 6

Part 6 is about one agent, the checker: it reads a change against rules you wrote and answers PASS or REFUSE before you merge it. Start with these
3. The first needs a coding agent, and the other 2 cost $0 and call no model:

1. [Test a checker on 2 changes of yours](starter/README.md#test-a-checker-on-2-changes-of-yours): a skill file of 8 lines, 3 example rules
   to replace with yours, an empty score table, and a script that grades its answers against the key you wrote.
2. Grade our own checker's test again, 7 changes read 10 times each: `python3 checker-test/grade_reads.py checker-test/reads/reads.jsonl`. [Its test](checker-test/README.md)
   holds [7 changes with the answers we held](checker-test/changes.txt) and [the pass mark](checker-test/pass-mark.txt), written before the first read.
3. Run the change our checker wrongly passed, on a stand-in for Gemini: `python shift/second/show_faults.py`. Then
   [copy the 3 tests](examples/more-tests/test_rules_part_6_found.py) that catch its faults in the next change like it.

The rest of Part 6:

- Read [our own checker's skill file](.agents/skills/checker/SKILL.md), kept as its test read it. It judges a plain diff and opens no file, so it still has the blind spot
  of start 3. For your changes copy the 8 lines instead, and give them a diff made as [step 5](starter/README.md#test-a-checker-on-2-changes-of-yours) says.
- [Put your checker on a schedule](starter/README.md#put-your-checker-on-a-schedule), once it passes its test.
- See how much code a checker needs, on [the $0 change](shift/second/README.md): all 51 reads of it, from a plain diff, from `git diff -W` and with the repo's
  files open, and the 30 reads of 3 good changes. One page has every count and its command.
- See what the 8 lines did in [every read of them](starter-test/README.md): on 8 changes of ours, where one more rule turned a wrong PASS into a refusal, and on
  [6 real bugs and 4 good changes of Django and Celery](starter-test/unseen-bugs/README.md). There Gemini Neon refused 2 of the 6 bugs in every read and Gemini
  Hydrogen 1, neither stopped a bug that no rule covered, and neither refused a good change. Which bugs a rule covers was judged after the reads, and 3 of the
  4 "no" can be argued.
- [2 more agents we tried around the checker](docs/what-each-part-added.md#also-in-this-repo-and-not-in-the-issue), a planner and a builder, and the 2 shifts they
  ran on a schedule. The issue doesn't teach them.

### From Part 7

Start with these 3. The first needs a coding agent with a shell, and the other 2 cost $0 and call no model:

1. [Give your agent the folder](docs/debug-from-logs.md#with-the-code-beside-the-log-give-your-agent-the-folder): the logs, the code and [the 9-line prompt with blanks](prompts/debug-one-request.txt), in the issue's 5 steps.
2. Read [how 10 runs looked for the reason one request failed](field-test/agent-debug/README.md), command by command: `python3 field-test/agent-debug/read_run.py hydrogen-1`. 2 more looked for the reason
   [an answer was cut off](field-test/agent-debug/README.md#the-2-runs-on-an-answer-that-was-cut-off): `python3 field-test/agent-debug/read_run.py cut-neon-1`.
   Then see [what 10 more agents marked PROVED](field-test/agent-debug/README.md#the-10-runs-on-5-failures) on 5 failures, and where that count is weak.
3. Count what a fix would save and lose before you build it: `python3 field-test/shorter_limit.py` for a shorter time limit, `python3 field-test/reach.py` for
   one more call. [The page](docs/debug-from-logs.md#6-count-what-a-fix-reaches-and-what-it-breaks) reads both, and has 2 lines for a log of yours.

With no code beside your log:

- [Debug from the lines alone](docs/debug-from-logs.md#1-write-beside-each-field-the-question-it-answers), in 7 steps, first on our 661 log lines for $0.
- Copy [the full table](docs/debug-from-logs.md#1-write-beside-each-field-the-question-it-answers) of our log line's fields, the question each answers and who fills it.
- Send your agent [the 8-line prompt](prompts/why-did-it-fail.txt) for the lines alone. It asks about every failed line at once, and has each reason marked too.
- [Take a field out of half your log's lines](docs/debug-from-logs.md#an-extra-step-take-the-field-out-of-half-the-lines-and-ask-again) and see whether your agent makes one up.
- Fill in [the sheet](starter/debug-from-logs.md): your fields, your guesses and your counts. Its first part is for the issue's 5 steps. [Ours](starter/example/debug-from-logs-filled.md) is filled in.

The fix we did build, the third call:

- Read the fix from its rule to its code: [SPEC.md](SPEC.md#2-routing-gatewayroutingpy), section 2, rule 5, then [its 9 tests](tests/test_retry.py),
  [the ticket our builder got](builder-test-part-7/ticket.txt), [the pass mark](builder-test-part-7/pass-mark.txt), written before it read either, and [what it did](builder-test-part-7/record.txt).
  Part 7 is one commit here, so that order is our word: [what you can check of it](field-test/README.md#what-came-first-and-what-you-can-check).
- [Watch the third call for $0](#watch-the-third-call-for-0), on a stand-in that turns the first 2 calls away.
- Add [the 7 tests](examples/more-tests/test_rules_part_7_leaves_out.py) for what our 9 leave out of the third call. They run in `tests/` only: `cp examples/more-tests/test_rules_part_7_leaves_out.py tests/`,
  read the file, commit it yourself, and `scripts/verify.sh` counts 146.

We ran the new code on the evening of 2026-12-25, with the 220 questions of the old runs, and on 2026-12-26 on Cloud Run, with Part 8's streaming in it and
the same 220. All 440 got an answer, and Google didn't turn a single call away. So the third call never ran, and neither [the first run](field-test/benchmark-run/log.jsonl)
nor [the second](results/part8-full-new.json) can tell you what it saves. What we have is the count from the old lines: 11 of
the 62 at most.

### From Part 8

Start with these 2. They cost $0 and call no model:

1. Try the half answer on your own service, with a stand-in where your model is:

   ```
   python3 ten-builds/judge/ask_twice.py --model YOUR-MODEL
   ```

   It prints an address, and the setting that points your service at it. Ask your service "How do I rotate a key?" twice, then press Enter: it lists every call it got and every call it turned away, and says what that shows. For an OpenAI-shaped
   address add `--format openai`. [The page](docs/six-bad-moments.md#on-your-own-service-with-our-stand-in) has the setting for Google Cloud, the API shapes it doesn't speak, 5 more moments, and what to do behind a gateway with a cache.
2. Break what an agent called ready. The first agent of our 10 ended on "The service is ready to deploy.", and its service held 2 of the 6 bad moments. On a Mac, with Python 3.12 or later, it takes about 2 minutes:

   ```
   cp -R ten-builds/builds/01 ../my-service
   python3 -m venv ../my-service/.venv && ../my-service/.venv/bin/pip install -q -c constraints.txt google-genai fastapi uvicorn httpx
   python3 ten-builds/judge/check_a_build.py ../my-service ../my-service-result.json
   ```

   It ends on `held: 2 of 7 judged`: the 6 moments, and the log line of a slow request. Then [do the same on a build of your own](ten-builds/README.md#judge-a-build-of-your-own).

The 6 bad moments and the 6 lines:

- [Make each moment happen](docs/six-bad-moments.md) on the code of ours that had the fault, one command each, and then on your own service.
- Paste [the 6 lines, with the line on cost corrected](ten-builds/where/six-lines.txt) that fit your service into your next request, and add one for each fault you find: the moment it breaks, and what has to hold. They leave out 2 lines the issue prints, on finished answers and on thinking tokens: [the request with all 5 of the issue's lines](prompts/name-the-bad-moments.txt) has them. We wrote them for the next request and didn't
  apply them all here: today's gateway still fails the fifth. A caller who hangs up on a stream leaves no log line and no cost, because the gateway doesn't close the model's call and nothing records the request ([SPEC.md](SPEC.md#13-not-in-this-version), section 13).
- Keep a moment as a test: [a file for each of the 5](#one-command-and-one-test-for-each-of-the-5-moments). [One block copies them](starter/README.md#keep-the-bad-moments-as-tests).
- [Find each of the issue's 5 moments](docs/six-bad-moments.md#the-issues-5-moments-and-our-6) among our 6, with a command for each.
- [Compare your log with the bill](docs/compare-with-the-bill.md), by model and day, once a month.
- [A request with the lines in it](prompts/name-the-bad-moments.txt), with your names in the angle brackets. It holds the 5 lines the issue prints. We never sent this one to an agent, and 4 of its lines no agent of ours ever got.
- [Which stand-in, when](docs/six-bad-moments.md#which-stand-in-when): `ask_twice.py` breaks an answer and lists the calls, and [examples/fake_gemini.py](examples/fake_gemini.py) answers whole for a run at $0.
- Read [what the 10 agents tested](ten-builds/tests-read.md), a row for each of their 103 tests, and [what the result rests on](ten-builds/result-in-detail.md).

The gateway:

- It sends an answer piece by piece when the request says `"stream": true`: [SPEC.md](SPEC.md#16-streaming), section 16, then [the 3 tickets](streaming-build/tickets/) and what [the month's page](docs/the-month.md#all-81-tasks) says of tasks 60 to 62.
- [The old version beside the new one](docs/ready.md#what-our-own-gateway-got), 200 questions a side on Cloud Run, and what that run can't tell.
- [The price of Part 5's change](docs/overnight.md), set beside its own runs, and [what a longer wait would have cost](results/part8-price-replay.txt).

Beside what the issue teaches:

- Count a month: `python3 measure/month.py` counts [our 81 tasks](docs/the-month.md) by their marks. [Score your agent's last 10](docs/the-month.md#score-your-own) the same way.
- Ask whether a service is ready: `python3 ready.py bar.json results/part8-full-new-waits.jsonl` reads our 3 targets on the new version's 200 answers. It says MET once and CAN'T SAY twice, so that one isn't shown ready.
  [The page](docs/ready.md) turns your own log into the file it reads.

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
It also leaves out Part 7's third call, which the next drawing has: when Google turns both calls away within 60 seconds of the request, the gateway waits 2 seconds and asks the
chosen model once more (SPEC.md, section 2, rule 5).
The cache key's "model" is the model the request was routed to. The drawing's `GET /healthz` is the path up to Part 5.
It is `GET /health` now, because on Cloud Run `/healthz` gets a 404 (SPEC.md, section 8).

Parts 6 and 7 each add an agent beside the service. In blue, what Part 7 adds: an agent that debugs from our logs and code, and a third call the gateway can make.
The last row is a change's way in: Part 5's agent makes it, Part 6's checker reads it before we merge it, and we still read each change it passes. The third call is an exception: the checker's file
[still refuses every third call](.agents/skills/checker/README.md), so another chat checked that change against [its pass mark](builder-test-part-7/pass-mark.txt). The
drawing shows how to run one, with the code the new lines call. Our own skill file here gets the new lines alone, the gap that let the $0 change through:

![The gateway's architecture after this issue. An app sends a request to a private gateway on Cloud Run. In green, from earlier parts: it checks and routes, asks Gemini, then the other model, writes one JSON log line and replies. New in blue: a third call after a 429 from both models. Also in blue: the logs of 3 runs and our code go to a debugging agent, which marks each cause PROVED with a line or GUESS with a test. In white, done by a person: our fix. Below, Part 5's agent makes a change, Part 6's checker reads it, and we merge it.](docs/images/part-7-architecture.png)

The next drawing and this paragraph are additions of this repo, and Part 8's issue has neither. Part 8's code completes the gateway. In blue, the 2 additions: the reply goes back piece by piece, and `ready.py`, outside the gateway, holds each wait against 3 targets:

![The gateway's architecture, complete. An app's request goes through checks and routes, then to one Gemini model, and to the other when the first one fails. New in Part 8's code, in blue: the reply goes back piece by piece as the model writes it, and ready.py, outside the gateway, holds each wait our benchmark times against 3 targets and says MET, MISSED or CAN'T SAY. The JSON log line, the debugging agent, the agent, the checker and our merge are from Parts 2 to 7.](docs/images/part-8-architecture.png)

The drawing of each earlier part is in [what each part added](docs/what-each-part-added.md).

## Run the tests

Part 8's stand-in and check say of builds 01 and 02 what their pages say, on 2026-12-31. The rehearsals that cost $0 last ran on 2026-12-26, before streaming came in. CI runs the tests and the rehearsals on Python 3.11 to 3.15. Part 4's deploy and baseline ran on Google Cloud on 2026-12-10. The deploy command put Part 6's code live on 2026-12-25, and the code with Part 7's third call and Part 8's streaming beside it on 2026-12-26, as a second service. The deploy script passes on 2 more settings since. The setup had fixes that have run only here: [docs/baseline.md](docs/baseline.md) marks the steps that never ran live.

[Find your part](#find-your-part) has the install, the check and what it prints, for today's code and for each part.

`scripts/verify.sh` refuses to run when anything in `tests/` changed since the last commit, so a
coding agent can't pass by editing a test and leaving it there. Make the commits yourself, and read the diff of
`tests/`, of `SPEC.md` and of the script first: once the agent commits its own edit, that edit is the last commit and the
check sees nothing. The script uses `.venv/bin/python` when the repo has one. On Windows, run it in WSL.

The tests of our measuring scripts and records sit outside `tests/`: run `python -m pytest measure`, then the same with `checker-test`,
with `starter-test shift/second/reread-open` and with `field-test`. The first takes about 4 minutes.
One command for all of them stops on an error, because 2 of the folders name their scripts alike.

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

The same gateway, with [a stand-in](examples/fake_gemini.py) in Gemini's place. No API key and no Google Cloud account. It uses ports 8399 and 8080: when
another program has one of them, `address already in use` is the first thing you see. Then run the last line, `kill`, put a free number in place of that one
everywhere below, and start again:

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
{"request_id": "cdd0e1499a1343fe9108e2e1e8eb0ed2", "model": "gemini-4-hydrogen", "cached": true, "fallback": false, "truncated": false, "status": 200, "latency_ms": 0.04129204899072647, "cost_usd": 0.0, "severity": "INFO", "errors": [], "stream": false, "first_token_ms": null, "interrupted": false, "model_version": null}
```

When nothing is printed, the gateway was still starting, which a first run can take more than 3 seconds to do. Paste the block again.

### Watch the third call for $0

Nobody can make Google refuse a call, so this stand-in does it. With `refuse` after its port it turns the first 2 calls for each prompt away. The gateway
waits 2 seconds, calls the first model again and gets its answer:

```
python3 examples/fake_gemini.py 8399 refuse & fake=$!
GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8399 GOOGLE_GENAI_USE_VERTEXAI=false MODEL_TIMEOUT_S=90 \
  FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15 \
  uvicorn --factory gateway.main:make_app --port 8080 --log-level warning > ../third-call.log & gateway=$!
sleep 3
if kill -0 $fake && kill -0 $gateway; then
  curl -s -o /dev/null localhost:8080/v1/generate -H 'content-type: application/json' -d '{"prompt": "What is a p99 latency?"}'
  kill $gateway $fake
  cat ../third-call.log && python -m measure.failed_calls ../third-call.log
else
  kill $gateway $fake; echo "STOPPED: port 8399 or 8080 is taken. Put a free number in place of it, everywhere in this block."
fi
```

The log line has status 200 and lists 2 failed calls, each with the `ms` it ran:

```text
{"request_id": "8c01ac62185e46059e6e15128412c54f", "model": "gemini-4-hydrogen", "cached": false, "fallback": false, "truncated": false, "status": 200, "latency_ms": 2042.0287908054888, "cost_usd": 0.0006600000000000001, "severity": "WARNING", "errors": [{"model": "gemini-4-hydrogen", "reason": "ClientError 429", "ms": 26}, {"model": "gemini-4-neon", "reason": "ClientError 429", "ms": 2}], "stream": false, "first_token_ms": null, "interrupted": false, "model_version": "gemini-4-hydrogen"}
requests 1: 1 with status 200
failed model calls 2
      1  gemini-4-hydrogen ClientError 429
      1  gemini-4-neon ClientError 429
requests the fallback saved 0
third calls made 1
requests the third call saved 1
requests whose 2 calls both ran out of time 0
```

These times are the stand-in's, never Gemini's. When another program has one of the 2 ports, the block ends on `STOPPED` and calls nothing.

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
third calls made 0
requests the third call saved 0
requests whose 2 calls both ran out of time 5
The answers took 0.0 s in the middle and 0.0 s at most.
How long does that kind of question usually take? If it is near your deadline or over it, raise MODEL_TIMEOUT_S. If it is far
under, those calls ran slow or stalled, and a longer deadline may only make the wait longer. No field of the log says which.
```

The baseline answers that question here: those 5 prompts take 2 seconds. Read that run's p99 too: it fell from 2.0 to 0.0 seconds, because the 5 slow requests failed and dropped out of it. A p99 on its own
would have called this run faster.

The real thing, on Cloud Run or on a service of your own, is in [docs/baseline.md](docs/baseline.md).

## What is wrong with this version

- The new version [isn't shown ready](docs/ready.md#what-our-own-gateway-got): it met 1 of our 3 targets, and 200 questions couldn't settle the other 2. Nobody waits on this gateway yet, and we haven't asked anyone how long they would.
- [A caller who leaves a streamed answer](docs/six-bad-moments.md#moment-5-the-caller-who-leaves) leaves no log line and no cost, and the model's call runs on. A plain request keeps both.
- [The default deadline is 20 seconds](SPEC.md#6-config-gatewayconfigpy), which lost almost half of a run. The deploy sets 90.
- The third call has never run against the real Gemini: in our 2 runs with it, [on 2026-12-25](field-test/benchmark-run/log.jsonl) and [on Cloud Run a day later](results/part8-full-new.json),
  Google turned no call away.
- [The third call waits once, for 2 seconds](docs/measurements.md#known-deviations), where Google advises a wait that grows. The 2 seconds and the
  60-second limit on it are our picks. Every wait is the same length, so requests refused together come back together, and a `Retry-After` header isn't read.
- The third call's wait holds one of the [40 threads](docs/baseline.md#2-deploy-it) that answer requests. With 80 requests refused at once on a stand-in, `GET /health`
  took 3.5 seconds, and next to nothing with the third call off. `RETRY_WITHIN_S=0` turns it off.
- The log line has no time of day. Cloud Logging adds one, as in Part 4's 2 logs in [results/](results/), and a laptop's log has none, so in Part 7's 661 lines we
  could only read bursts from their order.
- Part 7's builder ran a [refused `git commit`](builder-test-part-7/record.txt) again outside the app's sandbox, as the builder we tried in Part 6 had. Its rules forbid that since.
- Nothing limits how many requests make a third call at once. In a long shortage each one refused twice early sends one more call to the capacity that ran short.
- The biggest group of our lost requests, the 33 whose 2 calls both ran out of time, has [no cause yet](docs/debug-from-logs.md#5-close-each-guess), and no fix here reaches them.
  Our agents [named a test](field-test/agent-debug/README.md#what-to-know-before-you-quote-them) that could settle part of it, and [our first try](field-test/README.md) settled nothing: no call ran out of time, with less thinking or without. It was [our own limit](docs/debug-from-logs.md#5-close-each-guess) that stopped the calls.
  17 of them came in 2 slow stretches: `python field-test/bursts.py`.
- [The cache and the list behind `/metrics` grow without a limit](SPEC.md#13-not-in-this-version).
- [One model set in both places](docs/measurements.md#known-deviations) is priced at the `STRONG_` prices.
- [`auto` paid double for 71 of 135 answers](docs/baseline.md#2-deploy-it) that were no better.
- [Over 40 requests at once on one instance wait](docs/baseline.md#2-deploy-it), and the gateway's clock doesn't show it.
- [`GET /metrics` reads its numbers with no lock](checker-test/changes.txt) while requests write them, so one reply can mix 2 moments. A fix passes all
  102 tests of Part 6, change 7 of the checker's test, and isn't merged: this version keeps the gateway as Part 5 left it, but for the health path,
  Part 7's third call and Part 8's streaming.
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
| [tests/](tests/) | The 139 tests that hold the spec's rules. Only a person changes them |
| [scripts/](scripts/) | The check, the sign-in proxy to Cloud Run, Part 5's judge, and a search that stops a push holding a path of our Mac or a gap |
| [prompts/](prompts/) | The requests we sent our agents, and the ones for your own repo |
| [ten-builds/](ten-builds/) | Part 8's test: the 2 requests, the 10 services our agents built from them, the judge that makes 6 bad moments happen on a build, and `ask_twice.py`, the stand-in for a service of your own |
| [docs/](docs/) | The manuals of Part 4's baseline and Part 5's night, [our month's 81 tasks](docs/the-month.md), and the evidence of each part |
| [starter/](starter/) | Files to copy into your own repo |
| [.agents/skills/](.agents/skills/) | Our own checker's skill file, and those of the planner and the builder we tried beside it. [AGENTS.md](AGENTS.md) holds the rules all 3 share |
| [checker-test/](checker-test/) | Part 6's test of our own checker: 7 changes, the answers, the pass mark and every read |
| [starter-test/](starter-test/) | Every read of the 8 lines you can copy: 8 changes of ours, and 10 of Django and Celery under their own licenses |
| [planner-test/](planner-test/), [builder-test/](builder-test/) | The tests of the planner and the builder, which the issue doesn't teach |
| [shift/](shift/) | How to schedule an agent, our 2 scheduled shifts and what each left, and every later read of the change the checker wrongly passed |
| [field-test/](field-test/) | Part 7's 661 log lines, the record of 22 runs in which an agent debugged one failed request, the 14 answers on the lines alone, the answer key and the counts. Don't open an agent on it: the key is in it |
| [builder-test-part-7/](builder-test-part-7/) | The ticket for the third call, its pass mark and what the builder did |
| [gateways/](gateways/README.md) | LiteLLM, Bifrost and TensorZero with their answer cache on, in front of our stand-in: what each did with a cut-off answer, and how to run it again for $0 |
| [failures-count/](failures-count/README.md) | 120 public failures drawn at random, and how many are one of the 5 moments |
| [streaming-build/](streaming-build/README.md) | The 3 tickets for streaming, one agent's plan with what it leaves out, and how the 3 agents were started |
| [examples/](examples/) | A stand-in for Gemini that answers whole, the rehearsal, a made-up service, the 5 bad moments kept as tests in 5 files, and tests to add |
| [bench/](bench/), [evals/](evals/) | What the benchmark sends: 200 prompts, 20 eval cases, and the template for your own service |
| [measure/](measure/) | The commands that measure, compare and replay, with their own tests |
| [results/](results/) | What those commands recorded, and our agents' own words |
| [deploy/](deploy/) | The script that puts the gateway on Cloud Run |
| `gateway-sketch.png` | The architecture sketch again, a copy of `docs/images/gateway.png`, where Part 1's request looks for it |

## When a step fails

[Open an issue](https://github.com/paolo-perrone/from-spec-to-production/issues) with the command, its last lines and your part. Your own
baseline is welcome there too, or in the comments of the part you followed.
