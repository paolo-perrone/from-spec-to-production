"""Make the 3 agents' 52 breaks of Part 3 again, with no agent, and count what the tests catch.

Each agent broke its own file one rule at a time, in its own worktree, where the other 2 files were still Part 2's
placeholders. This makes the same breaks 3 times, in a throwaway clone at the tag part-3:

  1. each agent's file with the tests it was given, in a copy where the other 2 files are the placeholders;
  2. the same copy with the agent's new tests added;
  3. the merged code with all 73 tests, the agents' 26 new ones among them.

A break is caught when fewer tests pass than before it, because the cache agent's tests start at 6 of 7: one of them
needs the routing agent's file. The agents wrote their tests from their own breaks, so the third count says the lists are
covered. 8 breaks of ours that the lists leave out (measure/breaks_part3_ours.json) show what that leaves. No API key.

    python -m measure.part3_breaks              the counts
    python -m measure.part3_breaks --write      also write docs/part-3-breaks.md, the table of all of them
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
BREAKS = ROOT / "measure" / "breaks_part3.json"
OURS = ROOT / "measure" / "breaks_part3_ours.json"
PAGE = ROOT / "docs" / "part-3-breaks.md"
AGENTS = ("routing", "cache", "evals")
MERGED = ("tests/test_core.py", "tests/test_routing.py", "tests/test_cache.py", "tests/test_evals.py")


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def passed(repo, tests):
    env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, "-m", "pytest", *tests, "-q", "-p", "no:cacheprovider"], cwd=repo,
                       capture_output=True, text=True, env=env)
    if r.returncode not in (0, 1):
        sys.exit(f"pytest did not run: {(r.stdout + r.stderr).strip()[-400:]}")
    found = re.search(r"(\d+) passed", r.stdout)
    return int(found.group(1)) if found else 0


def broken(base, change, tests):
    """How many of these tests pass with one break made: a diff of an agent's, or a find and replace of ours."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        shutil.copytree(base, repo)
        if "diff" in change:
            r = subprocess.run(["git", "apply", "-"], cwd=repo, input=change["diff"], capture_output=True, text=True)
            if r.returncode:
                sys.exit(f"break {change['break']} does not apply to part-3's {change['file']}: {r.stderr.strip()}")
        else:
            path = repo / change["file"]
            text = path.read_text(encoding="utf-8")
            for c in change["change"]:
                if text.count(c["find"]) != 1:
                    sys.exit(f"our break {change['break']}: the code it changes is not in part-3's {change['file']}")
                text = text.replace(c["find"], c["replace"])
            path.write_text(text, encoding="utf-8")
        return passed(repo, tests)


def copies(tmp):
    """{name: folder}: each agent's own copy with the tests it was given, the same with its new ones, and the merged code."""
    merged = Path(tmp) / "merged"
    git("clone", "-q", str(ROOT), str(merged), cwd=ROOT)
    git("-c", "advice.detachedHead=false", "checkout", "-q", "part-3", cwd=merged)
    out = {"merged": merged}
    for a in AGENTS:
        own = Path(tmp) / a
        shutil.copytree(merged, own)
        git("checkout", "-q", "part-2", "--", *[f"gateway/{x}.py" for x in AGENTS if x != a], cwd=own)
        out[a + " after"] = Path(tmp) / f"{a}-after"
        shutil.copytree(own, out[a + " after"])
        git("checkout", "-q", "part-2", "--", f"tests/test_{a}.py", cwd=own)
        out[a] = own
    for folder in out.values():
        shutil.rmtree(folder / ".git")
    return out


def page(rows, ours, caught_of_ours):
    lines = ["# The 3 agents' 52 breaks of Part 3, and 8 they left out", "",
             "Each agent broke its own file one rule at a time, in its own worktree, where the other 2 files were still Part 2's "
             "placeholders. The counts are the tests of that agent's own test file that passed with the break in: first with the "
             "tests it was given, then with its new ones added. A count under the one in the heading means the break was caught. The "
             "cache's tests start at 6 of 7, because one of them needs the routing agent's file.", "",
             "`python -m measure.part3_breaks` makes them all again, and the counts are the ones the agents gave in their own tables: "
             "[their plans and reports](../results/part3-agent-reports.md).", "",
             f"## 8 breaks of ours: the 73 tests catch {caught_of_ours}", "",
             "Rules the agents' lists leave out, in sections 2, 3 and 5 of [SPEC.md](../SPEC.md). The agents wrote their tests from "
             "their own lists, so catching all 52 says those lists are covered, and nothing about the rest. A test for each of the 8 is in "
             "[examples/more-tests/test_rules_part_3_leaves_out.py](../examples/more-tests/test_rules_part_3_leaves_out.py), a file "
             "you can add to your own copy.", "", "| spec section | rule | what we changed |", "|---|---|---|"]
    lines += [f"| {b['section']} | {b['rule']} | {b['says']} |" for b in ours]
    lines += ["", "**And one fault that no break here shows:** in the cache agent's file, 2 requests that read the same expired entry at once raise a "
              "`KeyError`. It passed all 73 tests and the agent's 18 breaks. [measure/test_threads.py](../measure/test_threads.py) shows it, and "
              "[gateway/cache.py](../gateway/cache.py) here has the fix."]
    for a in AGENTS:
        mine = [r for r in rows if r["agent"] == a]
        first = mine[0]
        lines += ["", f"## The {a} agent's {len(mine)}: {first['old_before']} of {first['old']} old tests pass with no break, {first['new_before']} of {first['new']} with its new ones", "",
                  "| # | rule, in the agent's words | the break, in the agent's words | old tests | with its new tests | the new test |", "|---|---|---|---|---|---|"]
        lines += [f"| {r['break']} | {r['rule']} | {r['words']} | {r['alone']} of {r['old']}{'' if r['alone'] < r['old_before'] else ', missed'} | "
                  f"{r['after']} of {r['new']} | {', '.join(f'`{x}`' for x in r['new_test'])} |" for r in mine]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", action="store_true")
    a = p.parse_args(argv)
    breaks, ours = (json.loads(f.read_text(encoding="utf-8")) for f in (BREAKS, OURS))
    print(f"{3 * len(breaks) + len(ours)} runs of the tests, about a minute", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as pool:
        base = copies(tmp)
        size = {x: len(re.findall(r"^def test_", (base[x] / f"tests/test_{x.split()[0]}.py").read_text(encoding="utf-8"), re.M))
                for x in base if x != "merged"}
        before = {x: passed(base[x], [f"tests/test_{x.split()[0]}.py"]) for x in size}
        merged_before = passed(base["merged"], MERGED)
        rows = []
        for agent in AGENTS:
            mine, own = [b for b in breaks if b["agent"] == agent], [f"tests/test_{agent}.py"]
            alone = list(pool.map(lambda b: broken(base[agent], b, own), mine))
            after = list(pool.map(lambda b: broken(base[agent + " after"], b, own), mine))
            merged = list(pool.map(lambda b: broken(base["merged"], b, MERGED), mine))
            rows += [{**b, "words": b["the_agents_words"], "alone": x, "after": y, "merged": z, "old": size[agent], "old_before": before[agent],
                      "new": size[agent + " after"], "new_before": before[agent + " after"]} for b, x, y, z in zip(mine, alone, after, merged)]
            print(f"{agent}: its old tests passed {before[agent]} before any break, and caught {sum(x < before[agent] for x in alone)} of its "
                  f"{len(mine)} breaks; with its new tests, {sum(x < before[agent + ' after'] for x in after)}", flush=True)
        caught_of_ours = sum(pool.map(lambda b: broken(base["merged"], b, MERGED) < merged_before, ours))
    old = sum(r["alone"] < r["old_before"] for r in rows)
    print(f"the 3 agents' old tests caught {old} of {len(rows)} breaks")
    print(f"the merged code's {merged_before} tests catch {sum(r['merged'] < merged_before for r in rows)} of {len(rows)} breaks")
    print(f"{len(ours)} breaks of ours that the agents' lists leave out: the {merged_before} tests catch {caught_of_ours} of {len(ours)}")
    if a.write:
        PAGE.write_text(page(rows, ours, caught_of_ours), encoding="utf-8")
        print(f"wrote {PAGE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
