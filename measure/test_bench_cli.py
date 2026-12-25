"""Offline tests for the benchmark's command line: no gateway, no model call."""
import json
from pathlib import Path

import pytest

from gateway import bench

ROOT = Path(__file__).resolve().parent.parent
PRICES = ["--fast-price-in", "1.5", "--fast-price-out", "7.5", "--strong-price-in", "3", "--strong-price-out", "15"]


@pytest.fixture(autouse=True)
def a_service_that_is_there(monkeypatch):
    monkeypatch.setattr(bench, "_unreachable", lambda url: None)  # these tests replace the requests themselves


def test_the_summary_of_the_baseline_file_is_the_2_lines_the_baseline_page_prints():
    result = json.loads((ROOT / "results" / "bench-baseline-1.json").read_text())["result"]
    assert bench.summary_lines(result, 20) == [
        "requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s",
        "cost per request $0.0300   eval pass rate 0.95 (19 of 20)",
    ]
    assert "\n".join(bench.summary_lines(result, 20)) in (ROOT / "docs" / "baseline.md").read_text()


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
        text = "paris" if "France" in body["prompt"] else "3 words here" if body["prompt"] == "a" else "see ```x``` here"
        return 200, {"latency_ms": 1000.0, "cost_usd": 0.01, "cached": False, "text": text}
    monkeypatch.setattr(bench, "_make_post", lambda url, client: post)
    prompts = tmp_path / "p.jsonl"
    prompts.write_text('{"prompt": "a"}\n{"prompt": "b"}\n')
    cases = tmp_path / "c.jsonl"
    cases.write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    out = tmp_path / "r.json"
    bench.main(["--url", "http://x", "--out", str(out), "--prompts", str(prompts), "--evals", str(cases)] + PRICES,
               env={})
    data = json.loads(out.read_text())
    log = data["log"]
    assert log["python"]
    assert log["commit"] or not (ROOT / ".git").exists()  # a source archive has no commit to record
    assert data["result"]["typical_words"] == 3  # the median answer, in words
    assert data["result"]["with_code"] == 0.5  # 1 of the 2 answers shows code
    printed = capsys.readouterr().out.splitlines()
    assert printed[-2:] == ["requests 2   errors 0   p50 1.0 s   p99 1.0 s   uncached p99 1.0 s",
                            "cost per request $0.0100   eval pass rate 1.00 (1 of 1)"]


def test_a_run_names_the_repo_s_prompt_and_eval_files_from_the_repo_root(tmp_path, monkeypatch):
    # Recorded relative to the repo, a run made in a second clone or a worktree compares with the baseline by name.
    reply = (200, {"latency_ms": 1000.0, "cost_usd": 0.01, "cached": False, "text": "x"})
    monkeypatch.setattr(bench, "_make_post", lambda url, client: lambda body: reply)
    out = tmp_path / "r.json"
    bench.main(["--url", "http://x", "--out", str(out)] + PRICES, env={})
    log = json.loads(out.read_text())["log"]
    assert (log["prompts"], log["evals"]) == ("bench/prompts.jsonl", "evals/cases.jsonl")


def test_a_run_keeps_one_row_per_request_with_the_time_this_machine_waited(tmp_path, monkeypatch):
    def post(body):
        if body["prompt"] == "b":
            return 502, {"error": "upstream_unavailable", "request_id": "r-b"}
        return 200, {"latency_ms": 1000.0, "cost_usd": 0.01, "cached": False, "text": "paris", "model": "m",
                     "fallback": True, "truncated": False, "request_id": "r-" + body["prompt"][:1]}
    monkeypatch.setattr(bench, "_make_post", lambda url, client: post)
    prompts = tmp_path / "p.jsonl"
    prompts.write_text('{"prompt": "a"}\n{"prompt": "b"}\n')
    cases = tmp_path / "c.jsonl"
    cases.write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    out = tmp_path / "r.json"
    bench.main(["--url", "http://x", "--out", str(out), "--prompts", str(prompts), "--evals", str(cases),
                "--workers", "2"] + PRICES, env={})
    rows = json.loads(out.read_text())["rows"]
    assert [(r["kind"], r["index"], r["status"]) for r in rows] == [("prompt", 0, 200), ("prompt", 1, 502), ("eval", 0, 200)]
    assert rows[0]["model"] == "m" and rows[0]["fallback"] is True and rows[0]["latency_ms"] == 1000.0
    assert rows[1]["error"] == "upstream_unavailable" and rows[1]["request_id"] == "r-b"
    assert all(r["wall_ms"] >= 0 for r in rows) and rows[2]["text"] == "paris"
