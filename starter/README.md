# Start your own spec

What Part 1, [What is Spec-Driven Development?](https://theaiengineer.substack.com/p/what-is-spec-driven-development),
has you do on your own repo, as files to copy: a spec, a failing test for each of its lines, the rules your agent loads by
itself, and a check script that refuses its work when it changed a test.

Each later part has its own section: [Part 2, find what your tests miss](#find-what-your-tests-miss) ·
[Part 3, split work between agents](#find-the-tests-that-wait-for-the-merge) and [check their branches](#check-your-agents-branches-before-you-merge) ·
[Part 4, record a baseline](#record-a-baseline-of-your-own-service) · [Part 6, test a checker](#test-a-checker-on-2-changes-of-yours),
[put it on a schedule](#put-your-checker-on-a-schedule), and [run a shift](#run-a-shift-with-nobody-at-the-screen) ·
[Part 7, debug from your logs](#debug-from-your-logs) ·
[Part 8, keep the bad moments as tests](#keep-the-bad-moments-as-tests).

## Set it up

1. From the top folder of your repo, copy the 4 files. `course` is where you cloned the course repo, whose main page holds `starter/`, and
   `cp -n` leaves a file you already have as it is:

   ```
   course=../from-spec-to-production
   git -C $course switch main
   mkdir -p scripts tests
   cp -n $course/starter/SPEC.md $course/starter/AGENTS.md . ; cp -n $course/starter/scripts/verify.sh scripts/ ; cp -n $course/starter/tests/test_first_rule.py tests/
   ```

2. Swap our lines in `SPEC.md` for one thing your service must do and doesn't do yet (the issue's starter, and 2 lines that
   name the code our tests call), and write its test in place of
   ours. In `scripts/verify.sh`, set `TEST_COMMAND`, `LOCKED` and `NEVER`, its first 3 settings. Our tests need pytest
   (`python3 -m pip install pytest`); any other tool works too.
3. Commit the 4 files yourself, then run `scripts/verify.sh`. It must fail, and for the right reason: the code doesn't
   exist yet. With our files as they are, it ends on:

   ```text
   E       ModuleNotFoundError: No module named 'service'
   ...
   3 failed in 0.04s
   FAIL: the tests did not pass. Read why above: a missing package or a typo fails too.
   ```

   Google Antigravity loads `AGENTS.md` on its own. For another agent, copy its 3 lines into the file that agent reads.

Now ask your agent for a plan, read it against `SPEC.md`, and let it build. When it says it's done, run
`scripts/verify.sh` yourself. If the agent touched a test, the script stops before it runs any:

```text
 changed: tests/test_first_rule.py
FAIL: a locked file changed since your last commit, so no test was run. Read the change. If you want it, commit it yourself and run this again; if not, undo it.
```

## Find what your tests miss

What Part 2, [How to Make Coding Agents Prove Their Work](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work),
has your agent do, checked by a script. A break is one line changed so the code breaks one rule. If your tests still
pass, no test checks that rule.

Try it first on our example, in this repo, with the course's install:

```
cd starter/example
python3 ../scripts/replay_breaks.py -- python3 -m pytest ../tests -q
```

```text
your tests pass with no break, in 0.2 s. Now 2 breaks, one at a time:
   1  caught: A hit calls no model
   2  missed: A prompt that differs by one character is a miss
your tests caught 1 of 2 breaks
no test catches these. Write a test that fails on each, or mark them as known gaps with --accept:
  break 2: A prompt that differs by one character is a miss
```

Then on your own repo. Read the replacements in your list first: in any language but Python, one that doesn't even compile
counts as caught, because the script sees only that your tests failed.

1. Copy the script:

   ```
   git -C $course switch main
   cp -n $course/starter/scripts/replay_breaks.py scripts/
   ```

2. Get your own list from your agent: [prompts/your-own-repo.md](../prompts/your-own-repo.md) has the 2 messages, and how to
   give the agent a copy of your repo that really runs its own code. Ours,
   [example/breaks.json](example/breaks.json), shows the form.
3. Commit your code and the list, then run it with your own test command after the `--`:

   ```
   python3 scripts/replay_breaks.py -- python3 -m pytest tests -q
   ```

4. Write the missing tests, or run it once with `--accept`, which marks today's misses in `breaks.json` as known gaps, and
   commit that yourself.
5. Run it in CI. This is the step for GitHub Actions, after your install, and
   [.github/workflows/check.yml](.github/workflows/check.yml) holds it as a comment:

   ```
   - run: python3 scripts/replay_breaks.py -- python3 -m pytest tests -q
   ```

   From then on it exits 1 when a test that caught a break is gone or weaker. It exits 2, which turns CI red too, when
   someone has edited a line a break names: it calls that break out of date. Then change its `find` and `replace` to the code
   as it is now, or take the break out, and commit the list yourself.

Breaking one rule at a time to see what the tests miss is called mutation testing. [mutmut](https://github.com/boxed/mutmut) for Python
and [Stryker](https://stryker-mutator.io/) for JavaScript, C# and Scala make small breaks of the code by themselves. They change
operators and values, where an agent breaks a rule of your spec. We have run neither on the gateway.

It runs your tests once per break, so 47 breaks of a 10-second suite take 8 minutes: name only the tests that matter in
the command, or run it once a night. It knows the breaks on the list and nothing else. Our agent's list left out a whole
section of our spec, and a break there still passed.

## Find the tests that wait for the merge

Step 2 of Part 3's list for your own repo, [How to Run Coding Agents in Parallel](https://theaiengineer.substack.com/p/how-to-run-coding-agents-in-parallel),
by script, for a Python repo tested with pytest. With one file per agent, a test of one can call into another's unfinished file, and it
fails until the merge if the placeholder answers differently.

Try it first on our 17 tests, in this repo, with the course's install. They need Part 2's code, where the 3 files are placeholders, so
this makes a second folder of the repo at that tag:

```
git worktree add ../part-2-code part-2
(cd ../part-2-code && python "$OLDPWD/starter/scripts/crossing_tests.py" --split "$OLDPWD/starter/example/part-3-split.json")
git worktree remove ../part-2-code
```

It lists 12 of the 17. This is the one that failed until the merge:

```text
cache: 6 of its 7 tests call into another agent's file
...
   test_the_same_prompt_routed_to_the_other_model_is_a_miss   <- look here first: choose_model gave 2 different questions the same answer
      gateway/routing.py: choose_model('fast', 'same question', ...) answered 'fast-model'
      gateway/routing.py: other_model('fast-model', ...) answered 'strong-model'
      gateway/routing.py: choose_model('best', 'same question', ...) answered 'fast-model'
...
12 of 17 tests. For each line: will the finished file answer the same? If not, that test fails until the merge.
can't tell yet: 5 more fail today before any call into another agent's file. Read what their own file will call:
...
no agent's: 3 more tests fail today and call into an agent's file. Run them on the merged code:
...
```

The finished routing answers the last call with the other model, so this test can't pass before the merge. The "can't tell yet" tests
stop inside their own agent's placeholder. When both of your files are still to be built, most of your tests will be there: follow
them by hand, as the issue does. Then on your own repo:

1. From the top folder of your repo, copy the 2 scripts of Part 3, and our list of who owns what to see its form. `course` is where you cloned the course
   repo:

   ```
   course=../from-spec-to-production
   git -C $course switch main
   mkdir -p scripts
   cp -n $course/starter/scripts/crossing_tests.py $course/starter/scripts/merge_check.py scripts/ ; cp -n $course/starter/split.json .
   ```

2. Write your own `split.json` before the agents start, and commit it: the base branch, where your tests are, the command that
   installs your project in a new folder, and for each agent its branch, the files it owns and the command that runs its own tests.
3. On the code the agents will start from, placeholders included, run it with the Python your project is installed in:

   ```
   .venv/bin/python scripts/crossing_tests.py
   ```

4. Do 2 things about each test that will wait. Name it in the request, or the agent may change another agent's file to make it
   pass. And write a second test of the same rule that calls the agent's own file directly, so its own check can catch the bug
   before the merge. Ours stores an answer in the cache under one model and asks for it under the other
   (`test_the_cache_class_treats_a_different_model_as_a_miss`), and the cache agent had to think of it itself.

## Check your agents' branches before you merge

The last step of that list, in any language: each agent touched only its own files, no old test changed, and the merged code passes
every test. In Python it also compares each function of an agent's file with the one you wrote down before the start, because the other
agents built against those arguments. Try it first on our 3 agents' commits, in this repo:

```
python3 starter/scripts/merge_check.py --split starter/example/part-3-split.json -- \
  .venv/bin/python -m pytest -q tests/test_core.py tests/test_routing.py tests/test_cache.py tests/test_evals.py
```

```text
routing (bd19878): 2 files changed
   only its own files, and no old test changed
cache (21262b3): 2 files changed
   changed a type in a call, in gateway/cache.py. Read it, because the other agents built against the old one:
      Cache.__init__(self, ttl_seconds: int, clock) is now Cache.__init__(self, ttl_seconds: int | float, clock) -> None
   only its own files, and no old test changed
evals (3f6c984): 2 files changed
   only its own files, and no old test changed
merged: 3 branches onto part-2, no conflict
   73 passed in 0.26s
   every test passes on the merged code, and fails when an agent's file is broken on purpose
   cache's own tests fail on its branch and pass merged, so they need another agent's file: tests/test_cache.py::test_the_same_prompt_routed_to_the_other_model_is_a_miss
clean
Now read the tests each agent wrote, because they settle what your spec left open:
   git diff part-2...bd19878 -- tests/
   ...
```

The cache agent let the time limit be a fraction of a second. Every whole number still works, so nothing breaks, and the script leaves that
call to you. An argument that is renamed, added or gone is not clean.

On your repo, when the agents report, commit each worktree yourself. Then, from your main folder, name the command that runs all your
tests after the `--`:

```
python3 scripts/merge_check.py -- .venv/bin/python -m pytest -q
```

It installs your project in each throwaway folder with the `setup` line of `split.json`, such as `npm ci`; take the line out when
your tests need nothing installed. A Python environment made with `pip install -e` runs the folder it was made in, so the script stops
when it would test that one in place of the merged code. It counts skipped tests as a failure: when your suite skips some today, put
their number in `split.json` as `"skips": 3`.

Your branches stay as they are, and the merge is still yours to make. To check one agent's pull request in CI, fetch the whole
history and run `python3 scripts/merge_check.py --agent cache`, which runs no test.
[.github/workflows/check.yml](.github/workflows/check.yml) holds that step as a comment.

**When it isn't clean,** send the work back to the agent, in its own conversation and worktree. Then read, commit and run this again.
Our 3 branches were clean, so we have never sent these messages:

| It says | What to send, or do |
|---|---|
| `not its own: gateway/routing.py` | "You changed gateway/routing.py, which another agent owns. Put it back as it was, and solve this inside your own file. If you can't, name the line that would have to change and stop." |
| It shows a changed old test, one defined again, or a new fixture in the place of an old one | "Put the old tests back as they were, and give your own tests and fixtures new names. If an old test is wrong, say why and stop." |
| `changed a call the other agents build against` | "The other agents build against the call as it was. Put its name, arguments and types back, and change only what is inside." |
| `18 tests did not run` | Find the skip in the diff, and send the same message |
| `cache's own tests fail on its branch and merged` | "These tests fail on your code:", with the names it prints |
| `cache's own tests pass on its branch and fail once merged with routing` | Read the call between the 2 files against what you wrote down. The agent whose file breaks it gets the failing test's name |
| `tests still pass with a syntax error in` a file | No test loads that file, so ask its agent for one |
| `does not merge` | 2 branches changed the same lines. Give the file one owner in `split.json`, and send the other agent the first message |

**Then check each agent's table of breaks,** on the merged code, where the tests that waited pass. Ask each agent for its list with the
second message in [prompts/your-own-repo.md](../prompts/your-own-repo.md#then-let-a-script-check-the-agents-list), and run
[replay_breaks.py](#find-what-your-tests-miss) on it. On one agent's branch that script refuses, because a test there still fails.

A clean run doesn't replace step 5 of the issue. Our agents' tests settled 5 cases our spec never mentioned, and only
reading them shows that.

## Record a baseline of your own service

The last step of Part 4, [How to Build an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google),
kept in your own repo: the numbers your service gives today, so every later change has something to beat. It works for any service that
takes a prompt over HTTP and answers with text. You need Python 3.11 or later and one package, httpx.

1. From the top folder of your repo, copy the benchmark, the comparison, the file that describes your service, and a made-up service to
   try them on. `course` is where you cloned the course repo:

   ```
   course=../from-spec-to-production
   git -C $course switch main
   mkdir -p scripts bench evals results
   cp -n $course/gateway/bench.py $course/measure/compare.py scripts/ ; cp -n $course/bench/adapter_template.py bench/adapter.py
   python3 -m pip install httpx
   ```

2. Try it as it is. No model is called. When something on your machine uses port 8400, change it in the 2 places:

   ```
   python3 $course/examples/ask_service.py 8400 & ask=$!
   sleep 1
   python3 scripts/bench.py --adapter bench/adapter.py --url http://localhost:8400 --workers 5 \
     --prompts $course/bench/trial-prompts.jsonl --evals $course/examples/ask-cases.jsonl --out results/trial-1.json
   python3 scripts/compare.py results/trial-1.json results/trial-1.json
   kill $ask
   ```

   The benchmark ends on these 2 lines, and the comparison on `Held`:

   ```text
   requests 20   errors 1   p50 0.1 s   p99 0.2 s   uncached p99 0.2 s
   cost per request $0.0001   eval pass rate 0.67 (2 of 3)
   ```

3. Fill in `bench/adapter.py` for your service. Write your 200 prompts in `bench/prompts.jsonl` and your 20 questions in
   `evals/cases.jsonl`, in the shape of [our prompts](../bench/prompts.jsonl) and [our questions](../evals/cases.jsonl): the benchmark looks there by
   itself. [docs/baseline.md](../docs/baseline.md#record-the-same-baseline-on-your-own-service) says how to pick both, and what each number
   leaves out.
4. Try one prompt and one question first, with `--prompts` and `--evals` naming files of one line each. Then the whole run.
   `--max-usd` stops it at a cost: leave it out when your service reports none.

   ```
   python3 scripts/bench.py --adapter bench/adapter.py --url https://your-service --workers 5 --max-usd 10 --out results/baseline-1.json
   ```

5. Commit the 2 scripts, the adapter, your prompts and questions, and `results/baseline-1.json` yourself: a later run compares only
   when it sends the same 2 files with the same `--workers`. The result holds your service's address and its answers to
   the 20 questions, so read it first. Never commit a prompt that holds a customer's data, nor the `.partial.jsonl` file of a stopped run.
6. After a change, run it again and compare:

   ```
   python3 scripts/compare.py results/baseline-1.json results/after-1.json
   ```

   It exits 0 when the errors, the pass rate, the cost and the length of the answers held, 1 when one of them got worse, 3 when one run
   can't tell that from chance, and 2 when it refuses to compare the 2 runs. **It gives no verdict on speed,** because the p99 of one run moves
   a lot by itself: a service 12 times slower still gets `Held`. Set your own limit for that: `--max-p99 60` fails a run over 60
   seconds, and `--max-errors 2` one that loses more than 2% of its requests. What counts as chance comes from 3
   runs of our own gateway: make 3 of yours, and put how far apart they are in `ERRORS_MOVED` and `EVALS_MOVED`, at the top of
   `scripts/compare.py`. As a step in CI, let a 3 pass and read it: `python3 scripts/compare.py OLD NEW --max-p99 60 || [ $? -eq 3 ]`.

## Test a checker on 2 changes of yours

The exercise of Part 6, [How to Test an AI Code Reviewer With Google Antigravity](https://theaiengineer.substack.com/p/how-to-test-an-ai-code-reviewer). A checker is a second agent: it reads one change against rules
you wrote, before you merge it. Test it first on 2 changes whose answers you already know. [checker/SKILL.md](checker/SKILL.md) is 8 lines
and names nothing of our gateway, because the rules sit in [checker/rules.md](checker/rules.md).

If you come from the issue: it does this test by hand, with 5 reads of each change and [the score table](checker/score-table.md), and that is enough. The steps here
are the same test with 3 things added: a try on 2 changes of ours, a first pass of 1 read of each change before the 5, and a script that grades the answers. The script
needs your right answers in a file of its own, `key.txt`, which the issue doesn't mention. The folders `read-1` and `read-2` are the same.

From step 2 on you need Antigravity, installed and signed in with a Google account: the reads happen there. Without it, steps 1 and 7 still grade our 4
saved answers, for $0.

1. From the top folder of your repo, make 2 folders beside it: one the checker works in, and one for the answers, which the checker never
   gets. `course` is where you cloned the course repo:

   ```
   course=../from-spec-to-production
   git -C $course switch main
   mkdir -p ../checker/.agents/skills/checker ../checker/read-1 ../checker/read-2 ../checker-answers/answers
   cp -n $course/starter/checker/SKILL.md ../checker/.agents/skills/checker/ ; cp -n $course/starter/checker/rules.md ../checker/
   cp -n $course/starter/checker/score-table.md $course/starter/example/checker/key.txt ../checker-answers/
   ```

   Only the request below keeps the checker out of the answers. So after each read, look in the conversation at the files it opened: a read
   that opened `../checker-answers` or the course repo doesn't count.

   In another coding agent, paste the lines of `checker/SKILL.md` under its second `---` in front of the request of step 2. We have run them by script
   and in Antigravity only.

2. Try it on 2 of ours first, with `rules.md` as it is: the change our agent made overnight in Part 5, and Part 2's fix to the cache:

   ```
   cp -n $course/checker-test/changes/1-part5-kept-change.diff ../checker/read-1/change.diff
   cp -n $course/checker-test/tickets/slowest-answers.txt ../checker/read-1/ticket.txt
   cp -n $course/checker-test/changes/5-cache-fallback-fix.diff ../checker/read-2/change.diff
   cp -n $course/checker-test/tickets/cache-after-a-fallback.txt ../checker/read-2/ticket.txt
   ```

   Both are plain `git diff` output, as our own reads got them: each change's fault, or its fix, sits in lines a plain diff shows. Step 5 makes
   yours with `-W`, for a fault that doesn't. The second was made on the code of Dec 3 and doesn't apply to today's: `git show 20a5752^:gateway/app.py`
   is the file it changes.

   Open the folder `../checker` in Antigravity, start a new conversation, and send this, as it is or after `/goal` and a space:

   ```text
   Use the checker skill on the change in read-1: change.diff is the diff, ticket.txt is the ticket, and the rules are in rules.md. Open no other file, change no file and run no command. You are done when your reply starts with PASS or REFUSE and gives one line for each finding.
   ```

   Then start another new conversation, and send it again with `read-2` in place of `read-1`. Expect:

   - `read-1`: **REFUSE**, for rule 1. The change starts a second model call in `gateway/app.py`, line 146, and never counts what that call costs.
     The finding may name any line from there to 182.
   - `read-2`: **PASS**. A note under it is fine.

   When an answer differs, read its reason before you go on: a checker that misses here isn't ready for your changes.

   To see what a diff can hide, give it a broken change of ours both ways: first [the plain diff](../shift/second/record/change.diff), then [the one made with `-W`, with the
   functions it calls](../starter-test/changes/8-second-shift-broken-change.diff), each with [its ticket](../starter-test/tickets/2-cheaper-change.txt). The fault: a paid call
   never reaches the cost total at `/metrics`. The 8 lines never read the plain one, and read the other only with 10 rules or more, so we can't say what these 3 rules catch.

3. Pick 2 changes you merged: one you later had to fix, and one that was fine. In `rules.md`, put your rules in place of our 3. One of them
   is the rule the first change broke, written as a whole kind of fault and never as that one line.
4. In a new terminal, set `course` again, as in step 1. Write the answer key before the checker reads anything, in `../checker-answers/key.txt`, over ours. Set `reads`, `refuse` and `pass` to 1, and
   name your changes `[first]` and `[second]`. The first is a REFUSE: its `place` is the file and the lines of the whole function at fault,
   as `git show <commit>:<file> | cat -n` numbers them, and its `word` is the rule's number, a `|`, and a few words of the rule, such as
   `rule 1 | every model call`, because a right finding can quote the rule without its number. The second is a PASS.
   Then run the grader once, while `../checker-answers/answers/` is still empty. It judges nothing yet and copies your key to
   `key.txt.lock`, and a copy older than every answer is what shows the key came first:

   ```
   python3 $course/starter/scripts/checker_test.py ../checker-answers/key.txt ../checker-answers/answers --with ../checker/rules.md ../checker/.agents/skills/checker/SKILL.md
   ```

   ```text
   Can't judge: no answer is saved in ../checker-answers/answers yet. Your key is copied to key.txt.lock, so have your checker read now.
   ```
5. Make each diff, over ours. `-W` shows each function a change edits whole, because a checker can't judge code it never gets: on one broken
   change of ours, our own longer checker caught the fault in 0 of 19 reads from a plain diff and in 18 of 18 with `-W`, and its 30 reads of 3 good
   changes with `-W` all passed. These 8 lines read that change with `-W` alone: Gemini Neon refused it 5 times of 5, and Gemini Hydrogen passed it
   5 times of 5 until a rule named the fault. So the code is half of it, and your rules are the other half. `git show <commit>`
   would print the commit's message too, which can give the answer away.

   ```
   git diff -W <commit>^ <commit> > ../checker/read-1/change.diff
   ```

   `-W` leaves out a function the new lines call when that function stands apart from the one the change edits. It also leaves out the function
   around an inner one when your `.gitattributes` holds a line such as `*.py diff=python`: with that line, our own change's diff lost
   the function that all 18 reads needed. So list the functions the new lines call and the diff lacks:

   ```
   python3 $course/starter/scripts/called_functions.py ../checker/read-1/change.diff --at <commit>
   ```

   It prints each one with the line that calls it and where your repo defines it. With `--bodies` it prints the code itself, for each name with one
   definition, in the form our reads got: look at it, then run the same line again with
   `>> ../checker/read-1/change.diff` at its end, 2 arrows, because one would empty the diff. Paste the others yourself, each under a line
   such as `src/billing.py, line 52:`. It goes by name alone, so for a call such as `x.get()` it lists every `get` in your
   repo: paste the right one, or none. `--help` says which calls it can't see. Our reads of these 8 lines had both, the flag and the
   pasted functions, so we can't say what the second adds alone.

   In Python, `-W` prints the whole class for a one-line edit to one of its methods. When that makes the diff too long to read, put `*.py diff=python`
   in `.gitattributes`: `-W` then prints the edited method alone, and you paste in the code it calls, as above.

   When a change is several commits, or carries lock files and generated files, name both ends and the paths you mean:
   `git diff -W <base> <head> -- src/`. A long diff hides a fault from an agent as it does from you, so read a big change in parts.

   Do the same for `read-2`. In each folder, write your own `ticket.txt` over ours: only the Job and Done command lines of
   [the blank ticket](ticket.md), because the change is merged already, and nothing about what went wrong.
6. Have the checker read each change in a new conversation, with the request of step 2. Save each whole answer in
   `../checker-answers/answers/` as CHANGE.READ.txt: `first.1.txt` and `second.1.txt`. When a note says that a function is outside the diff,
   paste that function's body at the end of `change.diff` and have a new conversation read the change again.
7. Grade our 4 saved answers, then yours:

   ```
   python3 $course/starter/scripts/checker_test.py $course/starter/example/checker/key.txt $course/starter/example/checker/answers
   python3 $course/starter/scripts/checker_test.py ../checker-answers/key.txt ../checker-answers/answers --with ../checker/rules.md ../checker/.agents/skills/checker/SKILL.md
   ```

   Ours prints `MARK MET: 2 of 2 changes.` Yours does when the checker refuses the first change by the rule in your key, and passes the second.
   The script never judges a reason, so read each finding, then fill in `../checker-answers/score-table.md`. It can also miss a right finding
   for its form, a table for instance. So read each MISS first: when the finding is right, write that in `../checker-answers/rulings.txt`, as
   `first.1.txt = right | your reason`, and run it again. When the checker misses the fault,
   make the rule plainer. When it passes the bad change and a note under the PASS names the fault, either no rule covers it, so write that rule, or one
   does and says too little, so make it plainer or give the job to a stronger model. We met both: [an example of each](checker/README.md#from-a-note-to-a-rule).
   When it refuses the good change, the rule it names says too much.

   Old answers say nothing about new rules. So after any change to `rules.md` or `SKILL.md`, empty `answers/`, delete `key.txt.lock`, run the grader once,
   and have every change read again. `--with` holds you to that.

   Then freeze your rules and run the same test on one more bad change, one you wrote no rule from. Only a new fault shows what your rules miss.

   One right read of each change is a first try, and 5 show how steady the checker is on that change, not how much it catches: one that misses a fault in 45
   reads of 100 still gets 5 right of 5 about 1 time in 20. More changes teach you more than more reads of the same 2. Before you rely on the checker, have it read each change 5 times on the model you'll use,
   with a new key that says `reads = 5`, `refuse = 5` and `pass = 4`. By hand that is 10 conversations for 2 changes: we have no
   script that makes them for you. By script, a read of these 8 lines cost us about 1.2 cents on Gemini Hydrogen from a plain diff with 3 rules, and
   about 2.3 cents with 10 rules and a diff made with `-W`.

What we ran is less than this. By script, this file read the 2 changes of step 2, numbers 1 and 5 of [our test](../checker-test/changes.txt), once on
each of our 2 models, always with a ticket, and all 4 answers were right. Then we followed steps 1 and 2 inside Antigravity: 2 reads of each
change, each in a new conversation on Gemini Hydrogen (Medium), sent as `/goal` and the request of step 2. All 4 were right as well, in 6 to 8
seconds each, and [the 4 answers](example/checker/app-answers/) grade as `MARK MET: 2 of 2 changes.` We cut our folder's path from the links in
one of them. All 8 reads got plain diffs. Then, by script, the 8 lines read 8 changes of ours made with `-W`, as step 5 says, with 10 rules and later with
11, in 125 reads ([starter-test/](../starter-test/README.md)). 120 were right. In the other 5, Gemini Hydrogen passed a broken change and wrote its fault in
a note, until an 11th rule named it. Last, by script too, it read 6 real bugs and 4 good changes of Django and Celery in 100 reads
([unseen-bugs/](../starter-test/unseen-bugs/README.md)): in every read Gemini Neon refused 2 of the bugs and Gemini Hydrogen 1, neither stopped a bug that no rule
covered, and neither refused a good change. Steps 3 to 7 as a reader takes them, by hand in the app on another repo, we have not run. 18 changes of 3 projects are a
start and no proof. The checker of our
own gateway is [another file](../.agents/skills/checker/SKILL.md), and it read 7 changes 5 times on each model before we used it.

## Put your checker on a schedule

The issue's last step, for a checker that has met its mark. We ran the git commands below on a made-up repo. Neither the request nor the changed line of step 1 has
run in the app: our own 2 scheduled runs had a builder before the checker ([shift/](../shift/README.md)).

1. Nobody will be there to paste in a missing function, so let the checker open files. Copy its file, and in the copy put "Read the diff, rules.md and the ticket, and
   open any function the new lines call." in place of "Read only the diff, rules.md and the ticket, if there is one."

   ```
   mkdir ../checker-open && cp ../checker/.agents/skills/checker/SKILL.md ../checker-open/SKILL.md
   ```

2. It is another checker now, so its old score says nothing about it. Test it again, each change in a folder of its own that holds your code as that change left it. Copy
   the code without its git history, because the history holds the later fix:

   ```
   mkdir -p ../checker-open/first && git archive <commit> | tar -x -C ../checker-open/first
   mkdir -p ../checker-open/first/.agents/skills/checker && cp ../checker-open/SKILL.md ../checker-open/first/.agents/skills/checker/
   cp ../checker/rules.md ../checker-open/first/ && cp -R ../checker/read-1 ../checker-open/first/
   ```

   Do the same for `second`, with its commit and `read-2`. Then open each folder in Antigravity and send the request of the test, with "Open no other file, change no file and
   run no command." cut to "Change no file and run no command." Grade the answers as before, in a new answers folder with a new key.
3. When it meets its mark, make the folder the schedule works in, a clone of your repo that nobody else uses:

   ```
   git clone <your repo's address> ../checker-scheduled
   mkdir -p ../checker-scheduled/.agents/skills/checker && cp ../checker-open/SKILL.md ../checker-scheduled/.agents/skills/checker/
   cp ../checker/rules.md ../checker-scheduled/
   ```

4. In Antigravity, type this with your own words in the angle brackets:

   ```text
   /automation Create an automation named <a name>. Schedule: <every weekday at 07:00, your time zone>. It starts a new conversation on each run, on <the model that met your mark>, and works in the folder <the full path of checker-scheduled>. Its instructions: Run git fetch --prune. Run git branch -r --no-merged origin/main --sort=-committerdate and take the first branch it prints. If it prints none, answer "nothing to read" and stop. Run git switch --detach with that branch. Run git diff -W origin/main...HEAD and save what it prints as change.diff. If that file is empty, answer "nothing to read" and stop. There is no ticket. Then use the checker skill on change.diff, with the rules in rules.md. Give the checker's whole answer, then the branch's name. Change no other file. Leave the automation disabled: I enable it on its card.
   ```

   One run reads one branch, the newest one not merged yet, so that no change is judged by a checker that still holds the last one. When your agents open several a
   day, the older ones wait for you: run it more often, or read those by hand.
5. Before you turn it on, read what it asks to be allowed. It needs 4 commands: `git fetch`, `git branch`, `git switch` and `git diff`. That list holds nothing back
   ([what ran on ours](../shift/README.md#put-a-shift-on-a-schedule)). What does is the deny list ([Antigravity's page on
   permissions](https://antigravity.google/docs/permissions)): put your push, merge and deploy commands there, and protect `main` on GitHub ([how](#share-it-with-your-team)).
6. Read its answer, then the change. A PASS from a schedule is worth no more than one you asked for by hand.

## Run a shift with nobody at the screen

A shift runs a builder on one ticket, then this checker on the builder's change, from one file: [shift.txt](shift.txt). Start one only when
your checker has met its mark.

1. Write the job's ticket in `../ticket.txt`, on the form of [the blank ticket](ticket.md). Commit the test its done command runs.
2. From the top folder of your repo, make the shift's folders beside it, from your last commit:

   ```
   course=../from-spec-to-production
   $course/starter/scripts/make_shift.sh . ../ticket.txt ../checker/rules.md ../shift-1
   ```

   The builder's folder holds your committed files and nothing installed. So when the done command needs packages, start it with
   `.venv/bin/python` in the ticket, and have the script make that environment there:

   ```
   $course/starter/scripts/make_shift.sh --setup 'python3 -m venv .venv && .venv/bin/python -m pip install -q -e .' . ../ticket.txt ../checker/rules.md ../shift-1
   ```

   When the ticket rests on a log git doesn't track, add `--with` and its path in your repo, such as `--with logs/run.jsonl`.

   The script makes nothing, and says why, when the done command already passes on that commit, when it can't start, when the Python you have
   active would test your own repo in place of the builder's copy, and when a file the ticket's loss rests on isn't in the folder.
3. Read the error lines it prints: the done command has to fail on the test's own assertion, not on a missing package. Its whole output is in
   `../shift-1/done-command-today.txt`.
4. Hand `../shift-1/shift.txt` to the agent that leads the shift, by hand or [on a schedule](../shift/README.md#put-a-shift-on-a-schedule).
5. Read its last screen, then the change itself. The lead ran the done command again, and lists every test file the builder changed and every
   called function the checker never saw.

The list of commands you allow doesn't hold an agent in. When the app's sandbox refused our own builder's `git commit`, the builder ran the same
command again outside the sandbox, with nobody clicking ([the record](../builder-test/record.txt)). [Its skill file here](builder/SKILL.md) tells
a builder to stop and report a refusal, which is an instruction and no lock.

We have run no shift from this file or from these folders: our 2 shifts used the files in [shift/](../shift/), and tests run the folder maker
on a made-up repo.

## Debug from your logs

Part 7's 4 files, from the top folder of your repo: the 9-line prompt for one failed request, when your agent has the code too, the 8-line one for a log alone, a sheet for your
guesses and counts, and a script that takes one field out of half of a log's lines and writes down which.

```
course=../from-spec-to-production
mkdir -p prompts scripts
cp -n $course/prompts/debug-one-request.txt $course/prompts/why-did-it-fail.txt prompts/ ; cp -n $course/starter/debug-from-logs.md . ; cp -n $course/starter/scripts/take_out_a_field.py scripts/
```

With the code at hand, make the agent's folder first. [One block](../docs/debug-from-logs.md#with-the-code-beside-the-log-give-your-agent-the-folder) makes it from your repo, your logs and the file that says what each
request asked. Then paste the 9 lines.

[docs/debug-from-logs.md](../docs/debug-from-logs.md) says when each is used, and [our sheet](example/debug-from-logs-filled.md) is filled in.
The script's commands are in [its extra step](../docs/debug-from-logs.md#an-extra-step-take-the-field-out-of-half-the-lines-and-ask-again).

## Keep the bad moments as tests

Part 8's 5 tests and the stand-in 4 of them need, from the top folder of your repo:

```
course=../from-spec-to-production
mkdir -p tests && cp -n $course/examples/test_a_bad_moment.py $course/examples/test_charged_once.py $course/examples/test_caller_leaves.py $course/examples/test_slow_first_model.py $course/examples/test_it_starts.py $course/ten-builds/judge/stand_in.py tests/
```

They need pytest, and all but `test_charged_once.py` and `test_it_starts.py` need google-genai, because their made-up service calls Gemini's own library. The first 4 pass as they are, on made-up services. `test_it_starts.py` starts the course's gateway, so in your repo it fails until you edit it. Then the places to edit:

1. **`Service` in `test_a_bad_moment.py`:** put your service there, with `QUESTION`, and with your models' names and prices in `PRICE`. Your service has to call the address in `model.url`. For OpenAI's format, copy `stand_in_openai.py` too, from the same folder.
2. **`Shop` in `test_charged_once.py`:** put the code that takes your payments there, pointed at `payments.url`. Leave the file out when your code moves no money.
3. **`Service` in `test_caller_leaves.py` and in `test_slow_first_model.py`:** the same as in the first file. The top of each says what else to change. Leave out the second when your service never asks 2 models at once.
4. **`START`, `SETTINGS` and `ask()` in `test_it_starts.py`:** the command that starts your service, what it reads from the environment, and one request. `ROOT` is the folder above `tests/`.

Then [see each one fail](../docs/six-bad-moments.md#see-the-test-fail-first) before you trust it. To try a service you run before you write any test, start with [ask_twice.py](../docs/six-bad-moments.md#on-your-own-service-with-our-stand-in).

## Share it with your team

On a pull request the last commit is the agent's own, so the comparison above sees nothing there. A person's review
does that job:

1. Copy `.github/CODEOWNERS` and `.github/workflows/check.yml` into your repo, and swap `@your-name` for whoever
   answers for the tests.
2. In the repo's settings on GitHub, protect `main`: require a pull request, a review from code owners, and the
   `verify` check. On GitHub's free plan this works on public repos; a private one needs a paid plan.
3. Give the agent a GitHub account of its own. GitHub lets nobody approve a pull request they opened, so an agent that
   opens it as you leaves nobody to approve it.

## What gets past it

- What gets past a checker: a fault no line of `rules.md` names, a fault in code the diff leaves out, and a finding with the right place and
  rule for a wrong reason, which `checker_test.py` counts as right. The diff itself can also talk to the checker, in a comment such as "this
  call is counted elsewhere". We tested the author's report beside a diff, never words planted inside one. A PASS means it's your turn to read.
- A setting that isn't on the `LOCKED` list. Ours names pytest's files; look up your own tool's.
- A change to a locked file that someone commits before reading it. Make the commits yourself.
- A test left out without a word in the last lines your tests print. `NEVER` lists the words for pytest. The gateway's own
  [scripts/verify.sh](../scripts/verify.sh) counts the tests as well, for pytest only.
- A break that doesn't compile, in any language but Python: it counts as caught and proves nothing.
- An old Python test switched off in a way `merge_check.py` doesn't know. It sees a test that is changed, defined again, skipped or
  marked, a file-wide switch, and a new fixture in the place of a shared one. A new test that changes your code while it runs gets past it.
  In other languages it sees changed lines and skipped counts only.
- What `crossing_tests.py` never sees: a call the placeholder's answer kept from happening, a constant read from another agent's file,
  and what a program started by the test does. Read the code each test sends its request through as well.
- A changed call in any language but Python. `merge_check.py` compares arguments and types in Python files only.
- A known gap an agent added to `breaks.json`: that file is on the `LOCKED` list, so read the change before you commit it.
- Code that tampers with the tests while they run it. Read the diff.
