"""Read the second shift's change again, 10 times on each model, by script. Every read is a paid Gemini call.

    python shift/second/reread/read_again.py --cap 3 --project YOUR_PROJECT_ID     (--dry-run calls nothing)
    ... --whole-functions     the same change, made with git diff -W: each function it touches, whole. Its answers go to reads-whole-functions.jsonl

It sends what the checker's test sends: the skill file as the system instruction, then the spec, the ticket and the diff. Each answer goes to
reads.jsonl as it lands, so a stopped run goes on where it stopped. It starts no call that could take the total past the cap.
"""
import argparse
import concurrent.futures
import datetime
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "checker-test"))
import run_reads as rr  # noqa: E402

READS, OUT = 10, HERE / "reads.jsonl"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cap", type=float, required=True, help="dollars, over every read")
    p.add_argument("--project")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--whole-functions", action="store_true")
    a = p.parse_args()
    global OUT
    diff = "record/change.diff"
    if a.whole_functions:
        OUT, diff = HERE / "reads-whole-functions.jsonl", "reread/change-whole-functions.diff"
    skill = rr.SKILL.read_text(encoding="utf-8")
    text = rr.message({"ticket": "tickets/2-cheaper-change.txt", "diff": diff}, (HERE / "SPEC-as-read.md").read_text(encoding="utf-8"),
                      "base", HERE.parent)
    rows = [json.loads(l) for l in OUT.read_text(encoding="utf-8").splitlines()] if OUT.exists() else []
    if any((r["skill"], r["input"]) != (rr.sha(skill), rr.sha(text)) for r in rows):
        sys.exit("REFUSED: the skill file, the spec, the ticket or the diff changed after a read used it.")
    done = {(r["model"], r["n"]) for r in rows if r["kind"] == "read"}
    todo = [(m, n) for n in range(1, READS + 1) for m in ("hydrogen", "neon") if (m, n) not in done]
    spent, table = sum(r["cost_usd"] for r in rows), rr.models()
    print("%d reads to make on skill file %s; $%.2f spent, cap $%.2f" % (len(todo), rr.sha(skill), spent, a.cap))
    if a.dry_run or not todo:
        return
    dirty = subprocess.run(["git", "status", "--porcelain", "--", str(HERE.parent), str(rr.SKILL)], cwd=REPO, capture_output=True, text=True).stdout
    if [l for l in dirty.splitlines() if not l.endswith(".jsonl")]:
        sys.exit("REFUSED: commit these first, so the record shows they came before the reads:\n" + dirty)
    call, budget, lock = rr.gemini(a.project), rr.Budget(a.cap, spent), threading.Lock()

    def one(read):
        m, n = read
        model, price_in, price_out = table[m]
        most = (len(skill) + len(text)) / rr.CHARS_PER_TOKEN * price_in / 1e6 + rr.MAX_OUTPUT_TOKENS * price_out / 1e6
        for wait in (0, 5, 15, 45):
            time.sleep(wait)
            if not budget.take(most):
                return "%s %d: the next call could pass the cap" % read
            t0, row = time.monotonic(), {"kind": "read", "model": m, "n": n, "skill": rr.sha(skill), "input": rr.sha(text), "model_id": model,
                                         "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            try:
                row.update(call(model, skill, text))
                row["cost_usd"] = (row["input_tokens"] * price_in + (row["thinking_tokens"] + row["answer_tokens"]) * price_out) / 1e6
            except Exception as exc:
                code = getattr(exc, "code", None)
                row.update(kind="failed", why="%s %s" % (type(exc).__name__, code), cost_usd=0.0 if code == 429 else most)
            row["ms"] = round((time.monotonic() - t0) * 1000)
            budget.settle(most, row["cost_usd"])
            with lock, OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if row["kind"] == "read":
                return None
        return "%s %d: turned away 4 times" % read

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for why in filter(None, pool.map(one, todo)):
            print("STOPPED:", why)
    rows = [json.loads(l) for l in OUT.read_text(encoding="utf-8").splitlines()]
    for m in ("hydrogen", "neon"):
        first = [r["text"].strip().splitlines()[0] for r in rows if r["kind"] == "read" and r["model"] == m]
        print("%s: %d reads, %d REFUSE, %d PASS" % (m, len(first), sum(x.startswith("REFUSE") for x in first), sum(x.startswith("PASS") for x in first)))
    print("$%.2f spent" % sum(r["cost_usd"] for r in rows))


if __name__ == "__main__":
    main()
