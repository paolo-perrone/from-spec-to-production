"""Build 1: the benchmark summary (SPEC.md, section 9)."""
import pytest


def test_run_summarises_latency_errors_cost_and_evals():
    from gateway.bench import run

    replies = {
        "p1": (200, {"latency_ms": 100.0, "cost_usd": 0.001, "cached": False, "text": "x"}),
        "p2": (200, {"latency_ms": 100.0, "cost_usd": 0.003, "cached": False, "text": "x"}),
        "p3": (200, {"latency_ms": 900.0, "cost_usd": 0.0, "cached": True, "text": "x"}),
        "p4": (502, {"error": "upstream_unavailable"}),
        "What is the capital of France?": (200, {"latency_ms": 50.0, "cost_usd": 0.0, "cached": False, "text": "Paris"}),
    }
    sent = []

    def post(body):
        sent.append(body["prompt"])
        return replies[body["prompt"]]

    result = run(post, ["p1", "p2", "p3", "p4"], [{"prompt": "What is the capital of France?", "must_contain": "paris"}])
    assert result["requests"] == 4
    assert result["errors"] == 1
    assert result["error_rate"] == pytest.approx(0.25)
    assert result["p50_ms"] == pytest.approx(100.0)
    assert result["p99_ms"] == pytest.approx(900.0)
    assert result["cache_hit_rate"] == pytest.approx(1 / 3)
    assert result["cost_usd_per_request"] == pytest.approx(0.004 / 3)
    assert result["eval_pass_rate"] == pytest.approx(1.0)
    assert sent[:4] == ["p1", "p2", "p3", "p4"]


def test_the_uncached_p99_is_not_hidden_by_fast_cache_hits():
    from gateway.bench import run

    def post(body):
        if body["prompt"] == "slow":
            return 200, {"latency_ms": 1000.0, "cost_usd": 0.01, "cached": False, "text": "x"}
        return 200, {"latency_ms": 5.0, "cost_usd": 0.0, "cached": True, "text": "x"}

    result = run(post, ["slow"] + ["repeat"] * 99, [])
    assert result["p99_ms"] == pytest.approx(5.0)
    assert result["p99_ms_uncached"] == pytest.approx(1000.0)
