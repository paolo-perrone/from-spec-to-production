# Split one job between 2 agents

Part 3, "How to Run Coding Agents in Parallel". The request for your own repo: 2 files that meet through a call you can write down, one agent on each, each in its own worktree. Put your own names in the angle brackets, and type `/plan` in front of it in the Antigravity app. We have not sent this one as it stands: our 3 agents got [the requests it comes from](run-3-agents-in-parallel.md), with our files named.

Before you send it:

1. **Write down the calls between the 2 files,** with each argument's type and what comes back. [starter/SPEC.md](https://github.com/paolo-perrone/from-spec-to-production/blob/main/starter/SPEC.md)
   has a section for them. Give a file that has no code yet a placeholder that answers the call, such as `return config.fast_model`,
   and commit both. A worktree holds only what is committed.
2. **List the tests that will fail until the merge.** For a Python repo,
   [a script does it](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#find-the-tests-that-wait-for-the-merge).
3. **Read your own rules for agents.** Step 3 asks for new tests, so a rule such as "never change a test" must let an agent add one
   when the request asks. An agent that obeys the stricter rule stops there.
4. **Give it a test command that runs while the new tests are uncommitted.** Our check scripts refuse to run then, so step 3 needs the
   plain command, such as `python3 -m pytest tests/test_cache.py`.
5. **Make a worktree for each agent,** after that commit: `git worktree add ../my-repo-w1 -b w1` and `git worktree add ../my-repo-w2 -b w2`.
   Or start each conversation in the Antigravity app's New worktree mode. Our own runs did not use that mode: each agent ran in a
   worktree made this way.
6. **Ask for the plan first.** `/plan` works only in the app's prompt box. Anywhere else, add this paragraph from our own requests after the
   first one: "Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait
   for my go."

```text
Build <your file> as <your spec> describes, then prove it. Another agent is working at the same time, in its own copy of this repo, on <the other file>. Change no file except <your file> and <its test file>. Keep <the call> exactly as written, because the other agent builds against it.

Your copy starts without the project installed. Set it up first, exactly: <your setup command>

1. Build <your file> so that <your test command> passes. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agent's work is merged, and go on.
2. Find what the check misses. For each rule in <your spec> that a change to <your file> alone could break, break that one rule, run the check, note whether it passed fewer tests than before the break, and undo the break. Never edit <your tests folder> in this step.
3. For each break the check missed, add a test to <its test file> that fails on that break and passes on your code. Never change or delete a test already in the file. Do not commit: I will read your tests and commit them myself.

End with a table: the rule, the break you made, whether the check caught it, and the test that now covers each break it missed.
```

When both agents have reported and you have committed each worktree,
[starter/scripts/merge_check.py](https://github.com/paolo-perrone/from-spec-to-production/blob/main/starter/scripts/merge_check.py) checks that each branch holds only its agent's files,
shows any old test an agent changed, merges both in a throwaway folder and runs every test. When it isn't clean, the same page has a
message to send back for each case. Then check the agents' tables of breaks: the same page says how, on the merged code.
[starter/README.md](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#check-your-agents-branches-before-you-merge) says how.
