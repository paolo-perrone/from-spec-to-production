"""The 3 merged files and Google's real library, run together against a stand-in for Google on this Mac. Free, about 15 seconds.

    .venv/bin/python streaming-build/run_together.py

It ends on OK, or on the first thing that is wrong. No model is called: the library is sent to 127.0.0.1.
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
asked = []


def stay_here(event, args):
    """Refuse every connection that leaves this Mac, so a library that ignores the address it is given can't reach Google."""
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"run_together.py refused a connection to {args[1][0]}: nothing may leave this Mac")


sys.addaudithook(stay_here)


class Google(BaseHTTPRequestHandler):
    def do_POST(self):
        said = json.loads(self.rfile.read(int(self.headers["content-length"])))["contents"][0]["parts"][0]["text"]
        asked.append(said)
        if said == "refused twice" and asked.count(said) <= 2:
            self.send_response(429)
            self.end_headers()
            return self.wfile.write(b'{"error": {"code": 429, "message": "busy", "status": "RESOURCE_EXHAUSTED"}}')
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        if said == "silent":
            time.sleep(2.4)  # 80% of the 3-second deadline below
        pieces = [("planning", None, 0), ("one ", None, 1), ("two 4", None, 2), ("", "STOP", 3)]
        if said == "blocked late":
            pieces[2:] = [("", "SAFETY", 1)]
        if said == "cut off":
            pieces = pieces[:2]
        for number, (text, finish, tokens) in enumerate(pieces):
            part = {"text": text, **({"thought": True} if number == 0 else {})}
            one = {"candidates": [{"content": {"parts": [part]}, **({"finishReason": finish} if finish else {})}],
                   "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": tokens, "thoughtsTokenCount": 100}}
            self.wfile.write(b"data: " + json.dumps(one).encode() + b"\r\n\r\n")
            self.wfile.flush()
            time.sleep(0.3)

    def log_message(self, *args):
        pass


def check(right, what):
    if not right:
        sys.exit(f"WRONG: {what}")


google = ThreadingHTTPServer(("127.0.0.1", 0), Google)
threading.Thread(target=google.serve_forever, daemon=True).start()
for name in [name for name in os.environ if name.startswith("GOOGLE_")]:
    del os.environ[name]
os.environ.update(GEMINI_API_KEY="none", GOOGLE_GEMINI_BASE_URL=f"http://127.0.0.1:{google.server_address[1]}", FAST_MODEL="fast",
                  STRONG_MODEL="strong", FAST_PRICE_IN="1.5", FAST_PRICE_OUT="7.5", STRONG_PRICE_IN="3", STRONG_PRICE_OUT="15", MODEL_TIMEOUT_S="3")

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from gateway import bench  # noqa: E402
from gateway.main import make_app  # noqa: E402

server = uvicorn.Server(uvicorn.Config(make_app(), port=0, log_level="error"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(200):
    if server.started:
        break
    time.sleep(0.1)
check(server.started, "the gateway didn't start in 20 seconds")
url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

with httpx.Client(timeout=60) as client:
    def ask(prompt):
        """When each delta came, the text, and the last event."""
        came, text, name = [], "", None
        with client.stream("POST", url + "/v1/generate", json={"prompt": prompt, "stream": True}) as reply:
            if reply.status_code != 200:
                return [], reply.read().decode(), f"status {reply.status_code}", {}
            for line in reply.iter_lines():
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: "):
                    data = json.loads(line[6:])
                    if name == "delta":
                        came.append(time.perf_counter())
                        text += data["text"]
        return came, text, name, data

    came, text, name, done = ask("hello")
    check((text, name) == ("one two 4", "done"), f"the answer, without its thoughts: {text!r}, then {name}")
    check(len(came) == 2 and came[1] - came[0] > 0.2, "the pieces don't arrive one by one")
    check(abs(done["cost_usd"] - (10 * 1.5 + 103 * 7.5) / 1e6) < 1e-9, f"the cost isn't the last chunk's count: {done['cost_usd']}")
    _, text, name, done = ask("refused twice")
    check((text, name, asked.count("refused twice")) == ("one two 4", "done", 3), f"refused twice: {asked.count('refused twice')} calls, {name}")
    ask("silent")
    check(asked.count("silent") == 1, "a second model call started while the first ran, and no count holds it (section 16, rule 6)")
    _, _, name, last = ask("cut off")
    check((name, last.get("error")) == ("error", "upstream_interrupted"), f"half an answer passes for a whole one: {name} {last}")
    _, _, name, last = ask("blocked late")
    check((name, last.get("error")) == ("error", "blocked"), f"a block after the first words: {name} {last}")
    check(client.get(url + "/metrics").json()["cost_unknown_calls"] == 2, "/metrics doesn't count the 2 calls of unknown cost")

with tempfile.TemporaryDirectory() as folder:
    here = Path(folder)
    (here / "p.jsonl").write_text('{"prompt": "first"}\n{"prompt": "second"}\n')
    (here / "e.jsonl").write_text('{"prompt": "2 + 2?", "must_contain": "4"}\n')
    bench.main(["--url", url, "--out", str(here / "out.json"), "--stream", "--workers", "2", "--prompts", str(here / "p.jsonl"),
                "--evals", str(here / "e.jsonl")])
    result = json.loads((here / "out.json").read_text())["result"]
check((result["answered"], result["eval_pass_rate"], result["stream"]) == (2, 1.0, True), f"the benchmark's result: {result}")
check(250 < result["p50_first_ms"] < result["p50_ms"], f"the first words' wait: {result['p50_first_ms']} ms")
print("OK: the 3 files and Google's library work together")
