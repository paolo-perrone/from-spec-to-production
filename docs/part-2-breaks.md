# The agent's 47 breaks of Part 2, and 8 it left out

Part 2's agent broke these rules of [SPEC.md](../SPEC.md), sections 1 and 2, one at a time in `gateway/app.py`. The check caught 18 of the 47 with the 8 core tests it had then, and catches 47 with the core tests of today. The agent wrote 21 of those from this list, so the second number says the list is covered, and nothing about the rest of the spec.

`python -m measure.sweep` makes them all again. The agent's own table, in its own words and order, is in [results/part2-agent-report.md](../results/part2-agent-report.md).

## 8 breaks of ours: the core check catches 0

Rules the agent's list doesn't hold, or holds in another form. The last column names a test that catches the break where there is one: in [the other test files](../tests/), or, for the names that start with `test_rules`, in [examples/more-tests/](../examples/more-tests/), files you can add to your own copy.

| spec section | rule | what we changed | a test outside the core check |
|---|---|---|---|
| 1 | A 502 carries the error name and the request ID, and nothing of the models' own errors | the 502 also returns the list of errors | `test_rules_the_52_tests_miss.py` |
| 1 | A 400's `reason` is the one the model gave | the reason is always `SAFETY` | `test_rules_part_2_leaves_out.py` |
| 1 | `truncated` is `true` only when the model stopped at its cap | any finish reason but `STOP` counts | `test_rules_part_2_leaves_out.py` |
| 3 rule 1 | The gateway looks for an answer under the routed model | it looks under the smart model, whatever was routed | `test_cache.py`, from Part 3 on |
| 3 rule 4 | An answer cut off at the cap is never cached | it is cached | `test_observability.py` |
| 4 rule 1 | The cost uses the prices of the model that answered | it always uses the fast model's | `test_observability.py` |
| 4 rule 5 | A 502 logs `ERROR` | it logs `WARNING` | `test_observability.py` |
| 4 rule 6 | A request ID of up to 64 characters is echoed back | the limit is 10, the break the issue names | `test_rules_the_52_tests_miss.py` |

## The agent's 47

| # | rule it broke | with the 8 tests | a core test that catches it now |
|---|---|---|---|
| 1 | The endpoint is `POST /v1/generate` | caught | `test_max_tokens_is_forwarded_to_backend` |
| 2 | `prompt` is required | missed | `test_missing_prompt_is_rejected` |
| 3 | An empty `prompt` is rejected | caught | `test_empty_prompt_is_rejected` |
| 4 | A `prompt` over 32,000 characters is rejected | missed | `test_prompt_over_the_limit_is_rejected` |
| 5 | `prompt` is a string | missed | `test_non_string_prompt_is_rejected` |
| 6 | `max_tokens` under 1 is rejected | missed | `test_max_tokens_below_one_is_rejected` |
| 7 | `max_tokens` over 4,096 is rejected | caught | `test_max_tokens_over_the_limit_is_rejected` |
| 8 | `max_tokens` is 256 by default | caught | `test_a_fallback_answer_is_cached_under_the_routed_model` |
| 9 | `max_tokens` is an integer | missed | `test_non_integer_max_tokens_is_rejected` |
| 10 | `quality` is `auto`, `fast` or `best` | caught | `test_unknown_quality_is_rejected` |
| 11 | `quality` is `auto` by default | missed | `test_generate_delegates_to_choose_model_and_defaults_quality_to_auto` |
| 12 | An invalid body returns 422 | caught | `test_empty_prompt_is_rejected` |
| 13 | A 200 returns `text` | caught | `test_generate_returns_the_model_answer` |
| 14 | A 200 returns `model` | caught | `test_generate_returns_the_model_answer` |
| 15 | A 200 returns `cached` | missed | `test_200_response_includes_all_required_fields` |
| 16 | A 200 returns `fallback` | missed | `test_200_response_includes_all_required_fields` |
| 17 | A 200 returns `truncated` | missed | `test_200_response_includes_all_required_fields` |
| 18 | A 200 returns `latency_ms` | missed | `test_200_response_includes_all_required_fields` |
| 19 | A 200 returns `cost_usd` | missed | `test_200_response_includes_all_required_fields` |
| 20 | A 200 returns `request_id` | caught | `test_generate_returns_the_model_answer` |
| 21 | `truncated` is `true` when the model stops at its cap | missed | `test_max_tokens_finish_reason_sets_truncated_true` |
| 22 | A blocked prompt returns 400 | caught | `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 23 | A 400's `error` is `blocked` | caught | `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 24 | A 400 returns the `reason` | caught | `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 25 | A 400 returns the `request_id` | missed | `test_blocked_400_body_includes_request_id` |
| 26 | A blocked prompt is never retried on the other model | caught | `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 27 | A blocked prompt is never cached | missed | `test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 28 | When no model answers, the status is 502 | caught | `test_no_model_answering_returns_502_without_a_trace` |
| 29 | A 502's `error` is `upstream_unavailable` | caught | `test_no_model_answering_returns_502_without_a_trace` |
| 30 | A 502 returns the `request_id` | missed | `test_502_body_includes_request_id` |
| 31 | A 502 never carries a stack trace | caught | `test_no_model_answering_returns_502_without_a_trace` |
| 32 | `GET /healthz` returns 200 with `status` `ok` | caught | `test_healthz_is_ok` |
| 33 | `GET /metrics` returns its 7 numbers | missed | `test_metrics_returns_initial_shape_and_updates_after_requests` |
| 34 | The model is the one `choose_model` picks | missed | `test_generate_delegates_to_choose_model_and_defaults_quality_to_auto` |
| 35 | `choose_model` gets the request's `quality` | missed | `test_generate_delegates_to_choose_model_and_defaults_quality_to_auto` |
| 36 | The fallback is the one `other_model` picks | missed | `test_fallback_delegates_to_other_model` |
| 37 | When the chosen model fails, the other is tried | caught | `test_a_fallback_answer_is_cached_under_the_routed_model` |
| 38 | The other model is tried once, and no third call is made (since Part 7, except after 2 refusals) | missed | `test_retries_at_most_once_when_both_models_fail` |
| 39 | After a fallback, `fallback` is `true` | missed | `test_fallback_response_reports_fallback_model_and_flag` |
| 40 | After a fallback, `model` is the one that answered | missed | `test_fallback_delegates_to_other_model` |
| 41 | The model gets the request's `max_tokens` | missed | `test_max_tokens_is_forwarded_to_backend` |
| 42 | `quality` accepts `best` | missed | `test_best_quality_is_accepted` |
| 43 | A `prompt` of 1 character is accepted | missed | `test_prompt_boundaries_are_accepted` |
| 44 | A `prompt` of 32,000 characters is accepted | missed | `test_prompt_boundaries_are_accepted` |
| 45 | `max_tokens` of 4,096 is accepted | missed | `test_max_tokens_at_the_limit_is_accepted` |
| 46 | `max_tokens` of 1 is accepted | missed | `test_max_tokens_boundaries_are_accepted` |
| 47 | With no fallback, `fallback` is `false` | missed | `test_200_response_includes_all_required_fields` |
