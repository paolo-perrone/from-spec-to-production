"""Bad moment 5 of docs/six-bad-moments.md: the caller leaves before the first words of a streamed answer. Calls no model, costs $0, about 15
seconds.

    python -m measure.caller_leaves

What has to hold: the request still leaves its log line and its cost. It runs today's gateway with Google's real library, sent to a stand-in
for Google on this machine that thinks for a second before its first words. 3 callers ask: one stays, one asks for a stream and leaves
as soon as the model has the question, and one does the same on a plain request.
Today's gateway holds it for a plain request and not for a stream (SPEC.md, section 13). It ends on OK while that is so, and stops with a
sentence and exit code 1 when it changes. Every connection that would leave this machine is refused.
"""
import json
import logging
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

THINKS_S = 1.0  # before the first words
PIECES = [("one ", None, 1), ("two ", None, 2), ("three", None, 3), ("", "STOP", 4)]
COST = (10 * 1.5 + 4 * 7.5) / 1e6  # 10 tokens in and 4 out, at the prices main() sets
CALLERS = [("a caller who stays, streamed", True, False), ("a caller who leaves before the first words, streamed", True, True),
           ("a caller who leaves before the first words, plain", False, True)]


class Question:
    """What the stand-in saw of one question."""

    def __init__(self):
        self.asked, self.over = threading.Event(), threading.Event()
        self.whole = False  # did the model's call run to its end?


def stand_in(questions):
    """A stand-in for Google: its address."""
    class Google(BaseHTTPRequestHandler):
        def do_POST(self):
            q = questions[json.loads(self.rfile.read(int(self.headers["content-length"])))["contents"][0]["parts"][0]["text"]]
            q.asked.set()
            stream = "streamGenerateContent" in self.path
            whole = {"candidates": [{"content": {"role": "model", "parts": [{"text": "one two three"}]}, "finishReason": "STOP"}], "usageMetadata": usage(4)}
            try:
                if not stream:
                    time.sleep(THINKS_S)
                self.send_response(200)
                self.send_header("content-type", "text/event-stream" if stream else "application/json")
                self.end_headers()
                if stream:
                    time.sleep(THINKS_S)
                    for text, finish, tokens in PIECES:
                        one = {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, **({"finishReason": finish} if finish else {})}],
                               "usageMetadata": usage(tokens)}
                        self.wfile.write(b"data: " + json.dumps(one).encode() + b"\r\n\r\n")
                        self.wfile.flush()
                        time.sleep(0.2)
                else:
                    self.wfile.write(json.dumps(whole).encode())
                q.whole = True
            except OSError:  # the gateway hung up on the model
                pass
            q.over.set()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Google)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def usage(tokens):
    return {"promptTokenCount": 10, "candidatesTokenCount": tokens, "totalTokenCount": 10 + tokens}


def stay_here(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"caller_leaves.py refused a connection to {args[1][0]}: nothing may leave this machine")


def send(port, prompt, stream, leaves, q):
    """One caller: reads the answer to its end, or hangs up once the model has the question."""
    body = json.dumps({"prompt": prompt, "stream": stream}).encode()
    with socket.create_connection(("127.0.0.1", port), timeout=60) as s:
        s.sendall(b"POST /v1/generate HTTP/1.1\r\nhost: 127.0.0.1\r\nconnection: close\r\ncontent-type: application/json\r\ncontent-length: %d\r\n\r\n"
                  % len(body) + body)
        if not leaves:
            while s.recv(4096):
                pass
        elif not q.asked.wait(60):
            sys.exit("the model was never asked: nothing to show")


def missing(rows):
    """Why this no longer shows what SPEC.md says, one sentence each; empty when it does."""
    (stays, streamed, plain), out = rows, []
    if not all(whole for whole, _, _ in rows):
        out.append("a model call no longer runs to its end once the caller has left")
    if not (stays[1:] == (1, True) and plain[1:] == (1, True)):
        out.append("a caller who stays, or one who leaves a plain request, no longer leaves a log line and its cost")
    if streamed[1:] != (0, False):
        out.append("a caller who leaves a stream now leaves a log line or its cost: SPEC.md, section 13, docs/ready.md and docs/debug-from-logs.md say it doesn't")
    return out


def main():
    questions = {name: Question() for name, _, _ in CALLERS}
    sys.addaudithook(stay_here)
    for name in [n for n in os.environ if n.startswith("GOOGLE_")]:
        del os.environ[name]
    os.environ.update(GEMINI_API_KEY="none", GOOGLE_GEMINI_BASE_URL=stand_in(questions), FAST_MODEL="fast", STRONG_MODEL="strong", FAST_PRICE_IN="1.5",
                      FAST_PRICE_OUT="7.5", STRONG_PRICE_IN="3", STRONG_PRICE_OUT="15", MODEL_TIMEOUT_S="60",
                      NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")  # both spellings: a proxy your shell sets would take the calls to the stand-in
    import httpx
    import uvicorn
    from gateway.main import make_app

    logged = []

    class Lines(logging.Handler):
        def emit(self, record):
            logged.append(json.loads(record.getMessage()))

    server = uvicorn.Server(uvicorn.Config(make_app(), port=0, log_level="error"))
    log = logging.getLogger("gateway")
    for handler in list(log.handlers):
        log.removeHandler(handler)
    log.addHandler(Lines())
    threading.Thread(target=server.run, daemon=True).start()
    until = time.monotonic() + 60
    while not server.started:
        if time.monotonic() > until:
            sys.exit("the gateway didn't start in 60 seconds")
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    total = lambda: httpx.get(f"http://127.0.0.1:{port}/metrics", timeout=60).json()["cost_usd_total"]

    rows = []
    for name, stream, leaves in CALLERS:
        lines, cost, q = len(logged), total(), questions[name]
        send(port, name, stream, leaves, q)
        q.over.wait(60)
        until = time.monotonic() + 3
        while len(logged) == lines and time.monotonic() < until:  # the gateway writes its line after the model's last piece
            time.sleep(0.05)
        rows.append((q.whole, len(logged) - lines, abs(total() - cost - COST) < 1e-9))
        print(f"{name}: the model's call {'ran to its end' if q.whole else 'was dropped'} | log lines {rows[-1][1]} | "
              f"its cost is {'' if rows[-1][2] else 'not '}in /metrics", flush=True)
    if missing(rows):
        sys.exit("NOT AS SPEC.md SAYS: " + "; ".join(missing(rows)))
    print("OK: a caller who leaves a stream leaves no log line and no cost, as SPEC.md, section 13, says")


if __name__ == "__main__":
    main()
