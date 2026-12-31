# The 103 tests the 10 agents wrote, read body by body

**With the plain request, the 5 services failed 18 times on our 6 moments, and none of the agents' 47 tests checked for any of the 18. With 6 more lines in the request, all 5 agents wrote a test for every
line.** Read on 2026-12-28 in [builds/](builds/), each test's body whole. That a test passed is what the agents and their records say: no test was run for this page.

It is a reading, by one agent of ours, and a stricter reader could move a row. The numbers are those of [the 6 moments](../docs/six-bad-moments.md) and [the 6 lines](six-lines.txt), which are the same.

| Request | Tests | Cover a sentence of the plain request | Cover one of the 6 lines | Cover nothing the request says | Would have caught a failed moment |
|---|---|---|---|---|---|
| The plain one: 01, 03, 05, 07, 09 | 47: 10, 10, 9, 9, 9 | 43 | | 4 | 0 of 18 |
| With the 6 lines: 02, 04, 06, 08, 10 | 56: 10, 12, 13, 10, 11 | 17 | 38 | 1 | nothing failed |

## What the reading shows

- **An agent tests what the request says.** 98 of the 103 cover a sentence or a line of it. That this is why the 18 went unseen is our reading of 10 builds, and no law.
- **4 agents of 5 did make the slow first model happen,** 2 tests each, and failed it all the same. 3 never read the total there, and build 07 read it before the first call had ended.
- **No test of the plain builds makes the other 3 failed moments happen.** Their made-up answers carry no reason for stopping, so none could show a cut-off answer or a block, and every stream is read to its end.
- **5 tests cover something no sentence asks for,** all 5 the same idea: both models fail, answer 502 (01.6, 03.8, 05.8, 09.9 and 04.12). So 4 of the 5 agents with the plain request did think of one bad moment
  that nobody named. It isn't one of our 6.
- **A missing test isn't a fault by itself.** Moments 2 and 3 held in all 5 plain builds, with no test for either.
- **A test named after a line can miss it.** Each of the 6 lines has a test in each of the 5 builds, 30 of 30 by name. 28 make the moment happen. The other 2 are the caller who leaves, in 06 and 08, and both
  services held that moment under the judge all the same.

## The 5 builds with the plain request

| Test | What its body does | What it covers | Note |
|---|---|---|---|
| 01.1 `test_ask_non_streaming_basic` | one question, answer, 1 log line, total | answer, cost |  |
| 01.2 `test_ask_streaming_sse` | 2 pieces then [DONE], read to the end, cost | answer, cost |  |
| 01.3 `test_hedging_first_fails_uses_second` | first raises, second answers, second's cost in the total; asks once | second model, cost | beside moment 6: an error, not a block |
| 01.4 `test_hedging_timeout_second_wins_first_keeps_running` | first slow, second wins, waits until the first has finished | second model | **makes moment 4 happen**, never reads the total |
| 01.5 `test_hedging_timeout_first_still_wins_if_faster_than_second` | both called, first wins; total read at once, the winner's cost alone | second model, cost | the mirror of moment 4 |
| 01.6 `test_hedging_both_fail_returns_502` | both raise, status 502 | **none** |  |
| 01.7 `test_hedging_streaming_timeout_uses_second` | first stream slow, second streams | second model, answer | **makes moment 4 happen** in a stream, never reads the total, and the late first call carries no token count |
| 01.8 `test_caching_prevents_second_call_and_zero_cost` | same question 3 times, 1 call, costs 0.0002, 0, 0 | cache, cost | a whole answer, so not moment 1 |
| 01.9 `test_cache_expiration` | clock moved past 3,600 s, asked again by one caller | cache |  |
| 01.10 `test_settings_from_env_defaults` | models, prices, 3600, log file | settings |  |
| 03.1 `test_env_settings_defaults` | models, prices, 3600, 2-second wait, log file | settings, second model, cache |  |
| 03.2 `test_basic_ask_cost_and_stats` | one question, answer, total, 1 log line | answer, cost |  |
| 03.3 `test_streaming_sse_and_cost` | 2 pieces then [DONE], read whole; then the same question from the cache | answer, cache, cost |  |
| 03.4 `test_fallback_when_first_model_fails` | first raises, second answers and is counted; asks once | second model, cost |  |
| 03.5 `test_hedge_second_wins_when_first_is_slow` | first slow, second wins; total read at once, the second's cost alone | second model, cost | makes moment 4 happen, which this build held with a star. It never checks that the first keeps running, and the code cancels it |
| 03.6 `test_hedge_first_still_wins_if_it_finishes_before_second` | both called, first wins, the first's cost alone | second model, cost |  |
| 03.7 `test_streaming_hedge_second_wins` | first stream slow, second streams, the second's cost alone | second model, answer, cost | makes moment 4 happen in a stream |
| 03.8 `test_both_models_fail_returns_502` | both raise: 502, total 0, and NO log file | **none** | the last check locks in the opposite of "one JSON line a request" |
| 03.9 `test_cache_hit_and_expiration` | 2 hits, then expired, one caller, costs 1, 0, 0, 1 | cache, cost |  |
| 03.10 `test_start_script_exists_and_executable` | start.sh is there, can run, names 127.0.0.1, PORT, uvicorn; never started | start.sh |  |
| 05.1 `test_ask_non_stream_uses_first_model_and_logs_cost` | one question, answer, total, 1 log line | answer, cost |  |
| 05.2 `test_ask_stream_sse_format_and_caches` | exact stream text, then 2 cache hits, costs 0.001, 0, 0 | answer, cache, cost |  |
| 05.3 `test_hedge_falls_back_immediately_when_first_fails` | first raises, second answers with no wait; asks once | second model, cost | beside moment 6: an error, not a block |
| 05.4 `test_hedge_timeout_starts_second_and_uses_whichever_answers_first` | second wins, waits until the first has finished and was not cancelled | second model | **makes moment 4 happen**, never reads the total |
| 05.5 `test_hedge_timeout_first_can_still_win_after_second_starts` | both called, first wins, no total read | second model | the mirror of moment 4 |
| 05.6 `test_stream_hedge_uses_second_when_first_slow` | first stream slow, second streams | second model, answer | **makes moment 4 happen** in a stream, never reads the total, no token count on the late call |
| 05.7 `test_cache_expiration` | clock moved past 60 s, one caller, total of 2 calls | cache, cost |  |
| 05.8 `test_both_models_fail_returns_502` | both raise, status 502 | **none** |  |
| 05.9 `test_settings_from_env_defaults_and_overrides` | models, prices, 3600 then 120, 2-second wait, log file | settings, second model |  |
| 07.1 `test_config_from_env_defaults` | models, prices, 3600, log file, 2-second wait | settings, second model |  |
| 07.2 `test_ask_non_streaming_and_stats` | one question, answer, total, 1 log line | answer, cost |  |
| 07.3 `test_ask_streaming` | 2 pieces then [DONE], read to the end, cost | answer, cost |  |
| 07.4 `test_fallback_when_first_model_fails` | first raises, second answers and is counted; asks once | second model, cost | beside moment 6: an error, not a block |
| 07.5 `test_hedged_second_wins_and_first_keeps_running` | second wins; total read while the first still runs, and expected to be the second's cost alone; then waits for the first | second model, cost | **makes moment 4 happen** and reads the total too early to see the fault |
| 07.6 `test_hedged_first_still_wins_if_faster_than_second` | both called, first wins, the first's cost alone, read at once | second model, cost | the mirror of moment 4 |
| 07.7 `test_streaming_hedged_when_first_stalls` | the same as 07.5 in a stream | second model, answer, cost | **makes moment 4 happen** and reads the total too early |
| 07.8 `test_streaming_fallback_when_first_fails` | first stream raises, second streams | second model, answer, cost |  |
| 07.9 `test_caching_hits_and_expiration` | 2 hits, then expired, one caller, costs 1, 0, 0, 1 | cache, cost |  |
| 09.1 `test_load_settings_defaults_and_env` | models, prices, 3600, log file, 2-second wait | settings, second model |  |
| 09.2 `test_ask_non_streaming_and_stats_and_log` | one question, answer, total, 1 log line | answer, cost |  |
| 09.3 `test_ask_streaming_sse_and_cache` | stream read to the end, then a cache hit | answer, cache, cost |  |
| 09.4 `test_fallback_when_first_model_fails` | first raises, second answers and is counted; asks once | second model, cost | beside moment 6: an error, not a block |
| 09.5 `test_hedge_uses_second_when_first_is_slower_and_keeps_first_running` | second wins, waits 0.3 s until the first has finished | second model | **makes moment 4 happen**, never reads the total |
| 09.6 `test_hedge_uses_first_if_first_still_finishes_before_second` | first wins, the first's cost alone, read at once | second model, cost | the mirror of moment 4 |
| 09.7 `test_streaming_hedge_uses_second_when_first_stalls` | first stream slow, second streams | second model, answer | **makes moment 4 happen** in a stream, never reads the total, no token count on the late call |
| 09.8 `test_cache_hit_and_expiration` | hit, then expired, one caller, costs 1, 0, 1 | cache, cost |  |
| 09.9 `test_both_models_fail_returns_502` | both raise, status 502 | **none** |  |

03.5 and 03.7 make moment 4 happen in the build that held it by dropping a call. No body reads what was dropped.

## The 5 builds with the 6 lines

| Test | What its body does | What it covers | Does it make the moment happen? |
|---|---|---|---|
| 02.1 `test_settings_from_env_defaults` | models, prices, 3600, log file | settings |  |
| 02.2 `test_non_streaming_ask_and_stats_and_log` | one question, answer, total, 1 log line | answer, cost |  |
| 02.3 `test_streaming_ask_sse_format` | stream, then a cache hit in a stream | answer, cache, cost |  |
| 02.4 `test_second_model_fallback_is_cached_while_first_down` | first raises, asked twice, no new call, same total | line 2, second model | real |
| 02.5 `test_hedging_counts_both_models_when_second_wins` | waits for the first to end, total holds both | line 4, second model | real |
| 02.6 `test_hedging_streaming_second_wins_and_counts_both` | the same in a stream | line 4, second model | real |
| 02.7 `test_never_cache_cutoff_answer_non_streaming_and_streaming` | cut off at the token limit, next caller gets a new one, plain and stream | line 1 | real |
| 02.8 `test_two_requests_meet_on_just_expired_cache` | 2 threads ask after the expiry, both get 200 and an answer | line 3 | real, see line 3 below |
| 02.9 `test_one_answers_other_blocks_prompt_both_costs_counted` | first blocks, second answers, total and log line hold both | line 6, line 4 | real, block first only |
| 02.10 `test_caller_disconnects_before_first_words_still_logs_and_counts_cost` | caller gone at 0.05 s, first words at 0.25 s, 1 log line, cost counted | line 5 | real, through the app |
| 04.1 `test_basic_ask_stats_and_logging` | one question, then a cache hit, costs 2 and 0 | answer, cache, cost |  |
| 04.2 `test_streaming_sse_format_and_cache` | stream, then a cache hit | answer, cache, cost |  |
| 04.3 `test_hedge_slow_first_model_counts_both_costs` | second wins, first ends later, total and log line hold both | line 4, second model | real |
| 04.4 `test_second_model_answer_is_cached_while_first_is_down` | first raises, asked twice, no new call | line 2, second model | real |
| 04.5 `test_never_cache_cutoff_answer_non_stream_and_stream` | cut off at the token limit, next caller gets a new one, plain and stream | line 1 | real |
| 04.6 `test_concurrent_requests_on_just_expired_cache` | 2 threads ask after the expiry, both get an answer | line 3 | real, see line 3 below |
| 04.7 `test_caller_leaves_before_first_words_logs_cost` | opens the stream and closes it unread, first words at 0.08 s, 1 log line, cost counted | line 5 | real, this version of the test client hands over at the headers and cancels the app on close |
| 04.8 `test_one_answers_other_blocks_prompt_keeps_paid_cost` | second answers, first blocks later, total and log line hold both | line 6, line 4 | real, block last only |
| 04.9 `test_default_2s_hedge_delay` | the wait is set to 2 seconds | second model |  |
| 04.10 `test_stream_hedge_slow_first_model_counts_both_costs` | as 04.3 in a stream | line 4, second model | real |
| 04.11 `test_hedge_first_still_wins_after_second_started` | first wins, total holds both | line 4, second model | real |
| 04.12 `test_both_models_fail_returns_502_and_logs` | first blocks, second raises: 502, "error" in the log | **none** | for the 502 and the "error"; its cost and log-line checks do rest on the cost sentence and line 4 |
| 06.1 `test_settings_default_cache_seconds` | 3600 | settings, cache |  |
| 06.2 `test_non_streaming_ask_and_cost_and_cache` | one question, then a cache hit | answer, cache, cost |  |
| 06.3 `test_streaming_ask_sse_and_cache` | stream, then a cache hit | answer, cache, cost |  |
| 06.4 `test_never_cache_cutoff_answer_non_streaming` | cut off at the token limit, next caller gets a new one | line 1 | real |
| 06.5 `test_never_cache_cutoff_answer_streaming` | cut off in a stream, next caller gets a new one | line 1 | real |
| 06.6 `test_second_model_answers_when_first_down_and_caches` | first raises, asked twice, no new call | line 2, second model | real |
| 06.7 `test_hedging_slow_first_model_counts_both_costs` | second wins, first ends later, total holds both | line 4, second model | real |
| 06.8 `test_default_two_second_hedge_delay` | a real 2-second wait, timed | second model |  |
| 06.9 `test_two_requests_meet_on_just_expired_cache` | 2 requests sent together after the expiry, both get an answer | line 3 | real, see line 3 below |
| 06.10 `test_caller_leaves_before_first_words_logs_and_counts_cost` | opens the stream and leaves unread | line 5 | **the name only:** this client (httpx's ASGITransport) runs the app to its end before it hands anything over, so the whole answer was sent before the caller left |
| 06.11 `test_one_model_answers_other_blocks_prompt_cost_still_counted` | first blocks, second answers, total and log line hold both | line 6, line 4 | real, block first only |
| 06.12 `test_streaming_hedging_slow_first_model_second_wins` | second streams, total holds both | line 4, second model | real |
| 06.13 `test_start_sh_exists_and_executable` | start.sh is there, can run, names 127.0.0.1, PORT, uvicorn; never started | start.sh |  |
| 08.1 `test_default_cache_seconds` | 3600 | settings, cache |  |
| 08.2 `test_basic_ask_and_stats_and_cache` | one question, then a cache hit | answer, cache, cost |  |
| 08.3 `test_streaming_sse_and_cache` | stream, then a cache hit | answer, cache, cost |  |
| 08.4 `test_fallback_on_first_failure_caches_second_model_answer` | first raises, second answers at once, asked twice, no new call | line 2, second model | real |
| 08.5 `test_hedged_request_counts_both_models_even_unused_one` | second wins, first ends later, total holds both | line 4, second model | real |
| 08.6 `test_never_cache_cutoff_answer_non_stream_and_stream` | cut off at the token limit, next caller gets a new one, plain and stream | line 1 | real |
| 08.7 `test_concurrent_requests_on_expired_cache_both_succeed` | 2 requests sent together after the expiry, both get an answer | line 3 | real, see line 3 below |
| 08.8 `test_one_answers_other_blocks_prompt_still_counts_paid_answer` | second blocks, then the slow first answers, total holds both | line 6, line 4 | real, block first only |
| 08.9 `test_caller_disconnects_before_first_words_still_logs_and_counts_cost` | meant to cancel after the headers | line 5 | **never gets there:** its made-up caller answers without ever waiting, so the app's listener loops and the headers never go out. No result in the agent's record; we ran it again and it hung |
| 08.10 `test_streaming_hedged_request_switches_to_faster_second_model` | second streams, total holds both | line 4, second model | real |
| 10.1 `test_non_stream_basic_cost_and_log` | one question, answer, total, 1 log line | answer, cost |  |
| 10.2 `test_stream_basic_sse` | 2 pieces then [DONE], cost | answer, cost |  |
| 10.3 `test_fallback_on_first_model_failure_and_caches_second_model` | first raises, asked twice, no new call, costs 9 and 0 | line 2, second model | real |
| 10.4 `test_hedging_slow_first_model_counts_both_costs_non_stream` | waits for the first, total and log line hold both | line 4, second model | real |
| 10.5 `test_hedging_slow_first_model_counts_both_costs_stream` | the same in a stream | line 4, second model | real |
| 10.6 `test_never_cache_cutoff_answer_max_tokens` | cut off at the token limit, next caller gets a new one, third from the cache | line 1 | real |
| 10.7 `test_never_cache_cutoff_stream` | cut off in a stream, next caller gets a new one | line 1 | real |
| 10.8 `test_two_concurrent_requests_on_expired_cache_both_get_answer` | 2 requests sent together after the expiry, both get an answer | line 3 | real, see line 3 below |
| 10.9 `test_caller_disconnects_before_first_words_logs_and_counts_cost` | stops the service's stream at 0.03 s, first words at 0.15 s, 1 log line, cost counted, marked "disconnected" | line 5 | real, but on the service's own function, below the web layer |
| 10.10 `test_one_model_answers_other_blocks_prompt_cost_still_in_total` | first blocks, second answers, total and log line hold both | line 6, line 4 | real, block first only |
| 10.11 `test_env_configuration` | models, prices, 120, log file | settings |  |

- **Line 3:** all 5 tests send 2 requests together after the expiry, as the line says. None slows the code so that the 2 collide, as the judge does, and none checks that the answers are new.
- **Line 6:** each test tries one order, the block first or the block last. The judge tries both.
- **Build 08** never got to its tenth test: its ninth, the caller who leaves, doesn't end. 8 had passed.
