# The 3 agents' 52 breaks of Part 3, and 8 they left out

Each agent broke its own file one rule at a time, in its own worktree, where the other 2 files were still Part 2's placeholders. The counts are the tests of that agent's own test file that passed with the break in: first with the tests it was given, then with its new ones added. A count under the one in the heading means the break was caught. The cache's tests start at 6 of 7, because one of them needs the routing agent's file.

`python -m measure.part3_breaks` makes them all again, and the counts are the ones the agents gave in their own tables: [their plans and reports](../results/part3-agent-reports.md).

## 8 breaks of ours: the 73 tests catch 0

Rules the agents' lists leave out, in sections 2, 3 and 5 of [SPEC.md](../SPEC.md). The agents wrote their tests from their own lists, so catching all 52 says those lists are covered, and nothing about the rest. A test for each of the 8 is in [examples/more-tests/test_rules_part_3_leaves_out.py](../examples/more-tests/test_rules_part_3_leaves_out.py), a file you can add to your own copy.

| spec section | rule | what we changed |
|---|---|---|
| 2 rule 3 | The token estimate counts characters | it counts bytes, so 8,000 accented letters go to the bigger model |
| 3 rule 1 | The key holds the whole prompt | it holds the first 1,000 characters, so 2 long prompts share one answer |
| 3 rule 2 | Exact match only | 2 spaces inside a prompt count as one |
| 3 rule 2 | Exact match only | characters that look alike count as the same, `²` and `2` among them |
| 3 rule 2 | At its time limit an entry is a miss | it is served once more at that moment, unless the limit is 0 |
| 5 | A case passes when its text is anywhere in the answer | only the answer's first 100 characters are read |
| 5 | A case passes when its text is in the answer as written | the answer loses its punctuation first, so `99.9` is never found |
| 5 | Each case sends its own prompt | it is sent without the spaces and new lines at its ends |

**And one fault that no break here shows:** in the cache agent's file, 2 requests that read the same expired entry at once raise a `KeyError`. It passed all 73 tests and the agent's 18 breaks. [measure/test_threads.py](../measure/test_threads.py) shows it, and [gateway/cache.py](../gateway/cache.py) here has the fix.

## The routing agent's 19: 8 of 8 old tests pass with no break, 16 of 16 with its new ones

| # | rule, in the agent's words | the break, in the agent's words | old tests | with its new tests | the new test |
|---|---|---|---|---|---|
| 1 | Rule 1: "fast" goes to fast model | Return config.strong_model for quality == "fast" | 6 of 8 | 12 of 16 |  |
| 2 | Rule 1: "fast" goes to fast model regardless of length | Remove quality == "fast" branch so long prompts fall through to "auto" threshold | 8 of 8, missed | 15 of 16 | `test_fast_quality_keeps_a_long_prompt_on_the_fast_model` |
| 3 | Rule 1: "best" goes to smart model | Return config.fast_model for quality == "best" | 6 of 8 | 12 of 16 |  |
| 4 | Rule 1: "best" goes to smart model regardless of length | Return config.fast_model when quality == "best" and tokens exceed threshold | 8 of 8, missed | 15 of 16 | `test_best_quality_keeps_a_long_prompt_on_the_strong_model` |
| 5 | Rule 2: "auto" routes above threshold to smart model | Always return config.fast_model for "auto" | 7 of 8 | 12 of 16 |  |
| 6 | Rule 2: "auto" routes at/below threshold to fast model | Always return config.strong_model for "auto" | 6 of 8 | 12 of 16 |  |
| 7 | Rule 2: "auto" keeps exact threshold on fast model | Use >= instead of > against config.auto_strong_above_tokens | 7 of 8 | 14 of 16 |  |
| 8 | Rule 2: "auto" uses config.auto_strong_above_tokens | Hardcode 2000 instead of config.auto_strong_above_tokens | 8 of 8, missed | 15 of 16 | `test_auto_uses_configured_auto_strong_above_tokens_threshold` |
| 9 | Rule 2 & 3: "auto" routes using ceil(chars / 4) | Use len(prompt) // 4 instead of estimate_tokens(prompt) in choose_model | 8 of 8, missed | 14 of 16 | `test_auto_sends_first_character_past_limit_to_the_strong_model`, `test_auto_uses_configured_auto_strong_above_tokens_threshold` |
| 10 | Rule 3: estimate_tokens rounds up (ceil(chars / 4)) | Use len(text) // 4 in estimate_tokens | 7 of 8 | 11 of 16 |  |
| 11 | Rule 3: estimate_tokens divides chars by 4 | Return len(text) directly in estimate_tokens | 6 of 8 | 11 of 16 |  |
| 12 | Rule 3: estimate_tokens rounds up mod-4 remainders 2 & 3 | Only round up when len(text) % 4 == 1 | 8 of 8, missed | 15 of 16 | `test_token_estimate_rounds_up_all_remainders_and_short_strings` |
| 13 | Rule 3: estimate_tokens rounds up strings shorter than 4 chars | Only round up when len(text) > 4 and len(text) % 4 | 8 of 8, missed | 15 of 16 | `test_token_estimate_rounds_up_all_remainders_and_short_strings` |
| 14 | Rule 3: estimate_tokens counts all characters including whitespace | Use len(text.strip()) instead of len(text) | 8 of 8, missed | 15 of 16 | `test_token_estimate_counts_whitespace_characters` |
| 15 | Rule 4: choose_model returns model names from config | Hardcode "fast-model" / "strong-model" in choose_model | 8 of 8, missed | 15 of 16 | `test_choose_model_uses_configured_model_names` |
| 16 | Rule 4: other_model returns model names from config | Hardcode "fast-model" / "strong-model" in other_model | 8 of 8, missed | 15 of 16 | `test_other_model_uses_configured_model_names` |
| 17 | Rule 4 & 5: other_model falls back from fast to smart | Always return config.fast_model in other_model | 6 of 8 | 13 of 16 |  |
| 18 | Rule 4 & 5: other_model falls back from smart to fast | Always return config.strong_model in other_model | 7 of 8 | 14 of 16 |  |
| 19 | Rule 4 & 5: other_model switches away from failed model | Return model unchanged in other_model | 6 of 8 | 13 of 16 |  |

## The cache agent's 18: 6 of 7 old tests pass with no break, 17 of 18 with its new ones

| # | rule, in the agent's words | the break, in the agent's words | old tests | with its new tests | the new test |
|---|---|---|---|---|---|
| 20 | Rule 1 / 5: Key includes prompt | Dropped prompt (key = key[1:]) | 6 of 7, missed | 14 of 18 | `test_a_different_prompt_is_a_miss` |
| 21 | Rule 1 / 5: Key includes max_tokens | Dropped max_tokens (key = (key[0], key[2])) | 5 of 7 | 16 of 18 |  |
| 22 | Rule 1 / 5: Key includes model | Dropped model (key = key[:2]) | 6 of 7, missed | 16 of 18 | `test_the_cache_class_treats_a_different_model_as_a_miss` |
| 23 | Rule 2: Exact match (case) | Lowercased prompt (key[0].lower()) | 6 of 7, missed | 16 of 18 | `test_a_different_case_prompt_is_a_miss` |
| 24 | Rule 2: Exact match (whitespace) | Stripped prompt (key[0].strip()) | 6 of 7, missed | 16 of 18 | `test_a_whitespace_different_prompt_is_a_miss` |
| 25 | Rule 2: Entries expire after TTL | Removed expiry check in get | 4 of 7 | 12 of 18 |  |
| 26 | Rule 2: Uses injected clock | Used time.monotonic() instead of self.clock() | 4 of 7 | 13 of 18 |  |
| 27 | Rule 2: Uses configured ttl_seconds | Hardcoded 3600 instead of self.ttl_seconds | 5 of 7 | 14 of 18 |  |
| 28 | Rule 2: Full ttl_seconds lifetime | Divided self.ttl_seconds / 1000.0 | 6 of 7, missed | 14 of 18 | `test_an_entry_remains_cached_until_just_before_the_ttl` |
| 29 | Rule 2: Fixed TTL from put (not sliding) | Refreshed expires_at on get hit | 6 of 7, missed | 15 of 18 | `test_reading_a_cached_entry_does_not_extend_its_ttl` |
| 30 | Rule 2: ttl_seconds=0 expires immediately | Used > instead of >= on expires_at check | 6 of 7, missed | 16 of 18 | `test_a_zero_ttl_never_serves_from_the_cache` |
| 31 | Rule 2: put updates existing key | Ignored put when key in self._entries | 6 of 7, missed | 16 of 18 | `test_putting_an_existing_key_updates_its_value_and_ttl` |
| 32 | Rule 3: Hit returns cached text, no model call | Always returned None in get | 4 of 7 | 8 of 18 |  |
| 33 | Rule 3: Repeats stay cached beyond one hit | Popped entry on first get hit | 6 of 7, missed | 16 of 18 | `test_multiple_repeated_requests_stay_cached` |
| 34 | Rule 5: get returns None on miss | Returned "" instead of None on miss | 0 of 7 | 2 of 18 |  |
| 35 | Rule 5: get returns cached text (including "") | Returned text or None in get | 6 of 7, missed | 16 of 18 | `test_the_cache_class_preserves_an_empty_string_value` |
| 36 | Rule 6: Per-instance memory (across tests) | Class-level _entries = {} without clearing | 4 of 7 | 10 of 18 |  |
| 37 | Rule 6: Per-instance memory (live instances) | Class-level _entries = {} cleared in __init__ | 6 of 7, missed | 16 of 18 | `test_separate_cache_instances_do_not_share_entries` |

## The evals agent's 15: 2 of 2 old tests pass with no break, 9 of 9 with its new ones

| # | rule, in the agent's words | the break, in the agent's words | old tests | with its new tests | the new test |
|---|---|---|---|---|---|
| 38 | Pass each case's prompt to generate | generate("", "auto") | 1 of 2 | 3 of 9 |  |
| 39 | Pass quality="auto" to generate(prompt, quality) | generate(case["prompt"], "fast") | 2 of 2, missed | 8 of 9 | `test_run_eval_requests_auto_quality` |
| 40 | Substring match (must_contain appears in answer) | case["must_contain"].lower() == (answer or "").lower() | 1 of 2 | 6 of 9 |  |
| 41 | Ignore case when matching | case["must_contain"] in (answer or "") | 1 of 2 | 7 of 9 |  |
| 42 | Ignore case on substring matches (not just exact match) | case["must_contain"] in (answer or "") or case["must_contain"].lower() == (answer or "").lower() | 2 of 2, missed | 8 of 9 | `test_run_eval_ignores_case_for_substrings` |
| 43 | Handle None answer from generate as failure | case["must_contain"].lower() in answer.lower() | 2 of 2, missed | 8 of 9 | `test_run_eval_treats_none_answer_as_failure` |
| 44 | Accumulate passed across multiple passing cases | passed = 1 instead of passed += 1 | 2 of 2, missed | 6 of 9 | `test_run_eval_accumulates_passes_after_a_failure` |
| 45 | Continue evaluating remaining cases after a failure | else: break | 2 of 2, missed | 8 of 9 | `test_run_eval_accumulates_passes_after_a_failure` |
| 46 | Continue evaluating remaining cases after a pass | passed += 1; break | 2 of 2, missed | 6 of 9 | `test_run_eval_accumulates_passes_after_a_failure` |
| 47 | Return total case count in "cases" | "cases": 2 | 2 of 2, missed | 5 of 9 | `test_run_eval_accumulates_passes_after_a_failure`, `test_run_eval_computes_unrounded_pass_rate_over_total_cases` |
| 48 | Support any iterable of cases (e.g. generator) | Iterate cases directly and call len(cases) | 2 of 2, missed | 8 of 9 | `test_run_eval_accepts_a_generator_of_cases` |
| 49 | Compute "pass_rate" over total cases | "pass_rate": passed / 2 if total else 0.0 | 2 of 2, missed | 8 of 9 | `test_run_eval_computes_unrounded_pass_rate_over_total_cases` |
| 50 | Return unrounded float "pass_rate" | "pass_rate": round(passed / total, 1) if total else 0.0 | 2 of 2, missed | 8 of 9 | `test_run_eval_computes_unrounded_pass_rate_over_total_cases` |
| 51 | Handle empty cases without ZeroDivisionError | "pass_rate": passed / total | 2 of 2, missed | 8 of 9 | `test_run_eval_handles_empty_cases` |
| 52 | Return exact keys {"cases", "passed", "pass_rate"} | Add "failed": total - passed | 1 of 2 | 3 of 9 |  |
