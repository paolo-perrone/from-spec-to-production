# What counts in the second run, on Gemini Neon. Written before any build of it, 2026-12-29

**Everything of the first test stands** (`../part-8-ten-builds-2026-12-28/what-counts.md`): the 2 requests, the 6 lines, the 6 pass marks, the judge, `compare.py`, the 5 reasons to throw a build away and what follows. Only 2 things differ: the model, `gemini-4-neon-medium` in place of `gemini-4-hydrogen-medium`, at the same thinking level; and the names, n01 to n10, in a folder of their own. n00 is a rehearsal and is never counted.

**Known before it runs:** the first test's result, on Hydrogen. 4 moments failed there without the lines, in 5, 4, 5 and 4 builds of 5: the cut-off answer kept (1), the slow first model (4), the caller who leaves (5), the blocked prompt (6). The other 2 (2 and 3) held in every build. With the lines, 30 of 30 held.

## Question 1: do the same faults come back on another model?

Read on the 5 builds with the plain request, for moments 1, 4, 5 and 6. A fault **came back on Neon** when at least 3 of the 5 builds failed its moment.

| Ending | When | The sentence the issue prints |
|---|---|---|
| **The same faults** | all 4 came back | "We ran it again on Gemini Neon, and the same 4 faults came back, in [w], [x], [y] and [z] builds of 5." |
| **Some of them** | 1, 2 or 3 came back | "We ran it again on Gemini Neon: [n] of the 4 faults came back in most of its builds, [names], and [the others] didn't." |
| **None** | none came back | "We ran it again on Gemini Neon, and none of the 4 faults came back in most of its builds, so this list is one model's." |

A fault of moment 2 or 3 in any build is printed too, in one sentence.

## Question 2: do the 6 lines help on Neon?

`compare.py`, unchanged, picks the ending and its sentence, on Neon's 10 builds alone. The 2 runs are never added up into 20 builds.

## Printed whatever happens

- That this run was made after we knew the first one's result, and that its rules were written before its first build.
- All 4 counts on Neon, the ones that don't fit our story included. If the run stops, the issue says that it stopped and why.

## Never printed

Which model is better or makes fewer faults; a rate; the rehearsal's score.

## If it can't end

The quota runs out, or a fourth build has to go: the test stops, as the first page says. The issue then keeps the first test's words, "one model at one thinking level".
