# Part 6's 2 scheduled shifts

On 2026-12-25 the app's schedule ran our agents twice, by day, with nobody clicking. The planner had not passed its test, so the builders
worked from tickets we wrote.

- The first shift took 3 minutes 18 seconds and had 2 tickets. Both builders handed theirs back with no file changed, so the checker never ran.
- The second shift took 3 minutes 5 seconds and had the cheaper version of Part 5's change again, with 2 faults of ours fixed. The builder
  changed one file, 106 of 106 tests passed, and the checker passed the change.
- That PASS was wrong: the change has 3 faults no test covers. Read again by script, the checker named the lost cost in 0 of 19 reads from a
  plain `git diff`, and in 18 of 18 with `git diff -W`. The 3 good changes of its test, read with `-W`, passed in 30 reads of 30.

See the 3 faults for $0, on a stand-in for Gemini: `python shift/second/show_faults.py`

## Put a shift on a schedule

In Antigravity, type `/automation` with the time, the model, the folder, the commands to allow, and one sentence: "Read shift.txt and
follow it to the letter". A new automation stays paused until you turn it on. A date with no year repeats every year, so pause a
one-time run after it ends.

The list of allowed commands does not hold an agent in. On our first shift at least 13 commands that were not on the list ran, all
read-only: the list only spares its commands a question. To block a command, put it on the deny list
([Antigravity's page on permissions](https://antigravity.google/docs/permissions)).

- [shift.txt](shift.txt), [job-list.txt](job-list.txt) and [tickets/](tickets/): the first shift's instructions, the job list and the 2 tickets
- [make_folders.sh](make_folders.sh) and [cut_results.py](cut_results.py): each role's folder from one commit, with nothing that gives it an answer
- [record/](record/README.txt): what the first shift left
- [second/](second/): the second shift's instructions, ticket, folders and [record](second/record/README.txt), and the 4 tests its ticket added
- [second/reread/](second/reread/pass-mark.txt) and [second/reread-good/](second/reread-good/pass-mark.txt): the reads again, each with its
  pass mark and its count, `count_reads.py` and `count_good_reads.py`
