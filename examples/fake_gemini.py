"""A stand-in for the Gemini API, so scripts/measure.sh and scripts/decide.py run through a whole night with no model
and no cost: "Rehearse a whole night for $0" in docs/overnight.md gives the commands, and CI runs them (its last step).

    python3 examples/fake_gemini.py 8399 & fake=$!
    printf '%s\n' GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8399 > <the judge's folder>/env

measure.sh reads that env file, and google-genai sends every model call here. Each answer is the same 52 words with
a code example, and the usage it reports gives measure.sh a cost to count. Like the slowest requests of our
night, a few calls wait on one model: the strong model, which the gateway asks first for long prompts, takes 45
seconds on every 50th prompt of bench/prompts.jsonl, and every other call is answered at once. So the old code
answers those 4 prompts in 45 seconds, and examples/night-change.patch, which asks the other model after 40.5, in
about 40.5: the judge keeps that change for the reason it won on our night. No quality question passes, and a run
takes about 50 seconds. These numbers are a rehearsal's, never a measurement of Gemini.

examples/rehearse-baseline.sh starts it with one more word, and then every 4th prompt of bench/trial-prompts.jsonl takes 2
seconds on both models, in place of the 45:

    python3 examples/fake_gemini.py 8399 good      it knows the 3 answers of evals/trial-cases.jsonl
    python3 examples/fake_gemini.py 8399 wrong     it knows none of them
    python3 examples/fake_gemini.py 8399 dear      it knows them, and uses 3 times the tokens

One more word shows the gateway's third call (SPEC.md, section 2, rule 5), "Talk to the gateway for $0" in README.md:

    python3 examples/fake_gemini.py 8399 refuse    it turns the first 2 calls for each prompt away with a 429, then answers at once
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ANSWER = "Here is how it works, with a query to copy.\n\n```sql\nSELECT id FROM jobs FOR UPDATE SKIP LOCKED LIMIT 1;\n```\n"
PROMPTS = [json.loads(line)["prompt"] for line in (Path(__file__).parent.parent / "bench" / "prompts.jsonl").open()]
SLOW, SLOW_MODEL, WAIT_S = set(PROMPTS[49::50]), "gemini-4-neon", 45  # measure.sh's STRONG_MODEL
MODE = sys.argv[2] if len(sys.argv) > 2 else ""
if len(sys.argv) < 2 or MODE not in ("", "good", "wrong", "dear", "refuse"):
    sys.exit(__doc__)
REFUSED, LOCK = {}, threading.Lock()  # with refuse: how many calls for each prompt were turned away
KNOWN = {}
if MODE == "refuse":
    SLOW = set()  # no prompt waits, so the only wait is the gateway's own
elif MODE:
    ROOT = Path(__file__).parent.parent
    SLOW, WAIT_S = {json.loads(line)["prompt"] for line in list((ROOT / "bench" / "trial-prompts.jsonl").open())[3::4]}, 2
    if MODE != "wrong":
        KNOWN = {c["prompt"]: c["must_contain"] for c in map(json.loads, (ROOT / "evals" / "trial-cases.jsonl").open())}


def texts(node):
    """Every "text" string in the request, wherever google-genai put the prompt."""
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == "text" and isinstance(v, str)] + [t for v in node.values() for t in texts(v)]
    return [t for v in node for t in texts(v)] if isinstance(node, list) else []


def turned_away(prompt):
    """With refuse, True for the first 2 calls that carry a prompt, whichever model they ask."""
    if MODE != "refuse":
        return False
    with LOCK:
        REFUSED[prompt] = REFUSED.get(prompt, 0) + 1
        return REFUSED[prompt] <= 2


class Gemini(BaseHTTPRequestHandler):
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        model = self.path.split("/models/")[-1].split(":")[0]
        said = texts(asked.get("contents", []))
        if turned_away("\n".join(said)):
            return self.reply(429, {"error": {"code": 429, "message": "Resource exhausted, please try again later.", "status": "RESOURCE_EXHAUSTED"}})
        if (MODE or model == SLOW_MODEL) and SLOW.intersection(said):
            time.sleep(WAIT_S)
        answer = next((KNOWN[x] for x in said if x in KNOWN), "") + ANSWER + "word " * 30
        tokens = 240 if MODE == "dear" else 80
        self.reply(200, {
            "candidates": [{"content": {"role": "model", "parts": [{"text": answer}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": tokens, "totalTokenCount": 40 + tokens},
            "modelVersion": model,
        })

    def reply(self, status, body):
        reply = json.dumps(body).encode()
        try:
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the gateway stopped waiting: its deadline is shorter than this call

    def log_message(self, *args):
        pass                                                   # one line per call would bury measure.sh's own output


try:
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Gemini)
except OSError as e:
    sys.exit(f"the stand-in can't start on port {sys.argv[1]}: {e.strerror.lower()}. Stop here: whatever answers on that port is not it. Pick another port.")
server.serve_forever()
