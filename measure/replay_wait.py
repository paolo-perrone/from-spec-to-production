"""What would a second model call after WAIT seconds have cost, and bought? Worked out from old request logs, no run.

    python -m measure.replay_wait GATEWAY.log [MORE.log ...] --wait 40.5 60 67.5 70

Part 5's night kept a change that asks the second model once the first has been silent for 40.5 seconds. This replays
requests the old code already answered, with that wait and with longer ones. It is arithmetic on a log, never a
measurement: only a run shows what the second model does, and only Google's bill holds the true cost.

Extra calls. A first model that answered after WAIT would have had a second call started beside it: one extra call.
A first call that failed adds none. The old code asked the second model then too, so the wait only makes that call
start sooner.

Price. Each extra call costs what the second model's answers cost in these logs on the same kind of question: the ones
it answered after the other model, asked first, had failed. With none of those, the average answer's cost.

Time. When a first call ran out of time and the second model answered, that answer starts (the first call's end - WAIT)
seconds sooner. The first call's end is half the shortest request whose 2 calls both ran out of time, or --timeout
when the logs hold none. Every other answer keeps its time. A request that got no answer stays lost.

What the logs can't show, so the cut is "about" and never "at least": that the second model takes as long when it is
asked sooner, and that the added calls slow nothing down and draw no more refusals. The figures hold for all the logs
together, never for each run, and for the old routing only.
"""
import argparse
import json
import math
import sys


def request_lines(lines):
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "request_id" in entry and "status" in entry:
            yield entry


def p99(values):
    """The nearest-rank 99th percentile, as the gateway counts it."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.99 * len(ordered)) - 1)] if ordered else 0.0


def asked_first(row):
    return row["errors"][0]["model"] if row.get("errors") else row["model"]


def ran_out(error):
    return error["reason"].endswith("504")


def replay(rows, wait_s, timeout_s=90.0):
    """The second calls a wait of ``wait_s`` adds to ``rows``, their price, and the time they buy."""
    if len({r["request_id"] for r in rows}) < len(rows):
        raise ValueError("a request is in the logs twice: was one log given 2 times?")
    seconds = lambda r: r["latency_ms"] / 1000.0
    mean = lambda costs: sum(costs) / len(costs)
    answers = [r for r in rows if r["status"] == 200]
    if not answers:
        raise ValueError("no answered request in the logs")
    spent = sum(r["cost_usd"] for r in answers)
    rescues = {}  # the model asked first -> what the other model's answer cost after it failed
    for r in answers:
        if r.get("errors"):
            rescues.setdefault(asked_first(r), []).append(r["cost_usd"])
    price = lambda r: mean(rescues[asked_first(r)]) if asked_first(r) in rescues else spent / len(answers)
    twice = [seconds(r) for r in rows if len(r.get("errors") or []) == 2 and all(map(ran_out, r["errors"]))]
    first_end = min(twice) / 2 if twice else timeout_s

    extra = [r for r in answers if not r.get("errors") and seconds(r) > wait_s]
    sooner = max(0.0, first_end - wait_s)
    new_times = [seconds(r) - (sooner if r.get("errors") and ran_out(r["errors"][0]) else 0.0) for r in answers]
    old, new = p99(map(seconds, answers)), p99(new_times)
    return {"wait_s": wait_s, "requests": len(rows), "answered": len(answers), "extra_calls": len(extra),
            "extra_calls_per_200": 200 * len(extra) / len(rows), "cost_more": sum(map(price, extra)) / spent,
            "p99_old_s": old, "p99_new_s": new, "p99_cut": (old - new) / old}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+")
    parser.add_argument("--wait", nargs="+", type=float, required=True, help="seconds before the second call")
    parser.add_argument("--timeout", type=float, default=90.0,
                        help="when a call runs out of time, in seconds; read only when the logs can't show it")
    args = parser.parse_args(argv)
    rows = []
    for path in args.logs:
        with open(path) as log:
            rows.extend(request_lines(log))
    if not any(r["status"] == 200 for r in rows):
        sys.exit("no answered request in " + ", ".join(args.logs))
    print(f"{len(rows)} requests, {sum(r['status'] == 200 for r in rows)} answered. Worked out from logs, not measured.")
    print("wait       extra calls in 200   an answer costs   slowest 1% of answers")
    for wait_s in args.wait:
        try:
            one = replay(rows, wait_s, args.timeout)
        except ValueError as exc:
            sys.exit(str(exc))
        print(f"{wait_s:>5.1f} s   {one['extra_calls_per_200']:>10.0f}           +{one['cost_more']:<5.1%}           "
              f"{one['p99_old_s']:.1f} s to {one['p99_new_s']:.1f} s, about {one['p99_cut']:.0%} sooner")


if __name__ == "__main__":
    main()
