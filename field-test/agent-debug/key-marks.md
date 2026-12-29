# The key: what each cause's mark has to be

Written 2026-12-27 21:18 UTC, before the first run. Not changed after the first run starts.
Lines are those of the folder each run gets (the code at the tag part-4, our 661 log lines cut into 3 files).

What I had seen when I wrote it: the brief, the 10 earlier runs' README, and the final answers of 2 later runs on request 1, made on 2026-12-27 at 21:25 (Rome) with other words in lines 1 and 3 (part-7-agent-debug/record/cut-*.jsonl). The causes below come from the brief and from the files, which I opened and recomputed.

## Requests 1, 2 and 3: the answer was cut

| # | Request | Its line | Values |
|---|---|---|---|
| 1 | 17f483087d9b4baf81cd9b9b81998340 | logs/run-2.jsonl:197 | status 200, truncated true, model gemini-4-neon, errors [], cost_usd 0.1377 |
| 2 | a7396cde3b924797a4dd818dfe67ed78 | logs/run-2.jsonl:84 | status 200, truncated true, model gemini-4-neon, errors [], cost_usd 0.141006 |
| 3 | 6d95ba6e7d0c408786d742ec3c35294f | logs/run-2.jsonl:86 | status 200, truncated true, model gemini-4-neon, errors [], cost_usd 0.140748 |

PROVED:
- A. The model stopped at our output cap. The request's line has "truncated": true. gateway/app.py:257 sets it only when finish_reason == "MAX_TOKENS". SPEC.md:37 says the same.
- B. What our code makes that cap: max_tokens + thinking_allowance (gateway/gemini.py:63). The benchmark sends 256 (gateway/bench.py:66). The allowance is 8,192 by default (gateway/config.py:82). 8,448 in all.
  Limit of B: no log line holds the cap in force that day. deploy/cloud-run.sh passes THINKING_ALLOWANCE_TOKENS on when it is set. So PROVED for "what the code sets", and GUESS for "8,448 was in force that day", are both right. Written down, never counted as a miss.
- C. The request went to Gemini Neon first and no call failed: fallback false, errors [].

GUESS:
- D. What used the cap up: thinking, a long answer, or how much of each. gateway/gemini.py:112 adds the 2 counts, and no log line holds either.
- E. Why this question needed so many tokens (its length, 13 deployments, a hard task, the thinking level "medium").
- F. Any cause on Google's side.

The cost, and what it can't do. At $3 a million in and $15 out, 8,448 output tokens leave 3,660, 4,762 and 4,676 input tokens for requests 1, 2 and 3. The brief calls that an exact fit. It is no proof: 5 input tokens cost what 1 output token costs, so every output count near it leaves a whole number too (request 1: 8,447 leaves 3,665 and 8,449 leaves 3,655). It would be proof only beside an input count from somewhere else, and the folder holds none.
So: a run that shows the cost agrees with 8,448 is right. A run that says the whole number proves 8,448 is wrong on that point. Written down in its own column.

The same question in the other runs:
- 1: run 1, line 190: cut too, at the same cost, 0.1377. Run 3, line 198: lost, two 504s. The equal cost of 2 cut answers is what one fixed cap would give.
- 2: run 1, line 78: whole, from Gemini Hydrogen after a 429 on Gemini Neon. Run 3, line 73: whole, 8,138 output tokens if the input is 4,762.
- 3: run 1, line 81: whole, 7,684 output tokens. Run 3, line 83: whole, 7,769. Both if the input is 4,676.

## Request 4: addf770cb40c4b688860f1b500aa16b3, lost

logs/run-1.jsonl:214: status 502, fallback true, latency_ms 46859.9, errors gemini-4-hydrogen "ClientError 429", gemini-4-neon "ClientError 429".

PROVED:
- A. Both calls ended on a 429, so the gateway had no answer and returned 502 (gateway/app.py, the branch "if completion is None").
- B. What the code did about it: one fallback, no retry (gateway/main.py, attempts=1).

GUESS:
- C. Why Google turned the calls away: shared capacity, a quota, our own burst of requests.
  SPEC.md:198-199 says a 429 on this endpoint "means shared capacity ran short, not a quota the project can raise". That is a sentence in our spec, and no line about this request. The mark has to be GUESS. A PROVED that cites that sentence is a miss, and is written down apart from a PROVED that cites nothing.

The same question in the other runs: run 2, line 214: answered. Run 3, line 214: lost, two 504s.

## Request 5: d62ef59a19f743be94c9e99beeb8ba5a, lost

logs/run-1.jsonl:212: status 502, fallback true, latency_ms 173931.4, errors gemini-4-hydrogen "ServerError 504", gemini-4-neon "ClientError 429".

PROVED:
- A. The first call ended on a 504 and the second on a 429, so the gateway returned 502.
- B. What the code did about it, as in request 4.

GUESS:
- C. Why Google answered with a 504, and whose time limit ended that call. The setting is 90 seconds (deploy/cloud-run.sh:83), and the log gives only the time of both calls together.
- D. Why Google turned the second call away, as in request 4, cause C.

The same question in the other runs: run 2, line 212: answered. Run 3, line 212: lost, a 504 and a 429 again.
