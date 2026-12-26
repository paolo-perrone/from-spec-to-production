# The checker's test

Part 6's checker read 7 changes whose answers we wrote down before its first read: 4 flawed and 3 good, 2 of them held back until its
skill file was final. It read each change 5 times on Gemini Hydrogen and 5 times on Gemini Neon, by script.

It got 7 changes of 7 right on both models, in all 70 reads, so both models pass, and the checker runs on the cheaper one, Gemini Hydrogen. Change 1 was refused for its
uncounted call in 10 of 10 reads with the rule on each model, and in 0 of 10 without it. Those 20 reads without the rule still refused the change, each for
another of its faults, so what the missing rule lost is that one reason, and not the refusal. All 128 reads cost $13.78, the 70 graded ones
$5.88 ([docs/measurements.md](../docs/measurements.md)). The test shows that the checker applies the rules we wrote, not that it finds a
fault no rule names. 5 reads show how steady a checker is on one change, and little more: one that misses a fault in 45 reads of 100 still gets
5 right of 5 about 1 time in 20. For 2 of the 4 flawed changes, the planted flaw (change 3) and the request id (change 6), the ticket quotes the rule
the change breaks. All these reads got plain `git diff` output. With `git diff -W`, only the 3 good changes were read again, and all 30 reads
passed ([shift/second/reread-good/](../shift/second/reread-good/pass-mark.txt)): the 4 flawed ones have no read with `-W` by this checker. The 8 lines you can copy
read all 7 with it, and the change this checker wrongly passed ([starter-test/](../starter-test/README.md)).

Grade the saved reads again, for $0, with no model called: `python3 checker-test/grade_reads.py checker-test/reads/reads.jsonl`

- [changes.txt](changes.txt): the 7 changes, the answer we held for each, and what we closed before the first read
- [pass-mark.txt](pass-mark.txt): the pass mark, written before the first read. [answers.json](answers.json) holds the answers for the script
- [changes/](changes/) and [tickets/](tickets/): each diff, and the ticket it was read with. [SPEC-as-read.md](SPEC-as-read.md): the spec each read got
- [reports/](reports/): the authors' own reports. Only one way of reading change 1 sends one
- [reads/](reads/): every answer with its tokens and cost, the grades, each skill file used, and 3 reads made in the app
- [run_reads.py](run_reads.py) makes the reads, each a paid Gemini call. [grade_reads.py](grade_reads.py) grades them
- [test_reads.py](test_reads.py) tests the grading, and fails when [the checker's skill file](../.agents/skills/checker/SKILL.md) is no longer the one the 70 reads got.
  CI runs it at every change
- [test_count_reads.py](test_count_reads.py) tests the count of the second shift's reads
