#!/usr/bin/env bash
# measure.sh for a service of your own: it starts the service, runs this course's benchmark on it, and prints the one
# line decide.py reads. Copy it beside decide.py as measure.sh, and put 4 files of yours beside it:
#   adapter.py     a copy of bench/adapter_template.py, filled in for your service
#   prompts.jsonl  what one run sends, one {"prompt": ...} a line; 20 prompts make a run of minutes
#   cases.jsonl    your quality questions, one {"prompt": ..., "must_contain": ...} a line, as in evals/cases.jsonl
#   env            how to start and reach your service, and the Python of a clone of this course, installed:
#                    START='python3 -m uvicorn myservice.app:app --port 8000'
#                    HEALTH=http://127.0.0.1:8000/health
#                    URL=http://127.0.0.1:8000
#                    COURSE_PY=<full path of this course's clone>/.venv/bin/python
# START runs from your repo's folder, in the foreground, so the run can stop it. decide.py runs this script from your
# repo's folder too; run it from there by hand for the 3 old runs:  ../judge/measure.sh old >> ../judge/old.jsonl
# p99 is the benchmark's p99 in seconds, timed on this machine: a lower one wins. cost is 0 when your adapter reports
# no cost; set run_usd in judge.json to what one run costs you.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
commit="$(git rev-parse HEAD)"
fail() { echo "$1" >&2; exit 75; }                 # 75: it stopped before its first request, so decide.py charges nothing
set -a; . "$here/env"; set +a
mkdir -p "$here/${1:-runs}"
out="$here/${1:-runs}/$(date +%Y-%m-%d-%H%M%S)"
if curl -s "$HEALTH" >/dev/null; then fail "$HEALTH already answers: stop that service first, or this run would measure it"; fi
bash -c "exec $START" > "$out.start" 2>&1 &
service=$!
trap 'kill "$service" 2>/dev/null || true; wait "$service" 2>/dev/null || true' EXIT
for _ in $(seq 60); do
  if curl -sf "$HEALTH" >/dev/null; then break; fi
  kill -0 "$service" 2>/dev/null || fail "your service stopped at its start: $(tail -1 "$out.start")"
  sleep 1
done
curl -sf "$HEALTH" >/dev/null || fail "$HEALTH did not answer in 60 s: $(tail -1 "$out.start")"
mv "$out.start" "$out.log"                         # a .log is a run that started: decide.py counts them as spent

cd "$here"   # so the benchmark's own package is the one imported, never a folder of your repo with the same name
"$COURSE_PY" -m gateway.bench --adapter "$here/adapter.py" --url "$URL" --workers 5 --client-clock \
  --prompts "$here/prompts.jsonl" --evals "$here/cases.jsonl" --out "$out.json" --answers "$out.answers.jsonl" >&2
"$COURSE_PY" - "$out.json" "$out.answers.jsonl" "$commit" <<'PY'
import json, sys
run = json.load(open(sys.argv[1]))
r = run["result"]
for kind in ("prompt", "eval"):
    sent = [row for row in run["rows"] if row["kind"] == kind]
    failed = sum(row["status"] != 200 or row["latency_ms"] is None for row in sent)
    if sent and failed > min(len(sent) - 1, max(1, len(sent) / 4)):  # more than a quarter
        sys.exit(f"{failed} of {len(sent)} requests got no answer: check START, URL and adapter.py beside measure.sh")
print(json.dumps({"p99": round(r["p99_ms"] / 1000, 3), "cost": round(r["cost_usd_per_request"] or 0, 6),
                  "failures": r["errors"], "words": r["typical_words"], "code": round(r["with_code"], 4),
                  "quality": round(r["eval_pass_rate"], 4), "commit": sys.argv[3], "answers": sys.argv[2]}))
PY
