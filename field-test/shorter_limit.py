"""Count what a shorter time limit on each model call would cut off, from the log lines.

python field-test/shorter_limit.py

The biggest group of failures is the requests whose 2 calls both ran out of time, so a shorter
limit is the first fix to come to mind. This counts the other side: answers that came back on the
first call and took longer than the new limit.

It counts only requests with status 200 and an empty `errors`: they made one model call, so the
request's `latency_ms` stands for that call, the gateway's own time included. A request answered
after a failed call holds one time for 2 calls, and is left out. It reads our 661 lines and no other file: for a log of
yours, docs/debug-from-logs.md, step 6, has the count as one line of jq.
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
DEADLINE_S = 90              # MODEL_TIMEOUT_S on the gateway these lines came from
LIMITS_S = (45, 60, 70, 80)
LINES = 661                  # the 3 runs' whole logs: 220, 221 and 220 (key-counts.txt)


def main(lines_path=HERE / "lines.jsonl"):
    lines = [json.loads(x) for x in open(lines_path, encoding="utf-8")]
    if len(lines) != LINES:
        raise SystemExit(f"{lines_path} holds {len(lines)} request lines and the 3 runs wrote {LINES}: nothing is counted on a short file")
    first = [r for r in lines if r["status"] == 200 and not r["errors"]]
    if any(r["fallback"] or r["cached"] for r in first):
        raise SystemExit("a counted request used the other model or the cache, so its time is not one model call's")
    after = [r for r in lines if r["status"] == 200 and r["errors"]]
    twice = [r for r in lines if r["status"] != 200 and all(e["reason"] == "ServerError 504" for e in r["errors"])]
    waited = [r for r in after if r["errors"][0]["reason"] == "ServerError 504"]
    late = [r for r in lines if r["status"] != 200 and r["errors"][0]["reason"] == "ServerError 504"]
    ends = [r["latency_ms"] / 2000 for r in twice]
    models = sorted({r["model"] for r in first})

    def cut(limit, model=None):
        return sum(1 for r in first if r["latency_ms"] > limit * 1000 and model in (None, r["model"]))

    out = [
        f"answered on the first model call: {len(first)} of {len(lines)} requests, " + ", ".join(f"{sum(1 for r in first if r['model'] == m)} by {m}" for m in models),
        f"  left out, answered after one failed call: {len(after)}",
        f"  the slowest of the {len(first)}: {max(r['latency_ms'] for r in first) / 1000:.1f} seconds, under the {DEADLINE_S}-second limit they ran with",
        "",
        "time limit a call, first answers it would have cut off:",
        *(f"  {t} seconds: {cut(t)} of {len(first)} ({cut(t) / len(first):.0%}); " + ", ".join(f"{cut(t, m)} by {m}" for m in models) for t in LIMITS_S),
        "",
        f"what a shorter limit could win: {len(waited)} answers came only after a first call ran out of time, the fastest after "
        f"{min(r['latency_ms'] for r in waited) / 1000:.0f} seconds; asking the other model sooner could bring up to {len(waited)} of them sooner",
        "",
        "What the lines can't say:",
        "  cut off is not always lost: the gateway would then ask the other model, and no line shows what that call would have given",
        f"    in these lines {len(waited) + len(late)} first calls ran out of time at {DEADLINE_S} seconds; the other model then answered {len(waited)} of them. That is an estimate at best for calls cut sooner",
        f"  whether a second try started sooner would have saved any of the {len(late)} lost requests whose first call ran out of time: {len(twice)} whose second call did too, and {len(late) - len(twice)} whose second call got a 429",
        f"  the exact cut: the {DEADLINE_S}-second limit ended those calls after about {min(ends):.0f} to {max(ends):.0f} seconds, so a new limit may cut a little earlier than counted here: "
        + ", ".join(f"{cut(t - 2)} at {t}" for t in LIMITS_S) + " if it also ends 2 seconds early",
        f"  what a longer limit would have saved: every call was stopped at {DEADLINE_S} seconds",
        "  when the first words of an answer came: a line holds one time, for the whole answer",
    ]
    print("\n".join(out))
    return out


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("this reads our 661 lines and no other file: for a log of yours, see docs/debug-from-logs.md, step 6")
    (HERE / "shorter-limit.txt").write_text("\n".join(main()) + "\n", encoding="utf-8")
