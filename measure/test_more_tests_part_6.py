"""examples/more-tests/test_rules_part_6_found.py: its 3 tests pass on this code and fail on the change Part 6's checker passed.

The change goes on the gateway it was written on, Part 6's, because Part 7 changed the lines it touches."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = "test_rules_part_6_found.py"


def outcome(repo):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"tests/{FILE}"], cwd=repo, capture_output=True, text=True)
    return re.findall(r"^FAILED tests/\S+::(\w+)", r.stdout, re.M), r.stdout


def test_the_3_tests_pass_today_and_fail_on_the_change_the_checker_passed(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(repo)], check=True, capture_output=True)
    shutil.copy(ROOT / "examples" / "more-tests" / FILE, repo / "tests")
    names, said = outcome(repo)
    assert names == [] and "3 passed" in said, said
    held = [c for c in ("part-6", "dc50941")  # the tag, or in our own repo the commit the change was written on (shift/second/show_faults.py)
            if subprocess.run(["git", "cat-file", "-e", c + "^{commit}"], cwd=repo, capture_output=True).returncode == 0]
    subprocess.run(["git", "checkout", "-q", held[0], "--", "gateway"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "apply", str(ROOT / "shift/second/record/change.diff")], cwd=repo, check=True, capture_output=True)
    names, said = outcome(repo)
    assert len(names) == 3, said
