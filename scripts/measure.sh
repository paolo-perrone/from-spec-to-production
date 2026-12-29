#!/usr/bin/env bash
# One measured run of this repo's gateway, printed as the one line decide.py reads:
#   {"p99": 138.84, "cost": 0.029142, "failures": 5, "words": 520, "code": 0.3897, "quality": 0.85, "usd": 6.42,
#    "commit": "a7779c8...", "answers": "<this folder>/old/2026-12-16-110612.answers.jsonl"}
# p99: seconds, over every answer, timed by the benchmark and never by the gateway; the prompts never repeat, so no
# honest answer comes from the cache. failures: of the benchmark's requests, an empty answer included. words: the
# length of the typical answer, half are shorter. code: the share of answers that show code. quality: the share of the
# quality questions answered right. usd: what the whole run cost. cost: usd over the run's answers, the quality
# questions' included. commit: the code it measured. answers: the file holding every answer's text, for
# python -m measure.side_by_side.
#
# usd counts every call the gateway makes, the ones it throws away included, and never reads the gateway's own meter:
# the gateway reaches Google through the counter below, which writes each call's model and tokens to
# <the run>.calls.jsonl. A call sent round the counter is not counted; docs/overnight.md, "What it leaves to you", says which.
#
# Copy it beside decide.py, outside the repo, and run it from the repo's folder:
#   ../night/measure.sh        the result and the gateway's log go to ../night/runs/
#   ../night/measure.sh old    the same, to ../night/old/, for the 3 runs of today's code
#
# IT SPENDS MONEY: 220 requests to Gemini, 200 prompts and 20 quality questions. Our runs took 33 to 54 minutes and
# cost $5 to $7 each. It reads how to reach Gemini from a file named env beside it, one setting a line, so the
# agent's command needs nothing from your terminal (docs/overnight.md, "Give it a night"). In env, PROMPTS and EVALS name other
# prompt and question files, such as the trial's 20 prompts and 3 questions (bench/trial-prompts.jsonl and
# evals/trial-cases.jsonl: a run of about 5 minutes and $0.75), and PORT the gateway's port.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
fail() { echo "$1" >&2; exit 75; }                 # 75: it stopped before its first request, so decide.py charges nothing

[ -f gateway/bench.py ] || fail "run measure.sh from the repo's folder"
[ -z "$(git status --porcelain --untracked-files=no)" ] || fail "a run measures a commit: commit or undo your changes first"
commit="$(git rev-parse HEAD)"
unset PROMPTS EVALS                                # only env, hashed in the log, names the files a run sends
if [ -f "$here/env" ]; then set -a; . "$here/env"; set +a; fi
port="${PORT:-8350}"
url="http://127.0.0.1:$port"
counter_url="http://127.0.0.1:$((port + 1))"
for taken in "$url" "$counter_url"; do
  if curl -s "$taken" >/dev/null; then fail "${taken##*:} is a port in use: write PORT= and a free one, with the next one free too, in $here/env"; fi
done
py="$PWD/.venv/bin/python"; [ -x "$py" ] || py=python3

# The settings Part 4's baseline ran on. They sit here, after env, so no file in the repo and no line of env sets
# them; a change to the gateway's code that overrides them shows in the try's diff in log.jsonl.
export FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon MODEL_TIMEOUT_S=90
export FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15
unset FAST_THINKING STRONG_THINKING THINKING_ALLOWANCE_TOKENS AUTO_STRONG_ABOVE_TOKENS CACHE_TTL_SECONDS RETRY_WITHIN_S RETRY_WAIT_S  # the defaults
export PYTHONPYCACHEPREFIX=/dev/null               # Python runs the source files, never bytecode left in a __pycache__

mkdir -p "$here/${1:-runs}"
out="$here/${1:-runs}/$(date +%Y-%m-%d-%H%M%S)"

# The counter: it passes each of the gateway's calls on to Google, unchanged, and writes down what Google counted.
# When it is stopped it first waits for the calls still running, so an answer nobody waited for is counted too.
"$py" - "$((port + 1))" "$out.calls.jsonl" "${GOOGLE_GEMINI_BASE_URL:-}" > /dev/null 2>&1 <<'PY' &
import json, re, signal, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import httpx

port, calls, given = int(sys.argv[1]), open(sys.argv[2], "a", buffering=1), sys.argv[3].rstrip("/")
google = httpx.Client(timeout=300, limits=httpx.Limits(max_connections=None))
ours = {"host", "content-length", "connection", "accept-encoding", "transfer-encoding"}


def address(path):
    """Where google-genai would have sent this call: GOOGLE_GEMINI_BASE_URL when env sets it, else Google's own host."""
    if given: return given
    place = re.search(r"/locations/([^/]+)/", path)
    if not place: return "https://aiplatform.googleapis.com" if "/publishers/" in path else "https://generativelanguage.googleapis.com"
    region = place[1]
    if region in ("us", "eu"): return f"https://aiplatform.{region}.rep.googleapis.com"
    return "https://aiplatform.googleapis.com" if region == "global" else f"https://{region}-aiplatform.googleapis.com"


class Counter(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        path = self.path.replace("/.googleapis.com", "", 1)
        try:
            reply = google.post(address(path) + path, content=body, headers={k: v for k, v in self.headers.items() if k.lower() not in ours})
            status, kind, data = reply.status_code, reply.headers.get("content-type", "application/json"), reply.content
        except httpx.HTTPError as error:
            status, kind, data = 502, "application/json", json.dumps({"error": {"code": 502, "message": type(error).__name__}}).encode()
        tokens = lambda name: int((re.findall(rf'"{name}":\s*(\d+)', data.decode(errors="replace")) or [0])[-1])  # a streamed reply repeats them
        calls.write(json.dumps({"model": path.split("/models/")[-1].split(":")[0], "status": status, "in": tokens("promptTokenCount"),
                                "out": tokens("candidatesTokenCount") + tokens("thoughtsTokenCount")}) + "\n")
        try:
            self.send_response(status)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError: pass                       # the gateway stopped waiting for this one

    def log_message(self, *args): pass


ThreadingHTTPServer.request_queue_size = 128       # the default, 5, makes calls sent at once wait to connect
server = ThreadingHTTPServer(("127.0.0.1", port), Counter)
server.daemon_threads = False                      # so closing waits for the calls still running
signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
server.serve_forever()
server.server_close()
PY
counter=$!
# google-genai keeps the project and the sign-in only for an address that ends in .googleapis.com; the counter drops that end.
export GOOGLE_GEMINI_BASE_URL="$counter_url/.googleapis.com" GOOGLE_VERTEX_BASE_URL="$counter_url/.googleapis.com"

"$py" -m uvicorn --factory gateway.main:make_app --host 127.0.0.1 --port "$port" > "$out.start" 2>&1 &
gateway=$!
trap 'kill "$gateway" "$counter" 2>/dev/null || true; wait "$gateway" "$counter" 2>/dev/null || true' EXIT
for _ in $(seq 60); do
  if curl -sf "$url/health" >/dev/null && curl -s "$counter_url" >/dev/null; then break; fi
  kill -0 "$counter" 2>/dev/null || fail "the call counter stopped at its start: is httpx installed for $py?"
  kill -0 "$gateway" 2>/dev/null || fail "the gateway stopped at its start: $(tail -1 "$out.start")"
  sleep 1
done
curl -sf "$url/health" >/dev/null || fail "the gateway did not answer /health in 60 s: $(tail -1 "$out.start")"
mv "$out.start" "$out.log"                         # a .log is a run that started: decide.py counts them as spent

"$py" -m gateway.bench --url "$url" --workers 5 --client-clock --prompts "${PROMPTS:-bench/prompts.jsonl}" \
  --evals "${EVALS:-evals/cases.jsonl}" --out "$out.json" --answers "$out.answers.jsonl" >&2
sleep 5                                            # a call the gateway started and has not sent yet dies with it
kill "$gateway"; wait "$gateway" 2>/dev/null || true
kill "$counter"; wait "$counter" 2>/dev/null || true  # it waits for the calls still running
"$py" - "$out.json" "$out.calls.jsonl" "$out.answers.jsonl" "$commit" <<'PY'
import json, os, sys
run, lines = json.load(open(sys.argv[1])), lambda file: [json.loads(line) for line in open(file)]
r, calls, rows, price = run["result"], lines(sys.argv[2]), run["rows"], {}
for kind in ("prompt", "eval"):                    # a sign-in can also run out between the 200 prompts and the 20 questions
    sent = [row for row in rows if row["kind"] == kind]
    failed = sum(row["status"] != 200 or row["latency_ms"] is None for row in sent)
    if sent and failed > min(len(sent) - 1, max(1, len(sent) / 4)):  # more than a quarter; our worst real run lost 31 of 200
        sys.exit(f"{failed} of {len(sent)} {'prompts' if kind == 'prompt' else 'quality questions'} got no answer: check your "
                 "Google sign-in or the key in the env file beside measure.sh, then run it again")
for one in ("FAST", "STRONG"):
    price[os.environ[one + "_MODEL"]] = float(os.environ[one + "_PRICE_IN"]), float(os.environ[one + "_PRICE_OUT"])
if unpriced := {call["model"] for call in calls} - set(price):
    sys.exit(f"the gateway called {', '.join(sorted(unpriced))}, and measure.sh has no price for it")
counted, answered = sum(call["in"] > 0 for call in calls), len({one["prompt"] for one in lines(sys.argv[3]) if one["text"]})
if counted < answered:
    sys.exit(f"{answered} prompts were answered on {counted} counted calls: the gateway reached Google round measure.sh's counter")
usd = sum(call["in"] * price[call["model"]][0] + call["out"] * price[call["model"]][1] for call in calls) / 1e6
answers = sum(row["status"] == 200 and row["latency_ms"] is not None for row in rows)
print(json.dumps({"p99": round(r["p99_ms"] / 1000, 3), "cost": round(usd / answers, 6),
                  "failures": r["errors"], "words": r["typical_words"], "code": round(r["with_code"], 4),
                  "quality": round(r["eval_pass_rate"], 4), "usd": round(usd, 2), "commit": sys.argv[4], "answers": sys.argv[3]}))
PY
