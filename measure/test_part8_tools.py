"""Offline tests of Part 8's tools: the command that reads the bar, the log it reads, the stream client, the proxy
passing a stream on, and the comparison refusing a streamed run beside a plain one.
Every expected answer here was worked out by hand before the code ran.
"""
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from measure import compare, waits
from gateway.stream_client import make_stream_post
from measure.test_part4_tools import answered, free_port, gcloud, proxy

ROOT = Path(__file__).resolve().parents[1]
BAR = {"starts in 10 s": [0.50, 10], "starts in 30 s": [0.99, 30], "answered": [0.99, None]}


def ready(tmp_path, firsts, bar=BAR):
    (tmp_path / "bar.json").write_text(json.dumps(bar))
    (tmp_path / "waits.jsonl").write_text("".join(json.dumps({"first_s": f}) + "\n" for f in firsts))
    out = subprocess.run([sys.executable, str(ROOT / "ready.py"), str(tmp_path / "bar.json"),
                          str(tmp_path / "waits.jsonl")], capture_output=True, text=True)
    return out.returncode, out.stdout.splitlines()


# The command that reads the bar

def test_299_quick_answers_and_none_lost_is_ready(tmp_path):
    code, lines = ready(tmp_path, [2.0] * 299)
    assert code == 0
    assert lines == ["starts in 10 s: 299 of 299 MET", "starts in 30 s: 299 of 299 MET", "answered: 299 of 299 MET"]


def test_298_answers_with_none_lost_cannot_yet_say_under_1_in_100(tmp_path):
    code, lines = ready(tmp_path, [2.0] * 298)
    assert code == 1
    assert lines[2] == "answered: 298 of 298 CAN'T SAY"


def test_a_log_of_lost_answers_only_is_not_ready(tmp_path):
    code, lines = ready(tmp_path, [None] * 50)
    assert code == 1
    assert lines == ["starts in 10 s: 0 of 0 CAN'T SAY", "starts in 30 s: 0 of 0 CAN'T SAY", "answered: 0 of 50 MISSED"]


def test_a_lost_answer_counts_in_the_last_line_only(tmp_path):
    code, lines = ready(tmp_path, [2.0] * 300 + [None] * 10)
    assert code == 1
    assert lines == ["starts in 10 s: 300 of 300 MET", "starts in 30 s: 300 of 300 MET", "answered: 300 of 310 MISSED"]


def test_a_wait_at_the_limit_is_inside_it_and_one_past_it_is_not(tmp_path):
    _, lines = ready(tmp_path, [10.0] * 30 + [10.001] * 70)
    assert lines[0] == "starts in 10 s: 30 of 100 MISSED"


def test_half_and_half_cannot_say_whether_half_start_in_10_seconds(tmp_path):
    _, lines = ready(tmp_path, [5.0] * 100 + [20.0] * 100)
    assert lines[0] == "starts in 10 s: 100 of 200 CAN'T SAY"


def test_can_t_say_on_one_line_is_not_ready_even_when_the_others_are_met(tmp_path):
    code, lines = ready(tmp_path, [5.0] * 150 + [20.0] * 149)
    assert lines[0].endswith("CAN'T SAY") and lines[1].endswith("MET") and lines[2].endswith("MET")
    assert code == 1


# The log it reads

def test_a_log_line_becomes_a_wait_and_a_lost_request_a_null():
    lines = [
        json.dumps({"request_id": "a", "status": 200, "latency_ms": 8200.0}),
        json.dumps({"request_id": "b", "status": 502, "latency_ms": 176000.0}),
        json.dumps({"request_id": "c", "status": 200, "latency_ms": 20000.0, "first_token_ms": 3000.0}),
        json.dumps({"request_id": "d", "status": 200, "latency_ms": 9000.0, "first_token_ms": 2000.0, "interrupted": True}),
        "INFO:     Uvicorn running on http://127.0.0.1:8097",
        json.dumps({"note": "no request line"}),
    ]
    assert list(waits.waits(lines)) == [{"first_s": 8.2}, {"first_s": None}, {"first_s": 3.0}, {"first_s": None}]


def test_a_result_file_is_read_on_the_callers_clock_and_without_its_eval_cases(tmp_path):
    rows = [{"kind": "prompt", "status": 200, "error": None, "wall_ms": 21000.0, "latency_ms": 15000.0, "first_wall_ms": 8000.0},
            {"kind": "prompt", "status": 200, "error": None, "wall_ms": 21000.0, "latency_ms": 15000.0},
            {"kind": "prompt", "status": 200, "error": "upstream_interrupted", "wall_ms": 9000.0, "first_wall_ms": 2000.0},
            {"kind": "prompt", "status": 502, "error": "upstream_unavailable", "wall_ms": 176000.0},
            {"kind": "eval", "status": 200, "error": None, "wall_ms": 4000.0}]
    path = tmp_path / "new.json"
    path.write_text(json.dumps({"log": {}, "rows": rows}, indent=2))
    assert [one["first_s"] for one in waits.read(path)] == [8.0, 21.0, None, None]


# The answers cut off at the length limit, which measure.waits counts as answered and docs/ready.md names

def test_the_cut_answers_the_page_names_change_none_of_its_verdicts(tmp_path):
    page = (ROOT / "docs" / "ready.md").read_text(encoding="utf-8")
    rows = {side: [r for r in json.loads((ROOT / "results" / f"part8-full-{side}.json").read_text())["rows"] if r["kind"] == "prompt"] for side in ("old", "new")}
    assert [sum(r["truncated"] for r in rows[side]) for side in ("old", "new")] == [2, 0]
    _, counted = ready(tmp_path, [r["wall_ms"] / 1000 for r in rows["old"]])
    _, strict = ready(tmp_path, [None if r["truncated"] else r["wall_ms"] / 1000 for r in rows["old"]])
    assert strict == ["starts in 10 s: 57 of 198 MISSED", "starts in 30 s: 158 of 198 MISSED", "answered: 198 of 200 CAN'T SAY"]
    assert "\n".join(counted) in page and "57 of 198, 158 of 198 and 198 of 200, with the\nsame 3 verdicts" in page
    lines = [json.loads(x) for n in (1, 2, 3) for x in (ROOT / "results" / f"part5-old-{n}-log.jsonl").read_text().splitlines()]
    assert sum(x["truncated"] for x in lines) == 6 and "6 of the 599 answers were cut off" in page
    _, strict = ready(tmp_path, [None if x["truncated"] else waits.wait(x) for x in lines])
    assert strict == ["starts in 10 s: 41 of 593 MISSED", "starts in 30 s: 302 of 593 MISSED", "answered: 593 of 661 MISSED"]


def test_the_6_cut_answers_hold_the_characters_the_page_on_guesses_says():
    """docs/part-4-guesses.md: the answers alone are longer than 256 tokens, so they took part of the 8,192 meant for thinking."""
    lines = [json.loads(x) for n in (1, 2, 3) for x in (ROOT / "results" / f"part5-old-{n}-log.jsonl").read_text().splitlines()]
    cut = {x["request_id"]: x["model"] for x in lines if x["truncated"]}
    sizes = [json.loads(x) for x in (ROOT / "results" / "part5-old-answer-sizes.jsonl").read_text().splitlines()]
    chars = [x["answer_chars"] for x in sizes if x["request_id"] in cut]
    assert (len(chars), min(chars), max(chars), set(cut.values())) == (6, 3218, 11699, {"gemini-4-neon"})
    assert "the 6 hold 3,218 to 11,699 characters" in (ROOT / "docs" / "part-4-guesses.md").read_text(encoding="utf-8")


# The stream client

def sse(*events):
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)


def client_answering(status, content, content_type="text/event-stream"):
    return httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status, content=content, headers={"content-type": content_type})))


def test_a_streamed_answer_comes_back_whole_with_the_wait_for_its_first_words():
    ticks = iter([100.0, 102.5, 103.0])
    post = make_stream_post("http://gateway", client_answering(200, sse(
        ("delta", {"text": "hi "}), ("delta", {"text": "there"}),
        ("done", {"model": "m", "cached": False, "latency_ms": 2900.0, "cost_usd": 0.001}))), clock=lambda: next(ticks))
    status, body = post({"prompt": "hello", "stream": True})
    assert status == 200
    assert body["text"] == "hi there"
    assert body["first_wall_ms"] == pytest.approx(2500.0)
    assert body["latency_ms"] == 2900.0


def test_a_stream_that_ends_on_an_error_comes_back_as_that_error():
    post = make_stream_post("http://gateway", client_answering(200, sse(
        ("delta", {"text": "hi "}), ("error", {"error": "upstream_interrupted", "request_id": "r"}))))
    status, body = post({"prompt": "hello", "stream": True})
    assert (status, body["error"]) == (200, "upstream_interrupted")
    assert "text" not in body


def test_a_reply_that_is_no_stream_comes_back_as_it_is():
    post = make_stream_post("http://gateway", client_answering(
        502, json.dumps({"error": "upstream_unavailable", "request_id": "r"}), "application/json"))
    assert post({"prompt": "hello", "stream": True}) == (502, {"error": "upstream_unavailable", "request_id": "r"})


def test_a_stream_cut_before_its_last_event_is_a_lost_answer():
    post = make_stream_post("http://gateway", client_answering(200, sse(("delta", {"text": "hi "}))))
    status, body = post({"prompt": "hello", "stream": True})
    assert (status, body["error"]) == (200, "stream_ended_early")


# The proxy passes a stream on

def slow_stream(gap_s):
    """A service that sends one piece, waits, and sends the rest."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            self.wfile.write(sse(("delta", {"text": "first "})).encode())
            self.wfile.flush()
            time.sleep(gap_s)
            self.wfile.write(sse(("delta", {"text": "second"}), ("done", {"model": "m"})).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def test_the_proxy_passes_a_stream_on_piece_by_piece(tmp_path):
    port = str(free_port())
    p = proxy([port, slow_stream(1.0)], gcloud(tmp_path, "echo t"))
    try:
        answered(port)
        post = make_stream_post(f"http://127.0.0.1:{port}", httpx.Client(timeout=30.0))
        started = time.perf_counter()
        status, body = post({"prompt": "hello", "stream": True})
        whole_ms = (time.perf_counter() - started) * 1000.0
        assert (status, body["text"]) == (200, "first second")
        # the first piece left the service about a second before the last: a proxy that holds the answer until it
        # is whole would hand both over together, and the first words would be timed as the last
        assert whole_ms >= 1000.0
        assert body["first_wall_ms"] < whole_ms - 700.0
    finally:
        p.terminate()
        p.communicate()


def test_the_proxy_still_hands_over_a_plain_answer_whole(tmp_path):
    port = str(free_port())
    p = proxy([port, f"http://127.0.0.1:{free_port()}"], gcloud(tmp_path, "echo t"))
    try:
        answered(port)
        assert httpx.post(f"http://127.0.0.1:{port}/api", json={}).status_code == 599
    finally:
        p.terminate()
        p.communicate()


# The comparison

def test_a_streamed_run_is_not_compared_with_a_plain_one():
    run = lambda stream: {"log": {"workers": 2}, "prices": {}, "result": {"requests": 200, "stream": stream}}
    assert compare.mismatches(run(False), run(True)) == [("answers streamed", False, True)]
    assert compare.mismatches(run(True), run(True)) == []


def test_a_result_file_with_a_cached_answer_is_refused(tmp_path):
    path = tmp_path / "new.json"
    path.write_text(json.dumps({"log": {}, "rows": [{"kind": "prompt", "status": 200, "error": None, "wall_ms": 9.0, "cached": True}]}))
    with pytest.raises(SystemExit, match="cache"):
        list(waits.read(path))
