# Where each printed number comes from

The numbers the course prints come from files in `results/`, written by commands in this repo unless this
section names another source.
`python -m measure.run` (SPEC.md, section 12) records the time, the commit and the exact command.
`python -m gateway.bench` records the time, its settings, the commit, the Python version, a hash of the
prompt and eval files, and one row per request. `scripts/verify.sh` logs each of its own runs there too,
refusals included, in `results/verify-log.jsonl`, which each checkout keeps to itself. Which older files
record less, and which printed numbers have no file, is listed under [Known deviations](#known-deviations).

Part 5's files: the old code's 3 runs, [results/part5-old-1.json](../results/part5-old-1.json) to
`part5-old-3.json` (best uncached p99 138.8 s); the night's log,
[results/part5-night-log.jsonl](../results/part5-night-log.jsonl); the third run of the kept change, which we
paid for, [results/part5-finish-try3.json](../results/part5-finish-try3.json) (91.6 s); the 10 questions asked
of the old code and of the Dec 11 change, [results/part5-answers-1.json](../results/part5-answers-1.json)
(4,800 words against 1,654, the job queue answer 512 against 152); and the old code's run on the trial's 20
questions, [results/part5-trial-old.json](../results/part5-trial-old.json) (161.2 s). The issue's line for the
gateway, in "Decide what the change is worth", averages each side's 3 runs, the old code's 3 files, then the kept
change's 2 runs in the night's log and its third: the typical answer 30.0 s and 23.0 s, the slowest 1% 145.6 s and
95.6 s, 17 and 11 failures of 200, an eval pass rate of 90% and 95%, and full answers both times, 528 and 530 words,
with code in 39% and 37% of them; the old code's answer cost $0.0309, and the change's, with every call counted, is
in the table below. In these copies the prompt
and eval files are named by their place in this repo, in place of our Mac's paths; their hashes are as recorded,
and the trial's are [bench/trial-prompts.jsonl](../bench/trial-prompts.jsonl) and
[evals/trial-cases.jsonl](../evals/trial-cases.jsonl). Their p99 is the gateway's own `latency_ms`:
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

Part 1's files hold what its issue prints, copied on 2026-12-24 from our records of the runs of 2026-12-02:
[results/part1-one-sentence-run.json](../results/part1-one-sentence-run.json), the gateway the agent wrote from one
sentence (2,043 lines, 19 tests, and the lines behind each pick), with all its code and tests in
[results/part1-one-sentence-gateway/](../results/part1-one-sentence-gateway/), and
[results/part1-plan-run.json](../results/part1-plan-run.json), the plan request, our one comment, the line it changed, and
the 52 tests failing in 0.83 s. The agent's whole plan is in [results/part1-plan.md](../results/part1-plan.md).

2 runs were made after the issues, on 2026-12-25, and no issue prints them: [an agent that finished Part 1's
gateway](../results/part1-finished-build.md), and [one that saved 94 breaks of Part 2's in a file](../results/part2-breaks-2.md), which our script
made again with the same result.

Part 2's file, [results/part2-runs.json](../results/part2-runs.json), holds its runs of 2026-12-03 to 2026-12-05: the build,
the 22-second fix, the 15-minute run that found 29 of the 47 breaks missed, and the 21 tests the agent wrote after. The check
script's log of that run is [results/part2-agent-verify-log.jsonl](../results/part2-agent-verify-log.jsonl), 50 lines: a first
run that failed without the repo's environment, 47 with a break in (18 failed, 29 passed), and 2 with none. When we made the
47 again by script that day, 3 of them (rows 18, 19 and 20) were recorded in a form that made no break; the list here is
corrected, and `python -m measure.sweep` gives the same 18 and 29. The
study its first section cites, of 435 agent reports, is [arXiv 2611.25760](https://arxiv.org/abs/2611.25760).

Part 3's file, [results/part3-runs.json](../results/part3-runs.json), holds its run of 2026-12-05: when each agent planned,
started and finished, what its checks printed, and the merge. The 9 minutes 10 seconds were measured. **The 17 to 19 minutes for one
agent are an estimate:** we never ran one agent on all 3 jobs, and the file shows how we worked it out from the 3 agents' own
seconds. It holds no time for reading that agent's plan and changes, while the 9 minutes 10 seconds hold ours. The check script's log from each worktree is in
[results/part3-agent-verify-logs.jsonl](../results/part3-agent-verify-logs.jsonl), 59 runs. They name commit `d3781cb`, our own copy
of this repo's `82194e6`: the same files under another name. The 3
plans and reports, word for word, are in [results/part3-agent-reports.md](../results/part3-agent-reports.md), and each break with
its counts, 6 of 7 and 16 of 18 for the model left out of the key among them, is in [part-3-breaks.md](part-3-breaks.md).

Part 4's files: the thinking probe, [results/thinking-gemini-4-hydrogen.json](../results/thinking-gemini-4-hydrogen.json); the
first screening's counts, [results/build1-screening-1-timeouts.json](../results/build1-screening-1-timeouts.json); the screening
at 90 seconds, [results/build1-eval-screen-4.json](../results/build1-eval-screen-4.json); the first request after a quiet spell
and the cache, [results/real-traffic-1.json](../results/real-traffic-1.json); the baseline,
[results/bench-baseline-1.json](../results/bench-baseline-1.json); and the agents' plans and walkthroughs with the 10 times we
stepped in, [results/part4-agents.md](../results/part4-agents.md).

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

Part 6's numbers come from the 2 tests of a checker, from the reads of one broken change, and from 10 changes of 2 other projects. Every command below runs from the top folder of this repo, in its
environment, calls no model and costs $0. CI runs every grading and counting command, the replay and
the 3 faults, and fails when one of their main numbers moves.

| Number | Where the issue prints it | Source |
|---|---|---|
| An answer that costs, by our estimate, at least 11% more, and the change's 129 added lines | See What a Second Agent Can Catch | The low end of the estimate in the last row of Part 5's table above, rounded, and `git apply --stat examples/night-change.patch` |
| 70 right reads of 70: 7 changes, 5 reads of each on 2 models, 2 of the 7 held back. The pass mark: 5 of 5 on a flawed change, 4 of 5 on a good one | Test Your Checker on Changes You Already Know | `python checker-test/grade_reads.py checker-test/reads/reads.jsonl`, and [pass-mark.txt](../checker-test/pass-mark.txt). Readers who wrote none of the answers read all 70 answers and overturned no grade, so `reads/rulings.jsonl`, where the pass mark puts an overturned grade, does not exist |
| 3 more reads in Antigravity on Gemini Hydrogen, all right by our reading | Test Your Checker on Changes You Already Know | [in-the-app.txt](../checker-test/reads/in-the-app.txt), copied from the app's records. 2 of the 3, changes 6 and 7, had an answer we held. The other read the health check's change before we merged it, with no answer written first. They ran on the app's high setting, and the 70 on medium |
| A second fault in the overnight change that the checker missed: an error the gateway doesn't know ends in a 500 with no log line | Test Your Checker on Changes You Already Know | The line on Part 5's overnight change that `python shift/second/show_faults.py` prints. None of the 60 reads of change 1 in [reads.jsonl](../checker-test/reads/reads.jsonl) by our own checker names it |
| 102 of 102 tests pass on 3 of the 4 flawed changes, and 101 of 102 on the first hour's change | Test Your Checker on Changes You Already Know | `git apply` each of the 4 diffs in [checker-test/changes/](../checker-test/changes/), numbers 1, 2, 3 and 6, on a clean checkout, then `scripts/verify.sh` |
| Change 1 refused for the uncounted call in 10 reads of 10 with the rule, 0 without it, and 10 with the rule and the author's report, the same on both models. Without the rule, Gemini Neon noted the call in 3 reads and Gemini Hydrogen in 0 | Write a Rule for Each Fault You Find | The same command, its last 6 lines. They also show that all 20 reads without the rule still refused the change, for its other faults, which `--findings` prints |
| 3 faults in the change the checker passed. In one, the log line holds the cost of a paid call and `/metrics` holds $0 | Show Your Checker the Code a Change Calls | `python shift/second/show_faults.py`, on a stand-in for Gemini, with no model called. It applies [the change](../shift/second/record/change.diff) to a copy of the code it was written on and prints each fault: $0.002 in the log line and $0 in `/metrics`, the 2 calls' $0.0022 filed under the strong model, and a 500 with no log line where the code before the change answers 200. [shift/second/record/README.txt](../shift/second/record/README.txt) lists the 3 |
| All 106 tests pass on that change, 4 of them written for the job | Show Your Checker the Code a Change Calls | [builder.txt](../shift/second/record/builder.txt). The table below has the commands that show it |
| The same change read again: the lost cost named in 0 of 19 reads from a plain diff, all 19 a PASS, and in 18 of 18 with `git diff -W`, all 18 a REFUSE. 20 of the 37 reads are Gemini Hydrogen's and 17 Gemini Neon's | See What a Second Agent Can Catch, and Show Your Checker the Code a Change Calls | `python shift/second/reread/count_reads.py`, and [pass-mark.txt](../shift/second/reread/pass-mark.txt), written before the reads of each kind. It is one broken change |
| The checker's 3 good changes read again with `git diff -W`: all 30 reads a PASS, 5 of each change on each model, 15 on Gemini Hydrogen and 15 on Gemini Neon | Show Your Checker the Code a Change Calls, and the FAQ | `python shift/second/reread-good/count_good_reads.py`, and [pass-mark.txt](../shift/second/reread-good/pass-mark.txt), written before the reads. They are 3 changes of one gateway, all 3 inside the same function, read by script and never in the app. No answer was a REFUSE, so none was read by hand |
| With `-W`, the second fault, 2 calls' cost filed under one model: a finding in 2 of Gemini Neon's 8 reads, a note in the other 6, and in none of Gemini Hydrogen's 10. The third fault in none of the 18 | Show Your Checker the Code a Change Calls | [reads-whole-functions.jsonl](../shift/second/reread/reads-whole-functions.jsonl), read by hand |
| $13.78 for all 128 reads of the checker's test: $4.76 for the first 5 changes (50 reads) and $1.12 for the 2 held back (20), so $5.88 for the 70 graded reads, $1.64 of it on Gemini Hydrogen and $4.24 on Gemini Neon; then $7.71 for 50 more reads of change 1 in 3 ways, and $0.19 for the 8 reads of the 8-line checker | not printed in the issue | The sum of `cost_usd` in [reads.jsonl](../checker-test/reads/reads.jsonl) over the rows of each `stage`: `first`, `held-back`, `ways` and `starter`. All 128 rows have `kind` `read`. Each read's tokens at the prices we list. The `--cap` of [run_reads.py](../checker-test/run_reads.py) counts all 4 stages together |
| $6.12 for the 37 reads: $2.61 for the 19 and $3.51 for the 18 | not printed in the issue | The sum of `cost_usd` in [reads.jsonl](../shift/second/reread/reads.jsonl) and in `reads-whole-functions.jsonl`, each read's tokens at the prices we list. 3 reads of the 40 we planned were not made, because one more could have passed the cap |
| $2.61 for the 30 reads of the 3 good changes with `-W` | not printed in the issue | The sum of `cost_usd` in [reads.jsonl](../shift/second/reread-good/reads.jsonl), each read's tokens at the prices we list. The cap was $4.00 |
| 4 to 7 findings a read on change 1 | not printed in the issue | The grading command with `--findings`, Gemini Hydrogen's 10 reads with the rule |
| The checker of 8 lines: 8 right reads of 8, on changes 1 and 5, all from plain diffs | not printed in the issue | 4 by script, once on each model, and 4 in the app on Gemini Hydrogen, in [app-answers/](../starter/example/checker/app-answers/): `cd starter/example/checker && python ../../scripts/checker_test.py key.txt app-answers` prints `MARK MET: 2 of 2 changes.` The 4 by script are the last 4 rows of [reads.jsonl](../checker-test/reads/reads.jsonl), read by hand. 4 earlier rows, `"stage": "starter"` too, hold the same test on the wording before, also right |
| The 8 lines on 8 changes with 10 rules: Gemini Neon 40 right reads of 40, Gemini Hydrogen 35 of 40, all 5 wrong ones a PASS on change 8 with its fault in a note | Run an 8-Line Checker on Your Own Changes | `python starter-test/grade_8line.py`, and [pass-mark.txt](../starter-test/pass-mark.txt) |
| With an 11th rule: change 8 refused in 5 reads of 5 on each model, and on Gemini Hydrogen the other 7 changes right in 35 of 35 | Run an 8-Line Checker on Your Own Changes | `python starter-test/grade_8line.py new-rule`, then `new-rule-good` and `new-rule-bad` |
| From the plain diff with the repo's files open: the lost cost named in 14 reads of 14, 8 on Gemini Hydrogen and 6 on Gemini Neon, of 20 planned | Show Your Checker the Code a Change Calls, and the FAQ | `python shift/second/reread-open/grade_repo.py`, and [pass-mark.txt](../shift/second/reread-open/pass-mark.txt). A read whose cost the cap stopped is a row of its own. An agent that made none of the reads read each finding, and all 14 name the fault for its real reason |
| A read on Gemini Hydrogen: 24 cents with the repo's files open, 11 with `git diff -W`. On Gemini Neon 74 and 31 | Show Your Checker the Code a Change Calls (Hydrogen's 2) | The average `cost_usd` of the finished reads in [reread-open/reads.jsonl](../shift/second/reread-open/reads.jsonl) and in `reads-whole-functions.jsonl`, each read's tokens at the prices we list |
| 6 real bugs and 4 good changes of Django and Celery, read by the 8 lines with 10 rules a project: Gemini Neon refused 2 of the 6 in every read and Gemini Hydrogen 1. Of the 2 bugs a rule covered, 2 and 1. Of the 4 no rule covered, 0 and 0. None of the 4 good changes refused in 40 reads | See What a Second Agent Can Catch, Run an 8-Line Checker on Your Own Changes, and the FAQ | `python starter-test/unseen-bugs/grade_unseen.py --table`, and [pass-mark.txt](../starter-test/unseen-bugs/pass-mark.txt). An agent that built none of it read all 100 answers and judged which faults a rule covers, after the reads: [the page](../starter-test/unseen-bugs/README.md) says which of its calls can be argued |
| A bug no rule covered, in a note in all 5 of Gemini Neon's reads (`r1-bad-3`), and one a rule covered, in a note in all 5 of Gemini Hydrogen's (`r1-bad-1`) | Run an 8-Line Checker on Your Own Changes | The same command |
| $3.55 for those 100 reads | not printed in the issue | The sum of `cost_usd` in [reads.jsonl](../starter-test/unseen-bugs/reads.jsonl), each read's tokens at the prices we list |
| At least 13 commands that ran on our first shift and weren't on its list of allowed commands, all read-only | Put Your Checker on a Schedule | [shift/record/commands.txt](../shift/record/commands.txt), which holds both lists, copied from the app's own records, which this repo doesn't hold |
| 62 of 661 requests with no answer | The One Thing to Remember | `python planner-test/count_lines.py planner-test/lines/run-*.jsonl` |
| $5.11 for the 125 reads of the 8 lines, and $7.94 for the reads with the files open, the ones the cap stopped included | not printed in the issue | The sums of `cost_usd` in the 4 `reads.jsonl` of [starter-test/](../starter-test/) and in [reads.jsonl](../shift/second/reread-open/reads.jsonl), each read's tokens at the prices we list |

The issue also cites a study of 8 models, SWE-PRBench ([arXiv 2603.26130](https://arxiv.org/abs/2603.26130)): the 31% and the models that did worse with more files are its
numbers and none of ours. The FAQ's study of 278,790 review conversations on GitHub is [arXiv 2603.15911](https://arxiv.org/abs/2603.15911), a 2026 paper: what
the issue says of it comes from its abstract.

These are true and were run, and the issue doesn't teach them: the planner, the builder and the 2 shifts we tried around the checker.

| Number | Source |
|---|---|
| 661 requests, 62 with no answer, 95 over 90 seconds. 51 are in both counts | `python planner-test/count_lines.py planner-test/lines/run-*.jsonl` |
| 5, 31 and 15 failures of 200, 17 on average, beside the 62 | `errors` in [results/part5-old-1.json](../results/part5-old-1.json) to `part5-old-3.json`. The logs hold 12, 32 and 18, because they also hold 11 quality questions that got no answer |
| 2 marks of 3 for the planner's ticket, on each model | [planner-test/grades.txt](../planner-test/grades.txt), graded by hand |
| The health check: 101 of 102 tests before the change, 63 seconds for the builder, and a live path that answers | [builder-test/record.txt](../builder-test/record.txt). `git checkout part-6 && git checkout part-5 -- gateway/app.py`, then `scripts/verify.sh`, gives the 101, and `git checkout HEAD -- gateway` puts the code back. The deploy and the live call have no file here |
| The first shift: 3 minutes 18 seconds, 2 tickets handed back, no change | [shift/record/](../shift/record/README.txt), 17:22:44 to 17:26:02 |
| The second shift: 3 minutes 5 seconds, one file changed, 128 lines added and 46 removed, and the checker's PASS | [shift/second/record/](../shift/second/record/README.txt), 19:42:59 to 19:46:04, and `git apply --stat shift/second/record/change.diff` |
| 105 of 106 tests pass before the second shift's change, and 106 of 106 with it | `shift/second/make_folders.sh HEAD ../second-shift` stops unless today's code passes 105 of the 106. Then, in `../second-shift/builder`, `git apply` [the change](../shift/second/record/change.diff) and run `scripts/verify.sh` |
| The second call at 81 seconds: 79 of the 95 slow requests end about 7 seconds sooner, 39 of them still with no answer and none under 90 seconds, and 7 others end about 40 seconds later | `python -m measure.second_call_replay`, an estimate from the logs. [The script](../measure/second_call_replay.py) opens on what it assumes, and its output ends on how far each assumption can move the numbers |

To try the version that starts its second call at 81 seconds, put its patch on a clean checkout and run the check. We have never run it on Gemini:

```
git apply examples/second-call-at-81-seconds.patch
scripts/verify.sh
git apply -R examples/second-call-at-81-seconds.patch
```

The check ends on `OK: all 102 tests passed, tests/ unchanged.`, and the last line takes the patch out again.

These numbers come from the app's own records, which this repo doesn't hold: the 12 seconds Gemini Hydrogen's planner took, the 4 times
the second builder looked for the slow requests (3 found none and 1 stopped on an error), the 6 to 8 seconds of each read of the 8-line
checker in the app, and the last 5 lines an agent read from the live gateway's log.

## Known deviations

Where this repo differs from what Part 4 ran, printed or advised, in one place (Part 5's files are listed above):

- **The laptop request is untested with an API key.** On 2026-12-10, with a placeholder key, the gateway
  started on a laptop and answered `/healthz` and `/metrics`. On 2026-12-16 it answered real requests on
  our Mac, signed in to a Google Cloud project, never with a key. Its model ids and prices are the ones the deployed gateway ran with on
  Gemini Enterprise Agent Platform; we have not checked them on the Gemini Developer API, the route an
  API key takes.
- **An agent wrote the 200 prompts and the 150 candidate questions.** Its request is in
  [prompts/build-a-gateway-with-4-agents.md](../prompts/build-a-gateway-with-4-agents.md). 20 of the 40 long prompts open the same 2
  ways, and are filled with made-up logs and code, so the p99 is that mix's and no real team's.
- **The baseline's cost leaves out failed calls.** The $0.0300 is the average of the 177 answers. The gateway recorded $0 for the
  44 calls that failed, which Google may have billed.
- **The second screening's record holds counts and no answers.** SPEC.md, section 12, says a screening keeps every answer. The
  script has done so since; [results/build1-eval-screen-4.json](../results/build1-eval-screen-4.json) is older, so nobody can grade
  its answers again.
- **Prompt 151.** Prompt 151 of `bench/prompts.jsonl` differs by one word from the prompt our baseline
  sent: the name of one password-hashing function.
- **The baseline file is older than the benchmark here.** It names no commit, Python version or file
  hash, and keeps no row per request. The gateway's own log lines of that run do:
  [results/bench-baseline-1-log.jsonl](../results/bench-baseline-1-log.jsonl), copied from Cloud Run on 2026-12-25, holds 219 of its 220
  requests, 199 prompts and then the 20 eval cases. A test in `measure/` computes the p50, the p99 and the cost again from it, and gets
  the recorded numbers to the last digit. The baseline ran the benchmark as of commit `2a91a26`, the last
  commit before the run, against a service built from commit `5455cfa`: the deployed container's code
  matches that commit file for file.
- **Part 4's 2 scripts ran as earlier copies.** `python -m measure.thinking_probe` (the first real call
  to Gemini) and `python -m measure.real_traffic` (the first request after a quiet spell, and the
  cache): their 2 files leave out the service's address and the project's name, and the real-traffic
  file records no command.
- **The first screening's counts were read while it ran.** Its 1,222 log lines, 588 of them failures, are in
  [results/build1-screening-1-log.jsonl](../results/build1-screening-1-log.jsonl), copied from Cloud Run on 2026-12-25. The 545 of 594
  failed model calls that Gemini stopped at the 20-second deadline are a first look at 300 of the failures, and the one question that
  took 21.5 and 33.7 seconds after the fix came later: both are in
  [results/build1-screening-1-timeouts.json](../results/build1-screening-1-timeouts.json). Count all 588 with
  `python -m measure.failed_calls results/build1-screening-1-log.jsonl`.
- **The failed prompt that is in no log.** The baseline lost 23 of 200 prompts. The log holds 22 of them, with the 44 model calls that
  failed behind them, and the 24 answers the fallback saved. The other prompt never reached Cloud Run.
- **One number read from Cloud Run's logs has no file here:** the one instance that served all 140 requests of the cache test.
- **The gateway does not wait and retry after a 429.** Its only answer to a 429 is the other model, at
  the same global endpoint, so when Google's shared capacity runs short both calls can fail, as both
  calls of the baseline's 20th eval case did. Part 4's issue advises your own gateway to retry a 429
  after a short wait that doubles with each try; this gateway does not.
  [examples/wait_and_retry.py](../examples/wait_and_retry.py) is that advice as a file to copy.
- **The gateway takes one model in both places, and then gets the cost wrong.** With `FAST_MODEL` and `STRONG_MODEL` the same, it prices
  every answer at the `STRONG_` prices, and its fallback asks the model that just failed. The code is as Part 4 measured it, so
  `deploy/cloud-run.sh` refuses that in its place. On a laptop nothing does.
- **2 leftovers in how it starts.** `gateway/main.py` looks for `from_env` in 3 places, from when 3 agents worked apart; the first
  always answers. The container also holds `measure/`, which the service never uses.
- **The gateway's clock misses a queue.** An instance takes up to 80 requests at once and works on 40 at a time, and
  `latency_ms` starts when the work does. With 80 at once, half of them wait for a whole model call that `latency_ms` never shows.
  The baseline sent 5 at once, so it met no queue. SPEC.md, section 4, asks for the time since the request arrived.
- **The log says which calls failed, and not how long each call took or how many tokens it used.** So the log alone can't give the
  time a model needs, or split a cost into thinking and answer.
