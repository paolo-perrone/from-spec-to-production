"""Count the 30 reads of the checker's 3 good changes, each read from git diff -W. Calls no model.

    python shift/second/reread-good/count_good_reads.py

Prints, for each model and each change: the reads, and how many answered PASS and REFUSE. The mark is pass-mark.txt's, written before
the reads: a good change is passed on a model when 4 of its 5 reads or more answer PASS. The script reads first lines only. No answer
was a REFUSE, so the mark asked for no reading by hand, and nobody read the notes under the 30 answers by hand.

What the count can't say: these are 3 changes of one gateway, all 3 inside the same function, read by script and never in the app.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "checker-test"))
import grade_reads as g  # noqa: E402

CHANGES = ("4", "5", "7")


def show(folder=HERE):
    rows = [r for r in g.lines_of(Path(folder) / "reads.jsonl") if r["kind"] == "read"]
    lines, total = [], [0, 0, 0]
    for m in g.MODELS:
        for change in CHANGES:
            said = [g.verdict(r["text"]) for r in rows if r["model"] == m and r["change"] == change]
            passed, refused = said.count("PASS"), said.count("REFUSE")
            total = [total[0] + len(said), total[1] + passed, total[2] + refused]
            mark = "under 5 reads, so no mark" if len(said) < 5 else "passed" if passed >= 4 else "NOT passed"
            lines.append("git diff -W | %s | change %s | %d reads: %d PASS, %d REFUSE | %s" % (m, change, len(said), passed, refused, mark))
    lines.append("git diff -W | both models | 3 good changes | %d reads: %d PASS, %d REFUSE" % tuple(total))
    lines.append("$%.2f for the %d reads, each read's tokens at the prices we list" % (sum(r["cost_usd"] for r in rows), len(rows)))
    lines.append("This count reads first lines. 3 changes of one gateway, all 3 inside the same function, are not every change.")
    return "\n".join(lines)


if __name__ == "__main__":
    print(show())
