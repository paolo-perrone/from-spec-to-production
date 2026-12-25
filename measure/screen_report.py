"""Read a screening's record, say whether any question needed the bigger model, and pick the eval cases from it.

    python -m measure.screen_report results/build1-eval-screen-4.json
    python -m measure.screen_report results/my-screen.json --cases-out my_cases.jsonl

A screening (python -m measure.run screen-evals) sends each question several times to each model, and once with
quality "auto". This prints the counts Part 4's issue shows. "Clean" means every request for the question came back with
no error and no fallback: only those are counted, because an answer the other model gave says nothing about the model
asked.

--cases-out writes the set of eval cases, with no new model call: up to 10 hard ones, which only the bigger model passes
and auto sends to it, then easy ones, which both models pass on every run, until there are 20 (--cases). It never writes
over a file, and writes nothing when there are too few.

A screening of your own service through 1 or 2 adapters sends no request with "auto", and with 1 it asks one model. The
report then says "not asked" in place of a count.

It also reads the .rows.jsonl file a stopped screening leaves, with the candidates it finished. When the record keeps each
answer's time, it prints each model's slowest one: a deadline shorter than that fails.
"""
import argparse
import json
import sys
from pathlib import Path

from measure.run import select_cases


def runs_in(screened):
    return max((max(c["fast_passes"], c["strong_passes"]) for c in screened), default=0)


def counts(screened):
    runs = runs_in(screened)
    clean = [c for c in screened if c.get("stable", True)]
    fast = [c for c in clean if c["fast_passes"] == runs]
    strong = [c for c in clean if c["strong_passes"] == runs]
    only_strong = [c for c in strong if c["fast_passes"] == 0]
    asked = {x["quality"] for c in screened for x in c.get("answers", [])} or {"fast", "best", "auto"}  # Part 4's keeps no answers
    return {"screened": len(screened), "clean": len(clean), "runs": runs, "fast_every_run": len(fast),
            "strong_every_run": len(strong), "only_strong": len(only_strong),
            "misrouted": len([c for c in only_strong if not c["auto_to_strong"]]),
            "auto_to_strong": len([c for c in clean if c["auto_to_strong"]]),
            "not_asked": sorted({"best", "auto"} - asked)}


def slowest(screened):
    """{quality: the longest latency_ms} of the clean answers each model gave when it was asked by name."""
    times = {}
    for x in (x for c in screened for x in c.get("answers", [])):
        if x["quality"] != "auto" and x["status"] == 200 and not x.get("fallback") and not x.get("cached") and x.get("latency_ms"):
            times[x["quality"]] = max(times.get(x["quality"], 0), x["latency_ms"])
    return times


def read_record(path):
    """The screened candidates of a record, or of the rows a stopped screening left."""
    text = path.read_text(encoding="utf-8")
    if path.name.endswith(".rows.jsonl"):
        return sorted((json.loads(x) for x in text.splitlines() if x.strip()), key=lambda row: row["index"])
    return json.loads(text)["result"]["screened"]


def report(n):
    one, routed = "best" in n["not_asked"], "auto" not in n["not_asked"]
    rows = [("questions screened", n["screened"]), ("clean, every request answered by the model asked", n["clean"]),
            (f"clean, passed by the fast model on all {n['runs']} runs", n["fast_every_run"]),
            (f"clean, passed by the smart model on all {n['runs']} runs", "not asked" if one else n["strong_every_run"]),
            (f"clean, passed by the smart model on all {n['runs']} runs and by the fast model on none",
             "not asked" if one else n["only_strong"]),
            ("clean, sent to the smart model by auto", n["auto_to_strong"] if routed else "not asked")]
    width = max(len(name) for name, _ in rows)
    lines = [f"{name:<{width}}  {value:>4}" for name, value in rows]
    if not n["clean"]:
        lines.append("No question came back clean, so this says nothing about the models: read the errors first.")
    elif one:
        lines.append("Only one model was asked, so this can't say whether any question needs a bigger one.")
    elif n["only_strong"] and not routed:
        lines.append(f"{n['only_strong']} of the questions needed the bigger model. Nothing asked where your service sends them: keep them "
                     "as hard eval cases only if it sends them to that model.")
    elif not routed:
        lines.append("No question here needed the bigger model.")
    elif n["only_strong"]:
        right = n["only_strong"] - n["misrouted"]
        lines.append(f"{n['only_strong']} of the questions needed the bigger model.")
        if right:
            lines.append(f"auto sends {right} of them to it: keep those as hard eval cases.")
        if n["misrouted"]:
            lines.append(f"auto sends {n['misrouted']} of them to the fast model, which fails them: your routing rule misses these. "
                         "They can't be eval cases yet, because they fail today.")
    else:
        lines.append(f"No question here needed the bigger model, and auto sent {n['auto_to_strong']} of {n['clean']} to it.")
    return "\n".join(lines)


def pick(screened, cases):
    """Up to half of ``cases`` hard, the rest easy, or None when the record holds too few."""
    runs = runs_in(screened)
    hard = min(cases // 2, select_cases(screened, runs)["hard_found"])
    chosen = select_cases(screened, runs, hard=hard, easy=cases - hard)
    return None if chosen["short_by"] or not runs else (chosen["cases"], hard)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", help="the record screen-evals wrote")
    p.add_argument("--cases-out", help="also write the eval cases picked from the record to this new file")
    p.add_argument("--cases", type=int, default=20, help="how many eval cases to write (20)")
    a = p.parse_args(argv)
    try:
        screened = read_record(Path(a.file))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"{a.file} is no screening's record: {exc!r}")
    print(report(counts(screened)))
    names = {"fast": "the fast model", "best": "the smart model"}
    for quality, ms in slowest(screened).items():
        print(f"slowest answer of {names[quality]}: {ms / 1000:.1f} s. A deadline shorter than that fails it.")
    if a.cases_out:
        out, picked = Path(a.cases_out), pick(screened, a.cases)
        if out.exists():
            sys.exit(f"{out} exists; an eval set is never overwritten, pick a new --cases-out")
        if picked is None:
            sys.exit(f"the record holds fewer than {a.cases} cases to keep, so nothing was written: screen more questions, "
                     "or ask for fewer with --cases")
        out.write_text("".join(json.dumps(c) + "\n" for c in picked[0]), encoding="utf-8")
        print(f"wrote {out}: {picked[1]} hard and {a.cases - picked[1]} easy cases")


if __name__ == "__main__":
    main()
