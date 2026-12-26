"""Make tree/: the repo as the checker would find it, with the second shift's change applied. Calls no model.

    python shift/second/reread-open/build_tree.py NEW_FOLDER

It exports commit dc50941 from a clone of this repo in a temporary folder, applies record/change.diff, puts the shift's 4 new tests in tests/
(the ticket says they were there before the work started) and the spec the reads got in SPEC.md, then takes out what is in REMOVED.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BASE = "dc50941"  # shift/second/record/README.txt: the shift's folders came from this commit
REMOVED = ["checker-test", "shift", "planner-test", "builder-test", "starter", ".agents", "examples", "results", "docs", "prompts", ".github",
           "measure/test_agent_records.py"]
TELLS = re.compile(r"goes? missing|reread|broken change|second shift|first shift|night's change|0 of 19|18 of 18|never reaches|cost.{0,40}\blost\b|"
                   r"(block.{0,120}/metrics)|(/metrics.{0,120}block)|\bcounted\b|_record_metrics|cost_usd_total|checker", re.I)


def cut(text, first, then):
    if text.count(first) != 1 or text.count(then) != 1 or text.index(first) > text.index(then):
        sys.exit("README.md does not hold these words exactly once, in this order: %r, %r" % (first, then))
    return text[:text.index(first)] + text[text.index(then):]


def main(TREE, say=print):
    """Make the folder TREE, and say each line in it that touches the fault."""
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp) / "clone", Path(TREE), say)


def build(CLONE, TREE, say):
    def git(*args):
        return subprocess.run(["git", *args], cwd=CLONE, check=True, capture_output=True).stdout

    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(REPO), str(CLONE)], check=True, capture_output=True)
    if subprocess.run(["git", "checkout", "-q", "-f", BASE], cwd=CLONE, capture_output=True).returncode:
        sys.exit("this clone doesn't hold commit %s, the code the change was written on: get the tag part-6, or a whole clone" % BASE)
    diff = REPO / "shift/second/record/change.diff"
    git("apply", str(diff))
    if git("diff") != diff.read_bytes():
        sys.exit("the applied change is not change.diff, byte for byte")
    TREE.mkdir()
    for name in git("ls-files", "-z").decode().split("\0"):
        if name and not any(name == r or name.startswith(r + "/") for r in REMOVED):
            (TREE / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(CLONE / name, TREE / name)
    git("checkout", "-q", "-f", BASE)
    shutil.copy(CLONE / "shift/second/test_second_call.py", TREE / "tests/test_second_call.py")
    shutil.copy(REPO / "shift/second/reread/SPEC-as-read.md", TREE / "SPEC.md")
    readme = (TREE / "README.md").read_text(encoding="utf-8")
    readme = cut(readme, "### From Part 1\n", "## The gateway\n")
    readme = cut(readme, "## Where the numbers come from\n", "## What is in each folder\n")
    readme = "".join(l for l in readme.splitlines(True) if not re.match(r"\| \[(prompts|docs|starter|examples|results)/\]", l))
    (TREE / "README.md").write_text(readme, encoding="utf-8")
    hits = {}
    for p in sorted(x for x in TREE.rglob("*") if x.is_file()):
        for n, l in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            m = TELLS.search(l)
            if m and p.suffix != ".jsonl":
                hits.setdefault(str(p.relative_to(TREE)), []).append((n, l.strip()[:200]))
    for name, lines in hits.items():
        for n, l in lines:
            say("%s:%d: %s" % (name, n, l))
    say("%d files in the folder" % sum(1 for x in TREE.rglob("*") if x.is_file()))


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        sys.exit("name one folder that does not exist yet")
    main(Path(sys.argv[1]).resolve())
