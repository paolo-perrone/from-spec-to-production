"""Offline tests for the replay of examples/second-call-at-81-seconds.patch: made-up lines whose answer is known, then
the 661 logged requests against the numbers the replay prints. No gateway, no model call."""
import re
from pathlib import Path

import pytest

from measure import second_call_replay as replay

ROOT = Path(__file__).resolve().parent.parent
FAST, STRONG = "fast", "strong"


def line(total_s, model, *reasons, cost=0.0):
    return {"latency_ms": total_s * 1000, "model": model, "cached": False, "cost_usd": cost, "status": 502 if len(reasons) == 2 else 200,
            "errors": [{"model": "m", "reason": reason} for reason in reasons]}


BOTH_RAN_OUT = line(176, STRONG, "ServerError 504", "ServerError 504")  # so a call that runs out of time takes 88 s


def test_the_patch_is_change_4_of_the_checkers_test_with_one_number_changed():
    changed = lambda path: [x for x in (ROOT / path).read_text(encoding="utf-8").splitlines() if re.match(r"[+-](?![+-]{2} )", x)]
    ours = changed("examples/second-call-at-81-seconds.patch")
    theirs = changed("checker-test/changes/4-part5-change-every-call-counted.diff")
    assert len(ours) == len(theirs)
    assert [(a, b) for a, b in zip(theirs, ours) if a != b] == [("+_HEDGE_TIMEOUT_FRACTION = 0.45", "+_HEDGE_TIMEOUT_FRACTION = 0.9")]
    assert 0.9 * replay.DEADLINE_S == pytest.approx(replay.WAIT_S)


def test_a_first_call_that_runs_out_of_time_gives_the_second_a_7_second_start():
    r = replay.replay([BOTH_RAN_OUT, line(118, STRONG, "ServerError 504")])
    assert r["first_s"] == 88 and r["gains"] == pytest.approx([7, 7]) and r["late"] == []


def test_a_request_never_ends_before_its_first_call():
    assert replay.moved(line(90, STRONG, "ServerError 504"), 88) == 88  # its second call took 2 s


def test_a_first_call_that_fails_early_changes_nothing():
    assert replay.moved(line(120, STRONG, "ClientError 429"), 10) == 120


def test_an_answer_after_81_seconds_waits_for_a_second_call_and_pays_for_it():
    logged_second = line(118, STRONG, "ServerError 504", cost=0.05)  # 30 s after the first call ended
    r = replay.replay([BOTH_RAN_OUT, logged_second, line(84, FAST, cost=0.02), line(80, FAST, cost=0.02)])
    assert len(r["late"]) == 1
    assert r["added"] == [(pytest.approx(81 + 30 - 84), pytest.approx(0.05))]


def test_the_661_logged_requests():
    rows = replay.read(replay.LOGS)
    r = replay.replay(rows)
    assert (len(rows), len(r["slow"]), len(r["timed_out"]), len(r["late"])) == (661, 95, 79, 7)
    assert sum(row["status"] == 200 for row in r["timed_out"]) == 40
    assert all(7.05 < gain < 7.15 for gain in r["gains"])
    assert (round(r["slow_before"]), round(r["slow_after"])) == (143, 137)
    assert round(100 * sum(usd for _, usd in r["added"]) / r["cost"], 1) == 1.5
    assert len(replay.replay(rows, 40.5)["late"]) == 180


def test_the_report_prints_the_range_of_each_assumption():
    text = replay.report(replay.read(replay.LOGS))
    assert "the 79 end 5.2 to 9.0 s sooner" in text and "those 39 fail sooner" in text
    assert all(f"\n  {n}. " in text for n in (1, 2, 3, 4))
