"""Compare a new benchmark result with a baseline: the numbers side by side, then held or worse.

  python -m measure.compare results/bench-baseline-1.json results/bench-baseline-2.json

It refuses, with exit code 2, 2 runs made under different conditions: a different number of prompts at
once (--workers), different prices, a different prompt or eval file, or a clock read in a different place
(latency_from). It exits 1 when the share of failed requests rose, the eval pass rate fell, or the cost per
request rose more than 10%, so it can be a CI step. It gives no faster-or-slower verdict: on the p99 it
prints both values, because one run against one is a difference, not a verdict (SPEC.md, section 10).
Otherwise it exits 0.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICE_KEYS = ("fast_input_per_m", "fast_output_per_m", "strong_input_per_m", "strong_output_per_m")
MODEL_KEYS = ("fast_model", "strong_model")
COST_CEILING = 1.10
P99_NOTE = "p99: one run each is a difference, not a verdict."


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


def worse(base, new):
    """The guards that broke: errors rose, the eval pass rate fell, or the cost rose more than 10%."""
    rb, rn = base["result"], new["result"]
    broke = []
    if rn["error_rate"] > rb["error_rate"]:
        broke.append(f"errors rose: {rb['errors']} to {rn['errors']} of {rn['requests']}")
    if rn["eval_pass_rate"] < rb["eval_pass_rate"]:
        broke.append(f"eval pass rate fell: {rb['eval_pass_rate']:.2f} to {rn['eval_pass_rate']:.2f}")
    cb, cn = rb.get("cost_usd_per_request"), rn.get("cost_usd_per_request")
    if cb is not None and cn is not None and cn > COST_CEILING * cb:
        broke.append(f"cost per request rose more than 10%: ${cb:.4f} to ${cn:.4f}")
    return broke


def table(base, new):
    rb, rn = base["result"], new["result"]
    sec = lambda ms: f"{ms / 1000:.1f} s"
    cost = lambda c: "not recorded" if c is None else f"${c:.4f}"
    rows = [
        ("requests", str(rb["requests"]), str(rn["requests"])),
        ("errors", f"{rb['errors']} ({rb['error_rate']:.1%})", f"{rn['errors']} ({rn['error_rate']:.1%})"),
        ("p50", sec(rb["p50_ms"]), sec(rn["p50_ms"])),
        ("p99", sec(rb["p99_ms"]), sec(rn["p99_ms"])),
        ("uncached p99", sec(rb["p99_ms_uncached"]), sec(rn["p99_ms_uncached"])),
        ("cost per request", cost(rb.get("cost_usd_per_request")), cost(rn.get("cost_usd_per_request"))),
        ("eval pass rate", f"{rb['eval_pass_rate']:.2f}", f"{rn['eval_pass_rate']:.2f}"),
    ]
    return [f"{'':18}{'baseline':>14}{'new':>14}"] + [f"{name:18}{a:>14}{b:>14}" for name, a, b in rows]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("baseline", help="the result file every later run is measured against")
    p.add_argument("new", help="the new result file")
    a = p.parse_args(argv)
    try:
        base, new = (json.loads(Path(f).read_text()) for f in (a.baseline, a.new))
    except (OSError, ValueError) as exc:
        print(f"REFUSED: cannot read a result file: {exc}", file=sys.stderr)
        return 2

    differ = mismatches(base, new)
    if differ:
        print("REFUSED: these 2 runs were made under different conditions, so their numbers do not compare:",
              file=sys.stderr)
        for key, x, y in differ:
            print(f"  {key}: {json.dumps(x)} in the baseline, {json.dumps(y)} in the new run", file=sys.stderr)
        return 2

    print("\n".join(table(base, new)))
    print(P99_NOTE)
    if not (base.get("log", {}).get("prompts_sha256") and new.get("log", {}).get("prompts_sha256")):
        print("Prompt and eval files compared by name only: a run here records no hash of them.")
    cost_compared = None not in (base["result"].get("cost_usd_per_request"),
                                 new["result"].get("cost_usd_per_request"))
    if not cost_compared:
        print("Cost not compared: one of the runs recorded none.")
    broke = worse(base, new)
    for line in broke:
        print("WORSE: " + line)
    if broke:
        return 1
    print("Held: errors, eval pass rate" + (" and cost." if cost_compared else "."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
