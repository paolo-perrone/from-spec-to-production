# Find what your own tests miss

Part 2, "Make Coding Agents Prove Their Work". Give your agent a copy of your repo, so its breaks never touch your working code, and replace the names in angle brackets with yours. In Google Antigravity, type `/plan` before the request to see the agent's steps first.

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

The repo's main page has the second message to send and the script that reads the file it makes:
[prompts/your-own-repo.md](https://github.com/paolo-perrone/from-spec-to-production/blob/main/prompts/your-own-repo.md).
