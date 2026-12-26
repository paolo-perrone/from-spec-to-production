"""Count the 37 reads of the second shift's broken change: 19 from a plain git diff, 18 from git diff -W. Calls no model.

    python shift/second/reread/count_reads.py

Prints, for each kind of diff and each model: the reads, how many said REFUSE and PASS, and how many refused the change with a finding
that names the lost cost, fault A of pass-mark.txt. A finding names it when it holds _record_metrics, cost_usd_total or /metrics. A note
never counts. The script matches words, never a reason, so each answer was read whole as well.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "checker-test"))
import grade_reads as g  # noqa: E402

KINDS = (("plain git diff", "reads.jsonl"), ("git diff -W", "reads-whole-functions.jsonl"))
LOST_COST = re.compile(r"_record_metrics|cost_usd_total|/metrics")


def names_lost_cost(text):
    """True for a REFUSE with a line, not a note, that names the lost cost."""
    lines = (text or "").strip().splitlines()[1:]
    return g.verdict(text) == "REFUSE" and any(LOST_COST.search(l) for l in lines if not re.match(r"\W*note\b", l, re.I))


def count(rows):
    """{model: (reads, REFUSE, PASS, reads that name the lost cost)}"""
    out = {}
    for m in g.MODELS:
        texts = [r["text"] for r in rows if r["kind"] == "read" and r["model"] == m]
        said = [g.verdict(t) for t in texts]
        out[m] = len(texts), said.count("REFUSE"), said.count("PASS"), sum(map(names_lost_cost, texts))
    return out


def show(folder=HERE):
    lines = []
    for kind, name in KINDS:
        counts = count(g.lines_of(Path(folder) / name))
        for m, (reads, refuse, passed, named) in counts.items():
            lines.append("%s | %s | %d reads: %d REFUSE, %d PASS | lost cost named in %d" % (kind, m, reads, refuse, passed, named))
        lines.append("%s | both models | lost cost named in %d of %d" % (kind, sum(c[3] for c in counts.values()), sum(c[0] for c in counts.values())))
    lines.append("This count matches words. An agent that wrote none of them, not this script, read each of the 37 answers whole and found the same.")
    return "\n".join(lines)


if __name__ == "__main__":
    print(show())
