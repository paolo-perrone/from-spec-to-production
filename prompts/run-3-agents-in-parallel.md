# Run 3 agents in parallel

Part 3, "How to Run Coding Agents in Parallel". We sent these 3 requests in the same second, each to its own conversation in Antigravity, each agent in its own git worktree of the repo at `part-2`. The agents ran on Gemini 4 Hydrogen. We read each plan, sent each go, then committed and merged the 3 branches ourselves. Each request opened with a sentence giving the path to its worktree; it is shown here as `<path to this agent's worktree>`.

## Run it yourself

Each agent took us 6 to 7 minutes, and the whole run about 10. 3 agents at once also use up your Antigravity plan's limit 3 times as fast
as one: when all of them stop partway, look at that limit first. Ours read about 978,000 new tokens and 18.7 million from the
model's cache, and wrote 139,000, the 3 together.

1. **Clone Part 2 alone,** outside the course repo's folder, so no agent can read the finished files from a later tag. You need Python
   3.11 or later. When your `python3` is older, as Apple's is, name a newer one such as `python3.13` in 3 places: here, in `split.json`, and
   in each request's install line. On a second try, delete `~/gateway-part-3` first. Run this in the
   course repo's folder:

   ```
   course=$PWD
   mkdir ~/gateway-part-3 && cd ~/gateway-part-3 &&
     git clone --no-tags --single-branch --branch part-2 https://github.com/paolo-perrone/from-spec-to-production repo &&
     cd repo && git remote remove origin && git switch -c main &&
     python3 -m venv .venv && . .venv/bin/activate && python3 -m pip install -c constraints.txt -e ".[test]" &&
     git -C "$course" show origin/main:starter/scripts/crossing_tests.py > ../crossing_tests.py &&
     git -C "$course" show origin/main:starter/scripts/merge_check.py > ../merge_check.py &&
     git -C "$course" show origin/main:starter/example/part-3-split.json | sed 's/part-2/main/; s/bd19878/w1/; s/21262b3/w2/; s/3f6c984/w3/' > split.json &&
     git add split.json && git commit -m "Who owns what"
   ```

   The spec in this clone is the one our agents had, so your run compares with ours. It names the calls without their types, and its
   section 11 clashes with step 3 of each request (step 5 below). For a spec of your own, start from
   [today's](https://github.com/paolo-perrone/from-spec-to-production/blob/main/SPEC.md).

2. **List the tests that will wait for the merge,** before any agent starts:

   ```
   python ../crossing_tests.py
   ```

   12 of the 17 tests call into another agent's file. The first one in the cache's list will fail until the
   merge: it asks for `best`, and the placeholder answers with the fast model. The last lines name 3 tests of the endpoints that wait too.

   ```text
   test_the_same_prompt_routed_to_the_other_model_is_a_miss   <- look here first: choose_model gave 2 different questions the same answer
      gateway/routing.py: choose_model('fast', 'same question', ...) answered 'fast-model'
      gateway/routing.py: other_model('fast-model', ...) answered 'strong-model'
      gateway/routing.py: choose_model('best', 'same question', ...) answered 'fast-model'
   ```

3. **Make a worktree for each agent:** `git worktree add ../gateway-w1 -b w1`, then `w2` and `w3` the same way. `w1` is the
   routing agent's, `w2` the cache agent's and `w3` the eval runner agent's, as `split.json` says. In the
   Antigravity app, New worktree mode makes the folder for you when the conversation starts: delete the request's first
   sentence, because the agent opens in its folder. Our own run did not use that mode: our 3 agents ran in worktrees made with the
   command above. `git worktree list` then shows each folder and its branch. Put those branch names in
   `split.json`; where it says `(detached HEAD)`, run `git switch -c w1` in that folder first.
4. **Send the 3 requests below at once,** each in its own conversation, with your paths in. In a terminal, Google's
   [Antigravity CLI](https://antigravity.google/docs/cli/overview) does the same: run `agy` in each worktree. We sent ours with a
   script of our own, through a tool inside the app that Google's docs don't describe. So the script is not here, and we haven't sent
   the 3 requests through the CLI. To get the versions of the packages this repo is checked with,
   add `-c constraints.txt` before `-e` in each install line. Ours went without it. Each request asks for its plan in words, so paste
   it alone. If you type `/plan` in the app's prompt box first, take the paragraph about the plan out.
5. **Read each plan.** It must name only the agent's own 2 files. Then say go. The spec at `part-2` says that `tests/` changes only by
   hand (section 11, rule 1). Step 3 of each request asks for new tests all the same, and you commit them, so tell an agent that stops
   there to go on.
6. **When an agent reports, read its tests before you commit them:** `git -C ../gateway-w1 diff`. No old test may change, and each new
   one settles something: 5 of ours decided what the spec left open. Then `git -C ../gateway-w1 add -A` and
   `git -C ../gateway-w1 commit -m "Part 3: routing and its tests"`.
7. **Check the 3 branches, then merge them:**

   ```
   python ../merge_check.py -- .venv/bin/python -m pytest -q tests/test_core.py tests/test_routing.py tests/test_cache.py tests/test_evals.py
   git merge --no-edit w1 && git merge --no-edit w2 && git merge --no-edit w3
   scripts/verify.sh tests/test_core.py tests/test_routing.py tests/test_cache.py tests/test_evals.py
   ```

   The last line starts with `OK: all`. When the first command doesn't end on `clean`,
   [this table](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#check-your-agents-branches-before-you-merge) says what to send back, and to whom.
   Then make each agent's breaks again:
   [the same page](https://github.com/paolo-perrone/from-spec-to-production/tree/main/starter#check-your-agents-branches-before-you-merge) says how to get its list and run it.
   And add `tests/test_observability.py` to the last command: 3 of its 14 tests also needed the routing and the cache. Until the merge, `scripts/verify.sh tests/test_cache.py` can't print OK in the cache agent's
   folder, because of the test in step 2.
8. **Clean up:** `git worktree remove --force ../gateway-w1`, and the same for `w2` and `w3`. The force is for each folder's `.venv`.
   Everything else is in `~/gateway-part-3`, so delete that folder when you are done with it.

What our 3 agents planned and reported, in their own words, is in
[results/part3-agent-reports.md](https://github.com/paolo-perrone/from-spec-to-production/blob/main/results/part3-agent-reports.md).

## The 3 requests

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
