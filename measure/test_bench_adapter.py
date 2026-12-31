"""The benchmark on a reader's own service, through the adapter template, against a made-up local service.

No gateway and no model call: the service below answers from a dict.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gateway import bench

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "bench" / "adapter_template.py"


class _Service(BaseHTTPRequestHandler):
    """POST /api/ask {"question", "max_tokens"} -> {"answer"}, the template's made-up shape."""
    replies = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path != "/api/ask" or body.get("max_tokens") != 256:
            status, reply = 400, {"error": "bad request"}
        else:
            status, reply = 200, self.replies.get(body["question"], {"answer": "an answer"})
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def service():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Service)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    _Service.replies = {}


def _files(tmp_path):
    prompts = tmp_path / "my_prompts.jsonl"
    prompts.write_text("".join(json.dumps({"prompt": f"q{i}"}) + "\n" for i in range(10)))
    cases = tmp_path / "my_cases.jsonl"
    cases.write_text(json.dumps({"prompt": "capital of France?", "must_contain": "paris"}) + "\n")
    return ["--prompts", str(prompts), "--evals", str(cases)]


def test_the_template_runs_on_a_service_that_reports_no_time_and_no_cost(tmp_path, service, capsys):
    _Service.replies = {"q3": {"answer": ""}, "capital of France?": {"answer": "Paris."}}
    out = tmp_path / "my-baseline-1.json"
    bench.main(["--adapter", str(TEMPLATE), "--url", service, "--workers", "3", "--out", str(out)]
               + _files(tmp_path), env={})
    data = json.loads(out.read_text())
    assert data["log"]["latency_from"] == "client" and data["log"]["adapter"] == str(TEMPLATE)
    assert data["prices"] == {}
    r = data["result"]
    assert (r["requests"], r["errors"]) == (10, 1)  # the empty answer counts as an error
    assert r["cost_usd_per_request"] is None and r["eval_pass_rate"] == 1.0 and r["p99_ms"] > 0
    assert capsys.readouterr().out.splitlines()[-1] == "cost per request not recorded   eval pass rate 1.00 (1 of 1)"


def test_a_service_that_reports_its_own_time_and_cost_is_read_as_the_gateway_is(tmp_path, service):
    _Service.replies = {f"q{i}": {"answer": "x", "latency_ms": 100.0 * (i + 1), "cost_usd": 0.002}
                        for i in range(10)}
    _Service.replies["capital of France?"] = {"answer": "Lyon", "latency_ms": 5.0, "cost_usd": 0.002}
    out = tmp_path / "r.json"
    bench.main(["--adapter", str(TEMPLATE), "--url", service, "--out", str(out)] + _files(tmp_path), env={})
    data = json.loads(out.read_text())
    assert data["log"]["latency_from"] == "service"
    r = data["result"]
    assert r["errors"] == 0 and r["p50_ms"] == 500.0 and r["p99_ms"] == 1000.0
    assert r["cost_usd_per_request"] == pytest.approx(0.002) and r["eval_pass_rate"] == 0.0


def test_without_an_adapter_the_gateway_still_needs_its_prices(tmp_path):
    with pytest.raises(SystemExit) as stop:
        bench.main(["--url", "http://127.0.0.1:9", "--out", str(tmp_path / "r.json")], env={})
    assert stop.value.code == 2


def test_an_adapter_with_no_answer_function_is_refused(tmp_path):
    broken = tmp_path / "broken.py"
    broken.write_text("def request_body(prompt, max_tokens):\n    return {}\n")
    with pytest.raises(SystemExit) as stop:
        bench.main(["--adapter", str(broken), "--url", "http://127.0.0.1:9", "--out", str(tmp_path / "r.json")],
                   env={})
    assert stop.value.code == 2


@pytest.mark.parametrize("reply", [{"answer": "  \n"}, {"answer": ""}, {"answer": None}])
def test_a_blank_answer_counts_as_an_error_as_an_empty_one_does(tmp_path, service, reply):
    _Service.replies = {"q3": reply, "capital of France?": {"answer": "Paris."}}
    out = tmp_path / "r.json"
    bench.main(["--adapter", str(TEMPLATE), "--url", service, "--out", str(out)] + _files(tmp_path), env={})
    data = json.loads(out.read_text())
    assert data["result"]["errors"] == 1 and data["rows"][3]["error"] == "the answer is empty"
