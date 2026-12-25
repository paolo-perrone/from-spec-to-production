"""The made-up service that bench/adapter_template.py speaks to, so you can run the template before you change it.

    python3 examples/ask_service.py 8400

It answers POST /api/ask with {"question": ...}: a short text after 20 to 200 ms, an invented cost of $0.0001, and an
error for one question in 20. It knows the answer to 2 of the 3 cases in examples/ask-cases.jsonl. It calls no model.
Nothing to install.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zlib import crc32

KNOWN = {"What is the capital of France?": "Paris.", "How many days does a leap year have?": "It has 366 days."}


class Ask(BaseHTTPRequestHandler):
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        question = asked.get("question", "")
        n = crc32(question.encode())  # the same question always gets the same answer, wait and error
        time.sleep(0.02 + n % 181 / 1000)
        if self.path != "/api/ask":
            return self.reply(404, {"error": "no such path"})
        if question not in KNOWN and n % 20 == 0:
            return self.reply(503, {"error": "busy"})
        self.reply(200, {"answer": KNOWN.get(question, "I would look that up."), "cost_usd": 0.0001})

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Ask).serve_forever()
