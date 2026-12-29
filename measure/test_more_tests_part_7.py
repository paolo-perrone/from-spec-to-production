"""examples/more-tests/test_rules_part_7_leaves_out.py: each of its 7 tests fails on one of our 7 breaks of the third call."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = "test_rules_part_7_leaves_out.py"


def failed(repo, *files):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *files], cwd=repo, capture_output=True, text=True)
    return re.findall(r"^FAILED tests/\S+::(\w+)", r.stdout, re.M), r.stdout


def test_each_of_the_7_breaks_passes_our_9_tests_and_fails_its_own(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(repo)], check=True, capture_output=True)
    shutil.copy(ROOT / "examples" / "more-tests" / FILE, repo / "tests")
    names, said = failed(repo, f"tests/{FILE}")
    assert names == [] and "7 passed" in said, said
    caught = []
    for b in json.loads((ROOT / "measure" / "breaks_part7_ours.json").read_text(encoding="utf-8")):
        path = repo / b["file"]
        whole = path.read_text(encoding="utf-8")
        (change,) = b["change"]
        assert whole.count(change["find"]) == 1, b["rule"]
        path.write_text(whole.replace(change["find"], change["replace"]), encoding="utf-8")
        assert failed(repo, "tests/test_retry.py")[0] == [], b["rule"]
        names, said = failed(repo, f"tests/{FILE}")
        path.write_text(whole, encoding="utf-8")
        assert len(names) == 1, (b["rule"], said)
        caught += names
    assert len(set(caught)) == 7
