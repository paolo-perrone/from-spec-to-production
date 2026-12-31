"""Count the 81 tasks of docs/the-month.md, by the marks in its table. Calls no model, costs $0, needs nothing installed.

    python3 measure/month.py

Change a mark in the table and the counts follow. measure/test_month.py holds the page's own numbers to them.
"""
import re
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "docs" / "the-month.md"
MARKS = ("needed us", "fault found", "can't say", "no fault found")
SILENT, CLICK = {46, 52, 53, 54, 55, 59}, {24, 28, 29, 39, 67}  # the rest of "needed us" we corrected, or supplied something for
IN_CODE = {1, 3, 9, 19, 60, 69}  # the rest of "fault found" is in an answer or a report


def rows(text):
    """The table's rows: a dict each."""
    table = text.split("\n## All 81 tasks\n")[1].split("\n## ")[0]
    names = ("n", "part", "task", "kind", "check", "mark", "why", "link")
    out = [dict(zip(names, (cell.strip() for cell in line.strip().strip("|").split("|")))) for line in table.splitlines() if re.match(r"\| \d+ \|", line)]
    return [{**row, "n": int(row["n"]), "test": row["kind"].endswith(", test"), "kind": row["kind"].removesuffix(", test")} for row in out]


def report(tasks):
    of = {mark: {t["n"] for t in tasks if t["mark"] == mark} for mark in MARKS}
    needed, fault = of["needed us"], of["fault found"]
    notes = {"needed us": f"{len(needed & SILENT)} went silent, {len(needed & CLICK)} waited for a click, {len(needed - SILENT - CLICK)} we corrected or supplied something",
             "fault found": f"{len(fault & IN_CODE)} in code, {len(fault - IN_CODE)} in an answer or a report only", "can't say": "nobody checked the result"}
    out = [f"{mark:<16}{len(of[mark]):>3}   {notes.get(mark, '')}".rstrip() for mark in MARKS] + [f"{'all':<16}{len(tasks):>3}", ""]
    out.append(f"nobody had to step in on {len(tasks) - len(needed)} of {len(tasks)}")
    for check, words in (("yes", "a check existed before the task, inside the repo"), ("no", "no such check, inside the repo"),
                         ("outside", "the work reached Google Cloud or the real Gemini")):
        group = [t for t in tasks if t["check"] == check]
        out.append(f"  {words:<51}{sum(t['mark'] != 'needed us' for t in group):>4} of {len(group):>2}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(report(rows(PAGE.read_text(encoding="utf-8"))), end="")
