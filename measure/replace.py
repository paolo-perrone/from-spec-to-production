"""Does the new version replace the old one? 3 checks on one run of each, written before either run.

    python -m measure.replace results/old.json results/new.json

It says REPLACE and exits 0 only when all 3 hold. When one doesn't it says KEEP THE OLD ONE and exits 1.

1. Whole answers are not slower. On the prompts both sides answered, each question is a pair, timed on the caller's
   clock (wall_ms). The check fails when the new side is slower on more of them than chance gives: from 113 of 200,
   from 107 of 190. First words are not read here, because a stream always wins them.
2. No right answer turned wrong. A test question the old side got right and the new side answered wrong fails the
   check, once is enough. A test question that got no answer counts as lost, never as wrong. A long one is right when its
   last line holds the known value (measure/right_answer.py). With none to compare the check fails: can't say is a no.
3. Lost answers are not up beyond chance, over the prompts and the test questions together: from 34 when the old side
   lost 21 of 220, from 23 when it lost 12.

"Beyond chance" means chance alone would give a count like this less than 1 time in 20. A small rise in lost answers
passes: one run a side misses a rise from 9 to 14 in 100 most of the time, so REPLACE never means ready (ready.py).

Under the 3 checks it prints the typical length and the share of answers with code, old and new. They decide nothing here:
only the person who waits can say whether a shorter answer is enough.

It refuses, with exit code 2, what can't be compared: a file it can't read, a run with rows or fields missing, one file
given twice, different questions, a different number sent at once, answers that came from a cache, and a run made with
--client-clock, whose rows don't tell an empty answer from a whole one. A run through an adapter is read when the service
reports no time of its own: the benchmark then timed it here, and marked each empty answer as an error. measure.compare
refuses a streamed run beside a plain one, because its times are the gateway's own; these are the caller's.
"""
import argparse
import hashlib
import json
import sys
from math import comb
from pathlib import Path

from measure.right_answer import right

CHANCE = 0.05
NEVER_REACHED = (0, 599)  # gateway/bench.py: no connection, or the sign-in proxy could not deliver the request


class Refused(Exception):
    pass


def slower_by_chance(slower, shared):
    """How often a fair coin gives ``slower`` or more of ``shared``."""
    return sum(comb(shared, k) for k in range(slower, shared + 1)) / 2 ** shared


def lost_by_chance(old_lost, old_asked, new_lost, new_asked):
    """How often ``new_lost`` or more of all the lost requests fall on the new side when both lose alike."""
    lost = old_lost + new_lost
    return (sum(comb(new_asked, k) * comb(old_asked, lost - k) for k in range(new_lost, min(new_asked, lost) + 1))
            / comb(old_asked + new_asked, lost))


def is_lost(row):
    return row["status"] != 200 or bool(row.get("error")) or (row["kind"] == "eval" and not row.get("text"))


def load(path):
    try:
        data = json.loads(Path(path).read_text())
        log, rows, asked = data["log"], data["rows"], data["result"]["requests"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Refused(f"{path} is no result of this benchmark with a row per request ({type(exc).__name__}: {exc})")
    needed = {"kind", "index", "status", "wall_ms"}
    if any(not needed <= r.keys() or r["wall_ms"] is None or (r["kind"] == "eval" and "text" not in r) for r in rows):
        raise Refused(f"{path} has a row with a field missing")
    if not (log.get("prompts_sha256") and log.get("evals_sha256")):
        raise Refused(f"{path} doesn't record which questions it sent")
    if sum(r["kind"] == "prompt" for r in rows) != asked or not asked:
        raise Refused(f"{path} says {asked} prompts and holds {sum(r['kind'] == 'prompt' for r in rows)} rows of them")
    # Through an adapter "client" also means that the service reports no time, and there an empty answer is an error row.
    unmarked = any(r["status"] == 200 and not r.get("error") and r.get("latency_ms") is None for r in rows)
    if log.get("latency_from") == "client" and ("adapter" not in log or unmarked):
        raise Refused(f"{path} was made with --client-clock, which doesn't tell an empty answer from a whole one")
    if any(r.get("cached") for r in rows):
        raise Refused(f"{path} holds answers that came from the service's cache")
    return data


def decide(old, new, cases):
    """[(does it hold, the sentence)] for the 3 checks."""
    for name, key in (("questions", "prompts_sha256"), ("test questions", "evals_sha256"), ("number sent at once", "workers")):
        if old["log"].get(key) != new["log"].get(key):
            raise Refused(f"the 2 runs have different {name}: {old['log'].get(key)} and {new['log'].get(key)}")
    a, b = ({(r["kind"], r["index"]): r for r in side["rows"]} for side in (old, new))
    if a.keys() != b.keys():
        raise Refused("the 2 runs don't hold the same rows")
    if sum(kind == "eval" for kind, _ in a) != len(cases):
        raise Refused(f"the runs hold {sum(kind == 'eval' for kind, _ in a)} test questions and the file {len(cases)}")

    pairs = [(a[k]["wall_ms"], b[k]["wall_ms"]) for k in a
             if k[0] == "prompt" and not is_lost(a[k]) and not is_lost(b[k]) and a[k]["wall_ms"] != b[k]["wall_ms"]]
    if not pairs:
        raise Refused("no prompt was answered on both sides")
    slower = sum(y > x for x, y in pairs)

    is_right = lambda row: right(cases[row["index"]], row["text"])
    evals = [k for k in a if k[0] == "eval" and not is_lost(a[k]) and not is_lost(b[k])]
    before = [k for k in evals if is_right(a[k])]
    turned = [k[1] for k in before if not is_right(b[k])]

    old_lost, new_lost = (sum(map(is_lost, side.values())) for side in (a, b))
    return [
        (slower_by_chance(slower, len(pairs)) >= CHANCE,
         f"whole answers: the new side was slower on {slower} of the {len(pairs)} prompts both answered"),
        (bool(before) and not turned, f"right answers: {len(turned)} of the {len(before)} the old side got right turned "
                     "wrong" + (f" (test questions {', '.join(map(str, turned))}, counted from 0)" if turned else "")),
        (lost_by_chance(old_lost, len(a), new_lost, len(b)) >= CHANCE,
         f"lost answers: {old_lost} of {len(a)} before, {new_lost} of {len(b)} now"),
    ]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--evals", default="evals/cases.jsonl", help="the test questions both runs sent")
    a = p.parse_args(argv)
    try:
        if Path(a.old).resolve() == Path(a.new).resolve():
            raise Refused("the same file was given twice")
        old, new = load(a.old), load(a.new)
        try:
            text = Path(a.evals).read_bytes()
        except OSError as exc:
            raise Refused(f"can't read the test questions: {exc}")
        if hashlib.sha256(text).hexdigest() != old["log"]["evals_sha256"]:
            raise Refused(f"{a.evals} is not the file of test questions the old run sent")
        checks = decide(old, new, [json.loads(line) for line in text.decode().splitlines() if line.strip()])
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    for name, side in (("old", old), ("new", new)):
        print(f"{name}: {side['log'].get('note') or side['log'].get('url')}")
        missed = sum(r["status"] in NEVER_REACHED for r in side["rows"])
        if missed:
            print(f"  {missed} of its requests never reached the service. They count as lost: check the connection first.")
    for held, sentence in checks:
        print(("HOLDS   " if held else "FAILS   ") + sentence)
    for name, side in (("old", old), ("new", new)):
        r = side["result"]
        if None not in (r.get("typical_words"), r.get("with_code")):
            print(f"{name}: typical answer {r['typical_words']:.0f} words, with code {r['with_code']:.0%}")
    replace = all(held for held, _ in checks)
    print("REPLACE" if replace else "KEEP THE OLD ONE")
    return 0 if replace else 1


if __name__ == "__main__":
    sys.exit(main())
