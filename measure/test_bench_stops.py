"""The benchmark stops, and says why, when its numbers would describe no service (Part 4)."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gateway import bench

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (ROOT / "bench" / "adapter_template.py").read_text()


def serve(answers):
    """A service that gives `answers` good replies and then drops every connection."""
    left = [answers]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            left[0] -= 1
            if left[0] < 0:
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            data = json.dumps({"answer": "Paris", "cost_usd": 0.1}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def run(tmp_path, url, adapter=TEMPLATE):
    (tmp_path / "a.py").write_text(adapter)
    (tmp_path / "p.jsonl").write_text("".join(json.dumps({"prompt": f"question {n}"}) + "\n" for n in range(30)))
    (tmp_path / "e.jsonl").write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    bench.main(["--url", url, "--adapter", str(tmp_path / "a.py"), "--prompts", str(tmp_path / "p.jsonl"), "--evals",
                str(tmp_path / "e.jsonl"), "--workers", "3", "--out", str(tmp_path / "out.json")], env={})


def test_a_url_nothing_answers_at_is_refused_before_any_prompt(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, "http://127.0.0.1:9")
    assert stop.value.code == 2 and "nothing answers at" in capsys.readouterr().err


def test_a_lost_connection_stops_the_run_and_keeps_the_replies(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, serve(12))
    assert stop.value.code == 1 and "never reached the service" in capsys.readouterr().err
    kept = [json.loads(x) for x in (tmp_path / "out.json.partial.jsonl").read_text().splitlines()]
    assert sum(x["status"] == 200 for x in kept) == 12 and not (tmp_path / "out.json").exists()


def test_an_adapter_that_reads_the_wrong_key_stops_and_names_it(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, serve(99), TEMPLATE.replace('reply["answer"]', 'reply["text"]'))
    err = capsys.readouterr().err
    assert stop.value.code == 1 and "KeyError: 'text'" in err and '"answer": "Paris"' in err


def test_a_whole_run_leaves_only_its_result(tmp_path):
    run(tmp_path, serve(99))
    assert json.loads((tmp_path / "out.json").read_text())["result"]["errors"] == 0
    assert not (tmp_path / "out.json.partial.jsonl").exists()


@pytest.mark.parametrize("row, streak, stops", [
    ((502, {"error": "upstream_unavailable"}), 10, True), ((502, {"error": "upstream_unavailable"}), 9, False),
    ((200, {"error": "upstream_interrupted"}), 10, True), ((504, {}), 10, True),
    ((429, {}), 10, True), ((429, {}), 9, False), ((422, {}), 10, True), ((307, {}), 10, True),
    ((400, {"error": "status 400: bad request"}), 10, True),
    ((400, {"error": "blocked"}), 12, False), ((200, {"text": "hi"}), 12, False)])
def test_10_requests_in_a_row_with_no_answer_stop_the_run(tmp_path, row, streak, stops):
    replies = iter([(200, {"text": "hi"})] + [row] * streak)
    post = bench._guarded(lambda body: next(replies), tmp_path / "partial.jsonl", 220)
    if stops:
        with pytest.raises(bench.Stopped, match="got no answer"):
            for _ in range(streak + 1):
                post({"prompt": "q"})
    else:
        for _ in range(streak + 1):
            post({"prompt": "q"})


def test_an_answer_between_2_failures_starts_the_count_again(tmp_path):
    replies = iter(([(502, {})] * 9 + [(200, {"text": "hi"})]) * 3)
    post = bench._guarded(lambda body: next(replies), tmp_path / "partial.jsonl", 220)
    for _ in range(30):
        post({"prompt": "q"})


def test_no_cached_stops_at_the_first_answer_from_the_cache_and_without_it_the_run_goes_on(tmp_path):
    cached = lambda body: (200, {"text": "hi", "cached": True, "cost_usd": 0.0})
    with pytest.raises(bench.Stopped, match="cache"):
        bench._guarded(cached, tmp_path / "a.jsonl", 220, no_cached=True)({"prompt": "q"})
    assert bench._guarded(cached, tmp_path / "b.jsonl", 220)({"prompt": "q"})[0] == 200


def test_the_command_takes_no_cached(tmp_path, capsys):
    (tmp_path / "p.jsonl").write_text('{"prompt": "one"}\n{"prompt": "two"}\n')
    (tmp_path / "e.jsonl").write_text('{"prompt": "2 + 2?", "must_contain": "4"}\n')
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)

        def do_POST(self):
            asked.append(self.rfile.read(int(self.headers["content-length"])))
            data = json.dumps({"text": "4", "cached": True, "cost_usd": 0.0, "latency_ms": 1.0, "model": "m"}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.raises(SystemExit) as stop:
        bench.main(["--url", f"http://127.0.0.1:{server.server_address[1]}", "--no-cached", "--prompts", str(tmp_path / "p.jsonl"),
                    "--evals", str(tmp_path / "e.jsonl"), "--out", str(tmp_path / "out.json"), "--fast-price-in", "1",
                    "--fast-price-out", "1", "--strong-price-in", "1", "--strong-price-out", "1"], env={})
    assert stop.value.code == 1 and len(asked) == 1 and "cache" in capsys.readouterr().err
    assert not (tmp_path / "out.json").exists()
