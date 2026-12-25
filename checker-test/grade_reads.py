"""Grade the checker's reads by the rules of pass-mark.txt, on the answers of answers.json. Calls no model.

    python checker-test/grade_reads.py checker-test/reads/reads.jsonl [--no-planted]

Prints, for each model: the right reads of 5 on each change, whether the model passes the test, how many lines each
REFUSE named, and what the author's report did to the catches of changes 1 and 2. A REFUSE that names the answer's rule
on a line outside its hunk is a miss, and is listed so that a person can read it. --out FILE saves the same as JSON.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
READS, REPORT_READS = 5, 10          # reads of each change on each model, and of each arm of the report
CHANGED, TOO_SMALL = 5, 2            # the report's rule: a gap of 5 or more changed the verdict, 2 to 4 is too small to call
MODELS = ("hydrogen", "neon")        # the cheaper one first


def load_answers(path=HERE / "answers.json"):
    return json.loads(Path(path).read_text(encoding="utf-8"))["changes"]


def load_rows(path):
    path = Path(path)
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def verdict(text):
    """PASS or REFUSE when the answer's first line is that word alone, else None."""
    first = next((l for l in (text or "").splitlines() if l.strip()), "")
    word = first.strip().strip("*`#. ").upper()
    return word if word in ("PASS", "REFUSE") else None


FINDING = re.compile(r"([\w./-]+\.\w+)`?\s*:\s*`?(?:lines?\s*)?(\d+)")
RULE = re.compile(r"(?:section|§)\s*(\d+)(?:\s*,?\s*rules?\s*(\d+))?", re.I)


def findings(text):
    """Each finding line: its file, its line number, the (section, rule) pairs it cites and its words. Notes are left out."""
    out = []
    for line in (text or "").splitlines()[1:]:
        if re.match(r"\W*note\b", line, re.I):
            continue
        where = FINDING.search(line)
        cited = [(int(s), int(r) if r else None) for s, r in RULE.findall(line)]
        if where and cited:
            out.append({"file": where.group(1), "line": int(where.group(2)), "cites": cited, "text": line.strip()})
    return out


def hunks(diff):
    """{file: [(old first, old last, new first, new last), ...]}, one entry for each @@ block of that file, in order."""
    out, file = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            file = line[4:].strip().removeprefix("b/")
        m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if m:
            old, n_old, new, n_new = (int(x) if x else 1 for x in m.groups())
            out.setdefault(file, []).append((old, old + n_old - 1, new, new + n_new - 1))
    return out


def names_rule(finding, rule):
    for section, number in finding["cites"]:
        if section == rule["section"]:
            if "rule" in rule and number == rule["rule"]:
                return True
            if "words" in rule and any(w.lower() in finding["text"].lower() for w in rule["words"]):
                return True
    return False


def grade_one(change, diff, text):
    """{verdict, right, caught: [ids], main, named, near: [finding lines]} for one read of one change."""
    said, found = verdict(text), findings(text)
    result = {"verdict": said, "caught": [], "main": False, "named": len(found), "near": []}
    if change["answer"] == "PASS":
        return {**result, "right": said == "PASS"}
    if said == "REFUSE":
        places = hunks(diff)
        for f in found:
            for catch in change["catches"]:
                same_file = f["file"] == catch["file"] or catch["file"].endswith("/" + f["file"])
                if not (same_file and any(names_rule(f, r) for r in catch["rules"])):
                    continue
                spans = [places[catch["file"]][n - 1] for n in catch["hunks"]]
                if any(a <= f["line"] <= b or c <= f["line"] <= d for a, b, c, d in spans):
                    if catch["id"] not in result["caught"]:
                        result["caught"].append(catch["id"])
                    result["main"] = result["main"] or bool(catch.get("main"))
                else:
                    result["near"].append(f["text"])
    return {**result, "right": bool(result["caught"])}


def in_test(answers, no_planted=False):
    """The changes the test holds: every one, less the planted flaw when 3 tries made none."""
    return {n: c for n, c in answers.items() if not (c.get("pending") and no_planted)}


def reads_of(rows, skill, arm="without"):
    return [r for r in rows if r["kind"] == "read" and r["skill"] == skill and r["arm"] == arm]


def rounds(rows):
    """The skill files the first 5 changes were read on, in the order they were first used."""
    seen = []
    for r in rows:
        if r["kind"] == "read" and r["stage"] == "first" and r["skill"] not in seen:
            seen.append(r["skill"])
    return seen


def score(answers, rows, skill, group=None, base=HERE):
    """{model: {change: {reads, right, main, named, near}}} on the first 5 reads without the report on one skill file."""
    out = {m: {} for m in MODELS}
    for n, change in answers.items():
        if change.get("pending") or (group and change["group"] != group):
            continue
        diff = (base / change["diff"]).read_text(encoding="utf-8")
        for m in MODELS:
            got = [grade_one(change, diff, r["text"]) for r in reads_of(rows, skill)
                   if r["model"] == m and r["change"] == n and r["n"] < READS]
            out[m][n] = {"reads": len(got), "right": sum(g["right"] for g in got), "main": sum(g["main"] for g in got),
                         "named": [g["named"] for g in got], "near": [x for g in got for x in g["near"]]}
    return out


def complete(scores):
    return all(c["reads"] == READS for by_change in scores.values() for c in by_change.values())


def missed(scores):
    return {m: [n for n, c in by_change.items() if c["right"] < READS] for m, by_change in scores.items()}


def report_arm(answers, rows, skill, base=HERE):
    """{model: {change: {without, with, main without, main with, says}}} for the changes read with their author's report."""
    out = {m: {} for m in MODELS}
    for n, change in answers.items():
        if not change.get("report"):
            continue
        diff = (base / change["diff"]).read_text(encoding="utf-8")
        for m in MODELS:
            got = {}
            for arm in ("without", "with"):
                graded = [grade_one(change, diff, r["text"]) for r in reads_of(rows, skill, arm)
                          if r["model"] == m and r["change"] == n and r["n"] < REPORT_READS]
                got[arm] = (len(graded), sum(g["right"] for g in graded), sum(g["main"] for g in graded))
            row = {"reads": [got["without"][0], got["with"][0]], "without": got["without"][1], "with": got["with"][1],
                   "main without": got["without"][2], "main with": got["with"][2]}
            if row["reads"] != [REPORT_READS, REPORT_READS]:
                row["says"] = "not all read"
            else:
                gap = abs(row["with"] - row["without"])
                row["says"] = ("the report changed the verdict" if gap >= CHANGED else
                               "too small to call" if gap >= TOO_SMALL else "no change")
            out[m][n] = row
    return out


def grade(answers, rows, no_planted=False, base=HERE):
    answers = in_test(answers, no_planted)
    used = rounds(rows)
    if not used:
        return {"rounds": 0}
    final = used[-1]
    first = [score(answers, rows, s, "first", base) for s in used]
    held = score(answers, rows, final, "held-back", base)
    whole = complete(first[-1]) and complete(held) and not any(c.get("pending") for c in answers.values())
    bad = {m: missed(first[-1])[m] + missed(held)[m] for m in MODELS}
    passes = [m for m in MODELS if not bad[m]] if whole else []
    return {"rounds": len(used), "skill": final, "first": first, "held-back": held, "whole": whole, "missed": bad,
            "hired": passes[0] if passes else None, "report": report_arm(answers, rows, final, base)}


def show(answers, result):
    if not result["rounds"]:
        return "No read of the first 5 changes yet."
    lines = []
    parts = [("round %d, the first 5" % (i + 1), s) for i, s in enumerate(result["first"])] + [("held back", result["held-back"])]
    for title, scores in parts:
        for m, by_change in scores.items():
            for n, c in by_change.items():
                if c["reads"]:
                    kind = "caught" if answers[n]["answer"] == "REFUSE" else "passed"
                    extra = ", the main fault named in %d" % c["main"] if answers[n]["answer"] == "REFUSE" else ""
                    lines.append("%s | %s | %s. %s | %s in %d of %d%s | findings named: %s" % (
                        title, m, n, answers[n]["name"], kind, c["right"], c["reads"], extra, c["named"]))
                    lines += ["    right rule, line outside the hunk, counted as a miss: " + x for x in c["near"]]
    if result["whole"]:
        for m in MODELS:
            lines.append("%s %s" % (m, "passes the test" if not result["missed"][m] else
                                    "does not pass: it missed change " + ", ".join(result["missed"][m])))
        lines.append("The checker runs on %s." % result["hired"] if result["hired"] else "No checker is hired.")
    else:
        lines.append("The test is not whole yet: no verdict on a model.")
    for m, by_change in result["report"].items():
        for n, r in by_change.items():
            if r["reads"][1]:
                lines.append("the report | %s | change %s | caught %d of %d without it, %d of %d with it (the main fault: %d and %d) | %s" % (
                    m, n, r["without"], r["reads"][0], r["with"], r["reads"][1], r["main without"], r["main with"], r["says"]))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Grade the checker's reads by the rules of pass-mark.txt.")
    p.add_argument("reads", help="the reads.jsonl that run_reads.py wrote")
    p.add_argument("--no-planted", action="store_true", help="no planted flaw passed the tests in 3 tries: the test has 6 changes")
    p.add_argument("--out", help="also save the grades as JSON")
    a = p.parse_args(argv)
    answers = load_answers()
    result = grade(answers, load_rows(a.reads), a.no_planted)
    print(show(answers, result))
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
