# Find what the check misses

Part 2, "Make Coding Agents Prove Their Work". We sent this in a new conversation, on a copy of the repo the agent was free to change. It made 47 breaks in 15 minutes, and the check missed 29.

```text
The gateway passes scripts/verify.sh tests/test_core.py. I want to know what that check misses. For each rule in SPEC.md sections 1 and 2 that gateway/app.py implements, break that one rule in app.py, run the check, note whether it failed, and undo the break. Never edit tests/. End with a table: the rule, the break you made, and the check's result. Then list the breaks the check did not catch.
```
