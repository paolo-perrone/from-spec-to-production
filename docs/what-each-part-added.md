# What each part added

The state of the repo after each issue. Each part's code is at its own tag: [Find your part](../README.md#find-your-part) has the table.

Part 1, [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development): the spec and 52 failing tests.

![4 lines of the spec, each beside the test that checks it, and each test failing before any gateway code exists.](images/part-1-spec-lines-and-tests.png)

Part 2, [Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work): the gateway's endpoints, built by a coding agent. The core check grew from 7 tests to 30: one
test for cache rule 1, one for the `max_tokens` limit, and 21 the agent wrote for rules the check
missed, which we read and committed. The other test files cover later parts, so at that tag the whole suite
still failed.

![One request's path through Part 2's gateway: the endpoint and the model call built, the routing and the cache still placeholders until Part 3, and the line where Part 2's agent filed answers under the model that answered, against cache rule 1.](images/part-2-request-path.png)

Part 3, [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel): the routing, the cache and the eval runner, each built and tested by its own agent, at the
same time, in its own git worktree. Each agent broke its own file one rule at a time and wrote tests
for the breaks its check missed, 26 in all, which we read and committed. Merged, the code passes the
73 tests in `tests/test_core.py`, `tests/test_routing.py`, `tests/test_cache.py` and
`tests/test_evals.py`.

![Who owns what in Part 3: 3 agents, each in its own copy of the repo, each owning one file and its test file. gateway/app.py has no owner.](images/part-3-who-owns-what.png)

Part 4, [Building an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google): the settings, the Gemini calls and the benchmark, each built by its own agent in its own
worktree, and the Dockerfile by a fourth. Merged, the code passes all 101 tests. The gateway then ran
privately on Cloud Run, on Gemini 4 Hydrogen and Gemini 4 Neon. The eval screening kept 20 cases both
models pass, in [evals/cases.jsonl](../evals/cases.jsonl), and the benchmark recorded the first baseline,
in [results/bench-baseline-1.json](../results/bench-baseline-1.json):

```text
requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s
cost per request $0.0300   eval pass rate 0.95 (19 of 20)
```

Part 5, [How to Run a Coding Agent Overnight](https://theaiengineer.substack.com/p/how-to-run-a-coding-agent-overnight): the judge ([scripts/decide.py](../scripts/decide.py) and
[scripts/measure.sh](../scripts/measure.sh)), the test that the gateway sends only the user's words
(`tests/test_prompt_only.py`, so `scripts/verify.sh` passes all 102 tests), the night's goal
([prompts/night-goal.txt](../prompts/night-goal.txt)), its list of allowed commands
([prompts/allowed-commands.md](../prompts/allowed-commands.md)) and its log
([results/part5-night-log.jsonl](../results/part5-night-log.jsonl)), written by a longer judge than the one shipped. The night's
change is not in the serving code: the 3-of-3 rule kept it, and we haven't merged it, because of its price. The
serving code has only 2 thread-safety fixes, in `gateway/cache.py` and `gateway/app.py`. The benchmark gained `--client-clock`,
which times each request itself and counts an empty answer as a failure, `--answers`, which saves each answer for
`python -m measure.side_by_side`, and `typical_words` and `with_code` in its result. `python -m measure.run accept`
needs 3 runs a side, where it needed 5, and guards what users get, and `scripts/verify.sh` refuses a folder with no
commit. CI runs the checks on Python 3.11 to 3.15 with the versions the baseline ran on (`constraints.txt`), and runs
the gateway, the benchmark and the judge through a whole night against a stand-in for Gemini.

Part 6, [How to Test an AI Code Reviewer With Google Antigravity](https://theaiengineer.substack.com/p/how-to-test-an-ai-code-reviewer): a checker, an agent that reads a change against written rules and answers PASS or REFUSE before a
person merges it, and 2 tests of one:

- **Our own checker** ([its skill file](../.agents/skills/checker/SKILL.md)) read 7 changes whose answers we held, 5 times each on 2 models
  ([checker-test/](../checker-test/)), with a pass mark written before it read anything. All 70 reads were right, so it runs on the cheaper model, Gemini 4
  Hydrogen. The test shows that it applies the rules we wrote. It doesn't show that it finds a fault no rule names. The file is kept as those reads got it:
  it judges a plain diff and opens no file, so it still has the blind spot told below.
- **The checker you can copy** is 8 lines long ([starter/checker/](../starter/checker/)). It read the same 7 changes and an 8th
  ([starter-test/](../starter-test/)), with 10 short rules and diffs made with `git diff -W`. Gemini Neon got all 8 right, 5 reads of 5. Gemini Hydrogen got 7:
  it passed the 8th, a broken change, in all 5 reads, with the fault written in a note. With an 11th rule both models refused it, 5 of 5, and
  Hydrogen got the other 7 right again. Then it read 6 real bugs and 4 good changes of Django and Celery, 100 reads
  ([starter-test/unseen-bugs/](../starter-test/unseen-bugs/README.md)): in every read Neon refused 2 of the bugs and Hydrogen 1, neither stopped a bug that no rule
  covered, and neither refused a good change. Which bugs a rule covers was judged after the reads, and 3 of the 4 "no" can be argued.

The 8th change is one our own checker wrongly passed too. A builder of ours made it, all 106 tests passed, and our own runs then found 3 faults the tests
don't cover. In one of them, a model call we pay for never reaches the cost in `/metrics`. It isn't merged.

So we had our checker read that change again, by script, and counted how many reads named the lost cost ([all of them](../shift/second/README.md)):

- From a plain `git diff`, 0 of 19 ([shift/second/reread/](../shift/second/reread/pass-mark.txt)).
- From `git diff -W`, which shows each touched function whole, 18 of 18 (same folder). It is one change.
- From the plain diff with the repo's files open to it, 14 of 14 ([shift/second/reread-open/](../shift/second/reread-open/pass-mark.txt)). We planned 20: the
  spending cap stopped the other 6 before they answered.

Then it read its test's 3 good changes with `-W` ([shift/second/reread-good/](../shift/second/reread-good/pass-mark.txt)), 5 times each on
each model. All 30 reads passed, so `-W` made it refuse no good change of ours. They are 3 changes, all 3 inside the same function, read by script: 3
changes are not every change.

The drawing shows how to run a checker, with the code the new lines call. Our own skill file here gets the new lines alone, the gap told above.

![The gateway's architecture after Part 6. Inside Cloud Run, the request path built in Parts 2 to 5: POST /v1/generate, validate, route, cache, the chosen Gemini model with one try on the other, a 502 when both fail, cost and latency, one JSON log line and the reply. New below it: the checker, an agent that reads each change, its new lines and the code they call, against our written rules, and answers PASS or REFUSE. A refusal names the line and the rule it breaks. After a PASS we read the change too, and we decide on the merge.](images/part-6-architecture.png)

#### Also in this repo, and not in the issue

We tried 2 more agents around the checker, a planner and a builder, and put them on a schedule. The runs are real and their records stay here. The
rules all 3 agents share are in [AGENTS.md](../AGENTS.md). None of them merges or deploys.

- **The planner** wrote one ticket on each model from 661 lines of the gateway's log ([planner-test/](../planner-test/)). Both named the right job and the
  right lines, and both missed the done command, so nobody works from its tickets. The 62 failed requests it counts and the 95 slow ones overlap: 51 of the
  62 also took over 90 seconds. The 13 links in its 2 tickets lead nowhere: we kept the models' answers as they wrote them. Its [skill
  file](../.agents/skills/planner/SKILL.md) and [grades](../planner-test/grades.txt) are here too.
- **The builder** got one ticket ([builder-test/](../builder-test/)) and moved the health check from `/healthz` to `/health`. We merged it and
  deployed it, and the live service answers 200 on that path. [Its skill file](../.agents/skills/builder/SKILL.md) says who does what: the deploy is a person's. It is the only change to the serving code since Part 5, and the check passes all 102 tests.

So far a person wrote every ticket a builder got, and the health fix went live from its branch, before `main` took it.

Then we put them on the app's schedule twice, by day:

- **The first shift** had 2 tickets of ours. Both came back with no change, so the checker had nothing to read
  ([shift/record/](../shift/record/README.txt)). One of the 2, a cheaper version of Part 5's change, had 2 faults of ours in it.
- **The second shift** had that ticket alone, with both faults fixed ([shift/second/record/](../shift/second/record/README.txt)). The builder changed one
  file, all 106 tests passed, the ticket's 4 new ones included, and the checker passed it. That change is the 8th one above. It is one try each way, so we
  can't say that the 2 fixes are why the builder built it. Nothing here runs every night, and no agent merges or deploys.

We changed 4 things in [SPEC.md](../SPEC.md) by hand: the health path (sections 1 and 8), what a block returns when both models were called
(section 1), when the other model's call may start (section 2, rule 5), and that every call a request starts is counted (section 4, rule 1).
To run a shift of your own, start from [starter/README.md](../starter/README.md#run-a-shift-with-nobody-at-the-screen). We have run none from those files.
For your own repo there is [a checker of 8 lines](../starter/README.md#test-a-checker-on-2-changes-of-yours), with an empty score table.

The requests we sent the agent in each part are in [prompts/](../prompts/), word for word, but for one sentence of
Part 5's goal, changed since. Those of the 2 shifts are in [shift/shift.txt](../shift/shift.txt) and
[shift/second/shift.txt](../shift/second/shift.txt), with SHIFT in place of our folder, and in the tickets beside each. Both shift files are records of what ran: they hand the checker a
plain `git diff`, the setting that let the broken change through. For a shift of your own, start from
[starter/shift.txt](../starter/shift.txt), which saves the change with `-W`. Each part's
code is tagged: `git checkout part-1`, `git checkout part-2`, `git checkout part-3`,
`git checkout part-4`, `git checkout part-5` or `git checkout part-6` gives you the code as that issue left it. Part 4's commit
also carries the tag `build-1`, the name Part 4's issue gives it, so `git checkout build-1` gives you the
same code.
