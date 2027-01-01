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

The 3 trials of 2026-12-16 whole, for Part 8, because they are the only runs with only the thinking level changed: each has its
answers and its log lines, 27, 23 and 23, with the web server's own lines left out of the logs. `part5-trial-old` is the old code,
[part5-trial-hydrogen-low](../results/part5-trial-hydrogen-low-answers.jsonl) the same with low thinking on Gemini 4 Hydrogen, and
[part5-trial-both-low](../results/part5-trial-both-low-answers.jsonl) with low thinking on both models. They ran on the 20 trial questions and
3 test questions, 24 minutes and 2 hours apart. 8 of the old code's 27 first calls ran out of time, 6 on Hydrogen and 2 on Neon, so
their typical times don't compare; the 10 short questions Hydrogen answered at the first try in all 3 do.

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
| An answer costs an estimated $0.0343 to $0.0360 with every call counted, against the old code's $0.0309: 11 to 17% more, over the 10% limit | See what one night can get you, and Decide what the change is worth. Both first said 11 to 17%, and now say 21 to 27%, [beside its own runs](#the-price-of-part-5s-change-set-beside-its-own-runs) | The gateway's logs of the kept change's 3 runs: each call the meter left out is priced at its run's average answer, the low end counting the second model's calls thrown away, the high end also the first model's calls left running; only Google's bill holds the true cost |

Part 6's numbers come from the 2 tests of a checker, from the reads of one broken change, and from 10 changes of 2 other projects. Every command below runs from the top folder of this repo, in its
environment, calls no model and costs $0. CI runs every grading and counting command, the replay and
the 3 faults, and fails when one of their main numbers moves.

| Number | Where the issue prints it | Source |
|---|---|---|
| An answer that costs, by our estimate, at least 11% more, and the change's 129 added lines | See What a Second Agent Can Catch | The low end of the estimate in the last row of Part 5's table above, rounded, and `git apply --stat examples/night-change.patch` |
| 70 right reads of 70: 7 changes, 5 reads of each on 2 models, 2 of the 7 held back. The pass mark: 5 of 5 on a flawed change, 4 of 5 on a good one | Test Your Checker on Changes You Already Know | `python checker-test/grade_reads.py checker-test/reads/reads.jsonl`, and [pass-mark.txt](../checker-test/pass-mark.txt). Readers who wrote none of the answers read all 70 answers and overturned no grade, so `reads/rulings.jsonl`, where the pass mark puts an overturned grade, does not exist |
| 3 more reads in Antigravity on Gemini Hydrogen, all right by our reading | Test Your Checker on Changes You Already Know | [in-the-app.txt](../checker-test/reads/in-the-app.txt), copied from the app's records. 2 of the 3, changes 6 and 7, had an answer we held. The other read the health check's change before we merged it, with no answer written first. They ran on the app's high setting, and the 70 on medium |
| A second fault in the overnight change that the checker missed: an error the gateway doesn't know ends in a 500 with no log line | Test Your Checker on Changes You Already Know | The line on Part 5's overnight change that `python shift/second/show_faults.py` prints. None of the 60 reads of change 1 in [reads.jsonl](../checker-test/reads/reads.jsonl) by our own checker names it |
| 102 of 102 tests pass on 3 of the 4 flawed changes, and 101 of 102 on the first hour's change | Test Your Checker on Changes You Already Know | `git apply` each of the 4 diffs in [checker-test/changes/](../checker-test/changes/), numbers 1, 2, 3 and 6, on a clean checkout of `git switch --detach part-6`, then `scripts/verify.sh` |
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
| The health check: 101 of 102 tests before the change, 63 seconds for the builder, and a live path that answers | [builder-test/record.txt](../builder-test/record.txt). `git checkout part-6 && git checkout part-5 -- gateway/app.py`, then `scripts/verify.sh`, gives the 101, and `git checkout HEAD -- gateway` puts the code back. `git switch main` brings you back. The deploy and the live call have no file here |
| The first shift: 3 minutes 18 seconds, 2 tickets handed back, no change | [shift/record/](../shift/record/README.txt), 17:22:44 to 17:26:02 |
| The second shift: 3 minutes 5 seconds, one file changed, 128 lines added and 46 removed, and the checker's PASS | [shift/second/record/](../shift/second/record/README.txt), 19:42:59 to 19:46:04, and `git apply --stat shift/second/record/change.diff` |
| 105 of 106 tests pass before the second shift's change, and 106 of 106 with it | `shift/second/make_folders.sh part-6 ../second-shift` stops unless Part 6's code passes 105 of the 106. Then, in `../second-shift/builder`, `git apply` [the change](../shift/second/record/change.diff) and run `scripts/verify.sh` |
| The second call at 81 seconds: 79 of the 95 slow requests end about 7 seconds sooner, 39 of them still with no answer and none under 90 seconds, and 7 others end about 40 seconds later | `python -m measure.second_call_replay`, an estimate from the logs. [The script](../measure/second_call_replay.py) opens on what it assumes, and its output ends on how far each assumption can move the numbers |

To try the version that starts its second call at 81 seconds, put its patch on a clean checkout of Part 6's code and run the check. We have never run it on Gemini:

```
git switch --detach part-6
git apply examples/second-call-at-81-seconds.patch
scripts/verify.sh
git apply -R examples/second-call-at-81-seconds.patch
git switch main
```

The check ends on `OK: all 102 tests passed, tests/ unchanged.`, and the last 2 lines take the patch out again and bring you back. These
patches are written for the gateway as Part 6 left it. Part 7 changed the lines they touch, so they don't apply on `main`.

These numbers come from the app's own records, which this repo doesn't hold: the 12 seconds Gemini Hydrogen's planner took, the 4 times
the second builder looked for the slow requests (3 found none and 1 stopped on an error), the 6 to 8 seconds of each read of the 8-line
checker in the app, and the last 5 lines an agent read from the live gateway's log.

Part 7's numbers come from [field-test/](../field-test/). Every command below runs from the top folder of this repo, calls no model and costs $0.
CI runs the 7 counting scripts, the script that reads the 22 runs, the count of the 62, the count of the 2 reads in the app and the count of the benchmark run, and fails when one of their numbers moves.

| Number | Source |
|---|---|
| 661 requests in 3 runs of 220, 221 and 220, and 62 with no answer: 12, 32 and 18 | [key-counts.txt](../field-test/key-counts.txt), and `grep -c '"status": 502' field-test/lines.jsonl` for the 62. The answer key was made from the runs' whole logs, which are not here; the 661 request lines are, in [lines.jsonl](../field-test/lines.jsonl) |
| One lost request: 176.2 seconds, 2 calls that each ended on a 504, no answer. Its question in the 2 other runs: answered on the first call, in 35.1 and 28.9 seconds | `grep 3468d881 field-test/lines.jsonl`, then `grep -e 009e97f9 -e 80ce1717 field-test/lines.jsonl`. `grep -F "deadlock detected" field-test/questions.jsonl` ties the 3 to one question |
| 10 runs of an agent on that request: 2 a model with each of 2 prompts, then 2 more on Gemini Neon without our spec's hint. When each saw the 2 answers and the 90-second limit, when it began its last answer, and its marks | `python field-test/agent-debug/read_run.py`, from the app's records in [field-test/agent-debug/](../field-test/agent-debug/README.md). A step's second is when it began. The first run began its last answer at 44 seconds and was done at 58, by the time the app last wrote to its file: that time isn't in the record |
| 2 runs of an agent on another request, 1 a model: its answer was cut off at our own limit of 256 + 8,192 tokens, PROVED in both, and what used the tokens up, GUESS in both. Of the 661 requests, 6 got a cut-off answer | The same script, its second table and its last line. `grep 17f48308 field-test/lines.jsonl` prints the request's line, with `"truncated": true` |
| Gemini Neon failed on 56 of 85 calls as the fallback, 66%, and on 30 of 150 when it was asked first, 20% | The same script, from our 661 lines. 2 runs on Gemini Neon gave these numbers |
| No charge for the first 8 runs | The app ran on a plan we pay for by the month. There is no file for it here. The 14 later runs used the same app. The 10 on 5 failures had no charge either, and for the 4 between we haven't looked one up |
| "Both returned `ServerError 504`", what a plain question about a file of 124 lines got back on that request | [hydrogen-plain-2.txt](../field-test/reads/answers/hydrogen-plain-2.txt), line 7 |
| The issue's picture of one answer cut into 3 claims, 1 PROVED and 2 GUESS | the end of `python3 field-test/agent-debug/read_run.py marked-hydrogen-2` |
| The first agent's steps at 5, 8, 13, 20 and 23 seconds, and 33 failures like ours: 7, 15 and 11 by run | `python3 field-test/agent-debug/read_run.py hydrogen-1`. A step's second is when it began |
| Log lines 37, 38, 44, 48 and 49 of run 1 hold a failed call | `head -60 field-test/lines.jsonl \| grep -n reason \| cut -d: -f1` |
| An answer cut off in 2 of 3 runs, at our own limit of 256 + 8,192 = 8,448 tokens | [7 commands](debug-from-logs.md#with-the-code-beside-the-log-give-your-agent-the-folder), after "2 more runs". The question lists 13 Kubernetes deployments: `grep 17f48308 field-test/questions.jsonl \| grep -o 'kind: Deployment' \| wc -l` |
| That 8,192 checked on 10 short questions | [part-4-guesses.md](part-4-guesses.md), from [thinking-gemini-4-hydrogen.json](../results/thinking-gemini-4-hydrogen.json) |
| With less thinking, 0 of 220 first calls to Gemini Hydrogen ran out of time, and 0 of 170 on the old gateway the same day | `python field-test/less_thinking.py`, from the 2 services' own lines. The new version also sends every request to Gemini Hydrogen first and streams its answers |
| A 60-second limit could save 39 lost requests at most | The same 39 as in the row on the 79 first calls below: `python field-test/second_call.py` |
| 10 runs on 5 failures: no cause marked PROVED without a line that shows it, 23 PROVED and 19 GUESS. By a strict count, 4 of the 10 | [Every mark, the key and the limits](../field-test/agent-debug/README.md#the-10-runs-on-5-failures). `python3 field-test/agent-debug/read_run.py` counts the marks. That each cited line holds was read by 2 agents of ours |
| In the explanations above their marks, 5 of those 10 cite a wrong line | [Point 7 of the limits](../field-test/agent-debug/README.md#the-10-runs-on-5-failures) names each. `python3 field-test/agent-debug/read_run.py marks-3-hydrogen` prints one: it gives line 74 of the deploy script for the prices, which stand on line 82. `git show part-4:deploy/cloud-run.sh \| sed -n '74p;82p'` prints both |
| What each of the first 12 runs gave as a cause, and whether as a fact | [what-we-wrote-down.md](../field-test/agent-debug/what-we-wrote-down.md), from the records beside it |
| Of the 62: 33 ran out of time twice, 15 were turned away twice, 14 had one of each. The 33 took 174.9 to 177.8 seconds | [key-counts.txt](../field-test/key-counts.txt), and [key.jsonl](../field-test/key.jsonl), one row a request |
| The 33 questions answered inside the limit in at least 1 of our 2 other runs, 26 in both; the middle answer 27.5 seconds, the slowest 82.3. One of them: no answer after 177.8 seconds, and 27.1 in another run | `python field-test/other_run.py`, its first lines |
| 38 of the 62, and 17 of the 33, in 98 of the 661 lines, where Gemini Hydrogen took 27 ms a token against 12 elsewhere. 20 failed requests right after another one, against 6.5 by chance. Tokens against seconds on the first answers: 0.01 for Gemini Hydrogen, 0.75 for Gemini Neon | `python field-test/bursts.py`. The 2 stretches were picked after looking, and the tokens are worked out from each line's cost |
| Of 546 first answers, 160 cut off by a limit of 45 seconds, 96 by 60, 40 by 70 and 7 by 80. When 79 first calls ran out of time, the other model answered 40 | `python field-test/shorter_limit.py` |
| About half of the 96 lost with a 60-second limit | 96 × 39 / 79 is 47: when 79 first calls ran out of time, the other model failed on 39. An estimate, because those 79 were stopped at 90 seconds and these would be stopped at 60 |
| After a failed first call to Gemini Neon, the fallback call to Gemini Hydrogen failed 6 times in 30, or 20%. Asked first, Gemini Hydrogen failed 85 times in 511, or 17% | `python field-test/second_call.py` |
| 56 model calls ended on a 429 | The same script |
| 79 first calls ran out of time. The other model didn't save 39 of those requests: 33 ran out of time again and 6 got a 429. By the model asked first, 57 of the 79 were Gemini Hydrogen's and 22 Gemini Neon's | The same script |
| A call stopped by our limit of 90 seconds ran about 88: 87.5 to 88.9 in the 33 requests that ran out of time twice. At 20 seconds, about 18: 15.6 to 19.5 in 523 requests, 17.7 in the middle | `python field-test/close_guesses.py`, from our 661 lines and [the first screening's log](../results/build1-screening-1-log.jsonl). Each call's time is half of its request's |
| The 33 questions asked once more on 2026-12-25: all answered by the first call, the middle one in 11.8 seconds, the slowest in 83.2, the deadlock question in 5.2 | The same script, from [the benchmark run](../field-test/benchmark-run/) |
| A retry can reach 11 of the 62, 4, 6 and 1 by run. The longest a retried request can take is 152 seconds, and the slowest answer took 158 | `python field-test/reach.py` |
| What the 12 reads put under "why" | `python field-test/reads/count_answers.py`, from [the 12 answers](../field-test/reads/answers/) and [our label for each wording](../field-test/reads/labels.json). It gives the table of [hand-count.txt](../field-test/hand-count.txt), counted by hand from [reads.jsonl](../field-test/reads/reads.jsonl). `python field-test/grade_reads.py field-test/reads/reads.jsonl` counts something else in 5 places, listed there |
| The 2 reads in the app: 62 rows each, all 62 reasons marked GUESS, and what failed marked PROVED on 62 by Gemini Hydrogen and on 31 by Gemini Neon | `python field-test/app-read/count_rows.py`, from the 2 answers in [field-test/app-read/](../field-test/app-read/record.txt) |
| $4.85 for the 18 reads by script: 4 and 2 in the 2 trials, then the 12 | The sum of `cost_usd` in the 3 files of [field-test/reads/](../field-test/reads/), each read's tokens at the prices we list |
| 200 lines in our first copy of run 1's log, where the benchmark had sent 220 requests, and 7 of the 62 in the 20 it lacked | The 220 are in [questions.jsonl](../field-test/questions.jsonl), by run. The short copy is not here |
| 111 tests with the third call, and 100 of them before it | `git checkout part-7`, then `scripts/verify.sh`. For the 100, put Part 6's code under those tests: `git checkout part-6 -- gateway`, then the same check, then `git checkout HEAD -- gateway`. `git switch main` brings you back |
| One run of the new code, on the evening of 2026-12-25: 220 requests, 220 answered, 1 of 221 model calls failed, and the third call never ran | `python -m measure.failed_calls field-test/benchmark-run/log.jsonl`, on the run's 220 lines as the gateway wrote them. The 221 are the 220 answers and the 1 that failed |
| 87.4 of 112.9 seconds on the call that failed | The one line there with an entry in `errors`: `ms` and `latency_ms` |
| $7.04 for that run | The sum of `cost_usd` in the same file |

`builder-test-part-7/start.txt` and `field-test/reads/reads.jsonl` name commits of our own copy too, `081a8dc` and `09278d5` among them: none is in this repo. It holds Part 7 as one commit, so nothing here can show that the pass marks came before the reads, or the tests before the code: that order is our word. [What you can check of it](../field-test/README.md#what-came-first-and-what-you-can-check) has the 2 commands.

That run's result is in [bench.json](../field-test/benchmark-run/bench.json), without the answers, whose place on our Mac is cut from the file. It names commit `f10746f`, the
builder's own copy of the repo: `gateway/` there is the same as at the tag `part-7`. It is no before and after of the third call, which it never made, and we
didn't run the old code that evening.

Part 8's files, made on 2026-12-25 with no model call: the request lines of the old code's 3 runs,
[results/part5-old-1-log.jsonl](../results/part5-old-1-log.jsonl) to `part5-old-3-log.jsonl` (220, 221 and 220 lines, ids, models,
times and costs, no question and no answer); how long each one's question and answer were, in characters,
[results/part5-old-answer-sizes.jsonl](../results/part5-old-answer-sizes.jsonl); the wait of each, as `ready.py` reads it,
[results/part8-old-waits.jsonl](../results/part8-old-waits.jsonl); the price of a longer wait before the second call, worked out,
[results/part8-price-replay.txt](../results/part8-price-replay.txt); and the estimate of when a streamed answer would start, with medium and with low thinking,
[results/part8-first-words-estimate.txt](../results/part8-first-words-estimate.txt). The last 2 name the command that prints them again.

8 more come from Part 8's runs of 2026-12-26 on Cloud Run, the old version (`old`) beside the new one with streaming (`new`): `results/part8-trial-old.json` and
`part8-trial-new.json`, a trial on the first 10 questions of [bench/prompts.jsonl](../bench/prompts.jsonl) and 3 test questions, and
[part8-full-old.json](../results/part8-full-old.json) and [part8-full-new.json](../results/part8-full-new.json), all 200 and the 20 test questions. Each has its
waits in a file of its own, made by `python -m measure.waits`, such as `part8-full-new-waits.jsonl`. [docs/ready.md](ready.md#what-our-own-gateway-got) prints what they say.
The trial only checked that both sides ran: its verdicts mean nothing on 10 questions. The results hold the text of the test questions' answers and of no other,
so the typical lengths and the shares with code can't be counted again. No call failed in any of the 4. The 2 commits they name, `eb08229` and `d4e6fa2`,
stayed in our own copy; the serving code of `d4e6fa2` is the one here.

Part 8's numbers, from this repo alone. Every command runs from its top folder, calls no model and costs $0. The second column says what the issue is talking about where the number stands:

| Number | Where the issue prints it | Source |
|---|---|---|
| All 5 services kept the half answer and gave it to the next person, and all 5 agents called theirs ready to deploy | On the half answer | `python3 ten-builds/compare.py`, moment 1: held in 0 of 5. The agents' words: `last-answer.md` in [builds](../ten-builds/builds/) 01, 03, 05, 07 and 09 |
| One service: 10 tests passed, 2 moments hold, 4 are faults | The recording of one service | [Build 01's last answer](../ten-builds/builds/01/last-answer.md) and [the judge's result](../ten-builds/results/01.json) |
| Without the lines, none of the 5 logged a stream whose caller left before the first words, and 4 never counted a slow model's call | Not printed in the issue: what the agents left out | `python3 ten-builds/compare.py`, moments 5 and 4. The fifth, build 03, held moment 4 by dropping the call and counting nothing for it |
| 30 tests of 30 with the lines, 12 without. In the issue: all 5 services with the lines handled all 6 moments, and 4 of the 5 without them handled only 2 | On the 6 lines | `python3 ten-builds/compare.py`. 2 of the 12 held by dropping a call: 10 of 30 by [the strict count](../ten-builds/README.md#what-google-bills-for-a-dropped-or-blocked-call). No test looked at [thinking tokens](../ten-builds/README.md#does-it-count-the-tokens-the-model-thinks-with), which 5 of the 10 services leave out of a cost |
| 8 variations: 40 of 40 held with the lines, 9 without | On the 6 lines | [near-the-6.txt](../ten-builds/near-the-6.txt), its last 2 lines. Made after the first result, each run once, and again on 2026-12-29 with the same 80 verdicts |
| A stream that breaks off with no reason got past 4 of the 5 services with the lines, the same 5 that hold 30 of 30 and 40 of 40, and past 11 of all 20 with the lines | On the half answer, on [the page of the builds](../ten-builds/README.md#a-half-answer-with-no-reason) | [result.txt](../ten-builds/drops/result.txt), made after the results, 3 tries a build. `python3 ten-builds/drops/run_drops.py --read ten-builds/drops` counts it again from [the tries](../ten-builds/drops/tries.jsonl) |
| A second run on Gemini Neon pointed the same way | On the 6 lines, the second model | `python3 ten-builds/neon/compare.py`: 30 of 30 with the lines and 24 of 30 without, or 10 of 30 by [the strict count](../ten-builds/README.md#what-google-bills-for-a-dropped-or-blocked-call) |
| The shop's log has 1 charge of $19.99, the payment service's list 2 | On the payment that answers late | `python -m pytest examples/test_charged_once.py`, its second test. The shop is made up |
| LiteLLM, Bifrost and TensorZero gave our half answer to the next request, marked "length" | On gateways with a cache | [gateways/](../gateways/README.md): 48 times of 48 with the cache on, the versions, the settings, the outputs and the commands |
| 3 of the 5 services with the lines have both calls in the total and one in the log line | On the log line of a slow request | [near-the-6.txt](../ten-builds/near-the-6.txt), "the first model slow": 02, 06 and 08 add $0.0220 to the total and write $0.02 in the log |
| 10 new agents got the corrected line, and all 10 services logged both calls | On the log line of a slow request | [ten-builds/where/](../ten-builds/where/README.md), and its `log_check.py` on each build. Both calls are there in all 10. In c01 and c02 their cost leaves the thinking tokens out |
| 81 tasks in a month, and at least 13 came back with a fault: "about 1 task in 6" in the issue | On the quiet failures of the course | `python3 measure/month.py`, from [the month's page](the-month.md) |
| The gateway passed its tests, 101 of them, then left 62 of 661 requests unanswered: "almost 1 request in 10" in the issue | On passing tests and lost requests | `git checkout part-4`, then `scripts/verify.sh`, for the 101. `grep -c '"status": 502' field-test/lines.jsonl` for the 62 |
| Asking a second model raised the cost of an answer an estimated 21 to 27%: "about a quarter more" in the issue | On the cost of asking 2 models | [The table below](#the-price-of-part-5s-change-set-beside-its-own-runs) |
| 7 of the 20 services built on Gemini Hydrogen leave the thinking tokens out, and log $0.002 for a call that costs $0.006. Our judge had passed 5 of those 7, and 2 of the 5 had the corrected line on cost | On the thinking tokens. What our judge had passed isn't in the issue | [thinking-tokens.txt](../ten-builds/judge/thinking-tokens.txt), printed by `python3 ten-builds/judge/thinking_tokens.py`: 03, 06, 07, 08, 10, c01 and c02. The judge's results give 06, 08, 10, c01 and c02 6 of 6. c01 and c02 are [the ones with the corrected line](../ten-builds/where/README.md). The 10 on Gemini Neon all count them |
| 120 public failures, 60 outages and 60 bug reports: 25 are one of the 5 moments, 18 and 7. Among the outages, a late answer and a failed start are 16 and the other 3 moments 2 | Not printed in the issue: which moments to look for first. The 2 quiet outages are a half answer and an unlogged cost | [failures-count/](../failures-count/README.md): the rules written before the draw, the script that drew the cases, and all 120 with a link each. Agents did the sorting, and several are close calls |
| The first answer in 5.7 seconds for $0.00321, the second in 0.2 milliseconds for $0 | The last picture | The live service's reply on 2026-12-31. No file here holds it |
| One agent's plan, 58 lines, and the caller who leaves before the first words is in none of them | The picture of the plan | [endpoint-plan.txt](../streaming-build/endpoint-plan.txt), and [what its ticket had said](../streaming-build/README.md) |

The 81 tasks and their marks are on [the month's page](the-month.md), and `python3 measure/month.py` counts them. The numbers of the 10 builds come from `python3 ten-builds/compare.py`, and the
rest of that test's from [its own pages](../ten-builds/README.md).

### The price of Part 5's change, set beside its own runs

Part 5 first said that the overnight change made an answer 11 to 17% dearer, and now says 21 to 27%. The first figure compares the change's 3 runs with 3 older ones, and the older runs differ among themselves by 26% with no change in code. Set beside what the
gateway's meter counted in the change's own 3 runs, the same estimate is 21 to 27%:

| The change's run | The meter's cost of an answer | Answers | Second calls thrown away | First calls left running | With the first kind | With both |
|---|---|---|---|---|---|---|
| 1 | $0.025331 | 185 | 39 | 16 | $0.030671 | $0.032862 |
| 2 | $0.029826 | 195 | 37 | 12 | $0.035485 | $0.037321 |
| 3 | $0.029673 | 188 | 44 | 8 | $0.036617 | $0.037880 |
| **Average** | **$0.028277** | | | | **$0.034258** | **$0.036021** |

- **Each call the meter left out is priced at its run's average answer.** That is a guess. Only Google's bill holds the true cost, and we don't have it.
- **What you can check here:** the meter's 3 figures are in [part5-finish-try3.json](../results/part5-finish-try3.json). The counts of calls come from the gateway's logs of those 3 runs, which aren't in this repo.
- **A longer wait:** laid over our 3 old logs together, a second call after 70 seconds in place of 40.5 costs about 8% more an answer, under the 10% limit ([worked out](../results/part8-price-replay.txt), never run).
  On that same sum the change's own 40.5 seconds cost about 36%. The 8% and the 21 to 27% use other runs and other prices, so don't set one beside the other.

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
- **The gateway waits once after 2 refusals, and its wait doesn't grow.** Up to Part 6 its only answer to a 429 was the other model, at
  the same global endpoint, so when Google's shared capacity ran short both calls could fail, as both
  calls of the baseline's 20th eval case did. Since Part 7, when both are turned away within 60 seconds, it waits 2 seconds and calls the
  chosen model once more. The wait is the same for every request, with no random part, and no `Retry-After` header from Google is read. Part 4's issue advises your own gateway to retry a 429 after a short wait that doubles with each try.
  [examples/wait_and_retry.py](../examples/wait_and_retry.py) is that advice as a file to copy.
- **The gateway takes one model in both places, and then gets the cost wrong.** With `FAST_MODEL` and `STRONG_MODEL` the same, it prices
  every answer at the `STRONG_` prices, and its fallback asks the model that just failed. The code is as Part 4 measured it, so
  `deploy/cloud-run.sh` refuses that in its place. On a laptop nothing does.
- **2 leftovers in how it starts.** `gateway/main.py` looks for `from_env` in 3 places, from when 3 agents worked apart; the first
  always answers. The container also holds `measure/`, which the service never uses.
- **The gateway's clock misses a queue.** An instance takes up to 80 requests at once and works on 40 at a time, and
  `latency_ms` starts when the work does. With 80 at once, half of them wait for a whole model call that `latency_ms` never shows.
  The baseline sent 5 at once, so it met no queue. SPEC.md, section 4, asks for the time since the request arrived.
- **The log says how long each failed call ran, since Part 7, and not how many tokens a call used.** So the log alone can't
  split a cost into thinking and answer. The call that answered has no time of its own either: `latency_ms` is the whole request's. The line also holds no time of day, which Cloud Logging adds and a laptop's log lacks, and no size: not the
  prompt's length, `max_tokens` or `quality`. So a guess such as "the prompt was too long" can't be tested from it.
