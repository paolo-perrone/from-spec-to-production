# From Spec to Production, Part 3: three files built by 3 agents at once

This is the repo as Part 3, [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel),
left it: the LLM gateway's routing ([gateway/routing.py](gateway/routing.py)), its cache ([gateway/cache.py](gateway/cache.py))
and its eval runner ([gateway/evals.py](gateway/evals.py)), each written by its own agent, at the same time, in its own git
worktree. Each agent broke its own file one rule at a time and wrote tests for the breaks its check missed, 26 tests in
all, which we read and committed. The endpoints are from [Part 2](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work).
[Part 4](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google) adds the settings, the Gemini calls and
the benchmark, and deploys it.

The gateway is one HTTP service in front of two Gemini models. It picks which model answers each request, serves repeats
from a cache, falls back when a model fails, and records cost and latency per request. You can't start it at this version:
the code that calls Gemini comes in Part 4. The tests talk to it with a fake model in Gemini's place.

![Who owns what: 3 agents, each in its own copy of the repo, each owning one file and its test file. gateway/app.py has no owner.](docs/images/part-3-who-owns-what.png)

If you cloned on 2026-12-25 or earlier, [refresh your clone](#what-changed-here-since-the-issue) first.

## Run the check the merged work had to pass

You need Python 3.11 or later (`python3 --version` says which you have; the one Apple ships is older, so name a newer one, such
as `python3.13`, in the third line) and bash: on Windows, use WSL. Clone the whole history, with no `--depth`, because the next
section takes a file from Part 2. No API key: a fake model and a fake clock stand in for Gemini and time.

```
git clone https://github.com/paolo-perrone/from-spec-to-production && cd from-spec-to-production
git checkout part-3
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh tests/test_core.py tests/test_routing.py tests/test_cache.py tests/test_evals.py
```

```text
OK: all 73 tests passed, tests/ unchanged.
```

3 more tests needed the agents' work: they are in `tests/test_observability.py`, whose other 11 passed before it. Add that file to
the command, and the last line is `OK: all 87 tests passed, tests/ unchanged.`

With no test file named, `scripts/verify.sh` runs Part 4's tests too, and ends on
"FAIL: 87 of 101 tests passed. Every test must run and pass."

The script refuses to run when anything in `tests/` changed since the last commit. Make the commits yourself, and read the
diff of `tests/`, `SPEC.md` and the script first: once an agent commits its own edit, the check sees nothing. To change code here,
start a branch first: `git switch -c mine`.

## See the test that fails until the merge

One cache test needs the routing agent's file. Put Part 2's placeholder routing back, as the cache agent had it, and run
the cache's tests:

```
git checkout part-2 -- gateway/routing.py
scripts/verify.sh tests/test_cache.py
git checkout part-3 -- gateway/routing.py
scripts/verify.sh tests/test_cache.py
```

The first check ends on `FAIL: 17 of 18 tests passed. Every test must run and pass.`, and the second on
`OK: all 18 tests passed, tests/ unchanged.`

The one that fails is `test_the_same_prompt_routed_to_the_other_model_is_a_miss`, and the routing agent's file makes it pass.

## Read what each agent changed

Each agent's work is one commit, which we made after reading it. Look for a changed old test, and for what the new ones decide:

| Agent | Its work | Its plan and its report |
|---|---|---|
| Routing | `git show bd19878` | [in its own words](https://github.com/paolo-perrone/from-spec-to-production/blob/main/results/part3-agent-reports.md#the-routing-agent) |
| Cache | `git show 21262b3` | [in its own words](https://github.com/paolo-perrone/from-spec-to-production/blob/main/results/part3-agent-reports.md#the-cache-agent) |
| Evals | `git show 3f6c984` | [in its own words](https://github.com/paolo-perrone/from-spec-to-production/blob/main/results/part3-agent-reports.md#the-evals-agent) |

5 of their 26 tests settle something SPEC.md leaves open here, and the check has enforced it since:

| The test | What it decides |
|---|---|
| `test_run_eval_requests_auto_quality` | the eval runner asks for quality `auto`, so an eval also reads the routing |
| `test_run_eval_treats_none_answer_as_failure` | an answer of `None` fails its case |
| `test_run_eval_accepts_a_generator_of_cases` | the cases can come from a generator |
| `test_run_eval_handles_empty_cases` | an empty list of cases scores 0.0 |
| `test_a_zero_ttl_never_serves_from_the_cache` | an entry with a time limit of 0 is never served |

## What the agents' files leave out

- **2 requests at once can break the cache.** When both read the same expired entry, the second `del` in
  [gateway/cache.py](gateway/cache.py) raises a `KeyError`, and the app gets a 500. The counters behind `/metrics` in
  [gateway/app.py](gateway/app.py), Part 2's file, are added to with no lock. The 73 tests send one request at a time, so none sees it.
  See it fail, then take the 2 fixed files from the main page:

  ```
  git show origin/main:measure/test_threads.py > measure/test_threads.py
  python -m pytest -q measure/test_threads.py
  git checkout origin/main -- gateway/cache.py gateway/app.py
  python -m pytest -q measure/test_threads.py
  ```

  The first run ends on `2 failed, 1 passed`, the second on `3 passed`.

- **The cache has no size limit.** An expired entry leaves the memory only when the same request comes in again.
- **Identical requests that arrive together each call the model.** The cache helps once the first answer is stored: 10 at once make
  10 model calls. The third test of that file counts them.
- **The eval runner has no cases yet, and nothing calls it.** Part 4 adds 20 cases. To see it work on 2 made-up ones, with
  a made-up model:

  ```
  python -c 'from gateway.evals import run_eval; print(run_eval([{"prompt": "2 + 2?", "must_contain": "4"}, {"prompt": "3 + 3?", "must_contain": "6"}], lambda prompt, quality: "It is 4."))'
  ```

  ```text
  {'cases': 2, 'passed': 1, 'pass_rate': 0.5}
  ```

## Run agents side by side yourself

[prompts/run-3-agents-in-parallel.md](prompts/run-3-agents-in-parallel.md) holds the 3 requests we sent at once, word for
word, and the 8 steps around them: a clone that holds Part 2 alone, the worktrees, the plans to read, the merge.
[prompts/split-one-job-between-2-agents.md](prompts/split-one-job-between-2-agents.md) is the same request for 2 agents on
your own repo.

The calls the 3 agents built against, all made by `gateway/app.py`, which no agent owned. The spec they had names the calls, and
the types are the ones the code gives them. Write yours down with the types from the start, as the issue says:

| Call | It returns |
|---|---|
| `choose_model(quality: str, prompt: str, config: GatewayConfig)` | the model's name, a `str` |
| `other_model(model: str, config: GatewayConfig)` | the name of the model to try next, a `str` |
| `Cache(ttl_seconds: float, clock)`, where `clock()` gives the seconds as a `float` | the cache |
| `get(key: tuple[str, int, str])`, the prompt, its `max_tokens` and the routed model | the stored text, or `None` |
| `put(key: tuple[str, int, str], text: str)` | `None` |

2 scripts on this repo's main page do the reading for you. One
[lists the tests that wait for the merge](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#find-the-tests-that-wait-for-the-merge)
before any agent starts. The other
[checks the branches before you merge](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#check-your-agents-branches-before-you-merge):
each agent touched only its own files, no old test changed, and the merged code passes every test.

## What else is here

- `python -m measure.sweep` makes Part 2's 47 breaks of the endpoints again. The 52 breaks of this part's 3 agents are on the
  main page: `git switch main`, then `python -m measure.part3_breaks`. It also makes 8 breaks of ours that the agents' lists leave out, and
  the 73 tests catch none of them: [the table](https://github.com/paolo-perrone/from-spec-to-production/blob/main/docs/part-3-breaks.md).
  One of the 8 serves the wrong answer to a long prompt.
  [This file](https://github.com/paolo-perrone/from-spec-to-production/blob/main/examples/more-tests/test_rules_part_3_leaves_out.py)
  has a test for each: read it, copy it into your `tests/` and commit it.
- [results/part3-runs.json](https://github.com/paolo-perrone/from-spec-to-production/blob/main/results/part3-runs.json) holds the
  run's times. The 9 minutes 10 seconds were measured. The 17 to 19 minutes for one agent are our estimate, and the file shows how we
  worked it out.
- [SPEC.md](SPEC.md) is as it stood in early December, before the course's parts were renumbered. What it calls Build 1
  became Part 4, its Part 4 became Part 5, Build 2 became Part 6, its Part 5 became Part 7, and its Part 6 became Part 8.
- 6 lines of SPEC.md are wrong or unfinished at this version. The note at its top lists them, and
  [the main page's](https://github.com/paolo-perrone/from-spec-to-production/blob/main/SPEC.md) corrects them.
- `python -m measure.cache_key_cost`, on the main page, counts the model calls the issue compares, 6 before Part 2's fix to the cache
  key and 2 with it.

## What changed here since the issue

Checked on 2026-12-25 from a fresh clone, on macOS with Python 3.13: every command above prints what is shown. CI runs the
same check on Python 3.11 to 3.14.

The gateway's code, its tests and the 3 requests are as Part 3 left them on 2026-12-06. Fixed since, up to 2026-12-25: this README, the
check script, the CI file, the pinned versions, the replay of Part 2's breaks in `measure/`, the notes around the requests in
`prompts/`, and the note at the top of SPEC.md. If you cloned on 2026-12-25 or earlier, refresh your clone:
`git switch main && git pull && git fetch --tags --force && git checkout part-3`.
