# llm-gateway

[![check](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml/badge.svg)](https://github.com/paolo-perrone/from-spec-to-production/actions/workflows/check.yml)

> Status, Part 2: the gateway's 3 endpoints, and 30 core tests in `tests/test_core.py` that all
> pass. The routing and the cache are still placeholders; Part 3 builds them. Checked on 2026-12-05
> from a fresh clone, Python 3.14: it prints the lines below. CI runs the same check on 3.11 to 3.13. It needs Python 3.11 or later.

One HTTP service in front of two Gemini models. It picks which model answers each request, serves
repeats from a cache, falls back when a model fails, and records cost and latency per request.

The project built across "From Spec to Production: A Crash Course in Agentic Coding with Google
Antigravity", [The AI Engineer](https://theaiengineer.substack.com), December 2026. Each issue adds
one piece; [SPEC.md](SPEC.md), section 15, says which.

## Where it stands

Part 1: the spec and 52 failing tests.

Part 2: the gateway's endpoints, built by a coding agent. The core check grew from 7 tests to 30: one
test for cache rule 1, one for the `max_tokens` limit, and 21 the agent wrote for rules the check
missed, which we read and committed. The other test files cover later parts, so the whole suite
still fails.

The requests we sent the agent in each part are in [prompts/](prompts/), word for word. Each part's
code is tagged: `git checkout part-1` or `git checkout part-2` gives you the code as that issue left it.

## Run the tests

```
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
scripts/verify.sh
```

Today, at Part 2, the last line it prints is:

```text
FAIL: 49 of 75 tests passed. Every test must run and pass.
```

The core check, the one Part 2's agent had to pass:

```
scripts/verify.sh tests/test_core.py
```

```text
OK: all 30 tests passed, tests/ unchanged.
```

`scripts/verify.sh` refuses to run when anything in `tests/` changed since the last commit, so a
coding agent can't pass by editing a test. It uses `.venv/bin/python` when the repo has one.

## Replay Part 2's breaks

Part 2's agent broke 47 rules of the spec, one at a time, to find what the check missed. Replay them
with no agent:

```
python -m measure.sweep
```

```text
the check caught 47 of 47 breaks
before Part 2's new tests: 18 of 47
```

They run offline with no API key: a fake model backend and a fake clock stand in for Gemini and time.

## Measurements

Every number the course prints is recorded first by `python -m measure.run`, into `results/`, with
the time, the commit and the exact command. `scripts/verify.sh` logs each of its own runs there too,
refusals included. See SPEC.md, section 12.
