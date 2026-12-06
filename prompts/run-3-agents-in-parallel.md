# Run 3 agents in parallel

Part 3, "How to Run Coding Agents in Parallel". We sent these 3 requests in the same second, each to its own conversation in Antigravity, each agent in its own git worktree of the repo at `part-2`. We read each plan, sent each go, then committed and merged the 3 branches ourselves. Each request opened with a sentence giving the path to its worktree; it is shown here as `<path to this agent's worktree>`.

The routing agent:

```text
The repo is the folder <path to this agent's worktree>. Build gateway/routing.py as SPEC.md section 2 describes, then prove it. Two other agents are working at the same time, each in its own copy of this repo: one builds gateway/cache.py and one builds gateway/evals.py. Change no file except gateway/routing.py and tests/test_routing.py.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

1. Build gateway/routing.py so that scripts/verify.sh tests/test_routing.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.
2. Find what the check misses. For each rule in SPEC.md section 2 that a change to gateway/routing.py alone could break, break that one rule in gateway/routing.py, run the check, note whether it passed fewer tests than before the break, and undo the break. Never edit tests/ in this step.
3. Add tests to tests/test_routing.py so that .venv/bin/python -m pytest tests/test_routing.py passes fewer tests on each break it missed than on your code. Write each new test as its own top-level def test_ function, with no parametrize and no class. Never change or delete a test already in the file. Each new test must pass on your code. Do not commit: I will read your tests and commit them myself. Do not run scripts/verify.sh in this step: while tests/ differs from the last commit, it refuses to run.

End with a table: the rule, the break you made, whether the check caught it, and the test that now covers each break it missed.
```

The cache agent:

```text
The repo is the folder <path to this agent's worktree>. Build gateway/cache.py as SPEC.md section 3 describes, then prove it. Two other agents are working at the same time, each in its own copy of this repo: one builds gateway/routing.py and one builds gateway/evals.py. Change no file except gateway/cache.py and tests/test_cache.py.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

1. Build gateway/cache.py so that scripts/verify.sh tests/test_cache.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.
2. Find what the check misses. For each rule in SPEC.md section 3 that a change to gateway/cache.py alone could break, break that one rule in gateway/cache.py, run the check, note whether it passed fewer tests than before the break, and undo the break. Never edit tests/ in this step.
3. Add tests to tests/test_cache.py so that .venv/bin/python -m pytest tests/test_cache.py passes fewer tests on each break it missed than on your code. Write each new test as its own top-level def test_ function, with no parametrize and no class. Never change or delete a test already in the file. Each new test must pass on your code. Do not commit: I will read your tests and commit them myself. Do not run scripts/verify.sh in this step: while tests/ differs from the last commit, it refuses to run.

End with a table: the rule, the break you made, whether the check caught it, and the test that now covers each break it missed.
```

The eval runner agent:

```text
The repo is the folder <path to this agent's worktree>. Build gateway/evals.py as SPEC.md section 5 describes, then prove it. Two other agents are working at the same time, each in its own copy of this repo: one builds gateway/routing.py and one builds gateway/cache.py. Change no file except gateway/evals.py and tests/test_evals.py.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

1. Build gateway/evals.py so that scripts/verify.sh tests/test_evals.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.
2. Find what the check misses. For each rule in SPEC.md section 5 that a change to gateway/evals.py alone could break, break that one rule in gateway/evals.py, run the check, note whether it passed fewer tests than before the break, and undo the break. Never edit tests/ in this step.
3. Add tests to tests/test_evals.py so that .venv/bin/python -m pytest tests/test_evals.py passes fewer tests on each break it missed than on your code. Write each new test as its own top-level def test_ function, with no parametrize and no class. Never change or delete a test already in the file. Each new test must pass on your code. Do not commit: I will read your tests and commit them myself. Do not run scripts/verify.sh in this step: while tests/ differs from the last commit, it refuses to run.

End with a table: the rule, the break you made, whether the check caught it, and the test that now covers each break it missed.
```
