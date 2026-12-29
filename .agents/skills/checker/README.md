# Read this before you copy this skill file

[SKILL.md](SKILL.md) is our own checker, kept as [its test](../../../checker-test/README.md) read it: 70 right reads of 70. CI fails when it changes.

It judges a plain diff and opens no other file. So it passed [a broken change](../../../shift/second/README.md) whose fault sits in a function the diff left out.
2 things mend that: a diff made with `git diff -W`, or [2 changed lines](../../../shift/second/reread-open/skill.diff) that let the checker open the repo's files.

Its rules are Part 6's. Since Part 7, [SPEC.md](../../../SPEC.md), section 2, rule 5, allows a third model call in one case, and this file still tells the checker to refuse every third call.

For your own repo, copy [the checker of 8 lines](../../../starter/checker/README.md) instead.
