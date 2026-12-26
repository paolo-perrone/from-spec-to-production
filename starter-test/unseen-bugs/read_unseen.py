"""Read real changes from other people's repos with the 8-line checker, 5 times each on 2 models. Every read is a paid Gemini call.

    python starter-test/unseen-bugs/read_unseen.py --cap 12 --project YOUR_PROJECT_ID
    python starter-test/unseen-bugs/read_unseen.py --cap 12 --dry-run          calls nothing: prints the reads it would make, a likely cost and the most they can cost

The cases come from cases/index.json, in the format of FORMAT.txt. Each read sends SKILL.md as the system instruction, then
rules-<repo-name>.txt, the rules of the case's own repo, under the name rules.md, the case's ticket and its diff, in the shape of
starter-test/read_8line.py. Nothing else of the case is sent: not its id, its commit or its answer. The call, the waits, the thinking level, the
prices and the cap are those of checker-test/run_reads.py. Each answer goes to reads.jsonl as it lands, so a stopped run goes on where it stopped.

--cap is dollars over the whole of reads.jsonl. Before each call the most it can cost is set aside, and no call starts that could take the
total past the cap. A call that timed out counts at that most.

It refuses when a file is missing or empty, when a case breaks the format, and when the skill, the pass mark, or a case's rules, ticket,
diff or answer changed after a read used it. Until the first read of a repo lands, its rules file may be replaced.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True      # the repo is only read
HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "checker-test"))
import grade_reads as g  # noqa: E402
import run_reads as rr  # noqa: E402

READS, WORKERS, ARM = 5, 2, "starter"
# Measured on the 80 reads of starter-test/reads.jsonl, for the likely cost only: characters to a token, input tokens, and thinking plus answer tokens.
CHARS, INPUT, OUTPUT = 3.61, 3914, {"hydrogen": 2305, "neon": 3728}


def text_of(path):
    try:
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
    except UnicodeDecodeError:
        raise rr.Refused("%s is not UTF-8." % path)
    if not text.strip():
        raise rr.Refused("%s is missing or empty." % path)
    return text


def load_cases(base=HERE):
    """{id: the case, with the text of its rules, ticket and diff}, or Refused."""
    try:
        listed = json.loads(text_of(base / "cases/index.json"))
    except json.JSONDecodeError as no:
        raise rr.Refused("cases/index.json is not JSON: %s" % no)
    out, owners = {}, {}
    for c in listed:
        missing = [k for k in ("id", "repo", "kind", "answer", "ticket", "diff") if not c.get(k)]
        if missing:
            raise rr.Refused("case %s has no %s." % (c.get("id"), ", ".join(missing)))
        name, short = c["id"], c["repo"].split("/")[-1]
        if name in out:
            raise rr.Refused("2 cases are named %s." % name)
        if {"bad": "REFUSE", "good": "PASS"}.get(c["kind"]) != c["answer"]:
            raise rr.Refused("case %s is %s and its answer is %s." % (name, c["kind"], c["answer"]))
        if owners.setdefault(short, c["repo"]) != c["repo"]:
            raise rr.Refused("%s and %s would share rules-%s.txt." % (owners[short], c["repo"], short))
        if c["kind"] == "bad":
            fault = c.get("fault") or {}
            try:
                first, last = fault["lines"]
                fine = 1 <= first <= last and fault["file"] and fault["what"] and fault["why_regex"] and not re.search(fault["why_regex"], "", re.I)
            except (KeyError, TypeError, ValueError, re.error):
                fine = False
            if not fine:
                raise rr.Refused("the fault of case %s needs a file, 2 lines in order, what, and a why_regex that works and does not match every text." % name)
        files = {"rules": base / ("rules-%s.txt" % short),
                 **{k: base / c[k].removeprefix("unseen/") for k in ("ticket", "diff")}}
        out[name] = {**c, "text": {k: text_of(p) for k, p in files.items()}}
        if c["kind"] == "bad" and c["fault"]["file"] not in out[name]["text"]["diff"]:
            raise rr.Refused("the diff of case %s does not hold its fault's file, %s." % (name, c["fault"]["file"]))
    if not out:
        raise rr.Refused("cases/index.json holds no case.")
    return out


def message(case, _rules=None, arm=ARM, base=HERE):
    """What rr.message builds for the "starter" stage, with the rules of the case's own repo."""
    diff = case["text"]["diff"]
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", diff)), default=0))     # a diff that holds ``` can't close its own block
    parts = [("rules.md", case["text"]["rules"]), ("The ticket", case["text"]["ticket"]),
             ("The diff", "%sdiff\n%s\n%s\n" % (fence, diff.removesuffix("\n"), fence))]
    return "\n\n".join("%s:\n\n%s" % (title, text.strip("\n")) for title, text in parts) + "\n"


def shas(case):
    """The mark of everything a read of this case stands on. It is written in the read's row."""
    return {**{k: rr.sha(t) for k, t in case["text"].items()},
            "answer_key": rr.sha(json.dumps([case["answer"], case.get("fault")], sort_keys=True))}


def dollars(model, tokens_in, tokens_out, table):
    _, price_in, price_out = table[model]
    return (tokens_in * price_in + tokens_out * price_out) / 1e6


def main(argv=None, call=None, base=HERE, sleep=time.sleep):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cap", type=float, required=True, help="dollars, over every read")
    p.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    out, table = base / "reads.jsonl", rr.models()
    if a.dry_run:
        for times in (1, 4):
            print("10 cases, %d reads, with inputs %s: about $%.2f; the most, if every answer fills its %d tokens: $%.2f" % (
                10 * READS * len(g.MODELS), "as long as the 8-line test's" if times == 1 else "%d times as long" % times,
                10 * READS * sum(dollars(m, times * INPUT, OUTPUT[m], table) for m in g.MODELS), rr.MAX_OUTPUT_TOKENS,
                10 * READS * sum(dollars(m, times * INPUT * CHARS / rr.CHARS_PER_TOKEN, rr.MAX_OUTPUT_TOKENS, table) for m in g.MODELS)))
    try:
        skill, mark = text_of(base / "SKILL.md"), rr.sha(text_of(base / "pass-mark.txt"))
        cases, rows = load_cases(base), g.lines_of(out)
        texts = {n: message(c) for n, c in cases.items()}
        for r in (r for r in rows if r["kind"] == "read"):
            if r["change"] not in cases:
                raise rr.Refused("case %s was read and is no longer in cases/index.json." % r["change"])
            now = shas(cases[r["change"]])
            for what, then, is_now in (("skill file", r["skill"], rr.sha(skill)), ("pass mark", r["pass_mark"], mark),
                                       *(("%s of case %s" % (k.replace("_", " "), r["change"]), r[k], now[k]) for k in now),
                                       ("input of case " + r["change"], r["input"], rr.sha(texts[r["change"]])),
                                       ("model or its name", r["model_id"], table[r["model"]][0])):
                if then != is_now:
                    raise rr.Refused("the %s changed after a read used it." % what)
    except rr.Refused as no:
        print("REFUSED: %s" % no)
        return 2
    done = {(r["model"], r["change"], r["n"]) for r in rows if r["kind"] == "read"}
    todo = [(m, c, ARM, n) for n in range(READS) for c in cases for m in g.MODELS if (m, c, n) not in done]
    spent = sum(r["cost_usd"] for r in rows)
    size = {c: len(skill) + len(t) for c, t in texts.items()}
    most = [dollars(m, size[c] / rr.CHARS_PER_TOKEN, rr.MAX_OUTPUT_TOKENS, table) for m, c, _, _ in todo]
    print("%d cases (%d bad, %d good) from %d repos; %d reads to make (%s), %d at a time; skill %s; $%.2f spent so far, cap $%.2f" % (
        len(cases), sum(c["kind"] == "bad" for c in cases.values()), sum(c["kind"] == "good" for c in cases.values()),
        len({c["repo"] for c in cases.values()}), len(todo), ", ".join("%s %d" % (m, sum(t[0] == m for t in todo)) for m in g.MODELS),
        WORKERS, rr.sha(skill), spent, a.cap))
    print("they should cost about $%.2f; the most, if every answer fills its %d tokens: $%.2f; one read is set aside at $%.2f at most" % (
        sum(dollars(m, size[c] / CHARS, OUTPUT[m], table) for m, c, _, _ in todo), rr.MAX_OUTPUT_TOKENS, sum(most), max(most, default=0)))
    if a.dry_run or not todo:
        return 0
    if call is None:
        if not a.project:
            print("REFUSED: name the project: --project YOUR_PROJECT_ID")
            return 2
        call = rr.gemini(a.project)
    marks = {texts[n]: {"repo": c["repo"], "pass_mark": mark, **shas(c)} for n, c in cases.items()}

    def marked(model, system, text):      # rr.run writes what the call returns into the read's row
        return {**call(model, system, text), **marks[text]}

    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    budget = rr.Budget(a.cap, spent)
    theirs, rr.message = rr.message, message      # rr.run builds each read's input with it
    try:
        made, why = rr.run("unseen", todo, marked, table, cases, skill, None, out, budget, WORKERS, sleep, commit, base)
    finally:
        rr.message = theirs
    print("%d of %d reads made; $%.2f spent in all" % (made, len(todo), budget.spent))
    for line in why:
        print("STOPPED: %s" % line)
    if made < len(todo):
        print("Run the same command again to make the reads that are missing.")
        return 1
    print("Grade them: python starter-test/unseen-bugs/grade_unseen.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
