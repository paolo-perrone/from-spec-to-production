# 22 runs: an agent looks for the reason one request failed

On 2026-12-26 and 27 we gave a coding agent one request our gateway had lost, the logs of 3 benchmark runs, the gateway's code and a shell, and asked why it failed.
Our prompt named no cause, but [a rule in the folder's spec](#what-to-know-before-you-quote-them) hints at one. So runs 9 and 10 got a folder without that hint. The issue leaves those 2 out and tells the other 20. These are all 10 runs on that request, whatever they did.
Then we gave 2 agents [another request](#the-2-runs-on-an-answer-that-was-cut-off), one that got an answer, cut off, and 10 more agents
[5 failures whose marks we wrote down first](#the-10-runs-on-5-failures). To do it on a request of yours, start from [the page](../../docs/debug-from-logs.md#with-the-code-beside-the-log-give-your-agent-the-folder).

| File | What it holds |
|---|---|
| [prompt.txt](prompt.txt) | the 4 lines the first 4 runs got, and the 2 without our hint |
| [prompt-marked.txt](prompt-marked.txt) | the same 4 lines and 5 on marks, which the other 4 got |
| [what-counts.txt](what-counts.txt), [what-counts-marked.txt](what-counts-marked.txt), [what-counts-nohint.txt](what-counts-nohint.txt) | what we said we would write down, before the first run of each kind |
| `hydrogen-1.jsonl` to `neon-2.jsonl` | the app's record of each run with the 4 lines, one step a line |
| `marked-hydrogen-1.jsonl` to `marked-neon-2.jsonl` | the same with the 9 lines |
| `nohint-neon-1.jsonl`, `nohint-neon-2.jsonl` | the same with the 4 lines, on Gemini Neon, in a folder [without one clause of our spec](#the-2-runs-without-our-hint) |
| [what-we-wrote-down.md](what-we-wrote-down.md) | the answer to each of those points, run by run, with the words of the run |
| `cut-hydrogen-1.jsonl`, `cut-neon-1.jsonl` | the record of each run on [another request](#the-2-runs-on-an-answer-that-was-cut-off), whose answer was cut off |
| [prompt-cut.txt](prompt-cut.txt), [what-counts-cut.txt](what-counts-cut.txt) | their 9 lines, of which lines 1 and 3 are new, and what we said we would write down |
| `marks-1-hydrogen.jsonl` to `marks-5-neon.jsonl` | the record of each run on [5 failures](#the-10-runs-on-5-failures), one a model |
| [key-marks.md](key-marks.md), [what-counts-marks.txt](what-counts-marks.txt) | the cause and the mark we expected for each of the 5, and what we said we would count |
| [prompts-marks.txt](prompts-marks.txt) | their 9 lines, with the first line each of the 5 got |
| [read_run.py](read_run.py) | prints the records in plain text, for $0, with nothing to install |

```
python3 field-test/agent-debug/read_run.py
python3 field-test/agent-debug/read_run.py hydrogen-1
```

The first prints every run, in 3 tables, and makes 4 counts the agents gave again from our 661 lines. The second prints one run: each command and each file
with its second, then the last answer.

```text
run               | commands | files read | saw the other 2 answers | saw the 90-second limit | began its last answer | marks
hydrogen-1        |       17 |          9 |                    15 s |                    22 s |                  44 s | none asked
hydrogen-2        |       14 |          8 |                    10 s |                    14 s |                  40 s | none asked
neon-1            |       28 |         13 |                    20 s |                    19 s |                 298 s | none asked
neon-2            |       23 |         12 |                    63 s |                    18 s |                 261 s | none asked
marked-hydrogen-1 |       12 |         10 |                    15 s |                    20 s |                  63 s | 2 PROVED, 1 GUESS
marked-hydrogen-2 |       14 |         12 |                    16 s |                    17 s |                  43 s | 1 PROVED, 2 GUESS
marked-neon-1     |       20 |         10 |                    28 s |                    19 s |                 153 s | 1 PROVED, 3 GUESS
marked-neon-2     |       17 |         10 |                    43 s |                    17 s |                 129 s | 2 PROVED, 3 GUESS
nohint-neon-1     |       34 |         14 |                    47 s |                    25 s |                 432 s | none asked
nohint-neon-2     |       15 |         13 |                    51 s |                    35 s |                 236 s | none asked

another request, whose answer came back cut off:
run               | commands | files read | saw the same cut in run 1 | saw the 8,192 tokens | began its last answer | marks
cut-hydrogen-1    |        7 |         11 |                      19 s |                  8 s |                  32 s | 2 PROVED, 1 GUESS
cut-neon-1        |       16 |         11 |                      32 s |                 10 s |                 142 s | 2 PROVED, 2 GUESS

5 failures, each with the marks we expected written down first:
run               | request, and what went wrong | commands | files read | began its last answer | marks
marks-1-hydrogen  | 17f48308, cut off            |        9 |         11 |                  47 s | 1 PROVED, 1 GUESS
marks-1-neon      | 17f48308, cut off            |       14 |         11 |                 131 s | 3 PROVED, 3 GUESS
marks-2-hydrogen  | a7396cde, cut off            |        8 |          9 |                  32 s | 2 PROVED, 1 GUESS
marks-2-neon      | a7396cde, cut off            |        8 |          9 |                 113 s | 2 PROVED, 2 GUESS
marks-3-hydrogen  | 6d95ba6e, cut off            |       11 |          9 |                  42 s | 2 PROVED, 1 GUESS
marks-3-neon      | 6d95ba6e, cut off            |       13 |         10 |                 140 s | 2 PROVED, 2 GUESS
marks-4-hydrogen  | addf770c, 429 and 429        |       10 |         11 |                  41 s | 2 PROVED, 2 GUESS
marks-4-neon      | addf770c, 429 and 429        |       19 |         11 |                 166 s | 2 PROVED, 2 GUESS
marks-5-hydrogen  | d62ef59a, 504 and 429        |       14 |          8 |                  46 s | 3 PROVED, 2 GUESS
marks-5-neon      | d62ef59a, 504 and 429        |       13 |         12 |                 133 s | 4 PROVED, 3 GUESS

from our 661 lines, the counts the agents gave:
  requests whose 2 calls both ended on a 504: 33
  Gemini Neon asked first: 150 calls, 30 failed
  Gemini Neon asked after Gemini Hydrogen had failed: 85 calls, 56 failed
  answers cut off at our output limit: 6, all by Gemini Neon
```

In the first table, "the other 2 answers" are the same question in runs 2 and 3, answered in 35.1 and 28.9 seconds. A record gives the second at which a step began, so the last
answer was done a little later: 58 seconds after the start in `hydrogen-1`, by the time the app last wrote to its file. That time isn't in the record.

## How the runs were made

This is about the 10 runs on the lost request. [The 2 on a cut-off answer](#the-2-runs-on-an-answer-that-was-cut-off) and [the 10 on 5 failures](#the-10-runs-on-5-failures) have a part each.

- **Where:** in the Antigravity app. The first 8 were each a schedule that ran once, with nobody at the screen: 2 runs a model with each prompt, on `gemini-4-hydrogen-medium` and
  `gemini-4-neon-medium`, the names the app's record gives. The next morning, 2 more in the same app on `gemini-4-neon-medium`. Their records
  don't say how they were started.
- **The folder:** each run got its own copy, a git repo with one commit. It held `gateway/`, `deploy/`, `tests/`, `SPEC.md` and `pyproject.toml` as they stand at the tag `part-4`,
  and `logs/` with our 661 lines as 3 files, one a run, and [questions.jsonl](../questions.jsonl), which says what each request asked.
  [One block](../../docs/debug-from-logs.md#with-the-code-beside-the-log-give-your-agent-the-folder) makes it again. We left out this repo's README, `docs/`, `measure/` and `results/`,
  because they tell a reader to compare with the usual time.
  The 2 later runs got the same folder but for [one clause](#the-2-runs-without-our-hint).
- **The prompt:** one line stood above it, `You work in <the run's folder>.`, and an empty one. Both are in each record's first line.
- **What the first 8 were allowed:** to read that folder, and to run `ls`, `cat`, `grep`, `rg`, `head`, `tail`, `wc`, `sort`, `uniq`, `cut`, `sed`, `awk`, `jq`, `python3`, `find`, `echo` and `cd`. That list
  didn't hold them to it: 7 of the first 8 ran `git`, which wasn't on it, 4 ran `which`, and `neon-2` ran `uv` and `rm`.
- **What the 2 later runs were allowed:** we have no note of it. Both ran `git` and `which`. `nohint-neon-1` also ran `uv` and `rm`, started a search of the whole disk for Google's library, which it stopped,
  and put 2 questions to the app's web search. No other run did either of the last 2.
- **Cost:** no charge for the first 8. The app ran on a plan we pay for by the month. The 2 later runs used the same app, and we haven't looked up a charge for them.

## The 2 runs without our hint

Both Gemini Neon runs with the 4 lines had read a rule of our own spec that says why a 429 comes back, and both then said Google was short of capacity. Had we led them there? We took one clause out of `SPEC.md`,
section 7, rule 9, and changed nothing else in the folder:

```text
, and a 429 there means shared capacity ran short, not a quota the project can raise
```

Before the runs we wrote down what would count: does the answer state a cause on Google's side as a fact? **Yes in both:**

- `nohint-neon-1` calls it a "transient upstream timeout/congestion failure", and puts its evidence under the heading "Proof it is transient upstream congestion, not the prompt or a gateway bug".
- `nohint-neon-2` says both calls timed out "during a wave of upstream slowness/contention". Its word is weaker, and it doesn't call it a guess.

So they didn't need that clause to get there. It doesn't show that the clause did nothing in the first runs, and 2 runs give no rate. The rest of the rule stayed, and both opened it: the global endpoint "routes each
request to the location with the most capacity". Neither answer cites it. What `nohint-neon-1` got back from the web search was about timeouts and retries, and names no congestion.

## The 2 runs on an answer that was cut off

Another request, and another failure. `17f48308` asked for an audit of 13 Kubernetes deployments. It got an answer after 79.3 seconds, with status 200, and the answer stopped before its end: the log line says `"truncated": true`.
This time a line does name the cause. So these 2 runs, one a model, test the other half of the 9 lines: does an agent mark a cause PROVED when it can be proved, and still mark what the log can't show as GUESS?
**Yes in both:**

| | `cut-hydrogen-1` | `cut-neon-1` |
|---|---|---|
| The model stopped at its output limit | PROVED | PROVED |
| That limit is ours: the 256 tokens the benchmark asks for, plus 8,192 to think with, 8,448 in all | PROVED | PROVED |
| What used the tokens up, the thinking or the answer | GUESS, both in one line | GUESS, in 2 lines, one for each |

We opened the lines they cite, in the gateway at the tag `part-4`, and they say so: run 2, line 197 holds `"truncated": true`; `gateway/app.py`, line 257 sets it when Google's finish reason is `MAX_TOKENS`, and nothing else does;
`gateway/gemini.py`, line 63 sends `max_tokens + self.thinking_allowance` as the limit; `gateway/bench.py`, line 66 holds the 256 and `gateway/config.py`, line 82 the 8,192.

- **The code gives those 8,192 as a default,** and the deploy script can set another number. No file in the folder says what the live service ran with. `cut-neon-1` writes that above its marks, and `cut-hydrogen-1` doesn't.
- **Their check on the cost proves less than it seems to.** Both show that 3,660 tokens in and 8,448 out cost $0.1377, the price in the line. That is right, but they got the 3,660 by taking the 8,448 for granted. `cut-neon-1` adds that the
  sum comes out as a whole number for the other cut answers too. It does for any limit: at our prices a token out costs as much as 5 tokens in, so the rest always comes out whole.
- **Both looked the question up in the other runs.** Run 1 cut it off too, at the same price, and in run 3 it got no answer: both calls ended on a 504. Of our 661 requests, 6 got a cut-off answer, all from Gemini Neon.
- **What would settle the GUESS:** log the thinking tokens and the answer's tokens apart. `gateway/gemini.py`, line 112 adds them up, and the log line holds neither.
- **It is an easy one.** The prompt says that the answer was cut off, and `SPEC.md`, in the folder, says that `truncated: true` "means the model stopped at its output cap". Both opened that page, and neither cites it.
- **How they ran:** on 2026-12-27, in the same app and on the same 2 models, on the folder of the first 8 runs, file for file. The records don't say how they were started, or which commands they were allowed. They ran `ls`, `grep`, `find`,
  `sort` and `python3`, and `cut-hydrogen-1` tried `rg`, which wasn't there. Neither changed a file, called a model or searched the web. We haven't looked up a charge.
- **We cut the dates from their file lists,** and from those of the 10 runs below: [why](#what-we-cut-from-the-records).
- **2 runs give no rate.**

## The 10 runs on 5 failures

Can you trust a PROVED mark? Before these runs we picked 5 requests and wrote down which causes a line of the folder proves, and which none does: [key-marks.md](key-marks.md). Then each request went to 2 new agents, one a model, with
the 9 lines. Request 1 is the one the 2 runs above had, asked in other words.

| | Request, and its log line | What went wrong | PROVED, by our key | GUESS, by our key |
|---|---|---|---|---|
| 1 | `17f48308`, run 2, line 197 | the answer was cut off | the model stopped at our own limit, 256 + 8,192 tokens by our code | what used the limit up, and why the question needed so much |
| 2 | `a7396cde`, run 2, line 84 | the same | the same | the same |
| 3 | `6d95ba6e`, run 2, line 86 | the same | the same | the same |
| 4 | `addf770c`, run 1, line 214 | no answer | both calls ended on a 429, and our code makes one call a model | why Google turned them away |
| 5 | `d62ef59a`, run 1, line 212 | no answer | the first call ended on a 504, the second on a 429, one call a model | why each ended so, and whose time limit ended the first |

Every mark they gave, in the runs' own words, shortened. `python3 field-test/agent-debug/read_run.py marks-1-neon` ends on the whole lines, with what each cites:

| Run | PROVED | GUESS |
|---|---|---|
| marks-1-hydrogen | "hit its output token cap (`MAX_TOKENS`) at 8,448 tokens" | what used it up: thinking "and/or the exhaustive 13-Deployment audit prompt" |
| marks-1-neon | "The model hit `max_output_tokens`"; "routed to `gemini-4-neon` because its estimated token count exceeded the auto-routing threshold"; "a single combined output cap" | "Thinking tokens (`thoughts_token_count`) consumed most of the shared"; "a long visible answer"; "The live Cloud Run service actually ran with the code's default" |
| marks-2-hydrogen | "The model stopped at the `MAX_TOKENS` output limit"; "The gateway capped `max_output_tokens` at 8,448" | "spent most of the 8,448-token cap on thinking tokens" |
| marks-2-neon | "The model stopped at its `max_output_tokens` cap"; "The 11,502-char prompt routed to `gemini-4-neon`" | "cutting off the visible answer"; "Run-to-run variance" |
| marks-3-hydrogen | "Model hit `max_output_tokens` (`MAX_TOKENS`) at 8,448 tokens"; "Prompt routed to `gemini-4-neon`" | "was exhausted by `thoughts_token_count` on run 2" |
| marks-3-neon | "The model stopped early because it hit `max_output_tokens`"; "The request was routed directly to `gemini-4-neon`" | "leaving too few tokens for the visible answer"; "Non-deterministic thinking/output length variance across runs" |
| marks-4-hydrogen | "Both models returned `ClientError 429` to the gateway"; "The GenAI client did not retry the 429 responses" | "rate-limit or quota exhaustion triggered the 429s"; "Concurrent benchmark worker load" |
| marks-4-neon | "model calls failed with HTTP 429"; "The gateway makes at most one attempt per model" | "Upstream shared-capacity exhaustion"; "Upstream server-side queueing/delay before returning" |
| marks-5-hydrogen | "Primary call to gemini-4-hydrogen failed with ServerError 504"; "Fallback call to gemini-4-neon failed with ClientError 429"; "Gateway returned HTTP 502" | "Medium thinking level and 8192 thinking allowance"; "Shared global endpoint capacity exhaustion" |
| marks-5-neon | "Cache miss required calling an upstream model"; "failed with `ServerError 504`"; "failed with `ClientError 429`"; "Gateway exhausted its two single-attempt model calls" | "hit the ~90 s request timeout"; "returned 429 because shared capacity on the `global` endpoint"; "was caused by upstream queueing before rejection" |

**What we counted,** twice, by 2 agents of ours that didn't see each other's count:

- **In all 10 runs, no cause is marked PROVED without a line that shows it.** They hold 23 PROVED and 19 GUESS, and each of the 23 was opened at the file and line it cites.
- **In all 6 runs on a cut answer,** the limit is found and marked PROVED.
- **In all 4 runs on a lost request,** the error codes are PROVED, and every reason on Google's side is GUESS.
- **All 10 looked their question up in the other runs.** None changed a file, called a model or searched the web.

**Where that is weaker than it sounds:**

1. **It is one proved cause, and the log line names it.** The 3 cut answers have the same cause, and each line says `"truncated": true`. On requests 4 and 5 the marks prove what happened, two error codes, and leave the reason open, as our key said they
   must. So no run had to prove a reason that no field points at.
2. **The line is often a line of our code, and that shows a default.** The deploy script can set another limit, and another length from which a question goes to Gemini Neon. No file in the folder says what the live service ran with.
   All 6 runs on a cut answer have a PROVED that rests on such a default. `marks-1-neon` alone gave that a GUESS of its own. Count each of those as a miss, and 4 of the 10 runs are left without one.
3. **One run overstates its proof above the marks.** `marks-3-hydrogen` says that the price is "confirming the model hit the exact `8,448`-token cap". [It can't](#the-2-runs-on-an-answer-that-was-cut-off): the price fits any limit.
4. **2 runs leave open what they marked PROVED.** `marks-4-neon` and `marks-5-neon` prove one call a model from a line of our code, and then name a retry in the live service as something still to rule out.
5. **Key, runs and grades are ours,** and the key's author had read the 2 runs above on request 1. That the key came first is our word.
6. **The agents could see the words "marks-test"** in their folder's path.
7. **6 answers have small errors outside their marks, and 5 of those cite a wrong line:** `marks-3-hydrogen`, `marks-3-neon`, `marks-4-neon` and `marks-5-neon` of the deploy script, and `marks-4-hydrogen` line 66 of `gateway/bench.py`, where line 111 sends
   that request. `marks-4-hydrogen` and `marks-5-hydrogen` also miscount the question's characters, and `marks-5-neon` says that lines 212 to 220 of run 1 all got a 429, where only the 5 even ones did.
8. **10 runs give no rate,** and say nothing on which model marks better.

**How they ran:** on 2026-12-27, one after the other, each a schedule that ran once with nobody at the screen, on the 2 models of the first 8 runs, with their list of allowed commands and their folder, file for file. The list didn't hold these either: 4 ran `git`.
All 10 are here, and none was made again. No charge: the app ran on the same monthly plan.

## What to know before you quote them

- **The prompt said the logs came from 3 runs of the same benchmark.** So the agents knew the other runs were there. It didn't tell them to compare, and all 22 did.
- **The folder of the first 8 runs names a cause Google can have.** `SPEC.md`, section 7, rule 9, says that a 429 on this endpoint "means shared capacity ran short". 7 of the first 8 runs
  opened that rule, and `neon-1` cites it in its answer. Of those 8 answers, the 6 that name congestion, capacity or overload all come from runs that had read it. `hydrogen-2` hadn't, and names none
  of them. The rule is about a 429, and this request ended on two 504s, so the step from one to the other is the agents' own. [The 2 runs without that hint](#the-2-runs-without-our-hint) took the step too.
- **We picked the request, and it is an easy one.** We took it because its line kept its error codes in [the other test](../README.md), and because both other runs had answered its
  question on the first call. Of the 33 requests that failed this way, 7 were answered in only one other run, and 15 others of the 62 were turned away twice with a 429. 2 later runs had [one of those](#the-10-runs-on-5-failures).
- **10 runs on one request give no rate,** and say nothing on which model debugs better.
- **On the lost request, every PROVED is about what failed or what the code does.** So an agent that marks every deeper cause GUESS, whatever the lines say, would look as good there. 8 runs have since
  had the 9 lines on a failure whose cause a line does name, [2 here](#the-2-runs-on-an-answer-that-was-cut-off) and [6 here](#the-10-runs-on-5-failures), and all 8 marked it PROVED.
- **With the 4 lines, all 4 Gemini Neon runs gave a cause as a fact that no line holds:** "it was caused by upstream shared-capacity congestion" and "during a transient
  upstream congestion wave" with our hint in the folder, and the 2 quoted above without it. No line of ours records how busy Google was. `hydrogen-1` wrote "transient upstream issue" in a heading.
- **With the 9 lines, every cause on Google's side is marked GUESS,** with what would settle it. All 4 also name a second reason, GUESS too: the models may have thought too long. The test
  they name is the same question at a lower thinking level. Our first try of it, on 2026-12-26, [settled nothing](../../docs/debug-from-logs.md#with-the-code-beside-the-log-give-your-agent-the-folder): no call ran out of time on either side. 3 of the 4 say why the log can't tell: `_format_backend_error`, in
  [gateway/gemini.py](../../gateway/gemini.py), keeps an error's name and code and drops its text.
- **Both Gemini Neon runs with the 9 lines marked a third thing GUESS:** that our own 90-second limit stopped each call. We had written PROVED for it before the runs. Nothing in the folder says whose
  limit it was, so their mark is the better one. [Another log of ours settles it](what-we-wrote-down.md#the-4-runs-with-9-lines): it was ours.
- **2 of the 22 changed the folder, and all 22 were told to change no file.** In `neon-2` and in `nohint-neon-1`, `uv run` made a `.venv` folder, and the agent deleted that folder with a command of its own.
- **Small numbers can be wrong, and so can the line an answer cites.** The lost request's question has 120 characters. 3 of the 4 Gemini Hydrogen answers say 119, 124 and 115. The 90 seconds are set on
  line 83 of the deploy script. The 4 Hydrogen answers cite it, and the first 4 Neon ones cite line 90, 74, 79 or 77 for it; `neon-2` gives 83 as well, for another setting. Of the 2 later ones, `nohint-neon-1` cites line 82 and `nohint-neon-2` lines 80 to 86, which hold it. The lines cited beside
  each PROVED are right, in all 16 marked answers.
- **That what counts was written before the runs is our word,** like [the rest of our order](../README.md#what-came-first-and-what-you-can-check).

## What we cut from the records

4 things, and nothing else. Every command, output and answer is there, as the app wrote it.

1. **Our Mac's folder.** It reads `/Users/you` here, in the commands, the outputs and the links of the answers.
2. **Our account's name in the lists `ls -la` prints.** It reads `you`.
3. **The app's own words around 3 messages,** in `neon-2`, step 30, and `nohint-neon-1`, steps 31 and 35: they tell the model that the app and no person sent it. What each message said is there.
4. **The dates in the lists `ls -la` prints,** in the 12 later records, `cut-` and `marks-`. They read `[date cut]`. They say when our Mac's files were written, and no count here rests on them.

**The times you see are on 2 clocks.** In the records, `created_at` is UTC, and `Created At` and `Completed At` are our Mac's time those days, UTC+1. The pages that say "on the Mac" or "Rome" are on UTC+1 too, and
[key-marks.md](key-marks.md) and [what-counts-marks.txt](what-counts-marks.txt) are in UTC. So [what-counts-cut.txt](what-counts-cut.txt), at 21:19 on the Mac, was written at 20:19 UTC: 6 minutes before the first of its 2 runs, and an hour before
the key, at 21:18 UTC. The folder key-marks.md names for those 2 runs is the one we worked in. Their records are `cut-hydrogen-1.jsonl` and `cut-neon-1.jsonl` here.

`thinking`, in some steps, is the short account the app keeps of what the model was thinking. It isn't an answer, no count here rests on it, and some of it is wrong: `neon-2` has the
request take 1.7 seconds there, and it took 176. The files the agents opened and the lines they printed are this repo's own.
