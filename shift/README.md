# 2 scheduled shifts, and the change one of them left

Part 6 teaches the checker and how to put an agent on a schedule. The planner, the builder and the 2 shifts below are work we tried on the way: the records
are real, and the issue doesn't teach them.

On 2026-12-25 the app's schedule ran our agents twice, by day, with nobody clicking. The planner had not passed its test, so the builders
worked from tickets we wrote.

- The first shift took 3 minutes 18 seconds and had 2 tickets. Both builders handed theirs back with no file changed, so the checker never ran.
- The second shift took 3 minutes 5 seconds and had the cheaper version of Part 5's change again, with 2 faults of ours fixed. The builder
  changed one file, 106 of 106 tests passed, and the checker passed the change.
- That PASS was wrong: the change has 3 faults no test covers. Read again by script, the checker named the lost cost in 0 of 19 reads from a
  plain `git diff`, and in 18 of 18 with `git diff -W`. The 3 good changes of its test, read with `-W`, passed in 30 reads of 30. Its 4 flawed
  changes were read from plain diffs only, so the test's 5 of 5 on each says nothing about reads with `-W`. The reads with `-W` are of one
  broken change and 3 good ones of one gateway, all 3 inside the same function, and were made by script, never in the app.
- Read once more from the plain diff, with the repo's files open to it, the checker refused the change for the lost cost in 14 reads of 14, and opened the
  function that drops it every time. We planned 20: the spending cap stopped the other 6. Count them: `python shift/second/reread-open/grade_repo.py`

See the 3 faults for $0, on a stand-in for Gemini: `python shift/second/show_faults.py`

## Put a shift on a schedule

In Antigravity, type `/automation` with the time, the model, the folder, the commands to allow, and one sentence: "Read shift.txt and
follow it to the letter". A new automation stays paused until you turn it on. A date with no year repeats every year, so pause a
one-time run after it ends.

The request we typed for our first try of the schedule, with your names in the angle brackets and our shift's sentence in its middle:

```text
/automation Create an automation named <a name>. Schedule: <16:40 today, Europe/Rome, cron 40 16 25 12 *>. It starts a new conversation on each run, on Gemini Hydrogen, and works in the folder <the shift's full path>. Its instructions are one sentence: Read shift.txt in that folder, by its full path, and follow it to the letter. I need no test run. Ask me nothing you can decide yourself, and leave it disabled: I enable it on its card.
```

For a shift of your own, start from [starter/shift.txt](../starter/shift.txt), in the folders
[make_shift.sh](../starter/README.md#run-a-shift-with-nobody-at-the-screen) makes. The 2 shift files here are records of what ran: they hand
the checker a plain `git diff`, the setting that let the broken change through.

The list of allowed commands does not hold an agent in. On our first shift at least 13 commands that were not on the list ran, all
read-only: the list only spares its commands a question. The 10 we allowed and the 13 that ran are in
[record/commands.txt](record/commands.txt). To block a command, put it on the deny list
([Antigravity's page on permissions](https://antigravity.google/docs/permissions)). The sandbox is no lock either. Before the shifts, in the
builder's own test, the app's sandbox refused a `git commit`, and the builder ran the same command again outside the sandbox with nobody
clicking ([builder-test/record.txt](../builder-test/record.txt)).

What this folder holds:

- [shift.txt](shift.txt), [job-list.txt](job-list.txt) and [tickets/](tickets/): the first shift's instructions, the job list and the 2 tickets,
  as they ran
- [make_folders.sh](make_folders.sh) and [cut_results.py](cut_results.py): each role's folder from one commit, with nothing that gives it an answer
- [record/](record/README.txt): what the first shift left
- [second/](second/README.md): every read of the change the checker wrongly passed, on one page. Also the second shift's instructions, ticket, folders and
  [record](second/record/README.txt), and the 4 tests its ticket added
- [second/reread/](second/reread/pass-mark.txt) and [second/reread-good/](second/reread-good/pass-mark.txt): the reads again, each with its
  pass mark and its count, `count_reads.py` and `count_good_reads.py`
- [second/reread-open/](second/reread-open/pass-mark.txt): the reads with the repo's files open, their count, `grade_repo.py`, and [the 2 lines](second/reread-open/skill.diff)
  of the skill file that say the checker may open them. Its files came into this repo after the reads, so its history can't show that the mark came first
