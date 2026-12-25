# From Spec to Production, Part 2: endpoints an agent built, and the tests that check them

This is the repo as Part 2, [Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work),
left it: the LLM gateway's 3 endpoints in [gateway/app.py](gateway/app.py), written by a coding agent, and 30 core tests
in [tests/test_core.py](tests/test_core.py). 7 of the tests were there from
[Part 1](https://theaiengineer.substack.com/p/what-is-spec-driven-development). We wrote 2: one for cache rule 1, one for
the `max_tokens` limit. The agent wrote the other 21, for rules the check missed, and we read and committed them. The
routing and the cache are still placeholders, which [Part 3](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel) builds.

The gateway is one HTTP service in front of two Gemini models. It picks which model answers each request, serves repeats
from a cache, falls back when a model fails, and records cost and latency per request. You can't start it at this version:
the code that calls Gemini comes in Part 4. The tests talk to it with a fake model in Gemini's place.

> Checked on 2026-12-24 from a fresh clone, on macOS with Python 3.13: the lines below print what is shown. CI runs the
> same check on Python 3.11 to 3.14.
>
> The gateway's code and its tests are as Part 2 left them on 2026-12-05. This README, the pinned versions, the check
> script and the replay of the breaks were fixed on 2026-12-24, and the request that built the endpoints was added. If you cloned on 2026-12-25 or earlier, refresh your clone:
> `git switch main && git pull && git fetch --tags --force && git checkout part-2`.

## Run the check Part 2's agent had to pass

You need Python 3.11 or later, and bash: on Windows, use WSL. No API key: a fake model and a fake clock stand in for
Gemini and time.

```
git clone https://github.com/paolo-perrone/from-spec-to-production && cd from-spec-to-production
git checkout part-2
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
scripts/verify.sh tests/test_core.py
```

```text
OK: all 30 tests passed, tests/ unchanged.
```

With no test file named, `scripts/verify.sh` runs the later parts' tests too, and ends on
"FAIL: 49 of 75 tests passed. Every test must run and pass."

The script refuses to run when anything in `tests/` changed since the last commit. Make the commits yourself, and read the
diff of `tests/`, `SPEC.md` and the script first: once the agent commits its own edit, the check sees nothing. To change code here,
start a branch first: `git switch -c mine`.

## See the mistake the tests let through

The agent's first build passed its 7 tests and filed an answer after a fallback under the wrong model. The 3 states are in
this repo's history. With `.venv` active, look at each with `git switch --detach <commit>`, and run
`scripts/verify.sh tests/test_core.py`:

| Commit | What it holds | The last line |
|---|---|---|
| `245015e` | the agent's build, with the wrong key | `OK: all 7 tests passed, tests/ unchanged.` |
| `c7596b6` | the same code, with our test for cache rule 1 | `FAIL: 7 of 8 tests passed. Every test must run and pass.` |
| `20a5752` | the agent's one-line fix | `OK: all 8 tests passed, tests/ unchanged.` |

`git checkout part-2` brings you back. What the wrong key costs once the cache works, 6 model calls where the right one takes
2, is counted on the repo's main page: `git switch main`, then `python -m measure.cache_key_cost`.

To send your own agent the same job, use [prompts/build-the-endpoints.md](prompts/build-the-endpoints.md).

## Break one rule by hand

Lower the `max_tokens` limit from 4,096 to 4,095, which the spec forbids, run the check, and put the line back:

```
sed -i.bak 's/le=4_096/le=4_095/' gateway/app.py
scripts/verify.sh tests/test_core.py
mv gateway/app.py.bak gateway/app.py
```

```text
FAIL: 28 of 30 tests passed. Every test must run and pass.
```

Now a rule no core test checks. Section 4 echoes back a request ID of up to 64 characters. Cut that at 10:

```
sed -i.bak 's/{1,64}/{1,10}/' gateway/app.py
scripts/verify.sh tests/test_core.py
```

All 30 tests still pass. So write the test that should have failed, while the line is still broken:

```
cat >> tests/test_core.py <<'TEST'


def test_a_request_id_of_64_characters_is_kept(client):
    r = client.post("/v1/generate", json={"prompt": "hi"}, headers={"X-Request-ID": "a" * 64})
    assert r.json()["request_id"] == "a" * 64
TEST
python -m pytest tests/test_core.py -q
mv gateway/app.py.bak gateway/app.py
python -m pytest tests/test_core.py -q
git checkout -- tests/test_core.py
```

The first run ends on `1 failed, 30 passed`, the second, with the rule back, on `31 passed`. The last line takes your test out again:
leave it off, and commit the test on a branch of your own, to keep it.

## Replay the agent's 47 breaks

The agent broke 47 rules of the spec, one at a time, to find what the check missed. Make the same breaks with no agent, in
about a minute:

```
python -m measure.sweep
```

```text
the check caught 47 of 47 breaks
before Part 2's new tests: 18 of 47
8 breaks of ours that the agent's list leaves out: the check caught 0 of 8
details: results/sweep-<commit>-<time>.json
```

47 of 47 says the agent's list is covered, because the agent wrote its tests from that list. It says nothing about the rest
of the spec: the third line makes 8 breaks of ours, and the core check misses them all.
[The table of all 55](https://github.com/paolo-perrone/from-spec-to-production/blob/main/docs/part-2-breaks.md) is on the
repo's main page, with a test that catches each.

## Find what your own tests miss

On the repo's main page, [prompts/your-own-repo.md](https://github.com/paolo-perrone/from-spec-to-production/blob/main/prompts/your-own-repo.md)
holds the issue's request for your agent, how to give it a copy that runs its own code, and a second message that saves its
breaks in a file. [starter/](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#find-what-your-tests-miss)
has the script that reads the file, makes every break again on your repo, and says which ones no test catches.

## What else is here

- [prompts/](prompts/): the requests we sent the agent in this part, word for word.
- [SPEC.md](SPEC.md) is as it stood in early December, with a note on its part numbers. The main page's version corrects 3
  things you can meet here. Section 8 says Cloud Run checks `/healthz`, and Cloud Run answers that path itself with a 404.
  Section 1 says `max_tokens` is an integer, and the gateway also takes `"256"`, `true` and `10.0`. Section 4 says every request
  writes a log line and gets its ID back, and a 422 does neither, because it is answered before the gateway's own code.
- `git checkout part-1` is the code this part started from. The record of this part's runs is on the main page, in
  [results/](https://github.com/paolo-perrone/from-spec-to-production/tree/main/results).
- One line of SPEC.md is wrong, and the main page's version corrects it: section 8 says Cloud Run checks `/healthz`, and
  Cloud Run answers that path itself with a 404, as Part 4 found.
