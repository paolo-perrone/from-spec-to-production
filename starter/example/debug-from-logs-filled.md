# Debug from your logs: our sheet, filled in

[The blank one](../debug-from-logs.md), on the course gateway's 3 benchmark runs of 2026-12-16. Every number comes from a command on
[the page](../../docs/debug-from-logs.md).

## One failed request, with the code beside the log

From [marked-hydrogen-2](../../field-test/agent-debug/what-we-wrote-down.md), one of our 10 runs on this request: `python3 field-test/agent-debug/read_run.py marked-hydrogen-2`.

The request, and the question no field of its line answers: `3468d88177d0469fa847fdbf6aeb8701`. Why was each call still running at our 90-second limit?

| Cause the agent named | Its mark | The line or the test it cites | What you found there, or who runs the test and when |
|---|---|---|---|
| Both calls ended on a 504 | PROVED | run 1, line 44, and `gateway/app.py`, lines 235 to 255 | the line holds both 504s, and the code answers 502 when no call gave an answer |
| Google's shared capacity was short | GUESS | Google's own logs for the time of the run | we can't open them |
| The models thought too long | GUESS | the same question with less thinking | our benchmark, first tried on 2026-12-26: no call ran out of time, with less thinking or without, so it stays a GUESS |

The PROVED you opened, and whether the values say what the words beside them claim: the first. They do, and they say what failed, with no reason for it.

The GUESS you can settle soonest, and the test you will run or the field you will log: too much thinking, because we can test that one ourselves.

The fix as one line: it acts when a call passes 60 seconds, and it stops that call and asks the other model.

| Failures the fix could save | Answers it would stop |
|---|---|
| 39 lost requests at most: 33 where both calls ran out of time, and 6 whose second call got a 429. 40 more answers could come sooner | 96 of the 546 that came on the first call |

So we didn't build it. The rest of the sheet is for the 7 steps that work from the lines alone.

## What one line can prove (step 1)

| Field | The question it answers | Who fills it |
|---|---|---|
| `status` | Did the request get an answer? | the gateway |
| `errors` | Which calls failed, and with which code? | the gateway, from Google's error |
| `latency_ms` | How long did the whole request take? | the gateway's clock |
| `model` | Which model was called last? | the gateway |
| `request_id` | Which request is this? | the calling app, or the gateway |

Fields a caller can fill: `request_id`

The question no field answers: why did the code come back?

## The lines (step 2)

| Lines in the log | Requests counted by something else, and by what | Failed | Answered |
|---|---|---|---|
| 661 | 661, by the benchmark that sent them. Our first copy of one run held 200 of its 220 | 62 | 599 |

## The guesses closed (step 5)

| What failed | Requests | The guess | Closed by a field, a page, another day or another setting | What it showed |
|---|---|---|---|---|
| both calls, 504 | 33 | the model needed longer than our limit | the same question in our 2 other runs | each was answered inside the limit at least once, so the question fits the limit. That the model wrote more that time, was slow that day or stalled stays open. 17 of the 33 fall in 2 slow stretches of the log |
| both calls, 504 | 33 | a limit of Google's stopped the calls, and not ours | another setting: our log from when the limit was 20 seconds | the calls stopped after about 18 seconds then and 88 now, so it was our limit |
| both calls, 429 | 15 | our quota was used up | Google's page | on this endpoint a 429 is no sign of a fixed quota |

## The fix (steps 6 and 7)

It acts when both calls are turned away in the first 60 seconds, and it changes no answer that came back: it makes one more call, 2 seconds later.

The line it leaves in the log when it works: status 200, with 2 refused calls in `errors`

Found after the run? How many times? No, 0 times in 220 requests: no call was turned away that evening, so the run says nothing about the fix.

## The 3 counts

| Failures with a reason beyond the code | Reasons a line of the log proves | Failures the fix can reach |
|---|---|---|
| 16 of 62, in Gemini Neon's first read with the prompt: the rows with two 504s. On the 15 with a 429 its reason was a quota, which Google's page rules out, and the other 31 had lost their codes | 0 | 11 of 62 at most, 9 of them in 14 neighbouring lines |

Good answers the fix would cut off or change: none. A 60-second limit on each call, the fix we didn't build, would have cut off 96 of 546.
