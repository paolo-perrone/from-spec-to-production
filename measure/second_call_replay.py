"""Estimate, from the gateway's own log, what examples/second-call-at-81-seconds.patch would have done.

    python -m measure.second_call_replay

It reads the 661 requests of the old code's 3 benchmark runs of 2026-12-16 (planner-test/lines/), calls no model and
costs $0. It is an estimate: nobody has run the patch on Gemini.

The patch starts the second call once the first has run 81 seconds (0.9 of the 90-second deadline), waits for both
calls and counts both. When the first call fails sooner, the second starts at once, as in today's code.

What a log line says (SPEC.md section 4, rule 4): the total time, the cost, and in `errors` each call that failed, in
order, with its reason. So it says which model failed first and why. It never says how long each call took, so every
time of a single call below is worked out, not read.

What the replay assumes:
1. A first call that ran out of time (ServerError 504) took half the time of a request whose 2 calls both did.
2. The second call took the rest of the request's time. Started earlier, it takes as long and ends the same way.
3. The 16 slow requests whose first call failed for another reason don't change. The log doesn't say when that call
   failed. If it failed after 81 seconds, the request would end sooner, never later.
4. A first call that answered after 81 seconds gets a second call it didn't have. Its time and cost are the average of
   the answered second calls the log holds on that model, each one after a first call that ran out of time.
5. A call that failed costs $0, as in the gateway's own count. Google may bill it (SPEC.md section 4, rule 1).
6. Nothing else moves. In a real run, requests that end sooner shift the ones after them, and 2 calls at once may meet
   Google's limit (ClientError 429) more often.
The lines under "If an assumption is wrong" print how far each of 1 to 4 can move the numbers.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = sorted((ROOT / "planner-test" / "lines").glob("run-*.jsonl"))
DEADLINE_S = 90.0  # MODEL_TIMEOUT_S in scripts/measure.sh, which made the 3 runs
WAIT_S = 81.0      # what the patch derives from it: 0.9 of the deadline
SLOW_S = 90.0      # the ticket's "slow": latency_ms above 90000


def mean(values):
    values = list(values)
    return sum(values) / len(values)


def read(paths):
    return [json.loads(line) for path in paths for line in Path(path).read_text(encoding="utf-8").splitlines()]


def seconds(row):
    return row["latency_ms"] / 1000


def ran_out(row, call):
    """Whether the request's first (0) or second (1) failed call ran out of time."""
    return len(row["errors"]) > call and "504" in row["errors"][call]["reason"]


def timeout_totals(rows):
    return [seconds(row) for row in rows if ran_out(row, 0) and ran_out(row, 1)]


def moved(row, first_s, wait_s=WAIT_S):
    """When a request whose first call failed at first_s ends, with its second call started at wait_s at the latest."""
    second_s = seconds(row) - first_s
    return max(first_s, min(first_s, wait_s) + second_s)


def second_calls(rows, model, first_s, failed_too=False):
    """(seconds, cost) of the second calls on `model` that followed a first call that ran out of time."""
    return [(seconds(row) - first_s, row["cost_usd"]) for row in rows
            if ran_out(row, 0) and row["model"] == model and (failed_too or row["status"] == 200)]


def extra(rows, late, calls_on, wait_s=WAIT_S):
    """Average (seconds later, dollars) for each late answer, over the calls `calls_on(other model)` returns."""
    models = {row["model"] for row in rows}
    found = []
    for row in late:
        (other,) = models - {row["model"]}
        calls = calls_on(other)
        found.append((mean(max(seconds(row), wait_s + s) - seconds(row) for s, _ in calls), mean(usd for _, usd in calls)))
    return found


def replay(rows, wait_s=WAIT_S):
    first_s = mean(timeout_totals(rows)) / 2                                     # assumption 1
    timed_out = [row for row in rows if ran_out(row, 0)]
    gains = [seconds(row) - moved(row, first_s, wait_s) for row in timed_out]    # assumption 2
    late = [row for row in rows if not row["errors"] and not row["cached"] and seconds(row) > wait_s]
    added = extra(rows, late, lambda model: second_calls(rows, model, first_s), wait_s)  # assumption 4
    slow = [row for row in rows if seconds(row) > SLOW_S]
    slow_s = sum(map(seconds, slow))
    return {"first_s": first_s, "timed_out": timed_out, "gains": gains, "late": late, "added": added, "slow": slow,
            "slow_before": slow_s / len(slow), "slow_after": (slow_s - sum(gains)) / len(slow),
            "cost": sum(row["cost_usd"] for row in rows)}


def report(rows):
    r = replay(rows)
    first_s, gains, late, added, slow = r["first_s"], r["gains"], r["late"], r["added"], r["slow"]
    totals, n = timeout_totals(rows), len(gains)
    answered = [row for row in r["timed_out"] if row["status"] == 200]
    other = [row for row in slow if not ran_out(row, 0)]
    still = sum(seconds(row) - gain > SLOW_S for row, gain in zip(r["timed_out"], gains))
    later, dollars = sum(s for s, _ in added), sum(usd for _, usd in added)
    percent = lambda usd: 100 * usd / r["cost"]
    out = [
        f"requests: {len(rows)}, over {SLOW_S:.0f} seconds: {len(slow)}",
        f"of those {len(slow)}, first call ran out of time: {n}, failed for another reason: {len(other)}, answered: "
        f"{sum(not row['errors'] for row in slow)}",
        f"a call that ran out of time took {first_s:.1f} s, half of {len(totals)} requests' {2 * first_s:.1f} s",
        "",
        "The estimate, second call at 81 seconds, both waited for",
        f"  the {n} end {mean(gains):.1f} s sooner on average (assumption 1 gives them all one time); later: {sum(g < 0 for g in gains)}",
        f"  of the {n}, {len(answered)} got an answer and {n - len(answered)} got a 502: those {n - len(answered)} fail sooner",
        f"  the {len(slow)} go from {r['slow_before']:.1f} to {r['slow_after']:.1f} s on average; the {n} still over {SLOW_S:.0f} s: {still}",
        f"  second calls today's code would not make: {len(late)} (at the night's patch's 40.5 s: {len(replay(rows, 40.5)['late'])})",
        f"  those {len(late)} requests end later, by {later / len(late):.0f} s on average",
        f"  over all {len(rows)}: {sum(gains):.0f} s saved, {later:.0f} s added",
        f"  cost: ${r['cost']:.2f} becomes ${r['cost'] + dollars:.2f}, {percent(dollars):.1f}% more",
        "",
        "If an assumption is wrong",
    ]

    # 1: neither call of a request can pass the deadline, so the first ones averaged between total - 90 s and 90 s.
    low, high = mean(totals) - DEADLINE_S, DEADLINE_S
    gain = [mean(seconds(row) - moved(row, at) for row in r["timed_out"]) for at in (low, high)]
    out.append(f"  1. the first call ran out of time at {low:.1f} to {high:.1f} s: the {n} end {gain[0]:.1f} to {gain[1]:.1f} s sooner")

    # 2: give each answered second call the time of another one on the same model.
    redrawn = [[seconds(row) - max(first_s, WAIT_S + s) for s, _ in second_calls(rows, row["model"], first_s)] for row in answered]
    sooner, later_share = mean(map(mean, redrawn)), mean(mean(gain < 0 for gain in gains_of_one) for gains_of_one in redrawn)
    out.append(f"  2. a second call that takes {mean(gains):.1f} s longer than the logged one cancels the gain. With the time of another logged")
    out.append(f"     call on its model, the {len(answered)} answers end {sooner:.1f} s sooner on average, and {100 * later_share:.0f}% of them end later than today")

    # 3: the first call failed as late as it can: at the deadline, or where the request ended. When the second call ran
    # out of time, the first one had only the rest.
    best = []
    for row in other:
        at = min(DEADLINE_S, seconds(row) - (first_s if ran_out(row, 1) else 0))
        best.append(seconds(row) - moved(row, at))
    out.append(f"  3. the other {len(other)}: at most {sum(b > 0 for b in best)} could end sooner, by {max(best):.0f} s at most; the {len(slow)} then average "
               f"{r['slow_after'] - sum(best) / len(slow):.1f} s")

    # 4: other calls to draw the extra ones from. A second call that ran out of time took first_s by assumption 1.
    firsts = lambda model: [(seconds(row), row["cost_usd"]) for row in rows if not row["errors"] and row["model"] == model]
    pools = [("the first calls that answered", firsts), ("all the second calls, failed ones too", lambda model: second_calls(rows, model, first_s, True))]
    for name, calls_on in pools:
        got = extra(rows, late, calls_on)
        out.append(f"  4. extra calls like {name}: the {len(late)} end {mean(s for s, _ in got):.0f} s later, "
                   f"{percent(sum(usd for _, usd in got)):.1f}% more cost")
    every = lambda model: firsts(model) + second_calls(rows, model, first_s)
    for word, pick in (("cheapest", min), ("dearest", max)):
        got = extra(rows, late, lambda model: [pick(every(model), key=lambda call: call[1])])
        out.append(f"     every extra call the {word} logged on its model: {percent(sum(usd for _, usd in got)):.1f}% more cost")
    return "\n".join(out)


if __name__ == "__main__":
    print(report(read(LOGS)))
