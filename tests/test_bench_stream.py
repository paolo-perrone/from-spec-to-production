"""Part 8: the benchmark on streamed answers, timed on the caller's clock (SPEC.md, sections 9 and 16)."""
import pytest


def answered(first_wall_ms, latency_ms=20000.0):
    return 200, {"latency_ms": latency_ms, "first_wall_ms": first_wall_ms, "cost_usd": 0.001, "cached": False,
                 "text": "x"}


def test_a_stream_run_asks_for_a_stream_and_reports_first_words_on_the_callers_clock():
    import threading

    from gateway.bench import run

    together = threading.Barrier(3)  # opens once 3 requests are out at the same time: a stream run keeps to `workers` too
    waits = {"p1": 2000.0, "p2": 3000.0, "p3": 9000.0}
    sent = []

    def post(body):
        sent.append(body)
        together.wait(5)
        return answered(waits[body["prompt"]])

    result = run(post, ["p1", "p2", "p3"], [], workers=3, stream=True)
    assert all(body["stream"] is True for body in sent)
    assert result["stream"] is True
    assert result["p50_first_ms"] == pytest.approx(3000.0)
    assert result["p99_first_ms"] == pytest.approx(9000.0)


def test_a_plain_run_reports_no_first_words():
    from gateway.bench import run

    result = run(lambda body: (200, {"latency_ms": 100.0, "cost_usd": 0.001, "cached": False, "text": "x"}),
                 ["p1"], [])
    assert result["stream"] is False
    assert result["p50_first_ms"] is None
    assert result["p99_first_ms"] is None


def test_a_stream_that_ends_on_an_error_counts_as_a_lost_answer():
    from gateway.bench import run

    sent = []

    def post(body):
        sent.append(body["prompt"])
        if body["prompt"] == "cut":
            return 200, {"error": "upstream_interrupted", "first_wall_ms": 90000.0}
        return answered(2000.0)

    result = run(post, ["p1", "cut", "p2", "p3"], [], stream=True)
    assert result["errors"] == 1
    assert result["error_rate"] == pytest.approx(0.25)
    assert result["p99_first_ms"] == pytest.approx(2000.0)  # the first words of a lost answer are in no figure
    assert sent == ["p1", "cut", "p2", "p3"]  # nothing is asked twice: the lost call would be in no count


def test_the_command_with_stream_keeps_each_wait_for_the_first_words(tmp_path):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from gateway import bench

    asked = []

    class Gateway(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            asked.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            streamed = asked[-1].get("stream")
            done = {"model": "m", "cached": False, "fallback": False, "truncated": False, "latency_ms": 900.0,
                    "cost_usd": 0.001, "request_id": "r"}
            self.send_response(200)
            self.send_header("content-type", "text/event-stream" if streamed else "application/json")
            self.end_headers()
            self.wfile.write((f'event: delta\ndata: {{"text": "4"}}\n\nevent: done\ndata: {json.dumps(done)}\n\n'
                              if streamed else json.dumps({**done, "text": "4"})).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (tmp_path / "prompts.jsonl").write_text('{"prompt": "one"}\n{"prompt": "two"}\n')
    (tmp_path / "evals.jsonl").write_text('{"prompt": "2 + 2?", "must_contain": "4"}\n')
    bench.main(["--url", f"http://127.0.0.1:{server.server_address[1]}", "--out", str(tmp_path / "out.json"), "--stream",
                "--prompts", str(tmp_path / "prompts.jsonl"), "--evals", str(tmp_path / "evals.jsonl"),
                "--fast-price-in", "1", "--fast-price-out", "1", "--strong-price-in", "1", "--strong-price-out", "1"], env={})
    saved = json.loads((tmp_path / "out.json").read_text())
    assert [body["stream"] for body in asked] == [True, True, True]
    assert saved["result"]["stream"] is True
    assert saved["result"]["eval_pass_rate"] == pytest.approx(1.0)
    with pytest.raises(SystemExit):  # another service's stream is not this one's
        bench.main(["--url", f"http://127.0.0.1:{server.server_address[1]}", "--out", str(tmp_path / "other.json"), "--stream",
                    "--adapter", str(bench.ROOT / "bench" / "adapter_template.py"), "--prompts", str(tmp_path / "prompts.jsonl"),
                    "--evals", str(tmp_path / "evals.jsonl")], env={})
    assert len(asked) == 3
    waits = [row["first_wall_ms"] for row in saved["rows"] if row["kind"] == "prompt"]
    assert len(waits) == 2 and all(wait > 0 for wait in waits)
