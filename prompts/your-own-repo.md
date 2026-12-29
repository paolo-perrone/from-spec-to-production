# Find what your own tests miss

Part 2, "How to Make Coding Agents Prove Their Work". Give your agent a copy of your repo, so its breaks never touch your working code, and replace the names in angle brackets with yours. In Google Antigravity, type `/plan` before the request to see the agent's steps first.

```text
My tests pass with <your test command>. I want to know what they miss. For each rule in <your spec> that <your code file> implements, break that one rule, run the tests, note whether they failed, and undo the break. Never edit <your tests folder>. End with a table: the rule, the break you made, and whether the tests caught it. Then list the breaks they did not catch.
```

When it reports, make 2 or 3 of the breaks it says your tests missed again yourself, so you check its proof too. Where your tests still pass, write the missing test.

## Give the agent a copy that runs its own code

A copied folder brings its old virtual environment along, and that one still loads the code of the first folder. The agent
would break the copy, the tests would pass, and every row of its table would say "missed". So clone, and install again:

```
git clone . ../my-repo-breaks && cd ../my-repo-breaks
python3 -m venv .venv && . .venv/bin/activate && <your install command>
```

Then prove it with one break by hand: put `)(` on the first line of the file the agent will change and run your tests. They
must fail. If they pass, they don't run this copy. Undo it with `git checkout -- <your code file>`.

## Then let a script check the agent's list

Making 2 or 3 breaks again by hand checks 2 or 3 rows of the table. To make all of them again, send this second message
in the same conversation. It is not in the issue. We sent it once, on 2026-12-25: [the agent saved 94 breaks](../results/part2-breaks-2.md), and the script
read its file as it was. Read the file yours writes all the same:

```text
Save every break in your table, the ones the tests caught and the ones they missed, in breaks.json at the top of the repo. It is a JSON list. Each break is an object with 4 texts: "rule", the rule in one sentence; "file", the path of the file you changed; "find", the exact text you replaced, long enough to stand only once in that file; and "replace", the text you put in its place. When one break changed several places in a file, give it a "change" list of objects with "find" and "replace" in place of its own two. The code must still load with each break in. Change no other file.
```

Copy that file and [starter/scripts/replay_breaks.py](../starter/scripts/replay_breaks.py) into your repo, and run
`python3 scripts/replay_breaks.py -- <your test command>`. It makes each break, runs your tests and puts the file back,
then says which breaks no test catches. [starter/README.md](../starter/README.md#find-what-your-tests-miss) has the rest, and
the step for CI.
