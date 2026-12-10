"""Offline tests for the benchmark's command line: no gateway, no model call."""
import json
from pathlib import Path

import pytest

from gateway import bench

ROOT = Path(__file__).resolve().parent.parent
PRICES = ["--fast-price-in", "1.5", "--fast-price-out", "7.5", "--strong-price-in", "3", "--strong-price-out", "15"]


def test_the_summary_of_the_baseline_file_is_the_2_lines_the_readme_prints():
    result = json.loads((ROOT / "results" / "bench-baseline-1.json").read_text())["result"]
    assert bench.summary_lines(result, 20) == [
        "requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s",
        "cost per request $0.0300   eval pass rate 0.95 (19 of 20)",
    ]
    assert "\n".join(bench.summary_lines(result, 20)) in (ROOT / "README.md").read_text()


def test_an_existing_result_is_never_overwritten_and_no_request_is_sent(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(bench, "_make_post", lambda url, client: lambda body: sent.append(body))
    out = tmp_path / "bench-baseline-1.json"
    out.write_text("kept")
    with pytest.raises(SystemExit) as stop:
        bench.main(["--url", "http://127.0.0.1:9", "--out", str(out)] + PRICES, env={})
    assert stop.value.code == 2 and out.read_text() == "kept" and sent == []


def test_a_run_records_its_commit_and_python_and_ends_on_the_summary(tmp_path, monkeypatch, capsys):
    def post(body):
        return 200, {"latency_ms": 1000.0, "cost_usd": 0.01, "cached": False, "text": "paris"}
    monkeypatch.setattr(bench, "_make_post", lambda url, client: post)
    prompts = tmp_path / "p.jsonl"
    prompts.write_text('{"prompt": "a"}\n{"prompt": "b"}\n')
    cases = tmp_path / "c.jsonl"
    cases.write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    out = tmp_path / "r.json"
    bench.main(["--url", "http://x", "--out", str(out), "--prompts", str(prompts), "--evals", str(cases)] + PRICES,
               env={})
    log = json.loads(out.read_text())["log"]
    assert log["commit"] and log["python"]
    printed = capsys.readouterr().out.splitlines()
    assert printed[-2:] == ["requests 2   errors 0   p50 1.0 s   p99 1.0 s   uncached p99 1.0 s",
                            "cost per request $0.0100   eval pass rate 1.00 (1 of 1)"]
