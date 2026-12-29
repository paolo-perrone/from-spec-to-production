"""Count which failed requests a retry could reach, from the log lines, before any code is written.

python field-test/reach.py

The fix under test: when both model calls come back turned away (a 429) less than WITHIN_S
seconds after the request arrived, wait WAIT_S seconds and call the routed model once more. It reads our answer key and our 661 lines, and no other file: for a
log of yours, docs/debug-from-logs.md, step 6, has the count as one line of jq.
"""
import json
import pathlib
import statistics
import sys

HERE = pathlib.Path(__file__).parent
WITHIN_S = 60     # a pick, not a measurement
WAIT_S = 2        # a pick, not a measurement
DEADLINE_S = 90   # MODEL_TIMEOUT_S on the gateway these lines came from


def main(key_path=HERE / "key.jsonl", lines_path=HERE / "lines.jsonl"):
    key = [json.loads(x) for x in open(key_path, encoding="utf-8")]
    lines = [json.loads(x) for x in open(lines_path, encoding="utf-8")]
    answered = [r for r in lines if r["status"] == 200]
    typical = statistics.median(r["latency_ms"] for r in answered if not r["errors"]) / 1000
    slowest = max(r["latency_ms"] for r in answered) / 1000
    timed_out_twice = [k for k in key if k["class"] == "both ran out of time"]
    turned_away = [k for k in key if "turned away" in (k["hydrogen"], k["neon"])]
    both = [k for k in key if k["class"] == "both turned away"]
    early = [k for k in both if k["seconds"] < WITHIN_S]
    runs = sorted({k["run"] for k in key})
    out = [
        f"requests that got no answer: {len(key)}",
        f"  both calls ran out of time, so no retry of a turned-away call reaches them: {len(timed_out_twice)}",
        f"  at least one call turned away: {len(turned_away)}",
        f"  both calls turned away: {len(both)}",
        f"  both turned away less than {WITHIN_S} seconds after the request arrived: {len(early)}, by run: "
        + ", ".join(str(sum(1 for k in early if k["run"] == n)) for n in runs),
        "",
        f"a typical answer with no failed call took {typical:.1f} seconds",
        f"the longest a retried request can take: {WITHIN_S} + {WAIT_S} + {DEADLINE_S} = {WITHIN_S + WAIT_S + DEADLINE_S} seconds",
        f"the slowest answer the old code gave: {slowest:.1f} seconds",
        f"answered requests whose line lists 2 failed calls, in the old code's lines: {sum(1 for r in answered if len(r['errors']) >= 2)}",
        "  so a line with status 200 and 2 failed calls is a request the retry saved, with no old run to compare",
    ]
    print("\n".join(out))
    return out


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("this reads our 661 lines and no other file: for a log of yours, see docs/debug-from-logs.md, step 6")
    (HERE / "reach.txt").write_text("\n".join(main()) + "\n", encoding="utf-8")
