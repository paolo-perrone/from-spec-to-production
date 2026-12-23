"""A stand-in for the Gemini API, so scripts/measure.sh and scripts/decide.py run through a whole night with no model
and no cost: the README's "Rehearse a whole night for $0" gives the commands, and CI runs them (its last step).

    python3 examples/fake_gemini.py 8399 & fake=$!
    printf '%s\n' GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8399 > <the judge's folder>/env

measure.sh reads that env file, and google-genai sends every model call here. Each answer is the same 52 words with
a code example, and the usage it reports gives measure.sh a cost to count. Like the slowest requests of our
night, a few calls wait on one model: the strong model, which the gateway asks first for long prompts, takes 45
seconds on every 50th prompt of bench/prompts.jsonl, and every other call is answered at once. So the old code
answers those 4 prompts in 45 seconds, and examples/night-change.patch, which asks the other model after 40.5, in
about 40.5: the judge keeps that change for the reason it won on our night. No quality question passes, and a run
takes about 50 seconds. These numbers are a rehearsal's, never a measurement of Gemini.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ANSWER = "Here is how it works, with a query to copy.\n\n```sql\nSELECT id FROM jobs FOR UPDATE SKIP LOCKED LIMIT 1;\n```\n"
PROMPTS = [json.loads(line)["prompt"] for line in (Path(__file__).parent.parent / "bench" / "prompts.jsonl").open()]
SLOW, SLOW_MODEL, WAIT_S = set(PROMPTS[49::50]), "gemini-4-neon", 45  # measure.sh's STRONG_MODEL


def texts(node):
    """Every "text" string in the request, wherever google-genai put the prompt."""
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == "text" and isinstance(v, str)] + [t for v in node.values() for t in texts(v)]
    return [t for v in node for t in texts(v)] if isinstance(node, list) else []


class Gemini(BaseHTTPRequestHandler):
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        model = self.path.split("/models/")[-1].split(":")[0]
        if model == SLOW_MODEL and SLOW.intersection(texts(asked.get("contents", []))):
            time.sleep(WAIT_S)
        reply = json.dumps({
            "candidates": [{"content": {"role": "model", "parts": [{"text": ANSWER + "word " * 30}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 80, "totalTokenCount": 120},
            "modelVersion": model,
        }).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass                                                   # one line per call would bury measure.sh's own output


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Gemini).serve_forever()
