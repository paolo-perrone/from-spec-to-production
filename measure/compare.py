"""Compare a new benchmark result with a baseline: the numbers side by side, then held or worse.

  python -m measure.compare results/bench-baseline-1.json results/bench-baseline-2.json

In a repo of your own, where you copied it (starter/README.md): python3 scripts/compare.py OLD.json NEW.json

It refuses, with exit code 2, a run some of whose answers came from the service's cache, and 2 runs made under different
conditions: a different number of prompts at
once (--workers), different prices, a different prompt or eval file, or a clock read in a different place
(latency_from). It exits 1 when the share of failed requests rose or the eval pass rate fell by a lot, or the cost per
request rose more than 10%, and when the typical answer lost a fifth of its words or a fifth fewer answers hold code (guard
5 of section 10), so it can be a CI step. It gives no faster-or-slower verdict: on the p99 it
prints both values, because one run against one is a difference, not a verdict (SPEC.md, section 10).
Otherwise it exits 0.

"Held" says the new run is no worse than the old one, and never that either is good enough. Give your own limits for that,
and the new run fails when it is over one, whatever the baseline did:

  python -m measure.compare results/bench-baseline-1.json results/bench-baseline-2.json --max-errors 2 --max-p99 60

An eval case that got no answer counts as failed, as the issue counts it. When cases with no answer explain the whole
fall of the pass rate, it says so: read those errors first.

One run against one moves when nothing changed: Gemini's own errors and speed change from hour to hour. In Part 5, 3 runs of
the same code lost 5, 15 and 31 of 200 requests, and passed 0.85, 0.85 and 1.00 of the eval cases. So when the errors or the
eval pass rate got worse by no more than those runs moved, 13 points and 0.15, this says NOT CLEAR and exits 3. Beyond that it
says WORSE and exits 1. The cost has one limit, 10%, though those runs' costs were 26% apart. A CI step fails on a 3 as on a 1; to let a 3 pass, end the command with: || [ $? -eq 3 ]
To settle a 3, make 3 runs of each side, old and new in turn, and judge them with python -m measure.run accept.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICE_KEYS = ("fast_input_per_m", "fast_output_per_m", "strong_input_per_m", "strong_output_per_m")
MODEL_KEYS = ("fast_model", "strong_model")
COST_CEILING = 1.10
USERS_FLOOR = 0.8
P99_NOTE = "p99: one run each is a difference, not a verdict."
ERRORS_MOVED, EVALS_MOVED = 0.13, 0.15  # how far 3 runs of our same code were apart: results/part5-old-1.json to 3, on main.
# In your own repo, put how far 3 runs of your unchanged service are apart in their place.
JUDGE = "python -m measure.run accept" if (Path(__file__).parent / "run.py").exists() else "keep the new code when its slowest p99 beats the old code's fastest"
NOT_CLEAR_NOTE = f"""One run against one can't tell this from chance: 3 runs of the course's gateway moved as much with no change in its code.
To settle it, make 3 runs of each side, old and new in turn: {JUDGE}"""


def _file_name(path):
    """A prompt or eval file as the repo names it, whether the run recorded it absolute or relative."""
    if not path:
        return None
    p = Path(path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return p.as_posix()
    return p.as_posix()


def conditions(data):
    """What must match for 2 runs to compare."""
    log, result = data.get("log", {}), data.get("result", data)
    return {
        "prompts at once (--workers)": log.get("workers", 1),
        "prices": {k: v for k, v in data.get("prices", {}).items() if k in PRICE_KEYS},
        "prompt file": log.get("prompts_sha256") or _file_name(log.get("prompts")),
        "eval file": log.get("evals_sha256") or _file_name(log.get("evals")),
        "where each request's time was read": log.get("latency_from", "service"),
        "requests": result.get("requests"),
        "answers streamed": bool(result.get("stream", False)),
    }


def mismatches(base, new):
    """The conditions on which 2 runs differ. A file is compared by its hash when both runs recorded one."""
    a, b = conditions(base), conditions(new)
    # The 4 prices always count; a model id only when both runs recorded it (--fast-model is optional).
    for key in MODEL_KEYS:
        x, y = base.get("prices", {}).get(key), new.get("prices", {}).get(key)
        if x is not None and y is not None:
            a[key], b[key] = x, y
    for key, log_key in (("prompt file", "prompts"), ("eval file", "evals")):
        if not (base.get("log", {}).get(f"{log_key}_sha256") and new.get("log", {}).get(f"{log_key}_sha256")):
            a[key] = _file_name(base.get("log", {}).get(log_key))
            b[key] = _file_name(new.get("log", {}).get(log_key))
    return [(k, a[k], b[k]) for k in a if a[k] != b[k]]


def from_the_cache(name, data):
    """Why a run whose answers partly came from a cache can't be judged, or None. No 2 prompts of a run are the same, so
    a cached answer is an earlier run's: it took no time and cost nothing."""
    r = data.get("result", data)
    evals = r.get("eval_cached") or sum(bool(x.get("cached")) for x in data.get("rows") or [] if x["kind"] == "eval")
    share = f"{r['cache_hit_rate']:.0%} of the answers" if r.get("cache_hit_rate") else f"{evals} of the eval answers" if evals else None
    return share and (f"{share} in {name} came from the service's cache, so it measures an earlier run: start a "
                     "new instance, or wait until the cache forgets, and run it again")


def eval_counts(data):
    """(cases passed, cases with no answer, cases), or None for a run from before the benchmark counted them."""
    rows = [r for r in data.get("rows") or [] if r["kind"] == "eval"]
    lost = data["result"].get("eval_no_answer")
    if not rows or lost is None:
        return None
    return round(data["result"]["eval_pass_rate"] * len(rows)), lost, len(rows)


def no_answer_note(base, new):
    """A sentence when the eval pass rate fell only by cases that got no answer."""
    a, b = eval_counts(base), eval_counts(new)
    if not a or not b or not b[1] or new["result"]["eval_pass_rate"] >= base["result"]["eval_pass_rate"]:
        return None
    if a[2] == b[2] and b[0] + b[1] >= a[0]:
        return f"  {b[1]} of the {b[2]} eval cases got no answer, and that explains the whole fall: no more answers were wrong."
    return f"  {b[1]} of the {b[2]} eval cases got no answer, and the fall is larger than that."


def over(new, max_errors, max_p99):
    """The reader's own limits the new run is over."""
    r, out = new["result"], []
    if max_errors is not None and r["error_rate"] * 100 > max_errors:
        out.append(f"{r['error_rate']:.1%} of requests failed, and your limit is {max_errors:g}%")
    if max_p99 is not None and r["p99_ms"] / 1000 > max_p99:
        out.append(f"the p99 is {r['p99_ms'] / 1000:.1f} s, and your limit is {max_p99:g} s")
    return out


def lost_note(base, new):
    """A sentence when requests of either run never reached the service: they are in no error rate."""
    a, b = base["result"].get("lost") or 0, new["result"].get("lost") or 0
    if a or b:
        return (f"Lost on the way: {a} and {b} requests never reached the service. They count as no error of it: check the "
                "connection, and whether the service was up.")
    return None


def within_chance(line, base, new):
    """True for a line of worse() about errors or evals that got worse by no more than 3 runs of unchanged code moved."""
    rb, rn = base["result"], new["result"]
    if line.startswith("errors rose"):
        return round(rn["error_rate"] - rb["error_rate"], 6) <= ERRORS_MOVED
    return line.startswith("eval pass rate fell") and round(rb["eval_pass_rate"] - rn["eval_pass_rate"], 6) <= EVALS_MOVED


def worse(base, new):
    """The guards that broke: errors rose, the eval pass rate fell, the cost rose more than 10%, or users got a fifth less."""
    rb, rn = base["result"], new["result"]
    broke = []
    if rn["error_rate"] > rb["error_rate"]:
        broke.append(f"errors rose: {rb['errors']} to {rn['errors']} of {rn['requests']}")
    if rn["eval_pass_rate"] < rb["eval_pass_rate"]:
        broke.append(f"eval pass rate fell: {rb['eval_pass_rate']:.2f} to {rn['eval_pass_rate']:.2f}")
    cb, cn = rb.get("cost_usd_per_request"), rn.get("cost_usd_per_request")
    if cb is not None and cn is not None and cn > COST_CEILING * cb:
        broke.append(f"cost per request rose more than 10%: ${cb:.4f} to ${cn:.4f}")
    if None not in (rb.get("typical_words"), rn.get("typical_words")) and rn["typical_words"] < USERS_FLOOR * rb["typical_words"]:
        broke.append(f"the typical answer lost a fifth or more of its words: {rb['typical_words']} to {rn['typical_words']}")
    if None not in (rb.get("with_code"), rn.get("with_code")) and rn["with_code"] < USERS_FLOOR * rb["with_code"]:
        broke.append(f"a fifth or more of the answers with code are gone: {rb['with_code']:.0%} to {rn['with_code']:.0%}")
    return broke


def table(base, new):
    rb, rn = base["result"], new["result"]
    sec = lambda ms: f"{ms / 1000:.1f} s"
    cost = lambda c: "not recorded" if c is None else f"${c:.4f}"
    rows = [
        ("requests", str(rb["requests"]), str(rn["requests"])),
        ("errors", f"{rb['errors']} ({rb['error_rate']:.1%})", f"{rn['errors']} ({rn['error_rate']:.1%})"),
        ("p50", sec(rb["p50_ms"]), sec(rn["p50_ms"])),
        *([("p90", sec(rb["p90_ms"]), sec(rn["p90_ms"]))] if "p90_ms" in rb and "p90_ms" in rn else []),
        ("p99", sec(rb["p99_ms"]), sec(rn["p99_ms"])),
        ("uncached p99", sec(rb["p99_ms_uncached"]), sec(rn["p99_ms_uncached"])),
        *([("p99, waited here", sec(rb["p99_wall_ms"]), sec(rn["p99_wall_ms"]))] if "p99_wall_ms" in rb and "p99_wall_ms" in rn else []),
        *([("fallbacks", str(rb["fallbacks"]), str(rn["fallbacks"]))] if "fallbacks" in rb and "fallbacks" in rn else []),
        ("cost per request", cost(rb.get("cost_usd_per_request")), cost(rn.get("cost_usd_per_request"))),
        ("eval pass rate", f"{rb['eval_pass_rate']:.2f}", f"{rn['eval_pass_rate']:.2f}"),
        ("typical answer", *(f"{r['typical_words']} words" if "typical_words" in r else "not recorded" for r in (rb, rn))),
        ("answers with code", *(f"{r['with_code']:.0%}" if "with_code" in r else "not recorded" for r in (rb, rn))),
    ]
    lost = [x[1] if x else "not recorded" for x in (eval_counts(base), eval_counts(new))]
    if any(x not in (0, "not recorded") for x in lost):
        rows.append(("evals, no answer", *map(str, lost)))
    return [f"{'':18}{'baseline':>14}{'new':>14}"] + [f"{name:18}{a:>14}{b:>14}" for name, a, b in rows]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("baseline", help="the result file every later run is measured against")
    p.add_argument("new", help="the new result file")
    p.add_argument("--max-errors", type=float, metavar="PERCENT", help="the most requests that may fail in the new run, such as 2")
    p.add_argument("--max-p99", type=float, metavar="SECONDS", help="the longest p99 the new run may have, such as 60")
    a = p.parse_args(argv)
    try:
        base, new = (json.loads(Path(f).read_text()) for f in (a.baseline, a.new))
    except (OSError, ValueError) as exc:
        print(f"REFUSED: cannot read a result file: {exc}", file=sys.stderr)
        return 2

    cached = [x for x in (from_the_cache(a.baseline, base), from_the_cache(a.new, new)) if x]
    if cached:
        print("REFUSED: " + "\n  ".join(cached), file=sys.stderr)
        return 2
    differ = mismatches(base, new)
    if differ:
        print("REFUSED: these 2 runs were made under different conditions, so their numbers do not compare:",
              file=sys.stderr)
        for key, x, y in differ:
            print(f"  {key}: {json.dumps(x)} in the baseline, {json.dumps(y)} in the new run", file=sys.stderr)
        return 2

    for name, data in (("baseline", base), ("new run", new)):
        if data.get("log", {}).get("note"):
            print(f"{name}: {data['log']['note']}")
    print("\n".join(table(base, new)))
    print(P99_NOTE)
    if not (base.get("log", {}).get("prompts_sha256") and new.get("log", {}).get("prompts_sha256")):
        print("Prompt and eval files compared by name only: a run here records no hash of them.")
    cost_compared = None not in (base["result"].get("cost_usd_per_request"),
                                 new["result"].get("cost_usd_per_request"))
    if not cost_compared:
        print("Cost not compared: one of the runs recorded none.")
    if lost_note(base, new):
        print(lost_note(base, new))
    broke, limits = worse(base, new), over(new, a.max_errors, a.max_p99)
    unsure = [line for line in broke if within_chance(line, base, new)]
    for line in broke:
        print(("NOT CLEAR: " if line in unsure else "WORSE: ") + line)
        if line.startswith("eval pass rate") and no_answer_note(base, new):
            print(no_answer_note(base, new))
    for line in limits:
        print("OVER YOUR LIMIT: " + line)
    if broke:
        if unsure:
            print(NOT_CLEAR_NOTE)
        return 3 if unsure == broke and not limits else 1
    users = all(k in r for r in (base["result"], new["result"]) for k in ("typical_words", "with_code"))
    held = ["errors", "eval pass rate"] + ["cost"] * cost_compared + ["what users get"] * users
    print("Held: " + ", ".join(held[:-1]) + " and " + held[-1] + ".")
    return 1 if limits else 0


if __name__ == "__main__":
    sys.exit(main())
