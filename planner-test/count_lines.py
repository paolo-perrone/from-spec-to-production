"""Count a gateway's request log lines, the way the planner's ticket is written from them.

python planner-test/count_lines.py LOG.jsonl [LOG.jsonl ...]

Each line is one request as the gateway logs it (SPEC.md section 4, rule 4). Prints how many
requests got no answer, by status and by the reason of each failed model call, how many took
over 90 seconds, how many did both, and how many needed the other model.
"""
import collections
import json
import sys

if len(sys.argv) < 2:
    sys.exit(__doc__)
lines, no_answer, over_90, both, fallback = 0, 0, 0, 0, 0
status = collections.Counter()
reasons = collections.Counter()
for path in sys.argv[1:]:
    for raw in open(path, encoding="utf-8"):
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        row = json.loads(raw)
        if "request_id" not in row:
            continue
        lines += 1
        status[row.get("status")] += 1
        if row.get("status") != 200:
            no_answer += 1
        if (row.get("latency_ms") or 0) > 90_000:
            over_90 += 1
            both += row.get("status") != 200
        if row.get("fallback"):
            fallback += 1
        for err in row.get("errors") or []:
            reasons[err.get("reason")] += 1
if not lines:
    sys.exit("no request line in: " + " ".join(sys.argv[1:]))
print(f"request lines: {lines}")
print(f"no answer (status other than 200): {no_answer}")
print(f"by status: {dict(sorted(status.items(), key=lambda kv: str(kv[0])))}")
print(f"over 90 seconds: {over_90}")
print(f"both, no answer and over 90 seconds: {both}")
print(f"needed the other model (fallback): {fallback}")
print(f"failed model calls by reason: {dict(reasons.most_common())}")
