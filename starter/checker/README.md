# A checker of 8 lines

A checker is a second agent that reads one change against rules you wrote, before you merge it, and answers PASS or REFUSE. Copy 3 files:

- [SKILL.md](SKILL.md), its 8 lines. In Antigravity it goes in `.agents/skills/checker/` of the folder the checker works in.
- [rules.md](rules.md), with 3 of our rules to replace with yours.
- [score-table.md](score-table.md), to fill in after each read. Keep it out of the checker's folder.

Test it on 2 changes of yours before you trust it: [the 7 steps](../README.md#test-a-checker-on-2-changes-of-yours) make the folders, try it on 2
changes of ours, and grade its answers against a key you write first. Make each diff with `git diff -W`, and add the body of every function the
new lines call that the diff leaves out.

It has read 2 changes 8 times, all from plain diffs, and was right each time. That is a start and no proof.
