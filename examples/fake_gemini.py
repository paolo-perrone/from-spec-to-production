"""A stand-in for the Gemini API, so the gateway and the benchmark run with no model and no cost. google-genai sends every
model call here when GOOGLE_GEMINI_BASE_URL names this address.

    python3 examples/fake_gemini.py 8399

Each answer is the same 52 words with a code example, at once. examples/rehearse-baseline.sh adds a word, and then every
4th prompt of bench/trial-prompts.jsonl takes 2 seconds:

    python3 examples/fake_gemini.py 8399 good      it knows the 3 answers of evals/trial-cases.jsonl
    python3 examples/fake_gemini.py 8399 wrong     it knows none of them
    python3 examples/fake_gemini.py 8399 dear      it knows them, and uses 3 times the tokens

These numbers are a rehearsal's, never a measurement of Gemini.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent.parent
ANSWER = "Here is how it works, with a query to copy.\n\n```sql\nSELECT id FROM jobs FOR UPDATE SKIP LOCKED LIMIT 1;\n```\n"
MODE = sys.argv[2] if len(sys.argv) > 2 else ""
SLOW, KNOWN = set(), {}
if MODE:
    SLOW = {json.loads(line)["prompt"] for line in list((ROOT / "bench" / "trial-prompts.jsonl").open())[3::4]}
    if MODE != "wrong":
        KNOWN = {c["prompt"]: c["must_contain"] for c in map(json.loads, (ROOT / "evals" / "trial-cases.jsonl").open())}


def texts(node):
    """Every "text" string in the request, wherever google-genai put the prompt."""
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == "text" and isinstance(v, str)] + [t for v in node.values() for t in texts(v)]
    return [t for v in node for t in texts(v)] if isinstance(node, list) else []


class Gemini(BaseHTTPRequestHandler):
    def do_POST(self):
        said = texts(json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}").get("contents", []))
        if SLOW.intersection(said):
            time.sleep(2)
        answer = next((KNOWN[x] for x in said if x in KNOWN), "") + ANSWER + "word " * 30
        tokens = 240 if MODE == "dear" else 80
        reply = json.dumps({
            "candidates": [{"content": {"role": "model", "parts": [{"text": answer}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": tokens, "totalTokenCount": 40 + tokens},
            "modelVersion": self.path.split("/models/")[-1].split(":")[0],
        }).encode()
        try:
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the gateway stopped waiting: its deadline is shorter than this call

    def log_message(self, *args):
        pass  # one line per call would bury the rehearsal's own output


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Gemini).serve_forever()
