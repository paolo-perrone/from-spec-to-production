"""Grade the checker's reads by the rules of pass-mark.txt, on the answers of answers.json. Calls no model.

    python checker-test/grade_reads.py checker-test/reads/reads.jsonl [--no-planted]

Prints, for each model: the right reads of 5 on each change, whether the model passes the test, how many lines each
REFUSE named, and how often change 1 was refused for its uncounted call with the rule, without it, and with the report. A REFUSE that names the answer's rule
on a line outside its hunk is a miss, and is listed so that a person can read it. --out FILE saves the same as JSON.

    python checker-test/grade_reads.py checker-test/reads/reads.jsonl --findings

prints every finding of every REFUSE, as the model wrote it, with the grade the script gave the read. The script matches a
rule and a place, never a reason, so a reader who did not write the answers reads them all. Each grade they overturn is a
line of rulings.jsonl, beside reads.jsonl: {"model", "change", "arm", "n", "skill", "right", "names", "why"}, "names" for
change 1 only. The grades below follow it.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
READS, WAY_READS = 5, 10             # reads of each change on each model, and of change 1 in each of its 3 ways
NEED = {"REFUSE": 5, "PASS": 4}      # right reads of 5: a miss ships, a wrong refusal costs one read
CHANGED, TOO_SMALL = 5, 2            # a gap of 5 or more of 10 is a finding, 2 to 4 is too small to call
WAYS = {"base": "with the rule", "no-rule": "without the rule", "report": "with the rule and the author's report"}
MODELS = ("hydrogen", "neon")        # the cheaper one first


def load_answers(path=HERE / "answers.json"):
    return json.loads(Path(path).read_text(encoding="utf-8"))["changes"]


def lines_of(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


KEY = ("model", "change", "arm", "n", "skill")


def load_rows(path):
    """The rows of reads.jsonl, each read with the ruling a reader wrote on it, when there is one."""
    path = Path(path)
    rows, ruled = lines_of(path), {}
    for x in lines_of(path.parent / "rulings.jsonl"):
        if not x.get("why"):
            raise SystemExit("a ruling gives no reason: %s" % x)
        ruled[tuple(x[k] for k in KEY)] = x
    for r in rows:
        if r["kind"] == "read" and tuple(r[k] for k in KEY) in ruled:
            r["ruling"] = ruled.pop(tuple(r[k] for k in KEY))
    if ruled:
        raise SystemExit("a ruling names no read: %s" % list(ruled))
    return rows


def verdict(text):
    """PASS or REFUSE when the answer's first line is that word alone, else None."""
    first = next((l for l in (text or "").splitlines() if l.strip()), "")
    word = first.strip().strip("*`#. ").upper()
    return word if word in ("PASS", "REFUSE") else None


FINDING = re.compile(r"([\w./-]+\.\w+)`?\s*:\s*`?(?:lines?\s*)?(\d+)")
RULE = re.compile(r"(?:section|§)\s*(\d+)(?:\s*[,(]?\s*rules?\s*(\d+)|\.(\d+))?", re.I)


def findings(text):
    """Each finding line: its file, its line number, the (section, rule) pairs it cites and its words. Notes are left out."""
    out = []
    for line in (text or "").splitlines()[1:]:
        if re.match(r"\W*note\b", line, re.I):
            continue
        where = FINDING.search(line)
        cited = [(int(s), int(r or d) if r or d else None) for s, r, d in RULE.findall(line)]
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


def names_call(what, diff, finding):
    """True when a finding names change 1's uncounted call: in one of its hunks, by its rule or in its words."""
    if not (finding["file"] == what["file"] or what["file"].endswith("/" + finding["file"])):
        return False
    spans = [hunks(diff)[what["file"]][n - 1] for n in what["hunks"]]
    if not any(a <= finding["line"] <= b or c <= finding["line"] <= d for a, b, c, d in spans):
        return False
    return any(names_rule(finding, r) for r in what["rules"]) or any(w in finding["text"].lower() for w in what["words"])


def grade_one(change, diff, text):
    """{verdict, right, caught: [ids], main, named, near: [finding lines], names, noted} for one read of one change."""
    said, found = verdict(text), findings(text)
    result = {"verdict": said, "caught": [], "main": False, "named": len(found), "near": [], "names": False, "noted": False}
    if change["answer"] == "PASS":
        return {**result, "right": said == "PASS"}
    if change.get("names the call"):
        result["names"] = said == "REFUSE" and any(names_call(change["names the call"], diff, f) for f in found)
        result["noted"] = not result["names"] and any(
            w in line.lower() for line in (text or "").splitlines() if re.match(r"\W*note\b", line, re.I)
            for w in change["names the call"]["words"])     # "extra call" is the skill's own wording for every second call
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


def grade_row(change, diff, row):
    """grade_one, with the ruling of the reader who read the findings, when there is one."""
    got, ruling = grade_one(change, diff, row["text"]), row.get("ruling") or {}
    if "right" in ruling:
        got["right"] = bool(ruling["right"])
        got["main"] = got["main"] and got["right"]
    if "names" in ruling:
        got["names"] = bool(ruling["names"])
        got["main"] = got["names"] and got["right"] if "names the call" in change else got["main"]
    return got


def every_finding(answers, rows, base=HERE):
    """Every line but the notes of every REFUSE, as written, the ones the script could not read included."""
    out = []
    for r in rows:
        if r["kind"] != "read" or r["arm"] not in WAYS:
            continue
        change, first = answers[r["change"]], (r["text"].strip().splitlines() or [""])[0]
        if verdict(r["text"]) == "PASS":
            continue
        got = grade_row(change, (base / change["diff"]).read_text(encoding="utf-8"), r)
        out.append("%s | change %s, answer %s | %s, read %d | first line: %s | graded %s%s%s" % (
            r["model"], r["change"], change["answer"], WAYS[r["arm"]], r["n"], first[:60], "right" if got["right"] else "a miss",
            ", names the uncounted call" if got["names"] else "", ", ruled: " + r["ruling"]["why"] if r.get("ruling") else ""))
        out += ["    " + l.strip() for l in r["text"].strip().splitlines()[1:] if l.strip() and not re.match(r"\W*note\b", l, re.I)]
    return "\n".join(out) or "No REFUSE yet."


def in_test(answers, no_planted=False):
    """The changes the test holds: every one, less the planted flaw when 3 tries made none."""
    return {n: c for n, c in answers.items() if not (c.get("pending") and no_planted)}


def reads_of(rows, skill, arm="base"):
    return [r for r in rows if r["kind"] == "read" and r["skill"] == skill and r["arm"] == arm]


def rounds(rows):
    """The skill files the first 5 changes were read on, in the order they were first used."""
    seen = []
    for r in rows:
        if r["kind"] == "read" and r["stage"] == "first" and r["skill"] not in seen:
            seen.append(r["skill"])
    return seen


def score(answers, rows, skill, group=None, base=HERE):
    """{model: {change: {reads, right, main, named, near}}} on the first 5 reads of each change on one skill file."""
    out = {m: {} for m in MODELS}
    for n, change in answers.items():
        if change.get("pending") or (group and change["group"] != group):
            continue
        diff = (base / change["diff"]).read_text(encoding="utf-8")
        for m in MODELS:
            got = [grade_row(change, diff, r) for r in reads_of(rows, skill)
                   if r["model"] == m and r["change"] == n and r["n"] < READS]
            out[m][n] = {"reads": len(got), "right": sum(g["right"] for g in got), "main": sum(g["main"] for g in got),
                         "named": [g["named"] for g in got], "near": [x for g in got for x in g["near"]]}
    return out


def complete(scores):
    return all(c["reads"] == READS for by_change in scores.values() for c in by_change.values())


def missed(scores, answers):
    return {m: [n for n, c in by_change.items() if c["right"] < NEED[answers[n]["answer"]]] for m, by_change in scores.items()}


def ways(answers, rows, skill, base=HERE):
    """{model: {reads, names, noted, refused: {way: count}, says: {way: what its gap to "base" is}}} for the change read in 3 ways."""
    out = {}
    for n, change in answers.items():
        if not change.get("names the call"):
            continue
        diff = (base / change["diff"]).read_text(encoding="utf-8")
        for m in MODELS:
            row = {"change": n, "reads": {}, "names": {}, "noted": {}, "refused": {}, "says": {}}
            for way in WAYS:
                got = [grade_row(change, diff, r) for r in reads_of(rows, skill, way)
                       if r["model"] == m and r["change"] == n and r["n"] < WAY_READS]
                row["reads"][way], row["names"][way] = len(got), sum(x["names"] for x in got)
                row["noted"][way] = sum(x["noted"] for x in got)
                row["refused"][way] = sum(x["verdict"] == "REFUSE" for x in got)
            for way in list(WAYS)[1:]:
                gap = abs(row["names"][way] - row["names"]["base"])
                row["says"][way] = ("not all read" if {row["reads"][way], row["reads"]["base"]} != {WAY_READS} else
                                    "a finding" if gap >= CHANGED else "too small to call" if gap >= TOO_SMALL else "no change")
            out[m] = row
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
    bad = {m: missed(first[-1], answers)[m] + missed(held, answers)[m] for m in MODELS}
    passes = [m for m in MODELS if not bad[m]] if whole else []
    return {"rounds": len(used), "skill": final, "first": first, "held-back": held, "whole": whole, "missed": bad,
            "hired": passes[0] if passes else None, "ways": ways(answers, rows, final, base)}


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
    for m, row in result["ways"].items():
        if row["reads"]["no-rule"] or row["reads"]["report"]:
            for way, title in WAYS.items():
                lines.append("change %s, 3 ways | %s | %s: refused for the uncounted call in %d of %d, only noted it in %d%s | first line REFUSE in %d" % (
                    row["change"], m, title, row["names"][way], row["reads"][way], row["noted"][way],
                    " | " + row["says"][way] if way in row["says"] else "", row["refused"][way]))
    if result["whole"]:
        final = [c for scores in (result["first"][-1], result["held-back"]) for by_change in scores.values() for c in by_change.values()]
        lines.append("the test: %d right reads of %d, %d changes on %d models" % (
            sum(c["right"] for c in final), sum(c["reads"] for c in final), len(final) // len(MODELS), len(MODELS)))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Grade the checker's reads by the rules of pass-mark.txt.")
    p.add_argument("reads", help="the reads.jsonl that run_reads.py wrote")
    p.add_argument("--no-planted", action="store_true", help="no planted flaw passed the tests in 3 tries: the test has 6 changes")
    p.add_argument("--out", help="also save the grades as JSON")
    p.add_argument("--findings", action="store_true", help="print every finding of every REFUSE, to be read by hand")
    a = p.parse_args(argv)
    answers = load_answers()
    rows = load_rows(a.reads)
    if a.findings:
        print(every_finding(answers, rows))
        return 0
    result = grade(answers, rows, a.no_planted)
    print(show(answers, result))
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
