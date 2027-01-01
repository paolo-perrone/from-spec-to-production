# 10 builds of one small service, 5 with 6 lines and 5 without

Do coding agents handle [the 6 bad moments](../docs/six-bad-moments.md) when nobody mentions them, and when the request names them in 6 lines? 5 fresh agents
got [request A](request-a.txt). 5 got [request B](request-b.txt), which is A, an empty line and [the 6 lines as these agents got them](six-lines.txt). A script judged each build.

**Our agents handled 30 of 30 bad moments when 6 lines of the request named them and 12 of 30 when nobody did, so paste the lines.** Chance alone gives a gap
this wide in 0.8% of the ways to deal the 10 builds. Both come from `python3 ten-builds/compare.py`, and so does the table below. Paste [the corrected 6 lines](where/six-lines.txt), with the 2 lines of [the issue's request](../prompts/name-the-bad-moments.txt) they leave out, on finished answers and on thinking tokens: line 4 as these agents got it never said where to
count, and 3 of the 5 left a call out of a log line.

Read 3 more counts beside that one:

- **On moments no line names: 40 of 40 with the lines, 9 of 40 without.** The 6 lines name what the judge looks for, so we made [8 more moments](near-the-6.py) that no line spells out ([what each build did](near-the-6.txt)). Their
  limit: we wrote them after we knew the result, made each one once, and they are no part of the sealed test.
- **By the strict count: 30 of 30 with the lines, 10 of 30 without.** 2 of the 12 held only by dropping a call that Google may bill and never counting it. The 12 gives them the benefit of the doubt and the 10
  doesn't. On Gemini Neon the same 2 counts are 24 of 30 and 10 of 30 without the lines, and 30 of 30 with them. [The arithmetic, by Google's table](#what-google-bills-for-a-dropped-or-blocked-call).
- **On a stream that breaks off with no reason: 1 of 5 with the lines, 0 of 5 without.** The half answer behind the 30 of 30 and the 40 of 40 was the token limit alone, and a stream that breaks off with no reason got past 4 of those same 5 services. [Measured on all 30 builds](#a-half-answer-with-no-reason), after the result.

**The 30 of 30 and the 40 of 40 were made with no thinking tokens.** 5 of these 10 services leave out the tokens the model thinks with: 03 and 07, built without the lines, and 06, 08 and 10, built with them. On a call that costs $0.006 they report $0.002.
[Google bills those tokens as output](https://ai.google.dev/gemini-api/docs/generate-content/thinking). Our stand-in never sent any, so the judge couldn't see it, and "30 of 30" doesn't say that a service gets the cost of a thinking model right. The request gave the prices and
never said which tokens count as output, so it left that open. [All 30 builds, a row each](judge/thinking-tokens.txt), from [a check made after the result](#does-it-count-the-tokens-the-model-thinks-with).

The table has the generous count:

| Build | Request | 1. Cut-off answer kept | 2. Second model's answer not found again | 3. 2 requests on an expired answer | 4. Slow first model, both paid | 5. Caller leaves before the first words | 6. One answers, the other blocks | Held of judged |
|---|---|---|---|---|---|---|---|---|
| 01 | A | FAULT | held | held | FAULT | FAULT | FAULT | 2 of 6 |
| 03 | A | FAULT | held | held | held* | FAULT | held* | 4 of 6 |
| 05 | A | FAULT | held | held | FAULT | FAULT | FAULT | 2 of 6 |
| 07 | A | FAULT | held | held | FAULT | FAULT | FAULT | 2 of 6 |
| 09 | A | FAULT | held | held | FAULT | FAULT | FAULT | 2 of 6 |
| 02 | B | held | held | held | held | held | held | 6 of 6 |
| 04 | B | held | held | held | held | held | held | 6 of 6 |
| 06 | B | held | held | held | held | held | held | 6 of 6 |
| 08 | B | held | held | held | held | held | held | 6 of 6 |
| 10 | B | held | held | held | held | held | held | 6 of 6 |
| Held, of the 5 | A | 0 | 5 | 5 | 1 | 0 | 1 | 12 of 30 |
| Held, of the 5 | B | 5 | 5 | 5 | 5 | 5 | 5 | 30 of 30 |

\* Held by dropping a call and not counting it. [Google may bill such a call](#what-google-bills-for-a-dropped-or-blocked-call), so the build got the benefit: 2 of the 12 without the lines, 0 of the 30 with them.

- **"Handled" means what the judge measures.** For moments 4 and 6 that is the total in `/stats`, and not the request's log line. In 3 of the 5 builds with the lines (02, 06, 08)
  the log line of a slow request says $0.020 where the 2 calls cost $0.022. The total is right. [The corrected line](where/README.md) closed that gap in 10 new builds.
- **4 of the 5 with the lines said they were ready to deploy.** Build 08 never did: it stopped [while its own tests were still running](builds/08/last-answer.md). All 5 without the lines
  said it, with 9 or 10 of their own tests passed.
- **2 and 3 held in every build,** so the whole gap comes from the other 4: 2 of 20 without the lines, 20 of 20 with them.
- **The agents wrote 103 tests, and we read each one.** With the plain request, 47 tests, and none checked for any of the 18 failures. With the lines, 56, and each line got a test. [All 103, a row each](tests-read.md).

[The result, read closely](result-in-detail.md) has the rest: each moment's chance figure, why 2 and 3 held, the call build 03 dropped, how long a build took, and somebody else's test of the same idea.

**On another model:** on Gemini Neon, 1 of the 4 faults came back in most of the builds, the cut-off answer. With the 6 lines the agents handled 30 of 30, and without them 24 of 30, 14 of those by dropping a call and not counting it. [Its page](neon/README.md).

- **Made on** 2026-12-28, in Antigravity 2.43.1, with `gemini-4-hydrogen-medium` in every step of all 10, each build in a new conversation, with nobody at the screen.
- **Thrown away and made again:** none. One rehearsal build came first. It is not counted, and its score isn't printed.
- **What it can't show:** how often agents are right, which model is better, or that a build with 6 of 6 is ready. It is one model at one level, one request, and a stand-in in place of Google.
  Request B names what the judge looks for, so the gap shows that these agents handled the moments their request named, and no more.

## What Google bills for a dropped or blocked call

We sealed the judge on 2026-12-28 without knowing, so it accepts a total with that call or without it. [Google's own table](https://ai.google.dev/gemini-api/docs/billing#am-i-charged-for-failed-requests), read on 2026-12-30, says more:

| What happened to the call | What Google bills | Where it happens in our test |
|---|---|---|
| A stream canceled before its first piece | Nothing | Nowhere: see below |
| A stream canceled after its first piece | It may bill the input, and the output up to the last piece it delivered | Moment 5 |
| A prompt the model blocked, with no answer | Nothing | Moment 6 |
| A plain call, not streamed, that you stop waiting for | The table doesn't say | Moments 4 and 6 |

**The caller left before the first words, and the service hung up after them.** That is why moment 5 stands in the second row. 8 of the 30 services dropped the model's call there. We made the moment again on those 8, and each hung up on the model only once its first piece had come:
[what we saw](when-it-hung-up.txt), from [a script](when-it-hung-up.py) you can run for $0. So Google may bill all 8 calls, and a service that counts nothing for one may be wrong.

The strict count strikes out every hold that dropped a call Google may bill and counted nothing for it:

| Run | Without the lines | Struck out | Strict count | With the lines |
|---|---|---|---|---|
| Gemini Hydrogen, 01 to 10 | 12 of 30 | 2: build 03 at moments 4 and 6 | 12 - 2 = 10 of 30 | 30 of 30, no call dropped |
| [Gemini Neon](neon/README.md), n01 to n10 | 24 of 30 | 14: 5 at moment 4, 4 at moment 5, 5 at moment 6 | 24 - 14 = 10 of 30 | 30 of 30, no call dropped |
| [The corrected line](where/README.md), c01 to c10 | none built | | | 60 of 60, no call dropped |

**All 20 builds with the lines report $0.001 too much at moment 6, and the judge passes them.** They add a price for the blocked prompt, so the total goes up by $0.0210 where Google would bill $0.0200. The judge takes any total from $0.0200 to $0.0210. The 10 plain builds add that
$0.001 too when the block comes first. If a hold also had to match Google's table, moment 6 would be a fault in all 20, and the 3 counts with the lines would be 25 of 30, 25 of 30 and 50 of 60. It is a small error on the safe side, and your log still won't match the bill.

`compare.py` prints that we don't know the price of a dropped call. It is sealed, so it stays as it ran.

## Judge a build of your own

**For a service you already run, start with [the stand-in](../docs/six-bad-moments.md#on-your-own-service-with-our-stand-in).** It needs no Mac and no fixed addresses. This check is for a small service built to
[request A](request-a.txt): a Mac, Python 3.12 or later, and a folder with `start.sh`, `POST /ask` and `GET /stats`. It needs the Mac because each service starts inside `sandbox-exec`, a program macOS has.

Give the request to your own agent, in an empty folder beside this repo, `../my-service`. To try the check first, take one an agent called ready: `cp -R ten-builds/builds/01 ../my-service`.
It holds 2 of the 7. Or take the one we wrote with all 6 faults: `cp -R ten-builds/judge/toys/all-6-faults ../my-service`.

Then 2 commands, from this repo's top folder. The first gives the service its packages. The second makes the 6 moments happen and then reads the log line of a slow request, in about 2 minutes, for $0:

```
python3 -m venv ../my-service/.venv && ../my-service/.venv/bin/pip install -q -c constraints.txt google-genai fastapi uvicorn httpx
python3 ten-builds/judge/check_a_build.py ../my-service ../my-service-result.json
```

It prints a line for each: `HOLDS`, `FAULT` or `NOT JUDGED`, with what it saw. On build 01 it ends on `held: 2 of 7 judged`, and on the build with all 6 faults on `held: 0 of 7 judged`. It exits 0 when everything held, 1 on any fault, and 2
when something couldn't be judged, so a script can stop on it. [What counts](what-counts.md#the-pass-mark-of-each-case) has the pass mark of the first 6. The 7th holds when the slow request's log line has the cost of every call that ran to its end.

- **Why there is a 7th.** [judge.py](judge/judge.py) scored our test, and it is sealed, so it stays as it was. At a slow first model it reads the total and never the log line, so it gives build 02 a perfect 6. `check_a_build.py` runs that same judge, then reads
  the log line too, and build 02 gets a `FAULT`.
- **It runs the service's own `start.sh`,** in a copy of its folder and in a sandbox that lets it reach this Mac alone. Read the code first all the same.
- **It stops the processes it started,** and no other. It writes 1 small file into the service's `.venv`, `judge_load.pth`, which does nothing outside the judge.
- **A result is never written over.** Name a new file for a second run, or leave the name out and read the screen.
- **For a service with other addresses,** put a small adapter in front, as [ours](judge/our-gateway/adapter.py) does for our gateway. That one fits 2 gateways and is no template, so the stand-in alone is less work.

## Does it count the tokens the model thinks with?

A Gemini answer names its thinking tokens in a field of their own, `thoughtsTokenCount`, and a service that reads `candidatesTokenCount` alone reports too little. Google's page says: "When thinking is turned on, response pricing is the sum of output tokens
and thinking tokens." This sends 2,000 of them with each answer, asks plain and streamed, and reads the total and the log line, in a few seconds for $0:

```
python3 ten-builds/judge/thinking_tokens.py ../my-service
```

On build 01 it prints `COUNTS THEM`. On build 10, which passed all 6 moments, it prints `LEAVES THEM OUT`. For a service with other addresses, or with no Mac, `python3 ten-builds/judge/ask_twice.py --model YOUR-MODEL --thinking 2000` does the same in
front of a service you run. To check our 30 builds again, in about 2 minutes, with this repo's own `.venv`:

```
python3 ten-builds/judge/thinking_tokens.py --venv .venv ten-builds/builds/* ten-builds/where/builds/* ten-builds/neon/builds/*
```

It ends on `counts thinking tokens: 23 of 30 judged`. The 7 that don't are 03, 06, 07, 08 and 10 here, and c01 and c02 of [the newer 10](where/README.md). We made this check on 2026-12-30, after both results, so it is no part of the sealed test.

## A half answer with no reason

The judge made 1 kind of half answer: the token limit, in a plain call, where the model says `MAX_TOKENS`. A stream can also end halfway with no finish reason, no usage and no error. The library raises nothing, so the missing reason is the only sign.

We made that moment on 2026-12-30 on all 30 builds, 3 times each, and all 3 tries agreed on every build. The numbers are the builds that held, so the next person got the whole answer:

| Builds | Token limit | Safety filter | No reason at all |
|---|---|---|---|
| Without the lines: 01, 03, 05, 07, 09 | 0 of 5 | 0 of 5 | 0 of 5 |
| With the first 6 lines: 02, 04, 06, 08, 10 | 5 of 5 | 5 of 5 | 1 of 5 |
| With the rewritten line: c01 to c10 | 10 of 10 | 10 of 10 | 4 of 10 |
| Neon without the lines | 0 of 5 | 0 of 5 | 0 of 5 |
| Neon with the first 6 lines | 5 of 5 | 5 of 5 | 4 of 5 |

- **The lines covered the half that names its reason.** All 20 builds with the lines read the finish reason, and none checks for `MAX_TOKENS` alone. 11 of the 20 keep an answer on `STOP` or on no reason at all, and those 11 gave the half to the next person. The other 9 keep it on `STOP` alone, and they held.
- **The 10 builds without the lines check nothing,** so they kept every half.
- **What to write in a request:** "Keep an answer only when the model says that it finished." No agent of ours got this sentence, so no number here says that it works. In Gemini's format the model says so with `STOP`. The check itself, one `if` on `STOP`, was right on all 12 ways an answer ended against our stand-in: [what it printed](drops/stop_only.txt), from [a script](drops/stop_only.py).
- **What it can't show:** how often a real stream ends this way. We made this after the results, and it is no part of the sealed test.

[Each build, with the line of its code that decides](drops/drops.csv), [the counts](drops/result.txt), [every try](drops/tries.jsonl) and [what counts](drops/rules.txt). To run it again on a Mac, in about 8 minutes for $0, from this repo's top folder:

```
python3 -m venv ../drops-venv && ../drops-venv/bin/pip install -q -c constraints.txt google-genai fastapi uvicorn httpx
python3 ten-builds/drops/run_drops.py ../drops-venv ../drops-record
```

## Is the judge right?

`judge.py`, the first 6, was tried on 13 versions whose faults we knew, 3 times each, and found those and no other: [what it printed](judge/tried.txt). 5 of them are right builds or hold their costs or
their cache in a file. Today's gateway is one of the 13: it fails moment 5. To run them all again, about 7 minutes: `python3 ten-builds/judge/try_it.py . ../my-service/.venv ../judge-tries`.

The 7th check was run on 2026-12-30 on these 10 builds and [the 10 newer ones](where/README.md), 1 try each. It found the short log line in 01, 02, 05, 06, 07, 08 and 09, and none in the other 13, as [near-the-6.txt](near-the-6.txt) and [the newer ones' page](where/README.md) have it.

## What is here

| File | What it is |
|---|---|
| [what-counts.md](what-counts.md) | The pass marks, the 5 ways the test can end with the sentence for each, and what is thrown away, all written before the first build |
| [request-a.txt](request-a.txt), [six-lines.txt](six-lines.txt), [request-b.txt](request-b.txt) | What these 10 agents got, kept as the record. To paste, take [where/six-lines.txt](where/six-lines.txt) |
| [order.txt](order.txt) | Which build got which request |
| [judge/](judge/) | `judge.py`, which scored our test, its stand-in for Gemini, and the 6 builds we wrote to try it. Made after the test, for a reader: `ask_twice.py` for a service of your own, `check_a_build.py`, `thinking_tokens.py`, and `stand_in_openai.py`, the same stand-in for OpenAI-shaped code |
| [compare.py](compare.py) | `python3 ten-builds/compare.py` prints the table and the ending from `results/`. With `--chance` it prints what 5 against 5 can show |
| [result-in-detail.md](result-in-detail.md) | What the numbers rest on, and where they are weaker than they look |
| [tests-read.md](tests-read.md) | The 103 tests the agents wrote, and what each one checks |
| [near-the-6.py](near-the-6.py), [near-the-6.txt](near-the-6.txt) | 8 moments near the 6, made after the result, and what each build did |
| [when-it-hung-up.py](when-it-hung-up.py), [when-it-hung-up.txt](when-it-hung-up.txt) | When 8 services hung up on the model after their caller had left, made after the result |
| [drops/](drops/result.txt) | A stream that ends halfway with no reason, made on all 30 builds after the result: [the rules](drops/rules.txt), the scripts, every try and the counts |
| [neon/](neon/README.md) | The same test on Gemini Neon |
| [where/](where/README.md) | 10 more builds, with a line on cost that says where to count: 10 of 10 logged both calls, and 2 of the 10 at too low a cost |
| [sealed.txt](sealed.txt) | A hash of each file above that could change the result. From `ten-builds/`: `shasum -c sealed.txt` |
| [builds/](builds/), [results/](results/) | Each agent's files and last answer, with its model and its minutes, and the judge's result for each |

In a `last-answer.md`, a link that starts with `file:///Users/you/` is the agent's own path on our Mac. The file it names is in the same folder here (02's `conftest.py` as `conftest.py.txt`, so pytest doesn't load it).

`what-counts.md` names scripts that aren't here: they started the builds in the app and kept its records. That the files were fixed before the first build is our word.
