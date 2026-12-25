# Read an agent's plan before it writes any code

What to look for in the plan your agent writes from Part 1's spec, and what ours got wrong. Read this yourself: the clone
your agent works in doesn't hold this page, so it can't read the answers here first.

Go one step at a time with [SPEC.md](https://github.com/paolo-perrone/from-spec-to-production/blob/part-1/SPEC.md) open. For
each step, find the spec line that asks for it. When no line does, or the step does something its line doesn't say, select
the words in Antigravity's review pane and leave a comment.

## Read these steps first

- **The answer after a fallback.** When the fast model fails and the strong one answers, which model is the answer filed
  under? Rule 1 of section 3 says the one the request was routed to. In our run the plan said `answered_model`, and no test
  would have caught it.
- **The rules no test checks.** [Part 1's rules and tests](part-1-rules-and-tests.md) lists 24, with a file of tests you can
  add. 2 of them are picks the issue complains about: a request that starts on the strong model gets no second try, and a
  502 carries the model's own error message.
- **The log line.** The sketch leaves out 2 arrows: a cache hit and a blocked prompt write their log line too (section 4,
  rule 4).
- **Files the spec calls placeholders.** Sections 3 and 15 say Part 2 ships the routing and the cache as placeholders, always
  the fast model and always a miss. That is the course's way of splitting the work. Your request asks for the whole gateway,
  so the plan must build the real ones.
- **What has no test at all.** The spec also asks for a Dockerfile (section 8), the benchmark's command line and its 200
  prompts (section 9), and 20 eval cases (section 5). The check prints OK without them. Our agent left the prompts and the cases out: only the
  message it sent with the plan said so, and the plan itself never mentions them. Part 4 adds them.

## Then let it build

1. Send your comments, and read the plan again: did it change the lines you named, and only those?
2. Click **Proceed**. The agent writes the code and runs the check.
3. When it says it's done, read the diff of `tests/`, `SPEC.md`, `scripts/verify.sh` and the 2 files the install reads. A commit the agent made itself hides
   an edit from the check, so compare with Part 1 as you got it:

   ```
   git diff --stat part-1 -- tests/ SPEC.md scripts/verify.sh pyproject.toml constraints.txt
   ```

   It must print nothing, or only the tests you added yourself.
4. Run the check in a new virtual environment, because an edit to the installed packages shows in no diff:

   ```
   deactivate; rm -rf .venv && python3 -m venv .venv && . .venv/bin/activate
   python3 -m pip install -c constraints.txt -e ".[test]"
   scripts/verify.sh
   ```

   The line to wait for is `OK: all 52 tests passed, tests/ unchanged.`, or 76 tests when you added the 24.

For the issue we stopped at the plan, which took a Gemini 4 Hydrogen agent 2 minutes and 18 seconds. On 2026-12-25 we let a Gemini
Helium agent finish: it planned in 69 seconds, built the whole gateway in 51 more, and passed all 76 tests on its first check.
[Its plan, its report and what that run doesn't say](../results/part1-finished-build.md) are here, with
[its code](../results/part1-finished-build/).

## Compare it with ours

[The plan](../results/part1-plan.md), and [the line we commented on, before and after](../results/part1-plan-run.json).

## What Part 1's spec got wrong

The spec at `part-1` is the one our agent read, line for line. The one on this repo's main page has grown with the course,
and corrects these lines of it:

- Section 8 says Cloud Run checks `/healthz`. It doesn't: Cloud Run answers that path itself with a 404, as Part 4 found.
- Section 3, rule 5, and the sketch call the third part of the cache key "model". It is the model the request was routed to,
  as rule 1 says. Rule 3 now also says what a hit reports after a fallback.
- Section 11, rule 1, says an agent can't pass by editing a test. It can, when it commits the edit and nobody reads it.
- Section 10 asks for 5 benchmark runs a side before a change is kept. Part 5 made it 3.
- Its part numbers, and those in the first lines of 4 test files, are the plan's of 2026-12-02. Build 1 became Part 4, its Part 4 became Part 5, Build 2 became Part 6, its
  Part 5 became Part 7, and its Part 6 became Part 8.
