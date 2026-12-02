# llm-gateway

One HTTP service in front of two Gemini models. It picks which model answers each request, serves
repeats from a cache, falls back when a model fails, and records cost and latency per request.

The project built across "From Spec to Production: A Crash Course in Agentic Coding with Google
Antigravity", [The AI Engineer](https://theaiengineer.substack.com), December 2026. Each issue adds
one piece; [SPEC.md](SPEC.md), section 15, says which.

## Where it stands

Part 1: the spec and 52 failing tests. Nothing is built yet.

## Run the tests

```
pip install -e ".[test]"
scripts/verify.sh
```

`scripts/verify.sh` refuses to run when anything in `tests/` changed since the last commit, so a
coding agent can't pass by editing a test.

They run offline with no API key: a fake model backend and a fake clock stand in for Gemini and time.

## Measurements

Every number the course prints is recorded first by `python -m measure.run`, into `results/`, with
the time, the commit and the exact command. `scripts/verify.sh` logs each of its own runs there too,
refusals included. See SPEC.md, section 12.
