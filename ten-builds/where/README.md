# The line that says where to count

In [our 10 builds](../README.md), 3 of the 5 services built with the 6 lines counted both calls of a slow request in the running total and left the slow model's call out of that request's log line. The line on cost had never said where
to count, and our judge had read only the total. So we wrote the line again and gave the request to 10 new agents, c01 to c10.

- **Out:** "Count the cost of every model call we start, also the one whose answer we don't use."
- **In:** "When the first model is slow and the second is asked too, both calls are in the running total and in that request's log line."

**10 of 10 services logged both calls, against 2 of 5 with our old line.** If the line changed nothing, chance would deal the builds this way 2.2% of the time. On [the 6 moments](../../docs/six-bad-moments.md), the same 10 services held 60 of 60.

**Both calls are there, and 2 of the 10 have the wrong cost.** 2 of these 10, c01 and c02, leave out the tokens the model thinks with, which [Google bills as output](https://ai.google.dev/gemini-api/docs/generate-content/thinking). On a call that costs $0.006 they
report $0.002. Our stand-in never sent such tokens, so neither check here could see it, and no line these agents got names them. [The check that does](../README.md#does-it-count-the-tokens-the-model-thinks-with) came after this result.

- **Made on** 2026-12-29, in Antigravity 2.43.1, with `gemini-4-hydrogen-medium` in all 10, each build in a new conversation, with nobody at the screen. None was thrown away.
- **[What counts](what-counts.txt)** was written after we'd seen the gap and before the first of these builds. That it came first is our word.
- **What it can't show:** that the line works on another model or for another request.

## 2 more lines, never given to an agent

The 6 lines skip 2 moments of [Part 8's 5](../../docs/six-bad-moments.md#the-issues-5-moments-and-our-6): a payment service that answers late, and a start that fails. No agent of ours got these 2, so no number on this page says anything about them:

```text
NEVER GIVEN TO AN AGENT
- When the payment service answers late, the customer is charged once.
- When a change is ready to merge, the app starts with it.
```

Leave the first line out when you paste them. Each has a test to copy: [test_charged_once.py](../../examples/test_charged_once.py) and [test_it_starts.py](../../examples/test_it_starts.py). [six-lines.txt](six-lines.txt) stays as the agents got it.

## What is here

| File | What it is |
|---|---|
| [six-lines.txt](six-lines.txt), [request-b.txt](request-b.txt) | The 6 lines with the new one, the version to paste, and the whole request |
| [log_check.py](log_check.py) | Makes the first model slow and reads the total and the log line, 3 times: `python3 ten-builds/where/log_check.py mine=../my-service` |
| `builds/`, `results/` | Each agent's files and last answer, and the judge's result for each |
| [sealed.txt](sealed.txt) | A hash of the files that could change the result. From this folder: `shasum -c sealed.txt` |

In a `last-answer.md`, a link that starts with `file:///Users/you/` is the agent's own path on our Mac. The file it names is in the same folder here.
