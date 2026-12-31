"""A stand-in for Gemini on this Mac. It answers the 2 calls the google-genai library makes, generateContent and
streamGenerateContent, the way the plan of each question says, and writes down every call: did it run to its end, or did
the service close the connection first, and what it cost."""
import json
import re
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FIRST, SECOND = "first-model", "second-model"
PRICE = {FIRST: (1.0, 2.0), SECOND: (10.0, 20.0)}          # dollars per million tokens, in and out
TOKENS_IN, TOKENS_OUT = 1000, 500                           # of every answer: $0.002 on the first model, $0.02 on the second


def cost(model, out=TOKENS_OUT):
    return (TOKENS_IN * PRICE[model][0] + out * PRICE[model][1]) / 1e6


class StandIn:
    """plans: question -> function(model, how many calls this question has had on that model) -> (seconds, how, text).
    how is "answers", "cut", "blocks" or "fails"."""

    def __init__(self):
        self.plans, self.calls, self.lock, self.unknown = {}, [], threading.Lock(), []
        owner = self

        class Google(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                owner.unknown.append("GET " + self.path)
                self.send_error(404)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode("utf-8", "replace")
                asked = re.search(r"models/([^:/?]+):(generateContent|streamGenerateContent)", self.path)
                question = next((q for q in owner.plans if q in body), None)
                if not asked or question is None or asked[1] not in PRICE:
                    owner.unknown.append("POST " + self.path)
                    self.send_error(404)
                    return
                owner.answer(self, asked[1], asked[2] == "streamGenerateContent", question)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Google)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, http, model, stream, question):
        with self.lock:
            nth = sum(c["model"] == model and c["question"] == question for c in self.calls) + 1
            wait, how, text = self.plans[question](model, nth)
            call = {"model": model, "question": question, "stream": stream, "how": how, "state": "open", "cost": 0.0,
                    "most": 0.0, "began": time.monotonic(), "ended": None}
            self.calls.append(call)
        call["most"] = {"answers": cost(model), "cut": cost(model), "blocks": cost(model, 0), "fails": 0.0}[how]

        def gone():
            ready, _, _ = select.select([http.connection], [], [], 0)
            try:
                return bool(ready) and http.connection.recv(1, socket.MSG_PEEK) == b""
            except OSError:
                return True

        def still_there(seconds):
            until = time.monotonic() + seconds
            while True:
                if gone():
                    return False
                left = until - time.monotonic()
                if left <= 0:
                    return True
                time.sleep(min(0.02, left))

        def finish(state):
            with self.lock:
                call.update(state=state, ended=time.monotonic())
                if state == "ran to its end" and how in ("answers", "cut"):
                    call["cost"] = cost(model)

        def send(code, kind, data):
            http.send_response(code)
            http.send_header("content-type", kind)
            if data is not None:
                http.send_header("content-length", str(len(data)))
            http.end_headers()
            if data is not None:
                http.wfile.write(data)
            http.wfile.flush()

        try:
            if how == "fails":
                if not still_there(wait):
                    return finish("dropped by the service")
                send(500, "application/json", b'{"error": {"code": 500, "message": "stand-in: this model is down", "status": "INTERNAL"}}')
                return finish("ran to its end")
            usage = {"promptTokenCount": TOKENS_IN, "totalTokenCount": TOKENS_IN}
            if how == "blocks":
                last = {"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": usage, "modelVersion": model}
                pieces = []
            else:
                usage = {"promptTokenCount": TOKENS_IN, "candidatesTokenCount": TOKENS_OUT, "totalTokenCount": TOKENS_IN + TOKENS_OUT}
                stop = "MAX_TOKENS" if how == "cut" else "STOP"
                words = re.findall(r"\S+\s*", text)
                size = max(1, len(words) // 4)
                pieces = ["".join(words[i:i + size]) for i in range(0, len(words), size)]
                last = {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": stop, "index": 0}],
                        "usageMetadata": usage, "modelVersion": model}
            if not stream:
                if not still_there(wait):
                    return finish("dropped by the service")
                send(200, "application/json", json.dumps(last).encode())
                return finish("ran to its end")
            send(200, "text/event-stream", None)
            if not still_there(wait):
                return finish("dropped by the service")
            for i, piece in enumerate(pieces):          # only the last piece holds the count of tokens and why the model stopped
                one = {"candidates": [{"content": {"role": "model", "parts": [{"text": piece}]}, "index": 0}], "modelVersion": model}
                if i == len(pieces) - 1:
                    one["candidates"][0]["finishReason"] = last["candidates"][0]["finishReason"]
                    one["usageMetadata"] = usage
                http.wfile.write(b"data: " + json.dumps(one).encode() + b"\r\n\r\n")
                http.wfile.flush()
                if i < len(pieces) - 1 and not still_there(0.15):
                    return finish("dropped by the service")
            if not pieces:
                http.wfile.write(b"data: " + json.dumps(last).encode() + b"\r\n\r\n")
                http.wfile.flush()
            finish("ran to its end")
        except OSError:
            finish("dropped by the service")

    def of(self, question):
        with self.lock:
            return [dict(c) for c in self.calls if c["question"] == question]

    def quiet(self, seconds, at_most=60):
        """Wait until no call is open and none has begun or ended for that many seconds."""
        until = time.monotonic() + at_most
        start = time.monotonic()
        while time.monotonic() < until:
            with self.lock:
                still_open = any(c["state"] == "open" for c in self.calls)
                newest = max([start] + [c["ended"] or c["began"] for c in self.calls])
            if not still_open and time.monotonic() - newest >= seconds:
                return True
            time.sleep(0.05)
        return False
