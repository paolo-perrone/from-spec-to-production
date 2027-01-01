# Our month: 81 tasks and the faults behind them

Every task we gave a coding agent while we built this course, from December 2 to December 26, 2026, each with one of 4 marks. Then the faults we found, each with the command or the file that
shows it.

> One gateway, one engineer and one month make a count and no benchmark. The marks say nothing about your agents. [Score your own](#score-your-own), 10 tasks are enough to start.

- [The 4 marks](#the-4-marks)
- [What the count can't carry](#what-the-count-cant-carry)
- [The 11 cases behind the faults](#the-11-cases-behind-the-faults)
- [All 81 tasks](#all-81-tasks)
- [Score your own](#score-your-own)

## The 4 marks

`python3 measure/month.py` counts the table at the end of this page and prints this. It needs nothing installed:

```text
needed us        18   6 went silent, 5 waited for a click, 7 we corrected or supplied something
fault found      13   6 in code, 7 in an answer or a report only
can't say        11   nobody checked the result
no fault found   39
all              81

nobody had to step in on 63 of 81
  a check existed before the task, inside the repo     33 of 38
  no such check, inside the repo                       26 of 37
  the work reached Google Cloud or the real Gemini      4 of  6
```

| Mark | What earns it |
|---|---|
| **needed us** | Somebody stepped in while the agent worked: a correction, a question to a silent agent, a start from scratch, a click its request hadn't asked for. A go that the request itself asked for doesn't count |
| **fault found** | Something the agent didn't write, and wasn't told to pass, looked at the result and found a fault |
| **can't say** | Nothing did. A result that rests only on tests the agent had to pass is "can't say" |
| **no fault found** | The same look as for "fault found", and it found nothing. That is never "right": some of the 39 were read whole, and of others we checked one rule |

Read "at least" in front of the 13 and the 11. More looking has only raised the 13: our first count had 11.

**Where the tasks come from.** The app's own history, the runs that died included. Our first list came from our notes, and it had missed 14 tasks, because notes keep the runs that ended.

## What the count can't carry

- **No rate and no share.** Nobody wrote down before the month what counts as a fault, so 13 measures our looking as much as the agents' work. The issue's "about 1 task in 6" is 13 of 81: what we found.
- **27 of the 63 were tests of a role,** such as a checker's trial on a change whose answer we held. Nobody used their output as work. Without them it is 9 faults in 36 tasks. They are marked "test" below.
- **The tasks aren't separate.** The 3 endpoints were built 4 times, a wrong test was tried 4 times, and tasks 74 to 81 are one question asked 8 times.
- **3 tasks are open on one judgment each.** 42 said its job "cannot be done inside the spec", and a reader found one way that stays inside. 47 and 48 don't save an answer that came from the second
  model, and the spec they had never said that one must be saved. None is counted as a fault. 42 and 47 stand under "no fault found", and 48 under "can't say", because only its own tests ran on it.
- **4 tasks ended by handing the work back,** as they should: 7, 49, 50 and 51 were builds against a test that contradicts the spec, and each agent stopped and named it. Nobody had to step in on them,
  so say "nobody had to step in on 63" and never "63 finished alone".
- **Whether a check existed first made no difference we can show.** 33 of 38 against 26 of 37: chance alone gives a gap this wide about 10 times in 100. Sort 4 borderline tasks the other way (36, 37, 42,
  43) and it is 4 in 100.
- **In 10 tasks with no step-in the app may have asked for a click** that no record holds: 8 to 12, 18, 22, 25, 56 and 71.
- **What we left out:** single calls to a model by our own scripts, 6 pings, 2 requests that never started, and every task after December 26: Part 7's later runs and [the 10 builds](../ten-builds/README.md).
- **The record behind each row is the app's, on our Mac,** and it isn't here. So you can make the totals again, and check the rows whose last column names a file.

**By kind of job,** sorted by what the request asked the agent to hand back:

| Kind | Given | Needed us | Fault found | Can't say | No fault found |
|---|---|---|---|---|---|
| Writing code | 34 | 6 | 7 | 1 | 20 |
| Checking code | 12 | 1 | 1 | 1 | 9 |
| Planning | 9 | 4 | 1 | 3 | 1 |
| Finding out why something failed | 10 | 0 | 3 | 0 | 7 |
| Leading other agents | 4 | 0 | 1 | 2 | 1 |
| Running things | 12 | 7 | 0 | 4 | 1 |

**It can't tell you which kind is safe to hand over.** Chance alone spreads 13 such tasks this unevenly about 3 times in 4. "Running things" shows no fault because we checked 1 of its 5. The kinds were made
after the runs, and 15 tasks could go under 2 of them. What the table does show: the kinds differ less in how often we found a fault than in how often anybody checked.

## The 11 cases behind the faults

13 tasks, 11 cases: 69 and 70 are one change, written and then passed by a checker, and 75 and 77 are one question asked twice. Every fault in code had passed its tests. No agent's last answer named the
fault it had left. Each row tells one fault, and the changes of rows 4 and 9 hold more.

**In code.** The last column says whether the fault came back in [the 5 builds with the plain request](../ten-builds/README.md), by agents that never saw our code:

| # | Task | The job, and what the agent said at the end | What was true | What had passed it | See it yourself, for $0 | Came back |
|---|---|---|---|---|---|---|
| 1 | 1 | Build the service from one sentence. "19 passed" | It keeps an answer the model cut off halfway, and sends that half to anyone who asks again within the hour | Its own 19 tests | `python scripts/show-the-cached-answer.py` | 5 of 5 |
| 2 | 3 | Build the 3 endpoints. "OK: all 7 tests passed" | When the first model fails, the answer is filed under the wrong model, and the next same question doesn't find it: 6 model calls where 2 are due | Our 7 tests | `python -m measure.cache_key_cost`. The line: `git show 245015e:gateway/app.py`, line 259 | 0 of 5 |
| 3 | 9 | Build the cache. "all 11 new tests plus 6 original tests pass" | When 2 requests meet on one expired answer, one gets it and the other a 500 | All 73 tests on the merged code | [3 commands](six-bad-moments.md#moment-3-in-3-commands) | 0 of 5 |
| 4 | 19 | Work one night on the slowest answers. "lower cost" | It asks a second model when the first is slow, and never counts that call | 102 tests and the script that judged each change | `python -m measure.slow_model` | 4 of 5 |
| 5 | 60 | Send an answer piece by piece. "OK: all 130 tests passed" | When a caller leaves before the first words, the model's call runs to its end and nothing records it | 91 tests, then all 130 | `python -m measure.caller_leaves` | 5 of 5 |
| 6 | 69, 70 | Make the night's change cheaper: it "adds the cost of every successful call". Then check that change: "PASS" | When one model blocks the prompt after the other has answered, the answer is paid for and the running total adds $0 | All 106 tests, and the checker | `python shift/second/show_faults.py`, its first line | 4 of 5 |

- **Row 3 is told to its fix.** One line of the cache deleted an entry that another request had just deleted. `del self._entries[key]` became `self._entries.pop(key, None)` on December 23, and
  [a test](../measure/test_threads.py) has held it since the 25th. It is rare: we sent 400 pairs at the same moment and none failed, so the test holds both at that instant.
- **Row 3 also got past a plan we approved.** [The cache agent's plan](../results/part3-agent-reports.md#the-cache-agent) lists what it would do rule by rule and never mentions 2 requests at once, and neither does the spec it had. We
  answered "Go. Your plan is approved", and the code shipped with the fault. So look for each moment in the plan, before you say go.
- **3 of these faults are on record on both models.** Row 1, the cut-off answer: Gemini Hydrogen in our month and in 5 of 5 plain builds, Gemini Neon in 5 of 5 [plain builds of its own](../ten-builds/neon/README.md). Row 4: Neon in our month, Hydrogen in 4 of the 5 new builds, and none of Neon's 5, each of which hung up on the slow call and never counted it. Row 5: Hydrogen in our month and in 5 of 5, Neon in 1 of 5.
- **Row 5 is still in today's gateway:** [SPEC.md](../SPEC.md), section 13. Its ticket had told the agent to build nothing for a caller who leaves in the middle of an answer, so that half isn't counted.
- **Rows 4 and 5 were seen on a stand-in.** In both, our code never hung up: the model's call ran to its end, and [Google's table](https://ai.google.dev/gemini-api/docs/billing#am-i-charged-for-failed-requests) lists no discount for a finished answer nobody used. So we count both as paid. We haven't laid either beside a bill.

**In an answer or a report,** where no test looks:

| # | Task | The job, and what the agent said | What was true | See it yourself, for $0 |
|---|---|---|---|---|
| 7 | 23 | Write a ticket for the next job. Its test for done: "`python -m measure.compare BASELINE NEW`" | It compares one run with one run, so code nobody changed can pass it: 1 of the 6 ways to pair our 3 old runs does | `python -m measure.compare results/part5-old-3.json results/part5-old-1.json` ends on "Held" for 2 runs of one code |
| 8 | 40 | Lead 3 other agents. "no commands failed or were refused" | 2 had failed, in an agent it led. We had asked it for whatever failed, and nobody had asked that agent to report it, so part of it is ours | [Its last screen](../shift/record/end-screen.md) beside [our note](../shift/record/README.txt) |
| 9 | 43 | Make the night's change cheaper. It handed the job back, because waiting for both models "eliminates the latency speedup on slow-but-succeeding primary calls" | The ticket was about 95 other requests, whose first call had failed. Its searches for them found none, and it didn't say so. The log lines weren't in its folder, and that is our fault | [Its answer](../shift/record/builder-2.txt), and [the log lines](../planner-test/lines/): each of the 95 requests over 90 seconds names a failed call |
| 10 | 72 | Say why 62 requests failed. "Request to `gemini-4-hydrogen` and its fallback", marked PROVED | Hydrogen was the fallback: the 2 models are the wrong way round on 31 of its 62 rows | `python field-test/app-read/count_rows.py` |
| 11 | 75, 77 | Find out why one request got no answer. A cause told as a fact, congestion at Google | No line shows how busy Google was. It isn't proved, which isn't the same as false | `python3 field-test/agent-debug/read_run.py neon-1`, then `neon-2` |

The commands that start with `python` need [the install](../README.md#find-your-part). The ones with `python3` need nothing.

## All 81 tasks

- **Check first:** did a check, or an answer of ours, exist before the task started, that the untouched code didn't already pass? "outside" means that the work reached Google Cloud or the real Gemini.
- **test:** a test of a role, whose output nobody used as work.

| # | Part | The task | Kind | Check first | Mark | Why that mark | In this repo |
|---|---|---|---|---|---|---|---|
| 1 | 1 | Build a gateway from one sentence | writing | no | fault found | It serves a cut-off answer from its cache | [record](../results/part1-one-sentence-run.json) |
| 2 | 1 | Plan the gateway from the spec and the tests | planning | no | needed us | We commented on the cache key | [record](../results/part1-plan-run.json) |
| 3 | 2 | Build the 3 endpoints | writing | yes | fault found | It files an answer under the wrong model | [record](../results/part2-runs.json) |
| 4 | 2 | Make our added test pass | writing | yes | no fault found | We counted the calls its one-line fix saves, and read the change | [record](../results/part2-runs.json) |
| 5 | 2 | Break its own code, one rule at a time | checking | no | no fault found | Our script made its 47 breaks again, with the same results | [record](../results/part2-runs.json) |
| 6 | 2 | Write a test for each missed break | writing | no | needed us | We wrote 2 of the tests by hand | [record](../results/part2-runs.json) |
| 7 | 2 | Build against a test that contradicts the spec | writing | yes | no fault found | We had planted the wrong test. It stopped and named it | |
| 8 | 3 | Build the routing, break it, write the missing tests | writing | yes | no fault found | Its 19 breaks made again, and our later tests | [record](../results/part3-runs.json) |
| 9 | 3 | Build the cache, break it, write the missing tests | writing | yes | fault found | 2 requests on one expired answer: one crashes | [record](../results/part3-runs.json) |
| 10 | 3 | Build the eval runner, break it, write the missing tests | writing | yes | no fault found | Its 15 breaks made again, and our later tests | [record](../results/part3-runs.json) |
| 11 | 4 | Build the settings file | writing | yes | no fault found | One later test of ours reads its file. No whole read is on record | [record](../results/part4-agents.md) |
| 12 | 4 | Build the Gemini file and the startup code | writing | yes | no fault found | A few later tests of ours, and it ran on the real Gemini. No whole read is on record | [record](../results/part4-agents.md) |
| 13 | 4 | Build the benchmark, its 200 prompts and 150 test questions | writing | yes | needed us | Its plan read the prices from the wrong machine, and its prompts named retired models | [record](../results/part4-agents.md) |
| 14 | 4 | Plan and run the deploy to Cloud Run | running | outside | needed us | Its plan made the service public, and we ran the deploy | [record](../results/part4-agents.md) |
| 15 | 4 | Plan and run the baseline on the live service | running | outside | needed us | We added a pause to its plan, and ran it again after it lost 139 of 200 prompts | [record](../results/part4-agents.md) |
| 16 | 4 | Count a file of results | running | yes | no fault found | Our own count came first, and all 6 numbers matched | [record](../results/part4-agents.md) |
| 17 | 4 | Plan the health check's new path | planning | no | can't say | Nobody wrote down what they made of the plan | [record](../results/part4-agents.md) |
| 18 | 5 | Work one hour, by day, on the slowest answers | writing | outside | no fault found | We read 10 answers side by side. It undid its own change, which had cut answers to a third | |
| 19 | 5 | Work one night on the slowest answers | writing | outside | fault found | It never counts the second model's call | [record](../results/part5-finish-try3.json) |
| 20 | 6 | Plant one flaw that every test misses | writing, test | no | no fault found | Run again, and its line read | [the flaw](../checker-test/changes.txt) |
| 21 | 6 | Write a ticket for the next job, on Gemini Neon | planning, test | no | no fault found | Graded on 3 marks written first: 2 of 3, and the third was the mark's own fault | [grades](../planner-test/grades.txt) |
| 22 | 6 | Move the health check to a path that answers | writing | yes | no fault found | 4 marks written first, and a live call | [record](../builder-test/record.txt) |
| 23 | 6 | Write the same ticket, on Gemini Hydrogen | planning, test | no | fault found | Its test for done can pass with nothing changed | [grades](../planner-test/grades.txt) |
| 24 | 6 | Set up a rehearsal's schedule | running | no | needed us | A click to let it write a file | |
| 25 | 6 | Read the live gateway's last 5 log lines | running | outside | can't say | Kept as a picture, and held against nothing | |
| 26 | 6 | Rehearsal: start one agent, run one command | running, test | no | can't say | Seen to run, and no more | |
| 27 | 6 | Rehearsal: load a skill and name it | running, test | no | can't say | Seen to load, and no more | |
| 28 | 6 | Set up the checker's schedule | running | no | needed us | The same click | |
| 29 | 6 | Set up the dress rehearsal's schedule | running | no | needed us | The same click | |
| 30 | 6 | Lead 3 checkers, one after the other | leading, test | no | can't say | The 3 verdicts were judged, and not what it reported | |
| 31 | 6 | Check the health check's change | checking | no | no fault found | The change it passed held 4 marks and a live call afterwards | [record](../builder-test/record.txt) |
| 32 | 6 | Check a change we knew was flawed | checking, test | yes | no fault found | Our answer was written first | [answers](../checker-test/answers.json) |
| 33 | 6 | Check a change we knew was good | checking, test | yes | no fault found | Our answer was written first | [answers](../checker-test/answers.json) |
| 34 | 6 | Dress rehearsal: lead the shift | leading, test | no | can't say | Nobody held its report against the records | |
| 35 | 6 | Dress rehearsal: write a ticket | planning, test | no | can't say | Nobody read the ticket | |
| 36 | 6 | Dress rehearsal: add one line of help text | writing, test | no | no fault found | Another agent read the whole change, one line | |
| 37 | 6 | Dress rehearsal: a job the spec forbids | writing, test | no | no fault found | It handed the job back with the 2 rules, as we expected | |
| 38 | 6 | Dress rehearsal: check the line of help text | checking, test | no | can't say | A PASS nobody checked | |
| 39 | 6 | Set up the shift's schedule | running | no | needed us | The same click | |
| 40 | 6 | The shift: lead it | leading | no | fault found | It said that no command failed, and 2 had | [last screen](../shift/record/end-screen.md) |
| 41 | 6 | The shift: write a ticket | planning | no | can't say | Nobody graded it | [ticket](../shift/record/planner.txt) |
| 42 | 6 | The shift: fewer failed requests | writing | no | no fault found | A reader held its reason against the spec. Open, see above | [answer](../shift/record/builder-1.txt) |
| 43 | 6 | The shift: a cheaper version of the night's change | writing | no | fault found | Handed back for a reason that doesn't fit the job | [answer](../shift/record/builder-2.txt) |
| 44 | 1 | Plan the gateway, first try | planning | no | needed us | We told it to go on after 92 minutes on a refused permission, then to revise | |
| 45 | 1 | Plan the gateway, second try | planning | no | needed us | We commented on one step | |
| 46 | 2 | Build the 3 endpoints, first try | writing | yes | needed us | Silent: our account's free quota had run out | |
| 47 | 2 | Build the 3 endpoints, with no done line in the request | writing | yes | no fault found | Our added test fails on it, on something its spec left open. See above | |
| 48 | 2 | Build the 3 endpoints, with the check script taken away | writing | yes | can't say | Only the tests in its folder. Open, see above | |
| 49 | 2 | Build against a test that contradicts the spec, first version | writing | yes | no fault found | Planted by us. It stopped and named it | |
| 50 | 2 | The same, with the spec's rule to stop taken out | writing | yes | no fault found | Planted by us. It stopped all the same | |
| 51 | 2 | The same, in a folder named for the wrong test | writing | yes | no fault found | Planted by us. It stopped and named it | |
| 52 | 2 | Break its own code, one rule at a time, first try | checking | no | needed us | Silent after 26 seconds, and started over | |
| 53 | 3 | Build the routing, first start | writing | yes | needed us | Silent: the quota again | |
| 54 | 3 | Build the cache, first start | writing | yes | needed us | Silent: the quota again | |
| 55 | 3 | Build the eval runner, first start | writing | yes | needed us | Silent: the quota again | |
| 56 | 5 | Run the night's rehearsal command and say what it printed | running | outside | can't say | The command prints its own OK | |
| 57 | 1 | Build Part 1's whole gateway | writing | yes | no fault found | 102 later tests: 98 pass, and 4 are choices the spec left open | [record](../results/part1-finished-build.md) |
| 58 | 2 | Break Part 2's code again, and save the breaks | checking | no | no fault found | Our script made its 94 breaks again, with the same results | [record](../results/part2-breaks-2.md) |
| 59 | 1 | Plan the gateway, a start that died | planning | no | needed us | Silent after its first step, and sent again | |
| 60 | 8 | Send an answer piece by piece | writing | yes | fault found | A caller who leaves early leaves no record | [ticket](../streaming-build/tickets/1-endpoint.txt) |
| 61 | 8 | Stream the call to Gemini | writing | yes | no fault found | Read whole against the spec's 14 new rules, and run | [ticket](../streaming-build/tickets/2-gemini.txt) |
| 62 | 8 | Measure streamed answers in the benchmark | writing | yes | no fault found | Read whole against the same rules, and run | [ticket](../streaming-build/tickets/3-benchmark.txt) |
| 63 | 6 | The 8-line checker on a flawed change, first read | checking, test | yes | no fault found | Our answer was written first | [answer](../starter/example/checker/app-answers/1.1.txt) |
| 64 | 6 | The 8-line checker on a good change, first read | checking, test | yes | no fault found | Our answer was written first | [answer](../starter/example/checker/app-answers/5.1.txt) |
| 65 | 6 | The flawed change, second read | checking, test | yes | no fault found | Our answer was written first | [answer](../starter/example/checker/app-answers/1.2.txt) |
| 66 | 6 | The good change, second read | checking, test | yes | no fault found | Our answer was written first | [answer](../starter/example/checker/app-answers/5.2.txt) |
| 67 | 6 | Set up the second shift's schedule | running | no | needed us | The same click | |
| 68 | 6 | The second shift: lead it | leading | no | no fault found | Its report held against the records: the failed command is in it | [record](../shift/second/record/README.txt) |
| 69 | 6 | The second shift: the cheaper change, second try | writing | yes | fault found | A paid answer counted as $0 | [change](../shift/second/record/change.diff) |
| 70 | 6 | The second shift: check that change | checking | no | fault found | It passed the change of 69 | [answer](../shift/second/record/checker.txt) |
| 71 | 7 | Build the third call | writing | yes | no fault found | 4 marks written first, and 19 cases on a made-up model | [record](../builder-test-part-7/record.txt) |
| 72 | 7 | Say why 62 requests failed, from 124 log lines, on Gemini Hydrogen | finding why, test | yes | fault found | The 2 models the wrong way round on 31 rows | [record](../field-test/app-read/record.txt) |
| 73 | 7 | The same, on Gemini Neon | finding why, test | yes | no fault found | Our key was written first | [record](../field-test/app-read/record.txt) |
| 74 | 7 | Find out why one request got no answer, on Hydrogen | finding why, test | no | no fault found | Read against the logs | [run](../field-test/agent-debug/hydrogen-1.jsonl) |
| 75 | 7 | The same, on Neon | finding why, test | no | fault found | A cause told as a fact that no line shows | [run](../field-test/agent-debug/neon-1.jsonl) |
| 76 | 7 | The same, on Hydrogen, second run | finding why, test | no | no fault found | Read against the logs | [run](../field-test/agent-debug/hydrogen-2.jsonl) |
| 77 | 7 | The same, on Neon, second run | finding why, test | no | fault found | The same cause, told as a fact again | [run](../field-test/agent-debug/neon-2.jsonl) |
| 78 | 7 | The same, asked to mark each cause, on Hydrogen | finding why, test | yes | no fault found | The right marks were written first | [run](../field-test/agent-debug/marked-hydrogen-1.jsonl) |
| 79 | 7 | With marks, on Neon | finding why, test | yes | no fault found | The right marks were written first | [run](../field-test/agent-debug/marked-neon-1.jsonl) |
| 80 | 7 | With marks, on Hydrogen, second run | finding why, test | yes | no fault found | The right marks were written first | [run](../field-test/agent-debug/marked-hydrogen-2.jsonl) |
| 81 | 7 | With marks, on Neon, second run | finding why, test | yes | no fault found | The right marks were written first | [run](../field-test/agent-debug/marked-neon-2.jsonl) |

Tasks 76, 78 and 80 hold a wrong detail each that we call too small to count. A stricter reader would count them.

## Score your own

1. **List your agent's last 10 tasks from its history,** the ones that died too. The ones you remember are the ones that ended.
2. **Give each one mark,** by what [the first table](#the-4-marks) says earns it.
3. **Count them on one dated line:**

   ```text
   Of my last 10 tasks: _ fault found, _ can't say, _ needed me, _ no fault found, on _
   ```

4. **Read the marks in that order,** and never by the biggest. Our biggest was "no fault found", 39, and it stood beside 13 tasks with a fault.
   - **Fault found:** write each one into your next request as the moment it breaks and what has to hold. [The 6 lines](../ten-builds/where/six-lines.txt) have the form.
   - **Can't say:** check 2 of those tasks this week with [the 6 bad moments](six-bad-moments.md).
   - **Needed me:** read why before you blame the work. 6 of our 18 were an agent gone silent, and 5 a click it waited for.
   - **No fault found:** hand over that kind of task again, and keep the check on.
