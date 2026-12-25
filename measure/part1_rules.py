"""Which rules of the spec do Part 1's 52 tests miss? Break one rule at a time and see.

It makes a throwaway clone of this repo at part-1 with the finished gateway of part-5 in it, breaks rules of
SPEC.md's sections 1 to 7 in that gateway, one at a time (measure/breaks_part1.json holds each break), and runs the
52 tests on each. Then it makes the breaks they missed again with examples/more-tests/ added, a test for each. No agent
and no API key.

    python -m measure.part1_rules              print the count and the rules no test checks
    python -m measure.part1_rules --write      also write docs/part-1-rules-and-tests.md, the tables of all of them

A rule counts as checked when at least one test fails once it is broken. One break a rule, picked by us: a test can
catch this break and still miss another break of the same rule.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BREAKS = ROOT / "measure" / "breaks_part1.json"
PAGE = ROOT / "docs" / "part-1-rules-and-tests.md"
MORE = ROOT / "examples" / "more-tests" / "test_rules_the_52_tests_miss.py"
SECTIONS = ROOT / "measure" / "part1_tests_and_sections.json"  # written by hand: the rule each test checks


def git(*args, cwd=ROOT):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def finished_gateway(folder, at, more=False):
    """A copy of the repo as one tag left it, with part-5's gateway in it, and examples/more-tests/ when asked."""
    git("clone", "-q", str(ROOT), str(folder))
    git("-c", "advice.detachedHead=false", "checkout", "-q", at, cwd=folder)
    git("checkout", "-q", "part-5", "--", "gateway", cwd=folder)
    shutil.rmtree(folder / ".git")
    if more:
        shutil.copy(MORE, folder / "tests")


def failing_tests(base, change=None):
    """The tests that fail in a copy of base with one change made, as file::test names."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        shutil.copytree(base, repo)
        if change:
            path = repo / change["file"]
            text = path.read_text(encoding="utf-8")
            for c in change["change"]:
                if text.count(c["find"]) != 1:
                    sys.exit(f"break {change['break']}: the code it changes is not in part-5's {change['file']}")
                text = text.replace(c["find"], c["replace"])
            path.write_text(text, encoding="utf-8")
        env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"], cwd=repo,
                           capture_output=True, text=True, env=env)
        if r.returncode not in (0, 1):
            sys.exit(f"pytest did not run: {(r.stdout + r.stderr).strip()[-400:]}")
        return re.findall(r"^(?:FAILED|ERROR) tests/(\S+?)(?:\[|\s|$)", r.stdout, re.M)


def measure(breaks, at, more=False):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        finished_gateway(base, at, more)
        broken = failing_tests(base)
        if broken:
            sys.exit(f"the tests fail before any break: {broken}")
        with ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as pool:
            return list(pool.map(lambda b: failing_tests(base, b), breaks))


ISSUE = {"When the strong model fails, the gateway retries once on the fast one",
         "A 502 carries the error name and the request ID, and not the models' own error messages"}


def test_names(tag):
    """Every test of a tag, in file order, as file::test."""
    files = subprocess.run(["git", "ls-tree", "--name-only", tag, "tests/"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    names = []
    for f in files:
        source = subprocess.run(["git", "show", f"{tag}:{f}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        names += [f"{Path(f).name}::{n}" for n in re.findall(r"^def (test_\w+)", source, re.M)]
    return names


def page(breaks, at_part_1, by_part_5):
    checked = sum(bool(x) for x in at_part_1)
    missed = [b for b, now in zip(breaks, at_part_1) if not now]
    later = dict(zip((b["rule"] for b in missed), by_part_5))
    shown = [b for b in missed if b["rule"] in ISSUE]
    lines = [
        "# Which rules of the spec do Part 1's 52 tests miss?", "",
        f"We broke {len(breaks)} rules of [SPEC.md](../SPEC.md), sections 1 to 7, one at a time, in the finished gateway of "
        f"Part 5, and ran Part 1's 52 tests on each. The tests catch {checked} of the breaks. The other {len(missed)} pass "
        "all 52, so an agent could make any of them and the check would still print OK. When you read an agent's plan, read "
        "the steps for those rules first: [how to read an agent's plan](read-an-agents-plan.md).", "",
        "These are the breaks we thought of, one a rule. The spec holds rules that are not here, and a rule marked as "
        "checked can still be broken in a way its test misses. `python -m measure.part1_rules` makes the same breaks again, with "
        "no agent and no API key.", "",
        "2 of the 3 picks the issue complains about are among the missed ones:", ""]
    for b in shown:
        t = later[b["rule"]]
        lines.append(f"- {b['rule']}. " + (f"By Part 5, `{t[0]}` checks it." if t else "No test in `tests/` checks it, in Part 1 or since."))
    lines += ["", f"## The {len(missed)} broken rules none of the 52 tests catches", "",
              "[examples/more-tests/](../examples/more-tests/test_rules_the_52_tests_miss.py) holds a test for each. With them "
              "in `tests/`, every one of the breaks is caught. To hold your agent to these rules too, copy that file into your "
              "clone's `tests/`, read it, and commit it yourself before the agent starts.", "",
              "| spec section | rule | a test in this repo's `tests/` that catches it by Part 5 |", "|---|---|---|"]
    lines += [f"| {b['section']} | {b['rule']} | {'`' + later[b['rule']][0] + '`' if later[b['rule']] else 'none yet'} |"
              for b in missed]
    lines += ["", f"## The {checked} broken rules they catch", "",
              "| spec section | rule | a test that fails when it is broken |", "|---|---|---|"]
    lines += [f"| {b['section']} | {b['rule']} | `{b.get('own_test') or now[0]}` |" for b, now in zip(breaks, at_part_1) if now]
    lines += ["", "## From a failing test to its rule", "", "| test | the spec section it checks |", "|---|---|"]
    sections = json.loads(SECTIONS.read_text(encoding="utf-8"))
    names = test_names("part-1")
    if set(names) != set(sections):
        sys.exit(f"{SECTIONS.name} and part-1's tests differ: {sorted(set(names) ^ set(sections))}")
    lines += [f"| `{name}` | {sections[name]} |" for name in names]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", action="store_true")
    a = p.parse_args(argv)
    breaks = json.loads(BREAKS.read_text(encoding="utf-8"))
    at_part_1 = measure(breaks, "part-1")
    for b, now in zip(breaks, at_part_1):
        if b.get("own_test") and b["own_test"] not in now:
            sys.exit(f"break {b['break']}: {b['own_test']} no longer catches it")
    print(f"Part 1's 52 tests catch {sum(bool(x) for x in at_part_1)} of {len(breaks)} broken rules")
    for b, now in zip(breaks, at_part_1):
        if not now:
            print(f"no test checks: section {b['section']}: {b['rule']}")
    missed = [b for b, now in zip(breaks, at_part_1) if not now]
    with_more = sum(bool(x) for x in measure(missed, "part-1", more=True))
    print(f"with examples/more-tests/ added, {len(breaks) - len(missed) + with_more} of {len(breaks)}")
    if a.write:
        PAGE.parent.mkdir(exist_ok=True)
        PAGE.write_text(page(breaks, at_part_1, measure(missed, "part-5")), encoding="utf-8")
        print(f"wrote {PAGE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
