# Every read of the 8-line checker

The checker you can copy is 8 lines: [starter/checker/SKILL.md](../starter/checker/SKILL.md). These are all our reads of that file, 233. All but 4 were made by script:

| What it read | Reads | What came out | Count them again, for $0 |
|---|---|---|---|
| 8 changes of our gateway, with 10 rules | 80 | Right in 35 of 40 on Gemini Hydrogen and 40 of 40 on Gemini Neon | `python starter-test/grade_8line.py` |
| The same 8 with an 11th rule, in [3 runs](#8-changes-of-our-own-gateway) | 45 | All right: 40 of 40 on Hydrogen, and 5 of 5 on Neon, which read change 8 alone | the same command, with `new-rule`, `new-rule-good` or `new-rule-bad` after it |
| [6 real bugs and 4 good changes of Django and Celery](unseen-bugs/README.md), with 10 rules for each project | 100 | In every read Neon refused 2 of the 6 bugs and Hydrogen 1. No good change was refused | `python starter-test/unseen-bugs/grade_unseen.py --table` |
| 2 of the 8, as plain diffs, with [3 rules](../starter/checker/rules.md) | 8: 4 by script and 4 in the app | All right | `cd starter/example/checker && python ../../scripts/checker_test.py key.txt app-answers` for the 4 in the app |

The 4 by script of the last row are the last 4 rows of [checker-test/reads/reads.jsonl](../checker-test/reads/reads.jsonl). 4 earlier rows of the same
`stage`, `starter`, read an older wording of the lines, and are not in the 233.

To test the 8 lines on your own changes, follow [the 7 steps](../starter/README.md#test-a-checker-on-2-changes-of-yours).

## 8 changes of our own gateway

On 2026-12-26 the checker you can copy ([SKILL.md](SKILL.md), the same file as [starter/checker/SKILL.md](../starter/checker/SKILL.md)) read 8 changes to our
gateway whose answers we held: the 7 of [our own checker's test](../checker-test/README.md) and the broken change that checker wrongly passed, number 8 here. The issue calls number 8 [the $0 change](../shift/second/README.md).
5 of the 8 are bad and 3 are good. Each diff was made with `git diff -W`, and the functions its new lines call were pasted after it. The rules are 10
sentences ([rules.txt](rules.txt)), written by an agent that saw only [SPEC.md](../SPEC.md). Every read was made by script.

These rules are Part 6's, and so are the 11 of the other 3 runs below. Since Part 7 the spec, section 2, rule 5, allows a third model call in one case, and
rule 5 of ours still refuses every third call.

| Run | What it read | Reads | Right |
|---|---|---|---|
| this folder | all 8 changes, 10 rules, on Gemini Hydrogen | 40 | 35: change 8 passed in 5 of 5 |
| this folder | the same, on Gemini Neon | 40 | 40 |
| [new-rule/](new-rule/) | change 8, with an 11th rule, on both models | 10 | 10 |
| [new-rule-good/](new-rule-good/) | the 3 good changes, 11 rules, on Hydrogen | 15 | 15 |
| [new-rule-bad/](new-rule-bad/) | the 4 other bad changes, 11 rules, on Hydrogen | 20 | 20 |

In all 5 reads Hydrogen got wrong, a note under the PASS names the fault: a paid call's cost never reaches the total in `/metrics`. No rule spoke of that total,
and the 8 lines say to refuse only for a rule. The 11th rule does speak of it, and Hydrogen then refused the change 5 times of 5.

Count them again for $0, with no model called:

```
python starter-test/grade_8line.py
python starter-test/grade_8line.py new-rule
```

`new-rule-good` and `new-rule-bad` work the same way. Add `--findings` to read each finding. The script matches a place, a rule and words, never a reason, so an
agent that made none of the reads, the rules or the answers read the finding behind every catch, and overturned none.

What these reads can't say:

- They are 8 changes of one gateway, read by script and never in the app. For changes of other projects, see [unseen-bugs/](unseen-bugs/README.md).
- We wrote the 11th rule from the fault it then caught. It shows that a rule turns a note into a refusal, and nothing about new faults.
- With 11 rules, Neon read change 8 alone.
- For changes 3 and 6 the ticket quotes the rule the change breaks.
- Our own checker had the whole spec and read most of these changes from plain diffs, so the 2 tests can't be set side by side.
- Each pass mark says it was written before its reads, but these files came into this repo together, after the reads. So its history can't show the order, as it
  does for [checker-test/](../checker-test/).

What ties each read to these files: every row of a `reads.jsonl` holds a hash of the skill file, of the rules and of the whole message.
[read_8line.py](read_8line.py) refuses when one no longer matches, its `--dry-run` included, and CI runs that. [make_inputs.py](make_inputs.py) makes the 8
diffs again from this repo's history, and a test compares them with the ones here. The pass marks speak of `../run`, `run2` and `run3`: those are this folder,
`new-rule/` and `new-rule-good/`. We changed 2 things in the scripts since the reads: where they look for this repo, and the options that pick a run.

The 125 reads cost $5.11, $1.87 of it on Hydrogen, at the prices we list.
