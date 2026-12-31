# Part 7's records: 661 log lines, and what our agents did with them

Records of our own test, to read, count again and dispute. For your own log, use [the page](../docs/debug-from-logs.md) and copy from
[starter/](../starter/README.md#debug-from-your-logs). Don't open an agent on this folder: the answer key is in it.

| File | What it holds |
|---|---|
| [lines.jsonl](lines.jsonl), [questions.jsonl](questions.jsonl) | our 3 runs' 661 log lines, and the question each request carried |
| [agent-debug/](agent-debug/README.md) | 22 runs in the Antigravity app: an agent with our logs, the code and a shell looks for the reason one request failed. 10 are on a lost request. The issue tells 20 of the 22: it leaves out the 2 that got the folder without our spec's hint. 2 are on an answer that was cut off, and 10 on 5 failures whose marks we wrote down first |
| [for-the-agent/log.jsonl](for-the-agent/log.jsonl) | the 124 lines of the other test, in which agents read the lines alone: 12 reads by script and 2 in the app |
| [key.jsonl](key.jsonl), [pass-marks.txt](pass-marks.txt) | the answer key and the pass marks, written before the first read, [by our word](#what-came-first-and-what-you-can-check) |
| [reads/answers/](reads/answers/), [reads/labels.json](reads/labels.json) | the 12 answers, and our label for each wording |
| [hand-count.txt](hand-count.txt) | our count of the 12 answers |
| [app-read/](app-read/record.txt) | the 2 reads in the Antigravity app |
| [benchmark-run/](benchmark-run/log.jsonl) | Part 7's one benchmark run, with the third call in the gateway |
| [less-thinking/](less-thinking/) | the lines of 2 later benchmark runs on Cloud Run, on the afternoon of 2026-12-26: [our old gateway](less-thinking/old.jsonl), and [a newer version](less-thinking/new.jsonl) that thinks less, asks Gemini Hydrogen first for every request and streams its answers. No question and no answer is in them. Google's log keeps `severity` outside the line |

"Paolo" in the pass marks is the course's author, and the "Marks Tester" in [second-trial-verdict.txt](second-trial-verdict.txt) is an agent of ours. Each
read's row holds a hash of the pass marks, so they stay as written.

| Command, for $0 | What it counts |
|---|---|
| `python field-test/agent-debug/read_run.py` | the 22 runs, in 3 tables, and 4 counts the agents gave, made again from our lines. With a run's name after it, that run step by step |
| `python field-test/reads/count_answers.py` | the 12 answers, by our labels |
| `python field-test/app-read/count_rows.py` | the 2 answers from the app |
| `python field-test/other_run.py` | the 33 requests that ran out of time twice, looked up in the other runs |
| `python field-test/bursts.py` | when the 62 failed |
| `python field-test/close_guesses.py` | 2 guesses of the agents, against 2 other logs of ours: whose time limit stopped the calls, and the 33 questions asked once more |
| `python field-test/second_call.py` | how the second model did after the first one failed, and the calls that ended on a 429 |
| `python field-test/less_thinking.py` | the test our agents named, less thinking: the first calls that ran out of time on both versions, 0 of 170 and 0 of 220 to Gemini Hydrogen. With none on either side, it settles nothing |
| `python field-test/shorter_limit.py`, `python field-test/reach.py` | what 2 fixes would reach and cut off |

## What came first, and what you can check

This repo holds Part 7 as one commit. The commits our records name, such as `09278d5`, stayed in our own copy. So nothing here shows
which file came first, and every "before" in our records is our word:

| What we say | What you can check, for $0 | What you can't |
|---|---|---|
| The key, the pass marks and the grader were fixed before the 12 reads | They are the text that each read's row in [reads/reads.jsonl](reads/reads.jsonl) names. This prints `a83dea5cc5a2`, the `marks` of all 12 rows: `(cd field-test && python -c "import run_reads; print(run_reads.marks())")` | That we wrote them, or the hash, before the reads |
| [The builder's pass mark](../builder-test-part-7/pass-mark.txt) was written before it read its ticket | Its first 2 points: at the tag `part-7`, `scripts/verify.sh` prints OK with 111 tests, and `git diff --stat part-6 part-7 -- gateway` names 2 files | That it was written first |
| The 9 tests were written before the code | They fail without it: `git checkout part-7`, then `git checkout part-6 -- gateway`, then `scripts/verify.sh` counts 100 of 111, then `git checkout HEAD -- gateway` and `git switch main` | That they were written first |
| The second count of the answers was made before its agent saw the first | Both the answers and our labels are here, to count a third time | That it saw no other count |
