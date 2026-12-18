"""Replay the agent's 47 breaks from Part 2 and count how many the check catches.

Each break changes one rule of the spec in the gateway's code. For each one this script applies the
change, runs `scripts/verify.sh tests/test_core.py`, notes whether the check failed, and puts the
code back. No agent and no API key: the same fake backend the tests use.

    python -m measure.sweep

At tag part-2 it prints "the check caught 47 of 47 breaks". With the 8 tests the agent's build had
before Part 2's new tests, the same breaks were caught 18 times (the `caught_with_8_tests` field).
The results go to a new file, results/sweep-<commit>-<time>.json, and the check's 48 runs are logged in
results/sweep-verify-log.jsonl, apart from the agents' runs in results/verify-log.jsonl.
"""
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BREAKS = ROOT / "measure" / "breaks_part2.json"


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def check():
    env = {**os.environ, "VERIFY_LOG": "results/sweep-verify-log.jsonl"}  # replays, not an agent's runs
    r = subprocess.run(["scripts/verify.sh", "tests/test_core.py"], cwd=ROOT, capture_output=True, text=True, env=env)
    lines = (r.stdout + r.stderr).strip().splitlines()
    return lines[-1] if lines else ""


def main():
    if git("status", "--porcelain", "gateway", "tests"):
        sys.exit("gateway/ or tests/ has uncommitted changes: commit or undo them first, so the sweep can put the code back.")
    first = check()
    if not first.startswith("OK"):
        sys.exit("the check fails before any break: " + first)
    breaks = json.loads(BREAKS.read_text(encoding="utf-8"))
    rows = []
    for b in breaks:
        path = ROOT / b["file"]
        original = path.read_text(encoding="utf-8")
        text = original
        for c in b["change"]:
            if text.count(c["find"]) != 1:
                sys.exit(f"break {b['break']}: the code it changes is not in {b['file']} at this commit")
            text = text.replace(c["find"], c["replace"])
        try:
            path.write_text(text, encoding="utf-8")
            last = check()
        finally:
            path.write_text(original, encoding="utf-8")
        rows.append({"break": b["break"], "caught": last.startswith("FAIL"), "check": last,
                     "caught_with_8_tests": b["caught_with_8_tests"]})
    caught = sum(r["caught"] for r in rows)
    commit = git("rev-parse", "--short", "HEAD")
    out = ROOT / "results" / f"sweep-{commit}-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}.json"  # never overwritten
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"commit": commit, "caught": caught, "breaks": len(rows), "rows": rows}, indent=1))
    print(f"the check caught {caught} of {len(rows)} breaks")
    print(f"before Part 2's new tests: {sum(r['caught_with_8_tests'] for r in rows)} of {len(rows)}")
    for r in rows:
        if not r["caught"]:
            b = next(x for x in breaks if x["break"] == r["break"])
            print(f"missed: break {r['break']}: " + " | ".join(c["replace"].strip()[:80] for c in b["change"]))
    print(f"details: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
