"""examples/more-tests/test_rules_part_3_leaves_out.py: each of its 8 tests fails on one of our 8 breaks of Part 3."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = "test_rules_part_3_leaves_out.py"


def outcome(repo):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"tests/{FILE}"], cwd=repo, capture_output=True, text=True)
    return re.findall(r"^FAILED tests/\S+::(\w+)", r.stdout, re.M), r.stdout


def test_each_of_the_8_breaks_fails_its_own_test(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", "part-3"], cwd=repo, check=True, capture_output=True)
    shutil.copy(ROOT / "examples" / "more-tests" / FILE, repo / "tests")
    assert outcome(repo)[0] == [] and "8 passed" in outcome(repo)[1]
    caught = []
    for b in json.loads((ROOT / "measure" / "breaks_part3_ours.json").read_text(encoding="utf-8")):
        path = repo / b["file"]
        whole = path.read_text(encoding="utf-8")
        broken = whole
        for c in b["change"]:
            assert broken.count(c["find"]) == 1
            broken = broken.replace(c["find"], c["replace"])
        path.write_text(broken, encoding="utf-8")
        names, said = outcome(repo)
        path.write_text(whole, encoding="utf-8")
        assert len(names) == 1, (b["rule"], said)
        caught += names
    assert len(set(caught)) == 8
