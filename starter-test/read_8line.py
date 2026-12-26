"""Read 8 known changes with the 8-line checker, 5 times each on 2 models. Every read is a paid Gemini call.

    python starter-test/read_8line.py --cap 12 --project YOUR_PROJECT_ID
    python starter-test/read_8line.py --cap 12 --dry-run          calls nothing: checks that every saved read got the files that are here now, and
                                                                  prints the reads still to make and the most they can cost
    python starter-test/read_8line.py --run new-rule-good --models hydrogen --cap 3        another run, on one model

Each read sends SKILL.md as the system instruction, then the 10 rules of rules.txt under the name rules.md, the change's ticket and its
git diff -W, with the functions its new lines call pasted after it (make_inputs.py), in the shape of the "starter" stage of checker-test/run_reads.py. The call, the waits, the thinking level, the prices and the
cap are that script's own. Each answer goes to reads.jsonl as it lands, so a stopped run goes on where it stopped.

--cap is dollars over the whole of reads.jsonl. Before each call the most it can cost is set aside, and no call starts that could take the
total past the cap. A call that timed out counts at that most.

It refuses when rules.txt or pass-mark.txt is missing, and when the skill, the rules, a ticket, a diff or a model changed after a read used it. It also
refuses when a rule that answers.json names by its number no longer holds the words answers.json gives for it. Until the first read lands,
rules.txt may be replaced.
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
REPO = HERE.parent
sys.path.insert(0, str(REPO / "checker-test"))
import grade_reads as g  # noqa: E402
import run_reads as rr  # noqa: E402

READS, WORKERS, ARM = 5, 8, "starter"


def root(base):
    """Where a run's skill, tickets and diffs are: its own folder, or the one above, which the 3 later runs share with the first."""
    return base if (base / "changes").exists() else base.parent


def message(change, rules, arm=ARM, base=HERE):
    """What rr.message builds for the "starter" stage, with our rules in place of the starter's 3."""
    base = root(base)
    parts = [("rules.md", rules), ("The ticket", (base / change["ticket"]).read_text(encoding="utf-8")),
             ("The diff", "```diff\n%s```\n" % (base / change["diff"]).read_text(encoding="utf-8"))]
    return "\n\n".join("%s:\n\n%s" % (title, text.strip("\n")) for title, text in parts) + "\n"


def most_of(model, skill, text, table):
    """The most one call can cost, as rr.run sets it aside."""
    _, price_in, price_out = table[model]
    return (len(skill) + len(text)) / rr.CHARS_PER_TOKEN * price_in / 1e6 + rr.MAX_OUTPUT_TOKENS * price_out / 1e6


def main(argv=None, call=None, base=HERE, sleep=time.sleep):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cap", type=float, required=True, help="dollars, over every read")
    p.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    p.add_argument("--run", default=".", choices=[".", "new-rule", "new-rule-good", "new-rule-bad"], help="the run's folder, . for the first one")
    p.add_argument("--models", default=",".join(g.MODELS), help="hydrogen, neon or both, with a comma")
    p.add_argument("--workers", type=int, default=WORKERS)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    base, use = base / a.run, [m for m in g.MODELS if m in a.models.split(",")]
    out, table = base / "reads.jsonl", rr.models()
    try:
        for name in ("SKILL.md", "rules.txt", "pass-mark.txt", "answers.json"):
            at = root(base) if name == "SKILL.md" else base
            if not (at / name).exists() or not (at / name).read_text(encoding="utf-8").strip():
                raise rr.Refused("%s is missing or empty." % name)
        skill, rules = (root(base) / "SKILL.md").read_text(encoding="utf-8"), (base / "rules.txt").read_text(encoding="utf-8")
        answers, rows = g.load_answers(base / "answers.json"), g.lines_of(out)
        texts = {n: message(c, rules, base=base) for n, c in answers.items()}
        written = {int(n): words for n, words in re.findall(r"^(\d+)\.\s+(.+)$", rules, re.M)}
        for n, says in json.loads((base / "answers.json").read_text(encoding="utf-8"))["rules say"].items():
            if says.lower() not in written.get(int(n), "").lower():
                raise rr.Refused('rule %s of rules.txt no longer says "%s", so the answer sheet names the wrong rule. Set its numbers again.' % (n, says))
        for r in (r for r in rows if r["kind"] == "read"):
            for what, then, now in (("skill file", r["skill"], rr.sha(skill)), ("rules", r.get("rules", rr.sha(rules)), rr.sha(rules)),
                                    ("rules, the ticket or the diff of change " + r["change"], r["input"], rr.sha(texts[r["change"]])),
                                    ("model or its name", r["model_id"], table[r["model"]][0])):
                if then != now:
                    raise rr.Refused("the %s changed after a read used it." % what)
    except rr.Refused as no:
        print("REFUSED: %s" % no)
        return 2
    done = {(r["model"], r["change"], r["n"]) for r in rows if r["kind"] == "read"}
    todo = [(m, c, ARM, n) for n in range(READS) for c in answers for m in use if (m, c, n) not in done]
    spent = sum(r["cost_usd"] for r in rows)
    most = {m: [most_of(m, skill, texts[c], table) for mm, c, _, _ in todo if mm == m] for m in g.MODELS}
    print("%d reads to make (%s), %d at a time; skill %s, rules %s; $%.2f spent so far, cap $%.2f" % (
        len(todo), ", ".join("%s %d" % (m, len(most[m])) for m in g.MODELS), a.workers, rr.sha(skill), rr.sha(rules), spent, a.cap))
    print("the most they can cost, if every answer fills its %d tokens: $%.2f; one read is set aside at $%.2f at most" % (
        rr.MAX_OUTPUT_TOKENS, sum(map(sum, most.values())), max(map(max, filter(None, most.values())), default=0)))
    if a.dry_run or not todo:
        return 0
    if call is None:
        if not a.project:
            print("REFUSED: name the project: --project YOUR_PROJECT_ID")
            return 2
        call = rr.gemini(a.project)

    def marked(model, system, text):      # rr.run writes what the call returns into the read's row
        return {**call(model, system, text), "rules": rr.sha(rules)}

    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    budget = rr.Budget(a.cap, spent)
    theirs, rr.message = rr.message, message      # rr.run builds each read's input with it
    try:
        made, why = rr.run("8-line", todo, marked, table, answers, skill, rules, out, budget, a.workers, sleep, commit, base)
    finally:
        rr.message = theirs
    print("%d of %d reads made; $%.2f spent in all" % (made, len(todo), budget.spent))
    for line in why:
        print("STOPPED: %s" % line)
    if made < len(todo):
        print("Run the same command again to make the reads that are missing.")
        return 1
    print("Grade them: python starter-test/grade_8line.py%s" % ("" if a.run == "." else " " + a.run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
