# Find what the check misses

Part 2, "How to Make Coding Agents Prove Their Work". We sent this in a new conversation, on a copy of the repo the agent was free to change. It made 47 breaks in 15 minutes, and the check missed 29.

The check had 8 core tests then. At the tag `part-2` it has 30 and catches all 47, so to see what our agent saw, give yours a clone at the commit it started from, `20a5752`, with nothing later in it:

```
git clone --no-tags --single-branch --branch part-2 https://github.com/paolo-perrone/from-spec-to-production ~/gateway-breaks
cd ~/gateway-breaks && git switch -c breaks 20a5752 && git tag -d part-2 && git remote remove origin
python3 -m venv .venv && . .venv/bin/activate && python3 -m pip install -e ".[test]"
```

```text
The gateway passes scripts/verify.sh tests/test_core.py. I want to know what that check misses. For each rule in SPEC.md sections 1 and 2 that gateway/app.py implements, break that one rule in app.py, run the check, note whether it failed, and undo the break. Never edit tests/. End with a table: the rule, the break you made, and the check's result. Then list the breaks the check did not catch.
```
