"""The gateway's own log lines of Part 4, copied from Cloud Run, against the numbers the issue prints. No line holds a prompt."""
import json
import math
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"


def lines(name):
    return [json.loads(x) for x in (RESULTS / name).read_text(encoding="utf-8").splitlines()]


def nearest_rank(values, percent):
    return sorted(values)[math.ceil(percent / 100 * len(values)) - 1]


def test_the_baselines_numbers_come_out_of_its_log_again():
    recorded = json.loads((RESULTS / "bench-baseline-1.json").read_text(encoding="utf-8"))["result"]
    log = lines("bench-baseline-1-log.jsonl")
    prompts, evals = log[:-20], log[-20:]  # the 20 eval cases ran last; 1 of the 200 prompts never reached Cloud Run
    answered = [x for x in prompts if x["status"] == 200]
    failed = [x for x in prompts if x["status"] != 200]
    assert (len(prompts), len(answered), len(failed) + 1) == (199, 177, recorded["errors"])
    assert nearest_rank([x["latency_ms"] for x in answered], 50) == recorded["p50_ms"]
    assert nearest_rank([x["latency_ms"] for x in answered], 99) == recorded["p99_ms"]
    assert math.isclose(sum(x["cost_usd"] for x in answered) / len(answered), recorded["cost_usd_per_request"])
    assert sum(len(x["errors"]) for x in failed) == 44 and sum(x["fallback"] for x in answered) == 24
    assert [x["status"] for x in evals].count(502) == 1  # the 20th case of 20 that got no answer


def test_the_first_screening_lost_588_of_1222_requests():
    log = lines("build1-screening-1-log.jsonl")
    assert len(log) == 1222 and sum(x["status"] == 502 for x in log) == 588


def test_no_log_line_holds_a_prompt_or_an_address():
    fields = {"time", "request_id", "status", "model", "fallback", "cached", "truncated", "latency_ms", "cost_usd", "errors"}
    for name in ("bench-baseline-1-log.jsonl", "build1-screening-1-log.jsonl"):
        for x in lines(name):
            assert set(x) == fields and all(set(e) == {"model", "reason"} and len(e["reason"]) < 40 for e in x["errors"])
