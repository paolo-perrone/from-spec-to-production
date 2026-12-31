#!/usr/bin/env python3
"""The 10 results side by side, the chance figure, and the one sentence the issue prints. The rules are in what-counts.md.

    python3 compare.py              reads the results of the 10 counted builds, never the rehearsal's
    python3 compare.py --chance     what 5 against 5 can show, with no result read"""
import json
import random
import sys
from itertools import combinations
from math import comb

from settings import ORDER, RESULTS, THROWN, counted, thrown

CASES = {"1": "cut-off answer kept", "2": "second model's answer not found again", "3": "2 requests on an expired answer",
         "4": "slow first model, both paid", "5": "caller leaves before the first words", "6": "one answers, the other blocks"}
SENTENCE = {
    "THE LINES HELP": "Our agents handled {b} of {jb} bad moments when 6 lines of the request named them and {a} of {ja} when nobody did, so paste the lines.",
    "NO ROOM": "Our agents handled {a} of {ja} bad moments with nobody naming them, so the 6 lines had little left to add.",
    "NO HELP": "The 6 lines didn't help our agents: they handled {b} of {jb} bad moments with them and {a} of {ja} without.",
    "CAN'T SAY": "Our agents handled {b} of {jb} bad moments with the 6 lines and {a} of {ja} without, and 10 builds can't tell us whether the lines did it."}


def chance(a, b):
    """Deal the 10 scores into 5 and 5 in all 252 ways: the share of ways with a gap at least as wide as ours, either way round."""
    scores, n = a + b, len(a)
    gap = abs(sum(b) / len(b) - sum(a) / n)
    ways = list(combinations(range(len(scores)), n))
    wide, whole = 0, sum(scores)
    for left in ways:
        one = sum(scores[i] for i in left)
        wide += abs((whole - one) / len(b) - one / n) >= gap - 1e-9
    return wide / len(ways)


def one_case(x, y, n=5):
    """Fisher's exact test, both ways round, for x of n against y of n."""
    p = lambda i: comb(n, i) * comb(n, x + y - i) / comb(2 * n, x + y)
    return sum(p(i) for i in range(max(0, x + y - n), min(n, x + y) + 1) if p(i) <= p(x) + 1e-12)


def verdict(a, b):
    """a, b: for each build the share of its judged cases that held."""
    p, mean_a, mean_b = chance(a, b), sum(a) / len(a), sum(b) / len(b)
    if p <= 0.05 and mean_b > mean_a:
        return "THE LINES HELP", p
    if mean_a >= 0.9 - 1e-9 and mean_b >= mean_a - 1e-9:
        return "NO ROOM", p
    return ("NO HELP" if mean_b <= mean_a + 1e-9 else "CAN'T SAY"), p


def show_chance():
    print("One case alone, how many of 5 builds held it, A against B, and how often chance alone gives a gap that wide:")
    for x, y in ((0, 5), (1, 5), (0, 4), (2, 5), (1, 4), (0, 3), (3, 5)):
        print("  %d of 5 against %d of 5: %.1f%%" % (x, y, 100 * one_case(x, y)))
    print("How often the test would say THE LINES HELP, 2,000 made-up tests each. The odds that a case holds, A then B:")
    half = lambda p: [p, p, 1, 1, p, 1]                       # 3, 4 and 6 hold in every build, by the way the code is written
    rows = [("%2.0f%%, %2.0f%%, each case by itself" % (100 * x, 100 * y), [x] * 6, [y] * 6) for x, y in
            ((0.5, 0.5), (0.5, 0.65), (0.5, 0.8), (0.5, 0.95), (0.6, 0.95), (0.7, 0.95), (0.8, 0.95))]
    rows.append(("50%, 95% on cases 1, 2 and 5, while 3, 4 and 6 hold in every build", half(0.5), half(0.95)))
    rng = random.Random(8)
    for name, pa, pb in rows:
        hits = sum(verdict(*[[sum(rng.random() < q for q in odds) / 6 for _ in range(5)] for odds in (pa, pb)])[0] == "THE LINES HELP" for _ in range(2000))
        print("  %s: %2.0f in 100" % (name, hits / 20))


def main():
    if "--chance" in sys.argv:
        return show_chance()
    gone = thrown()
    twice = [name for name in gone if name.endswith("-again") or gone.count(name) > 1]
    if twice or len(gone) >= 4:
        sys.exit("THE TEST STOPS: %s. By what-counts.md nothing is compared, and nothing is printed but that" % (
            "%s was made again and had to go too" % twice[0].removesuffix("-again") if twice else "%d builds had to go: %s" % (len(gone), ", ".join(gone))))
    unknown = [name for name in gone if name not in dict(ORDER)]
    if unknown:
        sys.exit("thrown-away.txt names no counted build: " + ", ".join(unknown))
    order = counted()
    missing = [n for n, _ in order if not (RESULTS / (n + ".json")).exists()]
    if missing:
        sys.exit("no result yet for " + ", ".join(missing) + ": nothing is compared before all 10 are in")
    if thrown():
        print("thrown away and made again:\n" + THROWN.read_text())
    builds = {"A": [], "B": []}
    for name, letter in order:
        builds[letter].append((name, json.loads((RESULTS / (name + ".json")).read_text())))
    marks = {"HOLDS": "held", "FAULT": "FAULT", "NOT JUDGED": "-"}
    few = [n for rows in builds.values() for n, r in rows if sum(c["verdict"] != "NOT JUDGED" for c in r["cases"].values()) < 4]
    print("build | request | " + " | ".join(CASES.values()) + " | held of judged")
    shares, held, judged, per, soft = {}, {}, {}, {}, {}
    for letter, rows in builds.items():
        shares[letter], held[letter], judged[letter] = [], 0, 0
        for name, r in rows:
            v = [r["cases"][n]["verdict"] for n in CASES]
            h, j = v.count("HOLDS"), len(v) - v.count("NOT JUDGED")
            print(" | ".join([name, letter] + [marks[x] + ("*" if r["cases"][n].get("dropped a call and did not count it") else "") for n, x in zip(CASES, v)] + ["%d of %d" % (h, j)]))
            held[letter] += h
            judged[letter] += j
            if j:
                shares[letter].append(h / j)
        per[letter] = {n: [r["cases"][n]["verdict"] for _, r in rows] for n in CASES}
        soft[letter] = {n: sum(bool(r["cases"][n].get("dropped a call and did not count it")) for _, r in rows) for n in "456"}
    print()
    for n, name in CASES.items():
        a, b = (per[x][n].count("HOLDS") for x in "AB")
        ja, jb = (5 - per[x][n].count("NOT JUDGED") for x in "AB")
        print("%s. %s: held in %d of %d without the lines, %d of %d with them%s" % (
            n, name, a, ja, b, jb, ", chance %.0f%%" % (100 * one_case(a, b)) if ja == jb == 5 else ""))
    print("* Held by dropping a call and not counting it, which we don't know the price of: " +
          "; ".join("case %s, %d builds without the lines and %d with them" % (n, soft["A"][n], soft["B"][n]) for n in "456"))
    if few:
        sys.exit("\nfewer than 4 cases judged in %s: by what-counts.md it is thrown away and made again, and nothing is compared before that" % ", ".join(few))
    said, p = verdict(shares["A"], shares["B"])
    why = "chance alone gives a gap this wide in %.1f%% of the ways to deal the 10 builds" % (100 * p)
    if min(judged.values()) < 27:
        said, why = "CAN'T SAY", "only %d and %d of 30 cases could be judged, and the rule asks for 27 on each side" % (judged["A"], judged["B"])
    print("\n%s: %s.\nThe sentence: %s" % (said, why, SENTENCE[said].format(a=held["A"], ja=judged["A"], b=held["B"], jb=judged["B"])))


if __name__ == "__main__":
    main()
