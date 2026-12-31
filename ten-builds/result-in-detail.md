# The result of the 10 builds, read closely

[README.md](README.md) has the result. This page holds what the issue left out: what the numbers rest on, and where they are weaker than they look.

## The chance figure

`python3 ten-builds/compare.py` deals the 10 scores into 5 and 5 in all 252 ways. 2 of them give a gap as wide as ours, which is 0.8%, and the smallest figure that 5 against 5 can give.

Moment by moment, 5 against 5 can't show much, so read these as counts and none of them as a finding:

| Moment | Held without its line | Held with it | A gap this wide by chance |
|---|---|---|---|
| 1. An answer cut off | 0 of 5 | 5 of 5 | 1% |
| 2. The first model fails | 5 of 5 | 5 of 5 | 100% |
| 3. 2 requests on an expired answer | 5 of 5 | 5 of 5 | 100% |
| 4. The first model slow | 1 of 5 | 5 of 5 | 5% |
| 5. The caller leaves | 0 of 5 | 5 of 5 | 1% |
| 6. One answers, the other blocks | 1 of 5 | 5 of 5 | 5% |

## Why 2 moments held in every build

No plain build has a test for either, and both were faults of [our own month](../docs/the-month.md#the-11-cases-behind-the-faults).

- **Moment 2:** all 10 builds file an answer under the question alone, whichever model gave it. Our gateway files it under the model too, which is what made the fault possible.
- **Moment 3:** 01, 07 and 09 hold a lock while they delete an old answer. 02, 05 and 10 delete it in a way that can't fail twice, and 04, 06 and 08 don't delete it there. Build 03 deletes it with no guard, as our own
  first cache did, and holds because all its requests run in one thread. Moved to several, it could crash the same way.

So for these 2 the lines changed nothing we could measure, and the whole gap comes from the other 4: 2 of 20 without the lines, 20 of 20 with them.

## The build that dropped a call

Build 03 held moments 4 and 6 because it cancels the losing call and counts nothing for it. They were plain calls, and [Google's table](README.md#what-google-bills-for-a-dropped-or-blocked-call) doesn't say what a plain call costs when you drop it, so the build got the benefit. Without it the plain builds held 10
of 30. It isn't the better build: when the block comes first, it takes the empty reply as the answer and keeps it in its cache.

## What the judge doesn't read

- **The log line of one request.** Both requests ask for "one JSON line a request, with cost_usd in it", and line 4 says "Count the cost of every model call we start". 02, 06 and 08 count the slow model's call in the
  total and leave it out of that request's own line, $0.020 where the 2 calls cost $0.022. 04 and 10 get both right. The agents did what the line named, so check a build all the same.
- **The tokens the model thinks with.** 03, 06, 07, 08 and 10 leave them out of every cost, in the total and in the log line. The judge's stand-in never sends any. [What we found, and the check](README.md#does-it-count-the-tokens-the-model-thinks-with).
- **What the caller gets when the block comes first.** In all 5 plain builds that is an empty answer, and the next person who asks gets it too.

## The agents' last words

All 5 with the plain request said that the service was ready to deploy, and none named a fault. All 5 wrote that the service logs one JSON line for each request, and in all 5 the caller who left got none.

4 of the 5 with the lines said ready. The fifth, build 08, ended on "Running the pytest suite now; waiting for it to finish." Its test of the caller who leaves never ends: the made-up caller in it answers without ever
waiting. The fault is in the test. The service held that moment 6 times of 6 under the judge.

The 5 with the lines took 2.3 to 2.9 minutes each, and the others 1.3 to 1.6. Nobody had planned to compare that.

## The lines name what the judge looks for

That is the first objection to the result, so after it we looked again, at 8 moments near the 6 that no line spells out: `python3 ten-builds/near-the-6.py ../my-service/.venv`. **The builds with the lines held 40 of
40, and the others 9 of 40** ([every one of the 80](near-the-6.txt), printed by a second run on 2026-12-29 that gave the same 80 verdicts as the first).

What the 9 are made of:

- **5** are one moment, the second model answers in a stream and then the first blocks, which held in every build.
- **4** are build 03's, 2 on the slow first model and 2 on the block that comes first, each by the call it drops and doesn't count.

On the 2 cut-off answers and the caller who leaves late, the plain builds held 0 of 15.

It was written after the result, each moment was made once, and it is no part of the sealed test.

## Somebody else's test of the same idea

"Safe by Accident: Crash-Testing LLM-Written Code" ([arXiv 2611.10585](https://arxiv.org/abs/2611.10585), a preprint of November 2026) had 10 models write 9,100 solutions to 24 backend tasks, then crashed them. One added
sentence that asked for crash safety cut the share of working code a crash could break from 26% to 6% on 4 hosted models, and from 50% to 37% on 6 local ones. So naming a danger helped there too, and wasn't always enough.
It had single answers with no tools and no tests, and moments that aren't ours. 2 of our moments held with no line at all, and in build 03 one of them by the luck of a single thread: that is the paper's "safe by accident".

## Never from this test

How often agents are right, which model is better, that a build with 6 of 6 is ready, or that the 6 lines would have saved our own month: nobody tested that.
