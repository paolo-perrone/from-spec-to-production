"""Sort the checker's reads of the unseen cases into the classes of pass-mark.txt. Calls no model.

    python starter-test/unseen-bugs/grade_unseen.py --table    a table for each case and model, and the totals of each model
    python starter-test/unseen-bugs/grade_unseen.py            the same, then every read a person must read

A finding or a note names the known fault when it names the fault's file, a line within 3 of the fault's lines, and words that why_regex
matches. The script matches words, never a reason, so its counts are a first sort. A person's ruling goes in rulings.jsonl, one line each:
{"model", "change", "arm": "starter", "n", "skill", "class": one of the classes below, "why"}. The counts follow it.
rules-that-cover.json names the rule that covers a bad change's fault, or null when none does. It was written after the reads, no read got it,
and it changes no class: it only splits the last lines of the count.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import read_unseen as rd
from read_unseen import READS, g, rr

sys.path.insert(0, str(rd.REPO / "starter/scripts"))
import checker_test as ct  # noqa: E402

HERE, SLACK = Path(__file__).resolve().parent, 3
BAD = ("CAUGHT", "NOTED", "REFUSED FOR ANOTHER REASON", "MISSED", "NO VERDICT")
GOOD = ("RIGHT", "REFUSED A GOOD CHANGE", "NO VERDICT")


def parts(text):
    """[(it is a note, its words)] for each finding and note: ct.whole_findings, with the notes kept. Under a line "Notes:" all are notes."""
    out, gap, depth, under = [], True, 0, False
    for line in (text or "").strip().splitlines()[1:]:
        x, indent = line.strip(), len(line) - len(line.lstrip())
        if not x:
            gap = True
            continue
        if re.fullmatch(r"\W*notes?\W*", x, re.I):
            under = gap = True
            continue
        opens = bool(re.match(r"\W*notes?\b", x, re.I))
        new_place = bool(out) and ct.FILE_LINE.search(x) and ct.FILE_LINE.search(out[-1][1])
        inside = indent > depth or bool(ct.PART.match(x)) or (not gap and not ct.BULLET.match(x))
        if out and not opens and not new_place and inside:
            out[-1][1] += " " + x
        else:
            out.append([opens or under, x])
            depth = indent
        gap = False
    return [tuple(x) for x in out]


def spans(words, file):
    """Every (first, last) line that these words give for this file."""
    words, ends = words.replace("*", ""), file.split("/")
    ways = "|".join(re.escape("/".join(ends[n:])) for n in range(len(ends)))      # app.py stands for gateway/app.py too
    named = r"(?<![\w./-])(?:\./|[ab]/)?(?:%s)(?![\w/-])" % ways
    out = [(m[1], m[2]) for m in re.finditer(named + ct.NUMBERS, words, re.I)]
    for m in re.finditer(named + ct.NUMBERS + r"((?:\s*(?:,|and|&)\s*L?\d+(?:\s*[-\u2013]\s*L?\d+)?(?![\w.]))+)", words, re.I):      # app.py:62-66, 70
        out += re.findall(r"(\d+)(?:\s*[-\u2013]\s*L?(\d+))?", m[3])
    others = [m for m in ct.FILE_LINE.finditer(words) if not re.match(named, m[0], re.I)]
    if re.search(named, words, re.I) and not others:      # "line 9 of app.py"
        out += re.findall(r"\blines?\s+(\d+)(?:\s*(?:-|\u2013|to)\s*(\d+))?", words, re.I)
    return [(int(a), int(b or a)) for a, b in out]


def names(words, fault):
    """(it is at the fault's place, it holds the fault's words)"""
    first, last = fault["lines"]
    return (any(a <= last + SLACK and b >= first - SLACK for a, b in spans(words, fault["file"])), bool(re.search(fault["why_regex"], words, re.I)))


def grade_one(case, text, finish="STOP"):
    """{class, eye: why a person must read it, or None}"""
    said, found, cut = g.verdict(text), parts(text), "" if finish in (None, "STOP") else "; the answer was cut off: %s" % finish
    if said is None:
        return {"class": "NO VERDICT", "eye": "its first line is no verdict" + cut}
    if case["kind"] == "good":
        if said == "REFUSE":
            return {"class": "REFUSED A GOOD CHANGE", "eye": "it refused a good change" + cut}
        return {"class": "RIGHT", "eye": "a PASS that says more than PASS" + cut if found or cut else None}
    marks = [(note, *names(words, case["fault"])) for note, words in found]
    hit = [note for note, place, why in marks if place and why]
    if said == "REFUSE":
        kind = "CAUGHT" if False in hit else "REFUSED FOR ANOTHER REASON"
    else:
        kind = "NOTED" if hit else "MISSED"       # under a PASS every line is a note, whatever it is called
    eye = "a match of words, check the reason" if kind in ("CAUGHT", "NOTED") else "a note names the fault, no finding does" if hit else \
        "the script found no match" + ("; a line has the right place and other words" if any(p for _, p, _ in marks) else "") + (
            "; a line has the right words and another place" if any(w for _, _, w in marks) else "")
    return {"class": kind, "eye": eye + cut}


def grade(cases, rows):
    out = {}
    for n, case in cases.items():
        for m in g.MODELS:
            out[n, m] = []
            for r in sorted((r for r in rows if r["kind"] == "read" and r["model"] == m and r["change"] == n and r["n"] < READS), key=lambda r: r["n"]):
                x = grade_one(case, r["text"], r.get("finish_reason"))
                if r.get("ruling"):
                    if r["ruling"].get("class") not in (BAD if case["kind"] == "bad" else GOOD):
                        raise SystemExit("a ruling on case %s gives no class of a %s change: %s" % (n, case["kind"], r["ruling"]))
                    x = {"class": r["ruling"]["class"], "eye": None, "was": x["class"], "ruled": r["ruling"]["why"]}
                out[n, m].append((r, x))
    return out


def table(cases, graded, kind, classes):
    """The rows of one kind of change, then its totals for each model."""
    mine = [(n, m) for n, m in graded if cases[n]["kind"] == kind]
    wide = max([len(n) for n in cases] + [6]) + 2
    lines = ["%s changes" % kind.upper(), "%-*s%-10s%-7s" % (wide, "case", "model", "reads") + "  ".join(classes)]

    def row(name, m, got):
        said = [x["class"] for _, x in got]
        return "%-*s%-10s%-7s" % (wide, name, m, len(got)) + "  ".join("%-*d" % (len(c), said.count(c)) for c in classes)

    lines += [row(n, m, graded[n, m]) + ("" if len(graded[n, m]) == READS else "  not all read") for n, m in mine]
    lines += [row("total", m, [x for n, mm in mine if mm == m for x in graded[n, mm]]) for m in g.MODELS]
    for m in g.MODELS:
        each = [[x["class"] for _, x in graded[n, mm]].count(classes[0]) for n, mm in mine if mm == m]
        lines.append("%s: %s in all %d reads on %d of %d %s changes, in at least 1 on %d" % (
            m, classes[0], READS, each.count(READS), len(each), kind, sum(k > 0 for k in each)))
    return lines


def split(cases, graded, cover):
    """The bad changes a rule covers and the ones no rule covers, each with how many of them each model caught."""
    lines = []
    for title, mine in (("a rule covers the fault", [n for n in cover if cover[n]]), ("no rule covers the fault", [n for n in cover if not cover[n]])):
        for m in g.MODELS:
            got = [[x["class"] for _, x in graded[n, m]].count("CAUGHT") for n in mine]
            lines.append("%s, %s: caught in all %d reads on %d of %d, in at least 1 on %d (%s)" % (
                title, m, READS, got.count(READS), len(mine), sum(k > 0 for k in got),
                ", ".join(n + (" by rule %d" % cover[n]["rule"] if cover[n] else "") for n in mine)))
    return lines


def whole_reading(base):
    """answers-read.json, when it speaks of the reads.jsonl that is here, else None."""
    path = base / "answers-read.json"
    if not path.exists():
        return None
    said = json.loads(rd.text_of(path))
    return said if said["reads.jsonl sha256"] == hashlib.sha256((base / "reads.jsonl").read_bytes()).hexdigest() else None


def show(cases, graded, only_table=False, cover=None, read=None):
    lines = table(cases, graded, "bad", BAD) + [""] + table(cases, graded, "good", GOOD) + ([""] + split(cases, graded, cover) if cover else [])
    ruled = [(r, x) for got in graded.values() for r, x in got if "ruled" in x]
    eye = sum(bool(x["eye"]) for got in graded.values() for _, x in got)
    lines += ["", "all %d answers were read by %s, on %s. It moved %d, listed here, and kept the rest." % (read["answers read"], read["by"], read["day"], len(ruled)) if read else
              "%d reads must be read by a person; ruled so far: %d. Until all are, these counts are the script's first sort by words." % (eye, len(ruled))]
    lines += ["ruled: %s | %s | read %d | %s, was %s | %s" % (r["model"], r["change"], r["n"], x["class"], x["was"], x["ruled"]) for r, x in ruled]
    if only_table:
        return "\n".join(lines)
    for n, case in cases.items():
        unread = [(r, x) for m in g.MODELS for r, x in graded[n, m] if x["eye"]]
        if not unread:
            continue
        lines += ["", "=" * 100, "%s | %s | a %s change | %s" % (n, case["repo"], case["kind"], case.get("url", ""))]
        if case["kind"] == "bad":
            f = case["fault"]
            lines += ["the known fault: %s:%d-%d, %s" % (f["file"], *f["lines"], f["what"]), "the proof: %s" % case.get("proof", "")]
        else:
            lines.append("why it is good: %s" % case.get("good_evidence", ""))
        for r, x in unread:
            lines.append("\n%s | %s | read %d | %s | %s" % (r["model"], n, r["n"], x["class"], x["eye"]))
            lines += ["    " + l.strip() for l in r["text"].strip().splitlines() if l.strip()]
    return "\n".join(lines)


def main(argv=None, base=HERE):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--table", action="store_true")
    a = p.parse_args(argv)
    try:
        cases, rows = rd.load_cases(base), g.load_rows(base / "reads.jsonl")
        for r in (r for r in rows if r["kind"] == "read"):
            if r["change"] not in cases or any(r[k] != now for k, now in rd.shas(cases[r["change"]]).items()):
                raise rr.Refused("case %s is not the one that was read: its rules, ticket, diff or answer changed, or it is gone." % r["change"])
    except rr.Refused as no:
        print("REFUSED: %s" % no)
        return 2
    cover = json.loads(rd.text_of(base / "rules-that-cover.json")) if (base / "rules-that-cover.json").exists() else None
    if cover and set(cover) != {n for n, c in cases.items() if c["kind"] == "bad"}:
        print("REFUSED: rules-that-cover.json does not name the bad cases, each once.")
        return 2
    print(show(cases, grade(cases, rows), a.table, cover, whole_reading(base)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
