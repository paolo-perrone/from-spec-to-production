# Write the missing tests

Part 2, "Make Coding Agents Prove Their Work". We sent the first message with the agent's own list of missed breaks pasted below it. The agent wrote 21 tests; we read them and committed them ourselves, then sent the second message. The check then caught all 47 breaks.

First message:

```text
PYTHON=.venv/bin/python scripts/verify.sh tests/test_core.py passes with 9 tests. When each rule in SPEC.md sections 1 and 2 was broken in gateway/app.py one at a time, that check missed the breaks listed below. Write tests in tests/test_core.py so that the check fails on each of these breaks and still passes on the current code. Change no file outside tests/. Do not commit: I will read your tests and commit them myself. While tests/ differs from the last commit, scripts/verify.sh refuses to run, so run the tests with .venv/bin/python -m pytest tests/test_core.py. End with a list of each break and the test that now covers it, or why no test can cover it on this build.

<the list of breaks the check missed>
```

Second message, after we committed the tests:

```text
I read your tests and committed them. scripts/verify.sh tests/test_core.py now passes with 30 tests. Now, for each break listed in my first message, break that one rule again in gateway/app.py, run PYTHON=.venv/bin/python scripts/verify.sh tests/test_core.py, note whether it failed, and undo the break. Never edit tests/. End with a table: the break you made, and whether the check caught it. Then list the breaks the check still did not catch.
```
