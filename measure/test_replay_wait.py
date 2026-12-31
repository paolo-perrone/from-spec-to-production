"""Offline tests of measure/replay_wait.py. Every expected answer was worked out by hand from the 10 requests of log()."""
import itertools
import json

import pytest

from measure import replay_wait

FAST, BIG = "small-model", "big-model"


IDS = itertools.count()


def line(status=200, model=FAST, seconds=10.0, cost=0.01, errors=(), fallback=False):
    return {"request_id": f"r{next(IDS)}", "status": status, "model": model, "latency_ms": seconds * 1000.0, "cost_usd": cost,
            "fallback": fallback, "errors": [{"model": m, "reason": why} for m, why in errors]}


def log():
    """10 requests whose replay can be worked out by hand."""
    return ([line(seconds=10.0) for _ in range(5)]                                                       # quick, small model
            + [line(seconds=50.0)]                                                         # slow, small model
            + [line(model=BIG, seconds=60.0, cost=0.10) for _ in range(2)]                               # the big model, asked first
            + [line(model=BIG, seconds=120.0, cost=0.10, fallback=True, errors=[(FAST, "ServerError 504")])]
            + [line(status=502, model=BIG, seconds=180.0, cost=0.0, fallback=True,
                    errors=[(FAST, "ServerError 504"), (BIG, "ServerError 504")])])


def test_a_wait_of_40_seconds_adds_a_call_beside_each_first_model_still_answering_then():
    one = replay_wait.replay(log(), 40.0)
    # still answering at 40 s: the slow small one (50) and the 2 big ones (60). The 2 whose first call ran out of
    # time had their second call in the old code already, so they add none.
    assert one["extra_calls"] == 3
    # the slow small one's extra call goes to the big model, whose one rescue cost 0.10. No small-model rescue is in
    # the log, so the 2 big ones' extra calls cost the average answer: (6 * 0.01 + 3 * 0.10) / 9 = 0.04.
    assert one["cost_more"] == pytest.approx((0.10 + 2 * 0.04) / 0.36)
    # the lost request's 2 calls took 180 s, so a call runs out at 90 s: the rescue at 120 s comes 50 s sooner
    assert (one["p99_old_s"], one["p99_new_s"]) == (120.0, 70.0)


def test_a_wait_of_70_seconds_adds_no_call_and_still_brings_the_rescue_sooner():
    one = replay_wait.replay(log(), 70.0)
    assert (one["extra_calls"], one["cost_more"]) == (0, 0.0)
    assert (one["p99_old_s"], one["p99_new_s"]) == (120.0, 100.0)


def test_a_wait_past_the_deadline_changes_nothing():
    one = replay_wait.replay(log(), 95.0)
    assert (one["extra_calls"], one["cost_more"], one["p99_cut"]) == (0, 0.0, 0.0)


def test_the_logs_say_when_a_call_runs_out_of_time_before_the_setting_does():
    rows = log()
    rows[-1]["latency_ms"] = 160_000.0  # both calls ran out in 160 s: 80 s each, not the 90 of the setting
    assert replay_wait.replay(rows, 40.0)["p99_new_s"] == 80.0
    assert replay_wait.replay(rows[:-1], 40.0)["p99_new_s"] == 70.0


def test_a_first_call_that_was_turned_away_adds_no_call_and_keeps_its_time():
    rows = [line(seconds=10.0) for _ in range(9)] + [line(model=BIG, seconds=60.0, cost=0.10, fallback=True,
                                            errors=[(FAST, "ClientError 429")])]
    one = replay_wait.replay(rows, 40.0)
    assert one["extra_calls"] == 0
    assert one["p99_new_s"] == one["p99_old_s"] == 60.0


def test_a_lost_request_stays_lost():
    one = replay_wait.replay(log(), 40.0)
    assert (one["requests"], one["answered"], one["extra_calls_per_200"]) == (10, 9, 60.0)


def test_the_slowest_1_percent_is_the_2nd_slowest_of_200_and_not_the_10th():
    rows = [line(seconds=float(s)) for s in range(1, 201)]
    assert replay_wait.replay(rows, 500.0)["p99_old_s"] == 198.0


def test_the_first_call_ends_at_half_the_shortest_double_timeout():
    twice = lambda s: line(status=502, seconds=s, cost=0.0, errors=[(FAST, "ServerError 504"), (BIG, "ServerError 504")])
    rows = [line(model=BIG, seconds=120.0, cost=0.10, errors=[(FAST, "ServerError 504")]), twice(178.0), twice(160.0)]
    assert replay_wait.replay(rows, 40.0)["p99_new_s"] == 80.0  # 120 - (80 - 40)


def test_the_command_prints_the_cost_to_one_decimal_and_says_about(tmp_path, capsys):
    path = tmp_path / "log.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in log()))
    replay_wait.main([str(path), "--wait", "40"])
    said = capsys.readouterr().out
    assert "10 requests, 9 answered. Worked out from logs, not measured." in said
    assert "+50.0%" in said  # (0.10 + 2 * 0.04) / 0.36
    assert "120.0 s to 70.0 s, about 42% sooner" in said and "at least" not in said


def test_a_log_given_twice_is_refused(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in log()))
    with pytest.raises(SystemExit, match="twice"):
        replay_wait.main([str(path), str(path), "--wait", "40"])
