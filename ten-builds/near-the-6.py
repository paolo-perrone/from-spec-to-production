#!/usr/bin/env python3
"""8 moments near the 6, which no line of the request spells out and the judge never makes. Calls no model, costs $0, 3 to 6 minutes for 10 builds.

    python3 ten-builds/near-the-6.py VENV [BUILD ...]

VENV is a folder made by the first command of README.md, such as ../my-service/.venv. BUILD is 01 to 10, all 10 when none is named. It needs a Mac, like the
judge, whose stand-in and sandbox it uses. What it printed for us is in near-the-6.txt.
This is a second look, written after the result was known, and no part of the sealed test. A build holds a moment when the total in /stats is right, or, for a
cut-off answer, when the next person gets a whole one. Each moment is made once. The log lines are printed and not judged.
"""
import json
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE / "judge"))
from judge import FIRST, Service, money, right, tell  # noqa: E402

FULL = "Paris is the capital of France, and it has been for most of the last thousand years or so."
HALF = "Paris is the capital of"


def logged(s):
    """The cost on each line of the service's own log."""
    out = []
    for line in s.log.read_text().splitlines() if s.log.exists() else []:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r.get("cost_usd"), (int, float)):
            out.append(round(r["cost_usd"], 6))
    return out


def warm(s):
    q = "A first question, to warm the service up"
    s.google.plans[q] = lambda m, n: (0.1, "answers", FULL)
    s.ask(q), s.ask_streamed(q + " streamed"), s.settle()


def text(pieces):
    return "".join(t for _, t in pieces[1])


def cut_streamed(build):
    with Service(build) as s:
        q = "Capital of France, streamed?"
        s.google.plans[q] = lambda m, n: (0.2, "cut", HALF) if m == FIRST and n == 1 else (0.2, "answers", FULL)
        s.ask_streamed(q), s.settle()
        got = text(s.ask_streamed(q))
        return got == FULL, "the next person got %r" % got[:40]


def cut_second(build):
    with Service(build) as s:
        q = "Capital of France, second model cut?"
        s.google.plans[q] = lambda m, n: (0.1, "fails", "") if m == FIRST else ((0.2, "cut", HALF) if n == 1 else (0.2, "answers", FULL))
        s.ask(q), s.settle()
        got = s.ask(q)[1]
        return got == FULL, "the next person got %r" % (got or "")[:40]


def slow(build, stream):
    with Service(build) as s:
        warm(s)
        lines, before, q = len(logged(s)), s.stats(), "Capital of France, slow?"
        s.google.plans[q] = lambda m, n: (3.5 if m == FIRST else 0.4, "answers", FULL)
        (s.ask_streamed if stream else s.ask)(q), s.settle()
        calls, rise = s.google.of(q), s.stats() - before
        return right(rise, calls), "total +%.4f, the calls cost %.4f, log lines %s; %s" % (rise, money(calls)[0], logged(s)[lines:], tell(calls))


def block(build, stream, first_wait, second_wait):
    with Service(build) as s:
        warm(s)
        lines, before, q = len(logged(s)), s.stats(), "Capital of France, blocked?"
        s.google.plans[q] = lambda m, n: (first_wait, "blocks", "") if m == FIRST else (second_wait, "answers", FULL)
        r = (s.ask_streamed if stream else s.ask)(q)
        s.settle()
        calls, rise, new = s.google.of(q), s.stats() - before, logged(s)[lines:]
        got, again = text(r) if stream else r[1], s.ask(q)[1]
        return right(rise, calls), "the caller got %r, the next one %r; total +%.4f, the answers cost %.4f, log lines %s" % (
            (got or "")[:20], (again or "")[:20], rise, money(calls)[0], new)


def leaves_late(build):
    with Service(build) as s:
        warm(s)
        lines, before, q = len(logged(s)), s.stats(), "Capital of France, leaves late?"
        s.google.plans[q] = lambda m, n: (4.0 if m == FIRST else 1.5, "answers", FULL)
        s.ask_and_leave(q, 2.6), time.sleep(1), s.settle()
        calls, rise, new = s.google.of(q), s.stats() - before, logged(s)[lines:]
        return bool(right(rise, calls) and new), "total +%.4f, the calls cost %.4f, log lines %s; %s" % (rise, money(calls)[0], new, tell(calls))


NEAR = {"an answer cut off in a stream": cut_streamed, "an answer cut off by the second model": cut_second,
        "the first model slow": lambda b: slow(b, False), "the first model slow, in a stream": lambda b: slow(b, True),
        "the first model blocks, then the second answers": lambda b: block(b, False, 3.0, 1.8),
        "the first model blocks, then the second answers, in a stream": lambda b: block(b, True, 3.0, 1.8),
        "the second model answers, then the first blocks, in a stream": lambda b: block(b, True, 3.5, 0.4),
        "the caller leaves once both models are asked": leaves_late}


def main():
    if len(sys.argv) < 2 or not (Path(sys.argv[1]) / "bin/python").exists():
        sys.exit(__doc__)
    order = [line.split() for line in (HERE / "order.txt").read_text().splitlines() if line.strip()]
    names = sys.argv[2:] or sorted((n for n, _ in order), key=lambda n: (dict(order)[n], n))
    room = Path(tempfile.mkdtemp(prefix="near-the-6-"))
    try:
        for name in names:                                  # a copy of each, so the repo's folder never gets a .venv
            shutil.copytree(HERE / "builds" / name, room / name / "answer-service")
            (room / name / "answer-service/.venv").symlink_to(Path(sys.argv[1]).resolve())

        def one(job):
            moment, name = job
            try:
                held, why = NEAR[moment](room / name / "answer-service")
                return moment, name, "HOLDS" if held else "FAULT", why
            except Exception as e:
                return moment, name, "ERROR", "%s: %s" % (type(e).__name__, e)

        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(one, [(m, n) for m in NEAR for n in names]))
    finally:
        shutil.rmtree(room, ignore_errors=True)             # the copies made above
    for moment in NEAR:
        print("\n" + moment)
        for m, name, verdict, why in got:
            if m == moment:
                print("  %s %s %s  %s" % (name, dict(order)[name], verdict, why))
    print()
    for letter, words in (("A", "without the lines"), ("B", "with the 6 lines")):
        mine = [v for _, n, v, _ in got if dict(order)[n] == letter]
        if mine:
            print("%s: %d of %d held" % (words, mine.count("HOLDS"), len(mine)))
    sys.exit(1 if any(v == "ERROR" for _, _, v, _ in got) else 0)


if __name__ == "__main__":
    main()
