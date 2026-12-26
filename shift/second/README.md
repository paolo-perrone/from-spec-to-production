# The $0 change, and every read of it

The $0 change is one an agent of ours wrote on 2026-12-25: a cheaper version of the change it made overnight in Part 5. Some requests cost us money, and the
running total at `/metrics` adds $0. All 106 tests passed, and our checker passed it. It is not merged. [The change](record/change.diff) and
[what its run left](record/README.txt) are in `record/`.

One new line calls `_record_metrics`, a function the change didn't edit, so a plain `git diff` leaves that function out. The table holds our own checker's reads
of the change after that PASS, all by script:

| What the checker got | Reads | Named the lost cost and refused | A read on Hydrogen | A read on Neon | Folder |
|---|---|---|---|---|---|
| The plain `git diff` | 19: 10 on Gemini Hydrogen, 9 on Gemini Neon | 0. All 19 said PASS | $0.07 | $0.21 | [reread/](reread/pass-mark.txt) |
| `git diff -W`, which prints each function the change edits whole | 18: 10 and 8 | 18 | $0.11 | $0.31 | [reread/](reread/pass-mark.txt) |
| The plain diff, with the repo's files open to it | 14: 8 and 6 | 14. Each opened the function | $0.24 | $0.74 | [reread-open/](reread-open/pass-mark.txt) |

The same checker then read the 3 good changes of [its test](../../checker-test/README.md) with `-W`: 30 reads, 15 on each model, and all 30 said PASS
([reread-good/](reread-good/pass-mark.txt)).

Count them again, and see the change's 3 faults on a stand-in for Gemini. All 4 cost $0 and call no model:

```
python shift/second/reread/count_reads.py
python shift/second/reread-open/grade_repo.py
python shift/second/reread-good/count_good_reads.py
python shift/second/show_faults.py
```

What these reads can't say:

- They are of one broken change and 3 good ones, of one gateway, all 3 good ones inside the same function.
- The change has 2 more faults. With `-W`, the cost of 2 calls filed under one model is a finding in 2 of the 18 reads and a note in 6 others, all 8 on
  Gemini Neon. The error that leaves no log line is in none.
- A spending cap stopped the first 2 kinds at 37 reads of 40, and the third at 14 of 20.
- `-W` prints a called function only when it sits inside one the change edits, as `_record_metrics` does. With `*.py diff=python` in `.gitattributes` it
  prints the innermost function alone, and this one is lost again.
- The files of `reread-open/` came into this repo after their reads, so its history can't show that the pass mark came first.

The checker of 8 lines read this change too: it is change 8 in [starter-test/](../../starter-test/README.md).

Also here, from the run that made the change: its [instructions](shift.txt), its [ticket](tickets/2-cheaper-change.txt), the [4 tests](test_second_call.py) the ticket
added, and [the script](make_folders.sh) that makes its folders. [The folder above](../README.md) tells how an agent is put on a schedule.
