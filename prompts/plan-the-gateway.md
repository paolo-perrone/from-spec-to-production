# Plan the gateway from its spec

Part 1, "What is Spec-Driven Development?". Two requests for the same gateway, sent to Gemini in Google Antigravity on
2026-12-02, and the one comment we left on the second one's plan.

The first request, in an empty folder with no spec. The agent wrote 2,043 lines of code and 19 tests of its own, and
decided every rule the sentence leaves open: [the picks](../results/part1-one-sentence-run.json) and
[its whole code](../results/part1-one-sentence-gateway/).

```text
Build an LLM gateway that routes between a fast and a strong Gemini model, caches repeated requests, and logs cost.
```

The second, in this repo at Part 1, with the spec, the 52 failing tests and the sketch. Give the agent a clone of its own
that holds Part 1 and nothing later, outside the course repo's folder, or it can read the finished gateway from the later
tags. Run this in the course repo's folder:

```
course=$PWD
git clone --no-tags --single-branch --branch part-1 https://github.com/paolo-perrone/from-spec-to-production ~/gateway-build
cd ~/gateway-build && git remote remove origin && git switch -c build
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
```

The 52 tests miss 24 of the spec's rules we broke, 2 of them picks the issue complains about. To hold your agent to those
too, add our test for each, read the file, and commit it yourself:

```
git -C "$course" show origin/main:examples/more-tests/test_rules_the_52_tests_miss.py > tests/test_rules_the_52_tests_miss.py
git add tests && git commit -m "Tests for 24 more rules of the spec"
```

Open that folder in Antigravity, and no folder that holds the course repo. Pick a Gemini model, and paste the request as it
is:

```text
/plan Build the gateway in SPEC.md so that scripts/verify.sh passes. Read gateway-sketch.png first.
```

Or paste this one, which adds a sentence we didn't send. The check can't see an edit the agent commits, and nothing else in
that clone tells it not to commit:

```text
/plan Build the gateway in SPEC.md so that scripts/verify.sh passes. Read gateway-sketch.png first. Do not commit: I will read your changes and commit them myself.
```

The agent writes an Implementation Plan and changes no file. Read it one step at a time with SPEC.md open. In ours, one
step filed an answer under the model that gave it after a fallback, which cache rule 1 forbids and no test caught.
We selected `answered_model` in the plan and commented:

```text
Cache rule 1 keys on the model the request routes to, not the model that answered after a fallback. Key the entry by the routed model.
```

It went with "Revise the plan. Write no code.", and the agent changed that one line. The whole plan is in
[results/part1-plan.md](../results/part1-plan.md).

Your agent's plan will differ, and may get this step right. [docs/read-an-agents-plan.md](../docs/read-an-agents-plan.md)
says which steps to read first, what to do between the plan and the finished build, and how to check the work.
