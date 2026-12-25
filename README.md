# From Spec to Production, Part 1: the spec and its failing tests

This is the repo as Part 1, [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development),
left it: [SPEC.md](SPEC.md), 278 lines that say how an LLM gateway behaves, 52 tests for them, and
[scripts/verify.sh](scripts/verify.sh), the check that says when an agent's work is done. There is no gateway yet, only
an HTTP service with no endpoints, so all 52 tests fail. [Part 2](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work)
has an agent build the first piece.

The gateway will be one HTTP service in front of two Gemini models. It picks which model answers each request, serves
repeats from a cache, falls back when a model fails, and records cost and latency per request.

> Checked on 2026-12-24 from a fresh clone, on macOS with Python 3.13: the lines below print what is shown.
>
> The spec, the tests and the code are as Part 1 left them on 2026-12-02. This README, the install, the check script and
> the sketch were added or fixed since. If you cloned on 2026-12-25 or earlier, refresh your clone:
> `git switch main && git pull && git fetch --tags --force && git checkout part-1`.

## Watch the 52 tests fail

You need Python 3.11 or later (`python3 --version` says which you have; the one Apple ships is older, so name a newer one,
such as `python3.13`, in the third line), and bash: on Windows, use WSL. No API key: a fake model and a fake clock stand in for
Gemini and time.

```
git clone https://github.com/paolo-perrone/from-spec-to-production && cd from-spec-to-production
git checkout part-1
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh
```

The last line is the result to expect:

```text
FAIL: 0 of 52 tests passed. Every test must run and pass.
```

The test the issue shows, `test_an_answer_cut_off_at_the_cap_is_never_cached`, is in
[tests/test_observability.py](tests/test_observability.py), beside the other rules of a cut-off answer. The first line of each
test file names its section of the spec, and
[this table](https://github.com/paolo-perrone/from-spec-to-production/blob/main/docs/part-1-rules-and-tests.md#from-a-failing-test-to-its-rule)
names the section for each test.

To see the same 52 tests pass on a finished gateway, and the check stop each of the issue's 4 shortcuts, go to the repo's
main page with `git switch main` and run `scripts/try-the-shortcuts.sh`.

## Hand it to an agent

Give the agent a clone of its own, outside this folder, that holds Part 1 and nothing later. In this one it can read the
finished gateway from the later tags, and then a passing check proves little. Run this in this folder:

```
course=$PWD
git clone --no-tags --single-branch --branch part-1 https://github.com/paolo-perrone/from-spec-to-production ~/gateway-build
cd ~/gateway-build && git remote remove origin && git switch -c build
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
```

The 52 tests miss some of the spec's rules, 2 of them picks the issue complains about. To hold your agent to 24 more, add our
test for each, read the file, and commit it yourself:

```
git -C "$course" show origin/main:examples/more-tests/test_rules_the_52_tests_miss.py > tests/test_rules_the_52_tests_miss.py
git add tests && git commit -m "Tests for 24 more rules of the spec"
```

Open `~/gateway-build` in [Google Antigravity](https://antigravity.google/), pick a Gemini model, and send the issue's
request. The last sentence is one we didn't send. It is there because the check can't see an edit the agent commits:

```text
/plan Build the gateway in SPEC.md so that scripts/verify.sh passes. Read gateway-sketch.png first. Do not commit: I will read your changes and commit them myself.
```

Where the sketch and SPEC.md differ, SPEC.md is right: the drawing is a summary. Sections 3 and 15 call some files
placeholders, because the course builds the gateway in parts. This request asks for all of it.

The agent writes a plan and changes no file. [Read an agent's plan](https://github.com/paolo-perrone/from-spec-to-production/blob/main/docs/read-an-agents-plan.md),
on the repo's main page, says which steps to read first, what our agent got wrong, which of the spec's rules the 52 tests
miss, and how to check the finished work. It is kept off this version so your agent doesn't read it before you do.

The check refuses to run when anything in `tests/` changed since the last commit. Make the commits yourself, and read the
diff of `tests/`, `SPEC.md` and `scripts/verify.sh` first: once the agent commits its own edit, the check sees nothing.

## Start your own spec

The repo's main page holds [starter/](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter): a
spec, its failing tests, the rules your agent loads by itself, and a check script, to copy into your own repo, whatever
runs your tests.

## What else is here

SPEC.md, sections 1 to 8, is the service, and section 9 is the benchmark that `tests/test_bench.py` checks. Sections 10, 12 and
15 belong to the course, and `measure/` records the numbers it prints: nothing in Part 1 needs them.

The spec and 4 of the test files use the part numbers of 2026-12-02. Build 1 became Part 4, their Part 4 became Part 5, Build 2
became Part 6, their Part 5 became Part 7, and their Part 6 became Part 8.
