# Which rules of the spec do Part 1's 52 tests miss?

We broke 62 rules of [SPEC.md](../SPEC.md), sections 1 to 7, one at a time, in the finished gateway of Part 5, and ran Part 1's 52 tests on each. The tests catch 38 of the breaks. The other 24 pass all 52, so an agent could make any of them and the check would still print OK. When you read an agent's plan, read the steps for those rules first: [how to read an agent's plan](read-an-agents-plan.md).

These are the breaks we thought of, one a rule. The spec holds rules that are not here, and a rule marked as checked can still be broken in a way its test misses. `python -m measure.part1_rules` makes the same breaks again, with no agent and no API key.

2 of the 3 picks the issue complains about are among the missed ones:

- A 502 carries the error name and the request ID, and not the models' own error messages. No test in `tests/` checks it, in Part 1 or since.
- When the strong model fails, the gateway retries once on the fast one. By Part 5, `test_core.py::test_fallback_delegates_to_other_model` checks it.

## The 24 broken rules none of the 52 tests catches

[examples/more-tests/](../examples/more-tests/test_rules_the_52_tests_miss.py) holds a test for each. With them in `tests/`, every one of the breaks is caught. To hold your agent to these rules too, copy that file into your clone's `tests/`, read it, and commit it yourself before the agent starts.

| spec section | rule | a test in this repo's `tests/` that catches it by Part 5 |
|---|---|---|
| 1 | A prompt over 32,000 characters returns 422 | `test_core.py::test_prompt_over_the_limit_is_rejected` |
| 1 | `max_tokens` under 1 returns 422 | `test_core.py::test_max_tokens_below_one_is_rejected` |
| 1 | `max_tokens` is 256 when the request names none | `test_core.py::test_a_fallback_answer_is_cached_under_the_routed_model` |
| 1 | `quality` is `auto` when the request names none | `test_core.py::test_generate_delegates_to_choose_model_and_defaults_quality_to_auto` |
| 1 | A 400 carries the request ID | `test_core.py::test_blocked_400_body_includes_request_id` |
| 1 | A 502 carries the request ID | `test_core.py::test_502_body_includes_request_id` |
| 1 | A 502 carries the error name and the request ID, and not the models' own error messages | none yet |
| 1 | `GET /metrics` counts every request, a failed one included | none yet |
| 2 rule 2 | The 2,000-token limit is read from the config | `test_routing.py::test_auto_uses_configured_auto_strong_above_tokens_threshold` |
| 2 rule 5 | When the strong model fails, the gateway retries once on the fast one | `test_core.py::test_fallback_delegates_to_other_model` |
| 3 rule 1 | After a fallback, the answer is filed under the routed model, not the one that answered | `test_core.py::test_a_fallback_answer_is_cached_under_the_routed_model` |
| 3 rule 2 | A prompt that differs by one character is a miss | `test_cache.py::test_a_different_case_prompt_is_a_miss` |
| 3 rule 2 | The cache's lifetime is read from the config | none yet |
| 4 rule 4 | A cache hit writes its log line | none yet |
| 4 rule 4 | A blocked prompt writes its log line | none yet |
| 4 rule 4 | The log line names the model version that answered | none yet |
| 4 rule 4 | The log goes to stdout, where Cloud Run reads it | none yet |
| 4 rule 5 | A blocked prompt logs `WARNING` | none yet |
| 4 rule 6 | An `X-Request-ID` over 64 characters is replaced | none yet |
| 4 rule 6 | The `X-Request-ID` header comes back on a 400 and a 502 too | none yet |
| 6 | `CACHE_TTL_SECONDS` overrides the default | none yet |
| 7 rule 1 | The caller's `max_tokens` reaches the model | `test_core.py::test_max_tokens_is_forwarded_to_backend` |
| 7 rule 4 | The gateway sets no `temperature` | none yet |
| 7 rule 5 | Every finish reason the spec lists is a block, `PROHIBITED_CONTENT` and `RECITATION` included | none yet |

## The 38 broken rules they catch

| spec section | rule | a test that fails when it is broken |
|---|---|---|
| 1 | An empty prompt returns 422 | `test_core.py::test_empty_prompt_is_rejected` |
| 1 | `max_tokens` over 4,096 returns 422 | `test_core.py::test_max_tokens_over_the_limit_is_rejected` |
| 1 | An unknown `quality` returns 422 | `test_core.py::test_unknown_quality_is_rejected` |
| 1 | A blocked prompt returns 400 with the reason | `test_core.py::test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 1 | A blocked prompt is never retried on the other model | `test_core.py::test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` |
| 1 | An answer cut off at the cap is marked `truncated: true` | `test_observability.py::test_an_answer_cut_at_max_tokens_is_marked_truncated` |
| 1 | When no model answers, the status is 502 and the error `upstream_unavailable` | `test_core.py::test_no_model_answering_returns_502_without_a_trace` |
| 1 | A 502 never carries a stack trace | `test_core.py::test_no_model_answering_returns_502_without_a_trace` |
| 1 | `GET /healthz` returns 200 `{"status": "ok"}` | `test_core.py::test_healthz_is_ok` |
| 2 rule 1 | `fast` goes to the fast model | `test_routing.py::test_fast_quality_uses_the_fast_model` |
| 2 rule 1 | `best` goes to the strong model | `test_routing.py::test_best_quality_uses_the_strong_model` |
| 2 rule 2 | `auto` sends a prompt over 2,000 estimated tokens to the strong model | `test_routing.py::test_auto_sends_a_long_prompt_to_the_strong_model` |
| 2 rule 2 | Exactly 2,000 estimated tokens stays on the fast model | `test_routing.py::test_auto_keeps_a_prompt_at_exactly_the_limit_on_the_fast_model` |
| 2 rule 3 | The estimate is characters over 4, rounded up | `test_routing.py::test_token_estimate_is_characters_over_four_rounded_up` |
| 2 rule 5 | When the fast model fails, the gateway retries once on the strong one | `test_routing.py::test_a_failing_fast_model_falls_back_to_the_strong_model` |
| 2 rule 5 | An answer from the other model says `fallback: true` | `test_routing.py::test_a_failing_fast_model_falls_back_to_the_strong_model` |
| 3 rule 1 | The key holds `max_tokens` | `test_cache.py::test_a_different_max_tokens_is_a_miss` |
| 3 rule 1 | The key holds the model the request routes to | `test_cache.py::test_the_same_prompt_routed_to_the_other_model_is_a_miss` |
| 3 rule 2 | An entry is a miss after `cache_ttl_seconds` | `test_cache.py::test_an_entry_expires_after_the_ttl` |
| 3 rule 3 | A hit returns `cached: true` | `test_cache.py::test_a_repeated_request_is_served_from_the_cache` |
| 3 rule 3 | A hit costs 0 | `test_cache.py::test_a_repeated_request_is_served_from_the_cache` |
| 3 rule 3 | A hit calls no model | `test_cache.py::test_a_repeated_request_is_served_from_the_cache` |
| 3 rule 4 | A failed request is never cached | `test_cache.py::test_a_failed_request_is_never_cached` |
| 3 rule 4 | An answer cut off at the cap is never cached | `test_observability.py::test_an_answer_cut_off_at_the_cap_is_never_cached` |
| 4 rule 1 | The cost is the tokens times each model's own prices | `test_observability.py::test_cost_uses_the_model_prices` |
| 4 rule 2 | `latency_ms` includes the model's time | `test_observability.py::test_latency_includes_the_model_time` |
| 4 rule 3 | `p99_ms` uses the nearest-rank method | `test_observability.py::test_p99_catches_the_slow_tail` |
| 4 rule 4 | Every request writes one log line | `test_observability.py::test_each_request_writes_one_json_log_line_without_the_prompt` |
| 4 rule 4 | The prompt never appears in a log | `test_observability.py::test_each_request_writes_one_json_log_line_without_the_prompt` |
| 4 rule 5 | A fallback logs `WARNING` | `test_observability.py::test_a_fallback_logs_a_warning_with_the_reason` |
| 4 rule 5 | A 502 logs `ERROR` | `test_observability.py::test_a_502_logs_an_error_with_both_reasons` |
| 4 rule 6 | An `X-Request-ID` that holds other text is replaced | `test_observability.py::test_a_request_id_carrying_other_text_is_replaced` |
| 5 | An eval case passes whatever the case of its letters | `test_evals.py::test_run_eval_ignores_case` |
| 6 | A missing required variable raises an error that names it | `test_config.py::test_a_missing_variable_fails_at_start_and_names_it` |
| 7 rule 1 | The model's cap is `max_tokens` plus the thinking allowance | `test_gemini.py::test_each_model_gets_its_thinking_level_and_the_allowance_rides_on_top_of_max_tokens` |
| 7 rule 2 | Thinking tokens are counted as output | `test_gemini.py::test_generate_returns_text_counts_thoughts_and_names_the_model_that_answered` |
| 7 rule 5 | An answer a filter stopped is a blocked prompt, not an empty answer | `test_gemini.py::test_a_blocked_answer_is_a_blocked_error_and_an_unexplained_empty_one_a_backend_error` |
| 7 rule 8 | A client error keeps its type and status, and never its message | `test_gemini.py::test_a_client_error_keeps_its_type_and_status_and_drops_its_message` |

## From a failing test to its rule

| test | the spec section it checks |
|---|---|
| `test_bench.py::test_run_summarises_latency_errors_cost_and_evals` | 9 |
| `test_bench.py::test_the_uncached_p99_is_not_hidden_by_fast_cache_hits` | 9 |
| `test_cache.py::test_a_first_request_is_not_cached` | 3 rule 3 |
| `test_cache.py::test_a_repeated_request_is_served_from_the_cache` | 3 rule 3 |
| `test_cache.py::test_a_different_max_tokens_is_a_miss` | 3 rule 1 |
| `test_cache.py::test_the_same_prompt_routed_to_the_other_model_is_a_miss` | 3 rule 1 |
| `test_cache.py::test_an_entry_expires_after_the_ttl` | 3 rule 2 |
| `test_cache.py::test_a_failed_request_is_never_cached` | 3 rule 4 |
| `test_cache.py::test_the_cache_class_keeps_an_entry_until_its_ttl` | 3 rules 2 and 5 |
| `test_config.py::test_from_env_reads_models_and_prices` | 6 |
| `test_config.py::test_from_env_keeps_the_defaults_and_applies_overrides` | 6 |
| `test_config.py::test_from_env_sets_each_models_thinking_level_and_the_allowance` | 6 |
| `test_config.py::test_a_missing_variable_fails_at_start_and_names_it` | 6 |
| `test_core.py::test_healthz_is_ok` | 1 |
| `test_core.py::test_generate_returns_the_model_answer` | 1 |
| `test_core.py::test_empty_prompt_is_rejected` | 1 |
| `test_core.py::test_max_tokens_over_the_limit_is_rejected` | 1 |
| `test_core.py::test_unknown_quality_is_rejected` | 1 |
| `test_core.py::test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached` | 1 |
| `test_core.py::test_no_model_answering_returns_502_without_a_trace` | 1 |
| `test_evals.py::test_run_eval_counts_the_passing_cases` | 5 |
| `test_evals.py::test_run_eval_ignores_case` | 5 |
| `test_gemini.py::test_generate_returns_text_counts_thoughts_and_names_the_model_that_answered` | 7 rules 2 and 3 |
| `test_gemini.py::test_generate_passes_the_model_the_token_limit_and_the_timeout_in_ms` | 7 rule 1 |
| `test_gemini.py::test_a_client_failure_becomes_a_backend_error_named_after_it` | 7 rule 8 |
| `test_gemini.py::test_a_blocked_answer_is_a_blocked_error_and_an_unexplained_empty_one_a_backend_error` | 7 rules 5 and 8 |
| `test_gemini.py::test_each_model_gets_its_thinking_level_and_the_allowance_rides_on_top_of_max_tokens` | 7 rule 1 |
| `test_gemini.py::test_a_client_error_keeps_its_type_and_status_and_drops_its_message` | 7 rule 8 |
| `test_gemini.py::test_startup_hands_the_backend_the_configs_timeout_levels_and_allowance` | 8 |
| `test_gemini.py::test_the_app_calls_agent_platform_once_per_model_with_no_sdk_retries` | 7 rules 7 and 9 |
| `test_observability.py::test_cost_uses_the_model_prices` | 4 rule 1 |
| `test_observability.py::test_latency_includes_the_model_time` | 4 rule 2 |
| `test_observability.py::test_metrics_count_requests_and_cache_hits` | 1, `GET /metrics` |
| `test_observability.py::test_p99_catches_the_slow_tail` | 4 rule 3 |
| `test_observability.py::test_metrics_split_cost_by_model` | 1, `GET /metrics` |
| `test_observability.py::test_each_request_writes_one_json_log_line_without_the_prompt` | 4 rule 4 |
| `test_observability.py::test_an_answer_cut_at_max_tokens_is_marked_truncated` | 1 |
| `test_observability.py::test_an_answer_cut_off_at_the_cap_is_never_cached` | 3 rule 4 |
| `test_observability.py::test_an_incoming_request_id_is_echoed` | 4 rule 6 |
| `test_observability.py::test_a_request_id_carrying_other_text_is_replaced` | 4 rule 6 |
| `test_observability.py::test_a_request_id_is_made_when_none_comes_in` | 4 rule 6 |
| `test_observability.py::test_a_clean_answer_logs_info_with_no_errors` | 4 rule 5 |
| `test_observability.py::test_a_fallback_logs_a_warning_with_the_reason` | 4 rule 5 |
| `test_observability.py::test_a_502_logs_an_error_with_both_reasons` | 4 rule 5 |
| `test_routing.py::test_fast_quality_uses_the_fast_model` | 2 rule 1 |
| `test_routing.py::test_best_quality_uses_the_strong_model` | 2 rule 1 |
| `test_routing.py::test_auto_sends_a_short_prompt_to_the_fast_model` | 2 rule 2 |
| `test_routing.py::test_auto_sends_a_long_prompt_to_the_strong_model` | 2 rule 2 |
| `test_routing.py::test_auto_keeps_a_prompt_at_exactly_the_limit_on_the_fast_model` | 2 rule 2 |
| `test_routing.py::test_a_failing_fast_model_falls_back_to_the_strong_model` | 2 rule 5 |
| `test_routing.py::test_token_estimate_is_characters_over_four_rounded_up` | 2 rule 3 |
| `test_routing.py::test_routing_exposes_the_two_functions_app_py_calls` | 2 rule 4 |
