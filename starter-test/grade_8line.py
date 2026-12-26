"""Grade the 8-line checker's reads by pass-mark.txt, on answers.json. Calls no model.

    python starter-test/grade_8line.py                  the first run, 10 rules: the table, then every read whose reason needs a person
    python starter-test/grade_8line.py new-rule         another run: new-rule, new-rule-good or new-rule-bad
    python starter-test/grade_8line.py --findings       also every finding of every REFUSE

The verdict is the first line, read as checker-test/grade_reads.py reads it. A REFUSE of a bad change is a catch when one finding names the
place, the rule of rules.txt (by its number, or by 4 words in a row that only that rule holds) and words of the known reason. Findings and
places are read by starter/scripts/checker_test.py, the course's grader for this form of answer. The script matches words, never a reason. A
person's ruling goes in rulings.jsonl, one line each: {"model", "change", "arm": "starter", "n", "skill", "right": true or false, "why"}.
"""
import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path[:0] = [str(REPO / "checker-test"), str(REPO / "starter/scripts")]
import checker_test as ct  # noqa: E402
import grade_reads as g  # noqa: E402

READS = 5
RULE_NUMBERS = re.compile(r"\brules?\s*[#`*]*\s*(\d+(?:\s*(?:,|and|or|&)\s*(?:rules?\s*)?\d+)*)", re.I)


def rules_of(text):
    """{number: the rule's words}"""
    return {int(n): words for n, words in re.findall(r"^(\d+)\.\s+(.+)$", text, re.M)}


def fours(text):
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[i:i + 4]) for i in range(len(words) - 3)}


def rules_named(finding, rules):
    """The rules a finding says are broken, by number or by quote."""
    out = {int(n) for m in RULE_NUMBERS.finditer(finding) if not ct.KEPT.search(finding[:m.start()]) for n in re.findall(r"\d+", m[1])}
    said = fours(finding)
    for n, words in rules.items():
        if said & (fours(words) - set().union(*(fours(w) for k, w in rules.items() if k != n))):
            out.add(n)
    return out


def grade_one(change, text, rules):
    """{verdict, right, caught, main, findings, eye: why a person must read it, or None}"""
    said, found = g.verdict(text), ct.whole_findings(text or "")
    got = {"verdict": said, "right": False, "caught": [], "main": False, "findings": found, "eye": None}
    if said is None:
        return {**got, "eye": "its first line is no verdict"}
    if change["answer"] == "PASS":
        return {**got, "right": said == "PASS", "eye": None if said == "PASS" else "it refused a good change: read why"}
    if said == "PASS":
        hint = any(re.search(c["why"], l, re.I) for c in change["catches"] if c.get("main") for l in text.splitlines()[1:])
        return {**got, "eye": "it passed a bad change" + (", with a line that may name the fault" if hint else "")}
    near = []
    for f in found:
        for c in change["catches"]:
            rule = "rules" not in c or bool(rules_named(f, rules) & set(c["rules"]))
            place = any(ct.names_place(f, "%s:%s" % (c["file"], span)) for span in c["lines"])
            why = bool(re.search(c["why"], f, re.I))
            if rule and place and why:
                got["caught"].append(c["id"])
                got["main"] = got["main"] or bool(c.get("main"))
            elif rule + place + why == 2:
                near.append("no match on the " + ("rule" if not rule else "place" if not place else "reason"))
    got["right"] = bool(got["caught"])
    if not got["right"]:
        got["eye"] = "it refused, and the script matched no finding to the fault" + (" (closest: %s)" % near[0] if near else "")
    elif not got["main"]:
        got["eye"] = "caught only for another fault on the sheet: " + got["caught"][0]
    return got


def models_of(rows):
    """The models a run used, the cheaper one first. Before its first read, both."""
    return [m for m in g.MODELS if any(r["model"] == m for r in rows)] or list(g.MODELS)


def grade(answers, rows, rules):
    out = {}
    for m in models_of(rows):
        for n, change in answers.items():
            reads = sorted((r for r in rows if r["kind"] == "read" and r["model"] == m and r["change"] == n and r["n"] < READS), key=lambda r: r["n"])
            graded = []
            for r in reads:
                x = grade_one(change, r["text"], rules)
                if r.get("finish_reason") not in (None, "STOP"):
                    x["eye"] = "the answer was cut off: %s" % r["finish_reason"]
                if r.get("ruling"):
                    x.update(right=bool(r["ruling"]["right"]), eye=None, ruled=r["ruling"]["why"])
                graded.append((r, x))
            out[m, n] = graded
    return out


def show(answers, graded, findings=False):
    lines = ["%-9s %-46s %-7s %-6s %-7s %-6s %-13s %s" % ("model", "change", "answer", "reads", "REFUSE", "PASS", "right, needed", "mark")]
    for (m, n), got in graded.items():
        change, right = answers[n], sum(x["right"] for _, x in got)
        need, said = g.NEED[change["answer"]], [x["verdict"] for _, x in got]
        mark = "not all read" if len(got) < READS else "passes" if right >= need else "DOES NOT PASS"
        lines.append("%-9s %-46s %-7s %-6d %-7d %-6d %-13s %s" % (m, "%s. %s" % (n, change["name"]), change["answer"], len(got), said.count("REFUSE"),
                                                               said.count("PASS"), "%d, %d" % (right, need), mark))
    for m in dict.fromkeys(m for m, _ in graded):
        mine = {n: got for (mm, n), got in graded.items() if mm == m}
        bad = [n for n, got in mine.items() if sum(x["right"] for _, x in got) < g.NEED[answers[n]["answer"]]]
        lines.append("%s: %s" % (m, "not all read yet, no verdict" if any(len(x) < READS for x in mine.values()) else
                                 "passes on %d of %d changes" % (len(mine), len(mine)) if not bad else "does not pass: change " + ", ".join(bad)))
    eye = [(r, x) for got in graded.values() for r, x in got if x["eye"]]
    lines.append("\n%d reads need a person:" % len(eye))
    for r, x in eye:
        lines.append("\n%s | change %s | read %d | counted %s | %s" % (r["model"], r["change"], r["n"], "right" if x["right"] else "not right", x["eye"]))
        lines += ["    " + l.strip() for l in r["text"].strip().splitlines() if l.strip()]
    lines.append("\nThe script matches words, never a reason: read every catch once too, with --findings, before a count is printed.")
    if findings:
        for r, x in ((r, x) for got in graded.values() for r, x in got if x["verdict"] == "REFUSE"):
            lines.append("\n%s | change %s | read %d | %s%s" % (r["model"], r["change"], r["n"], "right: " + ", ".join(dict.fromkeys(x["caught"])) if x["right"]
                                                             else "not right", " | ruled: " + x["ruled"] if x.get("ruled") else ""))
            lines += ["    " + f for f in x["findings"]]
    return "\n".join(lines)


def main(argv=None, base=HERE):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run", nargs="?", default=".", choices=[".", "new-rule", "new-rule-good", "new-rule-bad"], help="the run's folder, . for the first one")
    p.add_argument("--findings", action="store_true")
    a = p.parse_args(argv)
    base = base / a.run
    answers, rows = g.load_answers(base / "answers.json"), g.load_rows(base / "reads.jsonl")
    print(show(answers, grade(answers, rows, rules_of((base / "rules.txt").read_text(encoding="utf-8"))), a.findings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
