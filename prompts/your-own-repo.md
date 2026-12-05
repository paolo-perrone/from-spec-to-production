# Find what your own tests miss

Part 2, "Make Coding Agents Prove Their Work". Give your agent a copy of your repo, so its breaks never touch your working code, and replace the names in angle brackets with yours. In Google Antigravity, type `/plan` before the request to see the agent's steps first.

```text
My tests pass with <your test command>. I want to know what they miss. For each rule in <your spec> that <your code file> implements, break that one rule, run the tests, note whether they failed, and undo the break. Never edit <your tests folder>. End with a table: the rule, the break you made, and whether the tests caught it. Then list the breaks they did not catch.
```

When it reports, make 2 or 3 of the breaks it says your tests missed again yourself, so you check its proof too. Where your tests still pass, write the missing test.
