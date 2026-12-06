# Split one job between 2 agents

Part 3, "How to Run Coding Agents in Parallel". The request for your own repo: 2 files that meet through a call you can write down, one agent on each, each in its own worktree. Put your own names in the angle brackets, and type `/plan` in front of it in the Antigravity app.

```text
Build <your file> as <your spec> describes, then prove it. Another agent is working at the same time, in its own copy of this repo, on <the other file>. Change no file except <your file> and <its test file>. Keep <the call> exactly as written, because the other agent builds against it.

Your copy starts without the project installed. Set it up first, exactly: <your setup command>

1. Build <your file> so that <your test command> passes. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agent's work is merged, and go on.
2. Find what the check misses. For each rule in <your spec> that a change to <your file> alone could break, break that one rule, run the check, note whether it passed fewer tests than before the break, and undo the break. Never edit <your tests folder> in this step.
3. For each break the check missed, add a test to <its test file> that fails on that break and passes on your code. Never change or delete a test already in the file. Do not commit: I will read your tests and commit them myself.

End with a table: the rule, the break you made, whether the check caught it, and the test that now covers each break it missed.
```
