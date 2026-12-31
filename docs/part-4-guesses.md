# The 4 guesses in the spec that Part 4 checked with real traffic

A guess is a line of the spec that something outside the code decides: the model, the cloud platform or the questions people
send. No test can hold one. Part 4, [How to Build an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google),
sent the gateway real requests to check 4 of ours, and 3 broke. All 101 tests passed before and after.

| The line in [SPEC.md](../SPEC.md) | What the tests could say | What real traffic said | Where that is recorded |
|---|---|---|---|
| 8,192 extra tokens for thinking (section 6) | the number reaches the call: `test_gemini.py::test_each_model_gets_its_thinking_level_and_the_allowance_rides_on_top_of_max_tokens` | **Held.** With none, all 10 answers were empty: 256 of 256 tokens went to thinking. With them, all 10 were whole, after 399 to 1,341 thinking tokens | [results/thinking-gemini-4-hydrogen.json](../results/thinking-gemini-4-hydrogen.json) |
| A 20-second deadline for each model call (section 6) | 20 seconds goes out as 20,000 ms: `test_gemini.py::test_generate_passes_the_model_the_token_limit_and_the_timeout_in_ms` | **Broke.** 588 of 1,222 screening requests failed. The live service runs at 90 | [results/build1-screening-1-timeouts.json](../results/build1-screening-1-timeouts.json), counts read from Cloud Run's logs |
| `GET /healthz` says the service is up (section 1) | the code answers 200: `test_core.py::test_healthz_is_ok` | **Broke.** Cloud Run answers that path itself with a 404 | a request to the live service, no file here (section 8 of the spec) |
| 10 hard eval cases that only the bigger model passes (section 5) | nothing | **Broke.** None among 135 clean questions: each model passed the same 133 | [results/build1-eval-screen-4.json](../results/build1-eval-screen-4.json) |

## The 3 lines, before and after

What real traffic changed in the spec's words, to copy into a spec of your own. The code followed the last 2 in Part 4, and the first in
Part 6:

| Before | After | In this repo |
|---|---|---|
| `GET /healthz` returns 200 | `GET /health` returns 200. No path of the service ends in "z", because Cloud Run answers some of those itself | Built in Part 6: `gateway/app.py` answers on `/health`, and so does the live service. The code at `part-4` and `part-5` still has `/healthz` |
| Each model call has a deadline of 20 seconds | Each model call has a deadline of `MODEL_TIMEOUT_S` seconds, 90 on Cloud Run, set from the slowest answers we timed | `deploy/cloud-run.sh` sets 90. The code's default is still 20 |
| Keep 10 hard eval cases and 10 easy ones | Keep the hard cases the screening finds, up to 10, and fill the rest of the 20 with cases both models pass | `evals/cases.jsonl` holds 20 easy ones. `measure.screen_report --cases-out` picks this way |

## The guesses we haven't checked

The same spec holds more of them. Each could break the way those 3 did:

| The line | What decides it | What we know, and how to check it |
|---|---|---|
| `auto` sends a prompt over 2,000 estimated tokens to the bigger model (section 2) | your questions, and what each model can do | On ours it bought nothing: 71 of 135 went to the bigger model for no better answer. Whether another line would is unknown. Run the screening on your questions |
| 4 characters are 1 token (section 2) | the model's tokenizer | On our 10 short questions Gemini counted 27 to 42 tokens more than this estimate. Nobody has compared a long prompt. Compare `input` with the prompt's length in a `measure.thinking_probe` result |
| An answer stays good for 1 hour (section 3) | how fast the facts behind it change | Nothing checks it. Ask who is hurt by an answer 59 minutes old |
| The cache saves calls when the prompt matches to the letter (section 3) | whether people send the same text twice | Our benchmark never repeats a prompt, so it says nothing. Read `cache_hit_rate` in `/metrics` after a week |
| Medium thinking is right for both models (section 6) | your questions | Unknown: we have no run with only the level changed. Set `FAST_THINKING=low` and make 3 runs a side |
| 8,192 extra tokens are enough to think with (section 6) | the model, and how hard the question is | Checked on 10 short questions, which used up to 1,341. **It wasn't enough for all:** in Part 7's 661 requests 6 long ones, all on Gemini Neon, came back cut off at 256 + 8,192 tokens. The answer took part of them: the 6 hold 3,218 to 11,699 characters ([the sizes](../results/part5-old-answer-sizes.jsonl)), far more than fit in 256 tokens. No file of ours shows how many went to thinking. Look for `"truncated": true` in the log |
| 90 seconds is the right deadline for each call (`deploy/cloud-run.sh`) | how long the model takes, and how often a call stalls | A guess that replaced a guess. The question that showed 20 was too short took 21.5 and 33.7 seconds, and nothing here says why 90. Most calls behind the baseline's 23 lost prompts ran to it or got a 429, and nobody has timed what a shorter or a longer one would do. Part 7 counted what a shorter one would cut off: `python3 field-test/shorter_limit.py` |
| When one model fails, the other answers (section 2) | whether both fail at the same time | Both go through one endpoint. In our baseline the second try saved 24 answers, and 23 prompts still failed. `python -m measure.failed_calls` counts both. Since Part 7 a request turned away twice within 60 seconds gets a third call |
| 60 seconds is how long a request may have run and still get a third call (section 2, rule 5) | how long the person will wait | Our pick. The longest such request takes 152 seconds, under the slowest answer we had logged, 158. Nobody has asked the person who waits |
| 2 seconds is the wait before the third call (section 2, rule 5) | how long Google's capacity stays short | Our pick. Google advises a wait that grows. No third call has run on the real Gemini, so nothing says whether 2 is enough |
| A cost 10% higher means the change costs more (section 10) | how much the cost moves on its own | It moved by more than that between runs of the same code: $0.0282, $0.0291 and $0.0354. Make 3 runs a side |
| One instance takes 80 requests at once (`deploy/cloud-run.sh`) | how long the model takes | It works on 40, and the other 40 wait. `export CONCURRENCY=40` before a deploy that will meet such traffic |

[prompts/find-the-guesses-in-your-spec.md](../prompts/find-the-guesses-in-your-spec.md) asks your agent for this table from your own spec.

## Read the screening yourself

```
python -m measure.screen_report results/build1-eval-screen-4.json
```

```text
questions screened                                                             150
clean, every request answered by the model asked                               135
clean, passed by the fast model on all 5 runs                                  133
clean, passed by the smart model on all 5 runs                                 133
clean, passed by the smart model on all 5 runs and by the fast model on none     0
clean, sent to the smart model by auto                                          71
No question here needed the bigger model, and auto sent 71 of 135 to it.
```

What that says depends on the questions. The benchmark's agent wrote all 150, and the 135 clean ones are 64 short facts, such
as "What is the capital city of Austria?", and 71 long puzzles made from 5 templates, such as finding the one policy that wins in
a list of access rules. Each has one short right answer. So the finding holds for facts and rule-following. It says nothing about
code review, design advice or any answer nobody can check with a word: run your own questions before you copy it.

The check is weak, too. 21 of the 135 hold their expected text in the question, 18 of them long puzzles, so an answer that only repeats
the question passes. The one that asks for the symbol of tungsten passes on any answer with a "w" in it. So "both models passed"
says less than it seems to, and the record keeps no answers to grade again. The screening now warns about such questions.

2 of the 135 failed on both models, every time: "Who created Git and the Linux kernel? Reply with his full name.", which had to hold
"Linus Torvalds", and "Who invented the World Wide Web and HTTP? Reply with his full name.", which had to hold "Tim Berners-Lee".
The record keeps no answers, so we can't show it, but a full name such as "Linus Benedict Torvalds" is right and fails that
check. When both models fail every time, doubt the expected text first. The screening now names such questions as suspect.

## Watch a guess pass its test

A test holds what the code does with a guess, and never the guess itself. See it on the 20-second deadline, offline and for $0. In a
clone that has the project installed ([Find your part](../README.md#find-your-part)):

```
git checkout build-1
grep -n "\* 1000" gateway/gemini.py
perl -pi -e 's/ \* 1000//' gateway/gemini.py
python -m pytest -q tests/test_gemini.py -k timeout_in_ms
git checkout -- gateway/gemini.py
scripts/verify.sh
git switch main
```

With the `* 1000` gone the deadline goes out in seconds, and the test fails with `assert 20 == 20000`. With it back, the check ends on
`OK: all 101 tests passed, tests/ unchanged.` The 20 seconds that proved too short for Gemini pass every test.

## Check your own

Read your spec line by line and mark each line that something outside your code decides. Then:

1. **Token limits.** Send each kind of question your service gets once, and read the whole answer. An empty one means the
   model spent the limit on thinking. For Gemini, this asks 10 questions with and without extra tokens, 20 paid calls in all:

   ```
   gcloud auth application-default login
   python -m measure.thinking_probe --model gemini-4-hydrogen --project your-project-id --out results/my-thinking.json
   ```

   For your own questions, add `--prompts my_prompts.jsonl`, one `{"prompt": ...}` on each line, at 2 paid calls each. For your service's own
   limit, add `--max-tokens`, and `--level` and `--allowance` for its thinking. The file it writes keeps every answer whole.

2. **Deadlines.** Time the model on your longest questions before you set one: the screening of step 4 prints each model's slowest
   answer. In the logs, a 504 on both models' calls of one
   request means no fallback saved it. Compare with the usual time for that kind of question before you raise the deadline: when it
   is far shorter, those calls ran slow or stalled, and the log can't say which. `python -m measure.failed_calls` counts them in
   this gateway's log ([how to get it](baseline.md#7-read-the-failed-calls)).
3. **Paths.** Call every path your spec names on the platform that will serve it, and read each status code:
   `python -m measure.call_paths https://your-service /health /metrics` prints them, and `--out` keeps them in a file. On Cloud Run,
   avoid a path that ends in "z".
4. **The bigger model.** Run your own questions through both. Put them in a file, one `{"prompt": ..., "must_contain": ...}`
   on each line, with this gateway running on [your laptop](../README.md#run-it-on-your-laptop) or on Cloud Run. For a service of
   your own, [the same command takes adapters](baseline.md#record-the-same-baseline-on-your-own-service).

   ```
   python -m measure.run screen-evals --id my-screen --url http://localhost:8080 --candidates my_questions.jsonl \
     --cases-out my_cases.jsonl --workers 5
   python -m measure.screen_report results/my-screen.json
   ```

   It makes 11 requests for each question, 5 to each model and 1 with `auto`, and each one is billed. At the $0.03 an answer cost in
   our baseline, 150 questions come to about $50, so start with 10. The report says which questions only the bigger model passes,
   and which of those your routing sends to the fast one, where they fail.

   The first command writes a set of eval cases only when it finds 10 hard and 10 easy ones, or the numbers you give with `--hard`
   and `--easy`. The record is written either way, with every answer. To keep the hard ones it found and fill the rest of the 20 with
   easy ones, with no new call:

   ```
   python -m measure.screen_report results/my-screen.json --cases-out my_cases.jsonl
   ```
