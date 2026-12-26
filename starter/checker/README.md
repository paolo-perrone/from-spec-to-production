# A checker of 8 lines

A checker is a second agent that reads one change against rules you wrote, before you merge it, and answers PASS or REFUSE. Copy 3 files:

- [SKILL.md](SKILL.md), its 8 lines. In Antigravity it goes in `.agents/skills/checker/` of the folder the checker works in.
- [rules.md](rules.md), with 3 of our rules to replace with yours.
- [score-table.md](score-table.md): your right answers and your pass mark, written before any read, then one row for each read. Keep it out of the checker's folder.

Test it on 2 changes of yours before you trust it: [the 7 steps](../README.md#test-a-checker-on-2-changes-of-yours) make the folders, try it on 2
changes of ours, and grade its answers against a key you write first. Make each diff with `git diff -W`, and add the body of every function the
new lines call that the diff leaves out.

How it did, on changes to our own gateway whose answers we held ([the test](../../starter-test/README.md)). The good changes are in the count, and so are
the bad ones:

| What it read | Reads | Right |
|---|---|---|
| 2 changes, as plain diffs, with the 3 rules here | 8: 4 by script on 2 models, 4 inside Antigravity | 8 |
| 8 changes, as `git diff -W` with the called functions, with 10 rules | 80 by script, 40 on each of 2 models | 75. Gemini Hydrogen passed one broken change 5 times of 5 |
| The same 8, with an 11th rule on the total that change breaks | 45 by script: all 8 on Gemini Hydrogen, that change on Gemini Neon too | 45 |

In those 5 wrong reads Hydrogen saw the fault and wrote it in a note, because no rule named it. So read the notes under a PASS.

### From a note to a rule

1. **The note,** under a PASS of Gemini Hydrogen: "line 299 calls `_record_metrics(latency_ms=latency_ms, cost_usd=cost_usd)` without `model`, so `metrics["cost_usd_total"]` skips
   `cost_usd` when one model answers before the other blocks (though the JSON log line's `cost_usd` is accurate and `rules.md` does not constrain `cost_usd_total`)."
2. **The rule we wrote from it:** "The cost total at `/metrics` is the sum of every request's `cost_usd`, whatever the request's status: a blocked or failed request adds its cost
   too." It names a whole kind of fault, and no line of that change.
3. **What it did:** Hydrogen refused the change in 5 reads of 5, and got the other 7 changes right as before.

We wrote that rule from the very fault it then caught, so this shows what a rule does for a fault you know, and nothing about the next one.

A note can also name a fault that a rule does cover. On one Django change below, rule 5 covered the fault, and Hydrogen still left it in a note in 5 reads of 5, where Gemini Neon
refused it 5 times of 5. Then make the rule plainer, or give the job to the stronger model.

Then it read changes of 2 projects that aren't ours, with 10 rules written from each project's docs ([the test](../../starter-test/unseen-bugs/README.md)). Of 6 real
bugs of Django and Celery, Gemini Neon refused 2 in every read and Gemini Hydrogen 1. Those 2 are the ones a rule covered: neither model stopped a bug that no rule
covered. None of 4 good changes was refused, in 40 reads. Which bugs a rule covers was judged after the reads, and 3 of the 4 "no" can be argued. So your rules decide what it stops, and the stronger model is the safer start.
