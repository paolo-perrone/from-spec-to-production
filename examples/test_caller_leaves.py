"""The caller leaves a stream before the first words, and the request still has to leave its log line: python -m pytest examples/test_caller_leaves.py

The stand-in answers where the model is, and waits a second before its first words. The caller closes the connection while it waits. The model runs on and you
pay for the call, so the log line has to be there, with its cost.

To use it on your service, copy this file and ten-builds/judge/stand_in.py into your tests, start your service in place of Service, with its model's address set
to model.url, and give leave() its address, its path and its body. PRICE names your model and its price. For OpenAI's chat completions copy stand_in_openai.py
too, and take StandIn from it.

See it fail before you trust it: put `raise` in place of `here = False`. The request then ends where the caller left it, and the second log line never comes.
"""
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from google import genai

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ten-builds" / "judge"))  # not needed once stand_in.py is beside this file
import stand_in  # noqa: E402

QUESTION, WHOLE = "How do I rotate a key?", "First, open the console."
PRICE = {"first-model": (1.0, 2.0)}  # dollars per million tokens, in and out


class Service:
    """A made-up service: it streams the model's answer to the caller as it comes, then writes a log line and adds the cost to a running total."""

    def __init__(self, url, log):
        self.log, self.total, client, owner = log, 0.0, genai.Client(vertexai=False, api_key="none", http_options={"base_url": url}), self

        class Http(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                question, here, used = self.rfile.read(int(self.headers["content-length"])).decode(), True, None
                self.send_response(200)
                self.end_headers()
                for piece in client.models.generate_content_stream(model="first-model", contents=question):
                    used = piece.usage_metadata or used
                    try:
                        if here:
                            self.wfile.write((piece.text or "").encode())
                    except OSError:  # the caller left
                        here = False  # read on: the last piece holds what the call costs
                owner.write(used)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Http)
        self.address = self.server.server_address
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def write(self, used):
        """Gemini bills the tokens it thinks with as output, and a count it leaves out is None."""
        tokens_out = (used.candidates_token_count or 0) + (used.thoughts_token_count or 0)
        cost = ((used.prompt_token_count or 0) * PRICE["first-model"][0] + tokens_out * PRICE["first-model"][1]) / 1e6
        self.total += cost
        with self.log.open("a") as f:
            f.write(json.dumps({"cost_usd": cost}) + "\n")


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(stand_in, "PRICE", PRICE)
    s = stand_in.StandIn()
    s.plans[QUESTION] = lambda name, nth: (1, "answers", WHOLE)  # a second before the first words
    yield s
    s.server.shutdown()


@pytest.fixture
def service(model, tmp_path):
    s = Service(model.url, tmp_path / "log.jsonl")
    yield s
    s.server.shutdown()


def send(address, path="/", body=QUESTION):
    s = socket.create_connection(address, timeout=30)
    s.sendall(("POST %s HTTP/1.0\r\ncontent-type: application/json\r\ncontent-length: %d\r\n\r\n%s" % (path, len(body.encode()), body)).encode())
    return s


def stay(address):
    with send(address) as s, s.makefile("rb") as reply:
        return reply.read().decode().split("\r\n\r\n", 1)[1]


def leave(address, model):
    """Closes the connection once the model has the question, and before its first words."""
    before = len(model.calls)
    with send(address):
        until = time.monotonic() + 10
        while len(model.calls) == before and time.monotonic() < until:
            time.sleep(0.02)
        assert model.calls[before]["state"] == "open"  # the model hasn't answered yet, so the moment happened


def lines(log, wanted, wait=10):
    """The log's costs, once it has that many lines: a line may be written after the caller is gone."""
    until = time.monotonic() + wait
    while True:
        costs = [json.loads(line)["cost_usd"] for line in log.read_text().splitlines()] if log.exists() else []
        if len(costs) >= wanted or time.monotonic() > until:
            return costs
        time.sleep(0.05)


def test_a_caller_who_leaves_before_the_first_words_leaves_a_log_line_and_its_cost(service, model):
    assert stay(service.address) == WHOLE  # a caller who stays, so you know the log works
    assert len(lines(service.log, 1)) == 1
    leave(service.address, model)
    logged = lines(service.log, 2)
    assert len(logged) == 2, "the caller who left has no log line"
    assert model.unknown == [] and [call["state"] for call in model.calls] == ["ran to its end"] * 2  # the stand-in's own list: both were paid for
    assert sum(logged) == pytest.approx(sum(call["cost"] for call in model.calls)) and service.total == pytest.approx(sum(logged))
