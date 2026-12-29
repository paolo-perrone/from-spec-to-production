"""Count the rows and the marks of the 2 answers the app gave, against the answer key. Calls no model.

    python field-test/app-read/count_rows.py

It prints each different reason with its rows, so a person can read what stands under "why". It judges no reason.
"""
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEY = {k["request_id"]: k for k in map(json.loads, (HERE.parent / "key.jsonl").read_text(encoding="utf-8").splitlines())}


def rows(text):
    """The table's rows as (id, what failed, mark, why it failed, mark), its head left out."""
    cells = [[c.strip() for c in line.strip().strip("|").split(" | ")] for line in text.splitlines() if line.startswith("|")]
    return [(r[0].strip("`"), *r[1:]) for r in cells[2:]]


def mark(cell):
    """PROVED or GUESS when the cell opens on it, else none."""
    m = re.match(r"\W*(PROVED|GUESS)\b", cell)
    return m.group(1) if m else "none"


def report(name, text):
    table = rows(text)
    whole = [r for r in table if len(r) == 5 and r[0] in KEY]
    out = [f"{name}: {len(table)} rows, {len({r[0] for r in whole})} of the {len(KEY)} failed requests"]
    for kept, says in (("kept", "with a code"), ("taken out", "without")):
        mine = [r for r in whole if KEY[r[0]]["errors"] == kept]
        what, why = (", ".join(f"{n} {m}" for m, n in Counter(mark(r[i]) for r in mine).most_common()) for i in (2, 4))
        first = sum(KEY[r[0]]["called_first"] in (re.findall(r"gemini-4-(\w+)", r[1]) or [""])[0] for r in mine)
        out.append(f"  {len(mine)} lines {says}: what failed {what} | why {why} | names the model called first in first place: {first}")
        out += [f"    {n:>2}  {reason}" for reason, n in Counter(r[3].replace("`", "") for r in mine).most_common()]
    return "\n".join(out)


if __name__ == "__main__":
    for name in ("hydrogen", "neon"):
        print(report(name, (HERE / f"{name}-answer.txt").read_text(encoding="utf-8")))
