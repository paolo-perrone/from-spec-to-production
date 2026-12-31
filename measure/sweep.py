"""Make the agent's 47 breaks of Part 2 again, and count how many the check catches.

Each break changes one rule of the spec in gateway/app.py. For each one this makes a throwaway clone, changes the code, and
runs `scripts/verify.sh tests/test_core.py`: once on this checkout, and once on the build the agent made its breaks on
(commit 20a5752), where the check had 8 tests. No agent and no API key: the tests use a fake model.

    python -m measure.sweep                the 47 breaks, then 8 breaks of ours that the agent's list leaves out
    python -m measure.sweep --write        also write docs/part-2-breaks.md, the table of all of them

The check catches all 47 because the agent wrote its tests from this list, so that number says the list is covered. It
doesn't say the spec is, and the 8 are there to show it. measure/breaks_part2.json holds the 47, measure/breaks_part2_ours.json
the 8. The verdicts go to a new file, results/sweep-<commit>-<time>.json.

A break whose code a later part rewrote keeps 2 texts: `change` for this checkout, and `on_the_old_build` for commit 20a5752, where
the old code still stands. Break 32 has both since Part 6 moved the health check from /healthz to /health, 22, 31 and 41 since Part 7 added the
third call, and 13 to 20, 23, 33 and 40 since Part 8 added streaming. Rewrite a break for
today's code and leave its old text out, and the sweep stops on the old build and names the break.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BREAKS = ROOT / "measure" / "breaks_part2.json"
OURS = ROOT / "measure" / "breaks_part2_ours.json"
PAGE = ROOT / "docs" / "part-2-breaks.md"
FIXED_BUILD = "20a5752"  # the commit of the agent's one-line fix, before the agent wrote its 21 tests


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def failing(base, change=None):
    """(the check's last line, the core tests that failed) in a clone of base with one break made."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        git("clone", "-q", str(base), str(repo))
        if change:
            path = repo / change["file"]
            text = path.read_text(encoding="utf-8")
            for c in change["change"]:
                if text.count(c["find"]) != 1:
                    sys.exit(f"break {change['break']}: the code it changes is not in {change['file']} at this commit")
                text = text.replace(c["find"], c["replace"])
            path.write_text(text, encoding="utf-8")
        env = {**os.environ, "PYTHON": sys.executable, "VERIFY_LOG": str(Path(tmp) / "log.jsonl"), "PYTHONDONTWRITEBYTECODE": "1"}
        env.pop("VIRTUAL_ENV", None)
        r = subprocess.run(["bash", "scripts/verify.sh", "tests/test_core.py"], cwd=repo, capture_output=True, text=True, env=env)
        lines = (r.stdout + r.stderr).strip().splitlines()
        last = next((x for x in reversed(lines) if x.startswith(("OK:", "FAIL:"))), "")
        if " tests passed" not in last:
            sys.exit(f"the check did not run: {lines[-1] if lines else 'no output'}")
        return last, re.findall(r"^FAILED tests/test_core\.py::(\w+)", r.stdout, re.M)


def the_fixed_build(folder):
    """A clone at FIXED_BUILD, the code the agent made its breaks on: 8 core tests, and the routing still a placeholder."""
    git("clone", "-q", str(ROOT), str(folder))
    git("-c", "advice.detachedHead=false", "checkout", "-q", FIXED_BUILD, cwd=folder)
    return folder


def page(breaks, now, before, ours, ours_now):
    lines = ["# The agent's 47 breaks of Part 2, and 8 it left out", "",
             "Part 2's agent broke these rules of [SPEC.md](../SPEC.md), sections 1 and 2, one at a time in `gateway/app.py`. The "
             f"check caught {sum(x[0].startswith('FAIL') for x in before)} of the 47 with the 8 core tests it had then, and "
             f"catches {sum(x[0].startswith('FAIL') for x in now)} with the core tests of today. The agent wrote 21 of those "
             "from this list, so the second number says the list is covered, and nothing about the rest of the spec.", "",
             "`python -m measure.sweep` makes them all again. The agent's own table, in its own words and order, is in "
             "[results/part2-agent-report.md](../results/part2-agent-report.md).", "",
             f"## 8 breaks of ours: the core check catches {sum(x[0].startswith('FAIL') for x in ours_now)}", "",
             "Rules the agent's list doesn't hold, or holds in another form. The last column names a test that catches the break "
             "where there is one: in [the other test files](../tests/), or, for the names that start with `test_rules`, in "
             "[examples/more-tests/](../examples/more-tests/), files you can add to your own copy.", "",
             "| spec section | rule | what we changed | a test outside the core check |", "|---|---|---|---|"]
    lines += [f"| {b['section']} | {b['rule']} | {b['says']} | {b['elsewhere']} |" for b in ours]
    lines += ["", "## The agent's 47", "", "| # | rule it broke | with the 8 tests | a core test that catches it now |", "|---|---|---|---|"]
    lines += [f"| {b['break']} | {b['rule']} | {'caught' if x[0].startswith('FAIL') else 'missed'} | `{y[1][0]}` |"
              for b, y, x in zip(breaks, now, before)]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", action="store_true")
    a = p.parse_args(argv)
    if git("status", "--porcelain", "gateway", "tests"):
        sys.exit("gateway/ or tests/ has uncommitted changes, and the sweep reads the last commit: commit or undo them first.")
    if subprocess.run(["git", "cat-file", "-e", FIXED_BUILD + "^{commit}"], cwd=ROOT, capture_output=True).returncode:
        sys.exit(f"this clone doesn't hold commit {FIXED_BUILD}, the build the agent made its breaks on: run git fetch --unshallow")
    if a.write and not PAGE.parent.is_dir():
        sys.exit("--write makes a page in docs/, which this version doesn't have: git switch main")
    print("about a minute, with no output until it ends", file=sys.stderr, flush=True)
    breaks, ours = (json.loads(f.read_text(encoding="utf-8")) for f in (BREAKS, OURS))
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as pool:
        old = the_fixed_build(Path(tmp) / "fixed-build")
        for base in (ROOT, old):
            last, _ = failing(base)
            if not last.startswith("OK"):
                sys.exit("the check fails before any break: " + last)
        now = list(pool.map(lambda b: failing(ROOT, b), breaks))
        before = list(pool.map(lambda b: failing(old, {**b, "change": b.get("on_the_old_build", b["change"])}), breaks))
        ours_now = list(pool.map(lambda b: failing(ROOT, b), ours))
    caught = [x[0].startswith("FAIL") for x in now]
    print(f"the check caught {sum(caught)} of {len(breaks)} breaks")
    print(f"before Part 2's new tests: {sum(x[0].startswith('FAIL') for x in before)} of {len(breaks)}")
    print(f"{len(ours)} breaks of ours that the agent's list leaves out: the check caught "
          f"{sum(x[0].startswith('FAIL') for x in ours_now)} of {len(ours)}")
    for b, c in zip(breaks, caught):
        if not c:
            print(f"missed: break {b['break']}: {b['rule']}")
    commit = git("rev-parse", "--short", "HEAD")
    out = ROOT / "results" / f"sweep-{commit}-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}.json"  # never overwritten
    out.parent.mkdir(exist_ok=True)
    left_out = [{"section": b["section"], "rule": b["rule"], "what_we_changed": b["says"], "now": x[0]} for b, x in zip(ours, ours_now)]
    rows = [{"break": b["break"], "rule": b["rule"], "now": x[0], "with_8_tests": y[0]} for b, x, y in zip(breaks, now, before)]
    out.write_text(json.dumps({"commit": commit, "caught": sum(caught), "breaks": len(breaks), "rows": rows, "ours": left_out}, indent=1))
    print(f"details: {out.relative_to(ROOT)}")
    if a.write:
        PAGE.write_text(page(breaks, now, before, ours, ours_now), encoding="utf-8")
        print(f"wrote {PAGE.relative_to(ROOT)}")
    return 0 if all(caught) else 1


if __name__ == "__main__":
    sys.exit(main())
