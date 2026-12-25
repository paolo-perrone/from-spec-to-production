#!/usr/bin/env bash
# Part 4's baseline and 4 later runs, rehearsed for $0 in under a minute: these numbers measure nothing about Gemini.
#
# It puts examples/fake_gemini.py in Gemini's place, starts the gateway in front of it, and runs the benchmark on the
# trial's 20 prompts and 3 eval cases, 5 prompts at a time: a baseline, then the same code again, then 3 runs that each
# break one guard: the answers got worse, they cost more, and the deadline is shorter than the slow prompts need, as
# Part 4's was at 20 seconds. It compares each later run with the baseline, says what the comparison exits with, and stops
# what it started. The result files and the gateway's logs go to a new folder it names. In the stand-in every 4th prompt
# takes 2 seconds. After the install lines of README.md, the project must be installed. No API key.
set -euo pipefail
cd "$(dirname "$0")/.."
py="${PYTHON:-}"
if [ -z "$py" ]; then if [ -x .venv/bin/python ]; then py=.venv/bin/python; else py=python3; fi; fi
"$py" -c "import uvicorn, fastapi, google.genai" 2>/dev/null || { echo "Install the project first: python3 -m pip install -c constraints.txt -e \".[test]\"" >&2; exit 1; }
port() { "$py" -c "import socket; s = socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])"; }
out=$(mktemp -d); pids=""
stop() { kill $pids 2>/dev/null || true; wait 2>/dev/null || true; }
trap stop EXIT
stand_in() { "$py" examples/fake_gemini.py "$2" "$1" & pids="$pids $!"; }   # a mode of the stand-in, and its port
good=$(port); stand_in good "$good"
wrong=$(port); stand_in wrong "$wrong"
dear=$(port); stand_in dear "$dear"

bench() {  # name, the port its model calls go to, the deadline: a new gateway each time, so its cache starts empty
  local at; at=$(port)
  env GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL="http://127.0.0.1:$2" GOOGLE_GENAI_USE_VERTEXAI=false \
    FAST_MODEL=gemini-4-hydrogen STRONG_MODEL=gemini-4-neon MODEL_TIMEOUT_S="$3" \
    FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15 \
    "$py" -m uvicorn --factory gateway.main:make_app --port "$at" > "$out/$1.log" 2>&1 & pids="$pids $!"
  for _ in $(seq 60); do if curl -s "http://127.0.0.1:$at/healthz" >/dev/null; then break; fi; sleep 0.5; done
  "$py" -m gateway.bench --url "http://127.0.0.1:$at" --prompts bench/trial-prompts.jsonl \
    --evals evals/trial-cases.jsonl --workers 5 --out "$out/$1.json" \
    --fast-price-in 1.5 --fast-price-out 7.5 --strong-price-in 3 --strong-price-out 15 2>"$out/$1.err" | grep -v "^wrote " \
    || { cat "$out/$1.err" >&2; exit 1; }
}
compare() {
  local code=0
  "$py" -m measure.compare "$out/baseline.json" "$out/$1.json" || code=$?
  echo "the comparison exits $code"
  [ "$code" -eq "$2" ] || { echo "it should exit $2" >&2; exit 1; }
}
echo "1. The baseline, with a 90-second deadline"; bench baseline "$good" 90
echo; echo "2. The same code, measured again"; bench again "$good" 90; compare again 0
echo; echo "3. A model that gets the 3 eval cases wrong"; bench wrong "$wrong" 90; compare wrong 1
echo; echo "4. A model that uses 3 times the tokens"; bench dear "$dear" 90; compare dear 1
echo; echo "5. A deadline of 1 second, for prompts that need 2"; bench too-short "$good" 1; compare too-short 1
"$py" -m measure.failed_calls "$out/too-short.log"
echo; echo "The 5 result files and the 5 logs are in $out"
