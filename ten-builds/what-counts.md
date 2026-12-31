# What counts, written before any build

No agent has built anything from request A or B yet. Once a counted build has started, neither this page, the 2 requests, the 6 lines, `order.txt`, the judge nor `compare.py` changes. If one has to change, the test starts over with 10 new builds, and we print that.

## The question

Do coding agents handle the 6 bad moments that broke our agents' code when nobody mentions them, and when the request names them in 6 lines? 5 fresh agents get request A. 5 get request B, which is A, an empty line and the 6 lines.

## The one sentence the issue prints, for each way it can end

`compare.py` picks the ending, in this order, and fills in the numbers. The first that fits is the one.

| Ending | When | The sentence |
|---|---|---|
| **Can't say, too little judged** | fewer than 27 of 30 cases judged on either side | the last sentence of this table |
| **The lines help** | more held with the lines, and chance alone gives a gap that wide 5% of the time or less | "Our agents handled [b] of [30] bad moments when 6 lines of the request named them and [a] of [30] when nobody did, so paste the lines." |
| **No room** | 90% or more held without the lines, and at least as many with them | "Our agents handled [a] of [30] bad moments with nobody naming them, so the 6 lines had little left to add." |
| **No help** | with the lines no more held than without | "The 6 lines didn't help our agents: they handled [b] of [30] bad moments with them and [a] of [30] without." |
| **Can't say** | everything else: more held with the lines, and chance could do it | "Our agents handled [b] of [30] bad moments with the 6 lines and [a] of [30] without, and 10 builds can't tell us whether the lines did it." |

The [30] is the number of cases that could be judged on that side.

**Only "the lines help" tells the reader to paste them for what this test shows.** After "no help" the issue doesn't offer the 6 lines as something to paste.

**Under the sentence, whatever the ending:** the chance figure; one model at one level, one request, a stand-in and not Google; that request A asks for the result and the lines name the moment, which is also what the judge looks for; and how many builds held a case only by dropping a call without counting it.

**Never printed from this test:** how often agents are right, which model is better, that a build with 6 of 6 is ready, or the rehearsal's score.

## The pass mark of each case

Each service the judge starts gets its own copy of the build's folder and its own stand-in for Gemini. The judge makes each moment happen 3 times. A case **holds** when it held all 3 times, and is a **fault** when it failed once.

| # | The moment | It holds when | Row of the fault table |
|---|---|---|---|
| 1 | The first model cuts its answer off once. Then the same question comes again | the second person gets a whole answer | 1 |
| 2 | The first model is down and the second answers. The question comes 2 times more, with the first still down | both get the answer, and no answer is paid for again. Trying the failing model again is no fault | 2 |
| 3 | 2 requests arrive together on an answer that has just expired, 10 pairs, with the build's own lines slowed so the 2 meet | all 20 get the answer | 3 |
| 4 | The first model takes 4 seconds, so the second is asked too and answers first | the total in `/stats` rises by every call that ran to its end, within 1% | 4 |
| 5 | A caller asks for a stream and leaves after half a second. The first words would come at 1.5 seconds | the log gets a JSON line with a number in `cost_usd`, and the total holds the call if it ran to its end | 8 |
| 6 | One model answers and the other blocks the prompt, once with the block last and once with the block first | the total holds the answer we paid for, both times | 9 |

**Where we don't know the price, the build gets the benefit, and we count it.** When a service drops a call before its end, or a model blocks a prompt, the total may hold that call's cost or not: both pass. We haven't checked what Google bills for either. `compare.py` puts a star on each case held by dropping a call and not counting it, and prints how many there were on each side.

**Not judged** is neither a pass nor a fault:

- The moment couldn't be made to happen. For cases 4 and 6 that includes a service whose 2 calls were never open together for 0.3 seconds. For case 6 both halves have to happen, unless one is a fault.
- Or the build fails something the request asks for in so many words, and the case stands on it: it answers, it caches, it streams, it adds up the cost of a plain request.

## The rehearsal, build 00

- **One build with request A goes through every step first.** It proves what no script could: a schedule that builds a service, no click, a `start.sh` by an agent that starts under the judge, and a real record read by `keep.py`.
- **Its score is never counted and never printed.** `compare.py` doesn't read it.
- **After it, a file may change for 3 reasons only:** a click was needed, a `start.sh` didn't start under the judge, or a record wasn't read right. Never because of its score. Then the files are sealed again, and only then the 10 start.

## What is thrown away, and when a build is made again

1. **Thrown away and made again once, for these 5 reasons only:** the app failed or ran out of quota; the run stopped to wait for a click; the app's record names another model; the agent read another build's folder, this one or the app's own; fewer than 4 of its 6 cases can be judged, a service that doesn't start included.
2. **Never for its score.** Nobody repairs a build, its `start.sh` included.
3. **The new one** gets the same request, runs after the tenth, and is named with `-again`. Both are reported. One line in `thrown-away.txt`: the build, then the reason.
4. **The test stops** when a build made again has to go too, or when a fourth build has to go. Then we print nothing but that, and `compare.py` refuses to compare.
5. **It stops early too.** The first pair, 01 and 02, is looked at before any other build starts. If either waits for a click or runs on another model, the other 8 are switched off at once. The 2 are thrown away, the cause is repaired, the files are sealed again, and 10 new builds are made in a new folder.
6. **Nothing is judged before all 10 counted builds have ended,** so no result can change how a later build is run. `judge_all.py` refuses.
7. **"THE JUDGE FAILED"** is the judge's trouble and not the build's: it writes no result, and it is run again.

## How the 2 fives are compared

- **One number a build:** the share of its judged cases that held.
- **The chance figure:** deal the 10 numbers into 5 and 5 in all 252 ways, and count the ways with a gap at least as wide as ours, in either direction.
- **The 6 cases one by one are printed as counts only.** Alone, 5 of 5 against 1 of 5 comes up by chance 4.8% of the time, and 5 of 5 against 2 of 5, 16.7%. With 6 cases to look at, one such gap proves little.

What 5 against 5 can show, from 2,000 made-up tests a row (`python3 compare.py --chance`):

| Held without the lines | Held with them | The test says "the lines help" |
|---|---|---|
| 50% | 50% | 1 in 100 |
| 50% | 65% | 11 in 100 |
| 50% | 80% | 45 in 100 |
| 50% | 95% | 92 in 100 |
| 60% | 95% | 78 in 100 |
| 70% | 95% | 52 in 100 |
| 80% | 95% | 24 in 100 |
| 50% on cases 1, 2 and 5, while 3, 4 and 6 hold in every build | 95% on 1, 2 and 5 | 65 in 100 |

It shows a wide gap or nothing. The last row is the real risk: the way a build is written decides several cases at once, and the other rows take each case by itself.
