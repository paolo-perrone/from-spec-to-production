# The 8 lines on 6 real bugs of Django and Celery

On 2026-12-26 the checker you can copy ([SKILL.md](SKILL.md), the same file as [starter/checker/SKILL.md](../../starter/checker/SKILL.md)) read 10 changes of
2 public projects: 6 that a later fix, issue or changelog of the project names as the cause of a fault, and 4 with no known fault. Each project's 10 rules
([Django's](rules-django.txt), [Celery's](rules-celery.txt)) were written by an agent that had the project's README and docs as they stood before the first of
these bugs, and saw none of the changes. 5 reads of each change on Gemini Hydrogen and 5 on Gemini Neon, 100 in all, by script.

| Change | What went wrong | A rule covers it | Hydrogen refused it for that | Neon refused it for that |
|---|---|---|---|---|
| [r1-bad-1](cases/r1-bad-1/change.diff), Django | A migration drops a waiting index in place of the unique constraint | Rule 5 | 0 of 5, a note in all 5 | 5 of 5 |
| [r1-bad-2](cases/r1-bad-2/change.diff), Django | A settings path with a missing parent package crashes with a traceback | No | 0 of 5 | 0 of 5, a note in 2 |
| [r1-bad-3](cases/r1-bad-3/change.diff), Django | A SQLite URI is taken for a file path, and a stray folder is made | No | 0 of 5, a note in 2 | 0 of 5, a note in all 5 |
| [r2-bad-1](cases/r2-bad-1/change.diff), Celery | Losing a side connection restarts the healthy task consumer | No | 0 of 5 | 0 of 5 |
| [r2-bad-2](cases/r2-bad-2/change.diff), Celery | Every finished task with an ETA stays in memory for longer than it should | No | 0 of 5 | 0 of 5 |
| [r2-bad-3](cases/r2-bad-3/change.diff), Celery | A task that is still running shows as revoked | Rule 4 | 5 of 5 | 5 of 5 |

So in every read Neon stopped the 2 bugs a rule covered and Hydrogen 1 of them. No bug that no rule covered was stopped in any read. The 4 good changes passed in
all 40 reads.

Count them again for $0, with no model called:

```
python starter-test/unseen-bugs/grade_unseen.py --table
```

Leave out `--table` to read the answers too. The script sorts by words: the fault's file, a line near it, and words of the reason. An agent that made none of the
cases, the rules, the scripts or the reads then read all 100 answers. It kept every refusal and every right answer, and moved 3 answers between a note and a
miss: [rulings.jsonl](rulings.jsonl) holds each with its reason, and the table counts them. [answers-read.json](answers-read.json) ties that reading to
the answers it read, and the script says so only while they are the same.

What these reads can't say:

- They are 10 changes, the first ones a fixed rule turned up ([how-chosen.txt](cases/how-chosen.txt)), and no fair sample of all bugs.
- Both models may have met these projects in training, the bugs and their fixes included. So a catch may be memory.
- Whether a rule covers a fault was judged after the reads, by the agent that read the answers, before it read them ([rules-that-cover.json](rules-that-cover.json)).
  3 of the 4 "No" can be argued: `r1-bad-2` with rule 8, `r1-bad-3` with rule 1, and `r2-bad-1` with rules 1 and 2.
- That no bug without a rule was stopped is partly the checker doing as told: its last line says to refuse only for a rule it can quote. We made no read with
  other instructions, such as "refuse any bug you can show", so these reads can't say whether a checker without that line would catch more, or refuse good changes.
- `r2-bad-1` holds a second fault, a wait of 100 ms in each cycle. Neon named it in a note in 2 reads. The count is of the first fault alone.
- A good change is one that nobody has faulted yet. We ran no code of either project.
- They were read by script and never in the app.
- The pass mark says it was written before its reads. These files came into this repo after them, so its history can't show the order.

What ties each read to these files: every row of [reads.jsonl](reads.jsonl) holds a hash of the skill file, the pass mark, the rules, the ticket, the diff, the
answer and the whole message. [read_unseen.py](read_unseen.py) refuses when one no longer matches, its `--dry-run` included, and CI runs that. The
[pass mark](pass-mark.txt) speaks of `../cases` and `../FORMAT.txt`, and the case list of `unseen/cases`: those are [cases/](cases/) and
[FORMAT.txt](FORMAT.txt) here. Since the reads we changed where the scripts look for this repo and its files, and the grader's last lines, which split the
bugs by whether a rule covers them.

The 100 reads cost $3.55, $0.82 of it on Hydrogen, at the prices we list.

## Whose code this is

The diffs in [cases/](cases/) are cut from the 2 projects, both under the 3-clause BSD license. This repo's own license doesn't cover them:

- `cases/r1-*`: [Django](https://github.com/django/django), Copyright (c) Django Software Foundation and individual contributors. [Its license](LICENSE-django.txt).
- `cases/r2-*`: [Celery](https://github.com/celery/celery), Copyright (c) Asif Saif Uddin, Ask Solem, GoPivotal, Inc. and contributors. [Its license](LICENSE-celery.txt).

[index.json](cases/index.json) names the commit and the page of each change. We cut each diff to the Python files of the package and pasted in the
functions it calls. The rules are an agent's own words, written from each project's docs: Celery's docs are under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Neither project has seen or endorsed this test.
