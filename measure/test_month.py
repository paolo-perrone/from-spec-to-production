"""docs/the-month.md: every count on the page is the table's own, every link leads to a file, and nothing of our Mac is in it. Then the price
in docs/measurements.md. Offline."""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from measure import month

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "the-month.md").read_text(encoding="utf-8")
TASKS = month.rows(PAGE)
FAULTS = {t["n"] for t in TASKS if t["mark"] == "fault found"}
KINDS = {"writing": "Writing code", "checking": "Checking code", "planning": "Planning", "finding why": "Finding out why something failed",
         "leading": "Leading other agents", "running": "Running things"}


def test_the_table_has_81_whole_rows():
    assert [t["n"] for t in TASKS] == list(range(1, 82))
    assert all(len(t) == 9 and t["mark"] in month.MARKS and t["kind"] in KINDS and t["check"] in ("yes", "no", "outside") and t["why"] for t in TASKS)


def test_the_page_prints_what_the_script_prints():
    r = subprocess.run([sys.executable, "measure/month.py"], cwd=ROOT, capture_output=True, text=True, check=True)
    assert f"```text\n{r.stdout}```" in PAGE
    assert month.SILENT | month.CLICK < {t["n"] for t in TASKS if t["mark"] == "needed us"} and month.IN_CODE < FAULTS


def test_the_kinds_add_up_to_the_table():
    for kind, name in KINDS.items():
        marks = Counter(t["mark"] for t in TASKS if t["kind"] == kind)
        assert f"| {name} | {sum(marks.values())} | " + " | ".join(str(marks[m]) for m in month.MARKS) + " |" in PAGE, name


def test_the_tests_of_a_role():
    alone = [t for t in TASKS if t["mark"] != "needed us"]
    role = [t for t in TASKS if t["test"]]
    work = [t for t in alone if not t["test"]]
    assert f"**{len(role)} of the {len(alone)} were tests of a role,**" in PAGE and all(t in alone for t in role)
    assert f"it is {sum(t['n'] in FAULTS for t in work)} faults in {len(work)} tasks" in PAGE


def test_the_cases_name_every_task_with_a_fault_once():
    cases = PAGE.split("\n## The 11 cases behind the faults\n")[1].split("\n## ")[0]
    rows = re.findall(r"^\| (\d+) \| (\d+(?:, \d+)?) \|", cases, re.M)
    assert [int(n) for n, _ in rows] == list(range(1, 12))
    tasks = [int(n) for _, several in rows for n in several.split(", ")]
    assert sorted(tasks) == sorted(FAULTS) and {int(n) for _, several in rows[:6] for n in several.split(", ")} == month.IN_CODE | {70}


def test_what_came_back_is_what_the_10_builds_show():
    said = subprocess.run([sys.executable, "-B", "compare.py"], cwd=ROOT / "ten-builds", capture_output=True, text=True, check=True).stdout
    held = [int(n) for n in re.findall(r"held in (\d) of 5 without", said)]
    came = [int(n) for n in re.findall(r"\| (\d) of 5 \|$", PAGE, re.M)]
    assert came == [5 - n for n in held]


def test_every_link_and_command_of_the_page_leads_to_a_file():
    paths = [p for p in re.findall(r"\]\(([^)#]+)", PAGE) if not p.startswith("http")]
    assert len(paths) > 50 and [p for p in paths if not (ROOT / "docs" / p).exists()] == []
    files = re.findall(r"python3? ([\w./-]+\.py)", PAGE) + [m.replace(".", "/") + ".py" for m in re.findall(r"python -m (measure\.\w+)", PAGE)]
    assert len(files) > 8 and [f for f in files if not (ROOT / f).is_file()] == []


def test_nothing_of_our_mac_is_on_the_page():
    ids = set(re.findall(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b", PAGE))
    assert ids == {"245015e"}  # a commit of this repo
    assert not re.search(r"/Users/|\bCET\b|\bUTC\b|\+0\d:?00|\d\d:\d\d|@\w+\.\w", PAGE)


def test_the_price_beside_its_own_runs_is_worked_out_as_the_page_says():
    page = (ROOT / "docs" / "measurements.md").read_text(encoding="utf-8")
    meter = [r["cost_usd_per_request"] for r in json.loads((ROOT / "results" / "part5-finish-try3.json").read_text())["runs"]]
    rows = re.findall(r"^\| (\d) \| \$([\d.]+) \| (\d+) \| (\d+) \| (\d+) \| \$([\d.]+) \| \$([\d.]+) \|$", page, re.M)
    assert [f"{m:.6f}" for m in meter] == [r[1] for r in rows]
    low = [m * (1 + int(r[3]) / int(r[2])) for m, r in zip(meter, rows)]
    high = [m * (1 + (int(r[3]) + int(r[4])) / int(r[2])) for m, r in zip(meter, rows)]
    assert [f"{x:.6f}" for x in low + high] == [r[5] for r in rows] + [r[6] for r in rows]
    assert [round(100 * (sum(x) / sum(meter) - 1)) for x in (low, high)] == [21, 27] and "the same estimate is 21 to 27%:" in page
