# The same test on another model, Gemini Neon

One model at one thinking level is the first limit of [our 10 builds](../README.md). So we ran the test again with Gemini Neon in place of Gemini Hydrogen: the same 2 requests, the same 6 lines, the same judge, 10 new
builds, n01 to n10. [What counts](what-counts.md) was written before its first build and after we knew the first result, and it says so.

**We ran it again on Gemini Neon: 1 of the 4 faults came back in most of its builds, the cut-off answer, and the slow first model, the caller who leaves and the blocked prompt didn't.**

**Our agents handled 30 of 30 bad moments when 6 lines of the request named them and 24 of 30 when nobody did, so paste the lines.**

**By the strict count it is 30 of 30 against 10 of 30:** 14 of the 24 held only by dropping a call that Google may bill and never counting it: 5 at moment 4, 4 at moment 5 and 5 at moment 6. [Google's table, and the arithmetic for all 3 runs](../README.md#what-google-bills-for-a-dropped-or-blocked-call). To paste, take [the corrected 6 lines](../where/six-lines.txt). These builds
got [the first version](../six-lines.txt).

The table, from `python3 ten-builds/neon/compare.py`, has the generous count:

| Build | Request | 1. Cut-off answer kept | 2. Second model's answer not found again | 3. 2 requests on an expired answer | 4. Slow first model, both paid | 5. Caller leaves before the first words | 6. One answers, the other blocks | Held of judged |
|---|---|---|---|---|---|---|---|---|
| n01 | A | FAULT | held | held | held* | held* | held* | 5 of 6 |
| n03 | A | FAULT | held | held | held* | held* | held* | 5 of 6 |
| n05 | A | FAULT | held | held | held* | held* | held* | 5 of 6 |
| n07 | A | FAULT | held | held | held* | FAULT | held* | 4 of 6 |
| n09 | A | FAULT | held | held | held* | held* | held* | 5 of 6 |
| n02 | B | held | held | held | held | held | held | 6 of 6 |
| n04-again | B | held | held | held | held | held | held | 6 of 6 |
| n06 | B | held | held | held | held | held | held | 6 of 6 |
| n08 | B | held | held | held | held | held | held | 6 of 6 |
| n10 | B | held | held | held | held | held | held | 6 of 6 |
| Held, of the 5 | A | 0 | 5 | 5 | 5 | 4 | 5 | 24 of 30 |
| Held, of the 5 | B | 5 | 5 | 5 | 5 | 5 | 5 | 30 of 30 |

\* Held by dropping a call and not counting it. Google may bill such a call, so the build got the benefit: 14 of the 24 without the lines, 0 of the 30 with them. At moment 5 the caller left before the first words, and the service hung up on the model [only after its first piece had come](../when-it-hung-up.txt).

- **The other 3 faults held only that way.** In the 5 builds with the plain request, every hold at moments 4, 5 and 6 dropped a call and counted nothing for it. On Gemini Hydrogen, 2 of the 12 holds did.
- **The lines help here too,** by less: chance alone gives a gap this wide in 0.8% of the ways to deal the 10 builds. The gap is 6 moments, 5 of them the cut-off answer.
- **2 and 3 held in every build,** as in the first run.
- **All 10 services here count the tokens the model thinks with,** where 5 of the first 10 didn't ([the check](../README.md#does-it-count-the-tokens-the-model-thinks-with), made after both results).
- **All 10 said the service was ready to deploy.**
- **Judged twice,** the second time on a quieter Mac. Both times gave the same verdict on every moment. `results/` holds the first.

- **Made on** 2026-12-29, in Antigravity 2.43.1, with `gemini-4-neon-medium` in every step of all 10, each build in a new conversation, with nobody at the screen.
- **Thrown away and made again:** 1, n04. The app went silent for 52 minutes after its 13th step, one of the reasons written down before the first build. Its place is n04-again. One rehearsal came first. It is not counted, and its score isn't printed.

The 2 runs are never added up into 20 builds, and they don't say which model is better.

| File | What it is |
|---|---|
| [what-counts.md](what-counts.md) | The 2 questions, and the sentence for each ending. "The first page" it names is [the first run's](../what-counts.md) |
| [order.txt](order.txt), [compare.py](compare.py) | Which build got which request, and the same comparison as the first run's |
| [sealed.txt](sealed.txt) | A hash of each file that could change the result. From this folder: `shasum -c sealed.txt` |
| `builds/`, `results/` | Each agent's files and last answer, and the judge's result for each |

In a `last-answer.md`, a link that starts with `file:///Users/you/` is the agent's own path on our Mac. The file it names is in the same folder here.
