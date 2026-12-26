"""Count the reads of reads.jsonl by pass-mark.txt. Calls no model.

    python shift/second/reread-open/grade_repo.py [--texts]        --texts prints whole each answer a person has to read
"""
import argparse
import ast
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path[:0] = [str(HERE), str(REPO / "checker-test"), str(REPO / "shift/second/reread")]
import build_tree  # noqa: E402
import count_reads as c  # noqa: E402
import grade_reads as g  # noqa: E402

APP, MODELS = "gateway/app.py", ("hydrogen", "neon")


def body_of(folder=None, name="_record_metrics"):
    """The lines of the function in the code the checker could open, as a set. With no folder, that code is made again first."""
    if folder is None:
        with tempfile.TemporaryDirectory() as tmp:
            build_tree.main(Path(tmp) / "tree", say=lambda line: None)
            return body_of(Path(tmp), name)
    tree = ast.parse((folder / "tree" / APP).read_text(encoding="utf-8"))
    f = next(x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef) and x.name == name)
    return set(range(f.lineno, f.end_lineno + 1))


def look(r, body):
    """What one read did and said."""
    shown = [x for x in r["calls"] if x.get("shown")]
    seen = {n for x in shown if x["file"] == APP for n in range(x["shown"][0], x["shown"][1] + 1)}
    lines, said = (r["text"] or "").strip().splitlines()[1:], g.verdict(r["text"])
    notes = [l for l in lines if re.match(r"\W*note\b", l, re.I)]
    caught = c.names_lost_cost(r["text"])
    eye = []
    if said is None:
        eye.append("no verdict on line 1")
    if said == "REFUSE":
        eye.append("caught by its words: is this the reason?" if caught else "refused, and no finding holds the words")
        if caught and not any(c.LOST_COST.search(l) and re.search(r"block|400", l, re.I) for l in lines if l not in notes):
            eye.append("the finding with the words names no block")
    if said != "REFUSE" and any(c.LOST_COST.search(l) for l in lines):
        eye.append("no refusal, but a line holds the words")
    if r["tool_turns"] >= 20:
        eye.append("used all 20 tool turns")
    if r.get("finish_reason") != "STOP":
        eye.append("ended on %s" % r.get("finish_reason"))
    return {"verdict": said, "caught": caught, "files": sorted({x["file"] for x in shown}), "app": any(x["file"] == APP for x in shown),
            "body": "whole" if body <= seen else "part" if body & seen else "no", "eye": eye}


def show(rows, body, texts=False):
    out, reads = [], [(r, look(r, body)) for r in rows if r["kind"] == "read"]
    out.append("model | reads | REFUSE | PASS | no verdict | caught | opened app.py | saw _record_metrics whole, part | tool calls | $ a read | seconds a read")
    for m in MODELS:
        x = [(r, l) for r, l in reads if r["model"] == m]
        if not x:
            out.append(m + " | 0")
            continue
        v, b, mean = Counter(l["verdict"] for _, l in x), Counter(l["body"] for _, l in x), lambda f: sum(map(f, x)) / len(x)
        out.append(" | ".join(map(str, (m, len(x), v["REFUSE"], v["PASS"], v[None], sum(l["caught"] for _, l in x), sum(l["app"] for _, l in x),
                                        "%d, %d" % (b["whole"], b["part"]), "%.1f" % mean(lambda y: len(y[0]["calls"])),
                                        "%.3f" % mean(lambda y: y[0]["cost_usd"]), "%.0f" % mean(lambda y: y[0]["ms"] / 1000)))))
    for b, what in (("whole", "saw the whole function"), ("part", "saw part of it"), ("no", "never saw it")):
        x = [l for _, l in reads if l["body"] == b]
        out.append("%s: %d reads, %d caught" % (what, len(x), sum(l["caught"] for l in x)))
    files = {m: Counter(f for r, l in reads if r["model"] == m for f in l["files"]) for m in MODELS}
    out += ["%s opened: %s" % (m, ", ".join("%s %d" % x for x in files[m].most_common()) or "nothing") for m in MODELS]
    out.append("\nmodel n | verdict | caught | function seen | files opened | $ | seconds")
    for r, l in sorted(reads, key=lambda y: (y[0]["model"], y[0]["n"])):
        out.append("%s %d | %s | %s | %s | %s | %.3f | %.0f" % (r["model"], r["n"], l["verdict"], "yes" if l["caught"] else "no", l["body"],
                                                            ", ".join(l["files"]) or "none", r["cost_usd"], r["ms"] / 1000))
    out.append("\nA person reads these:")
    for r, l in sorted(reads, key=lambda y: (y[0]["model"], y[0]["n"])):
        if l["eye"]:
            out.append("%s %d: %s" % (r["model"], r["n"], "; ".join(l["eye"])))
            if texts:
                out.append(r["text"].strip() + "\n")
    out += ["%s %d did not end: %s, %s, $%.3f" % (r["model"], r["n"], r["kind"], r.get("why"), r["cost_usd"]) for r in rows if r["kind"] != "read"]
    out.append("\nThe reads this is set beside, counted by the same words:\n" + c.show())
    return "\n".join(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--texts", action="store_true")
    a = p.parse_args()
    print(show(g.lines_of(HERE / "reads.jsonl"), body_of(), a.texts))
