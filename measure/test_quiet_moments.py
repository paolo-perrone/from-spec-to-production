"""The 2 tests to copy for the moments nobody sees, a caller who leaves and a slow first model, each seen to fail with the one change its own page names. And
the script of docs/compare-with-the-bill.md on a log like a real one. Offline."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("name, says", [("test_caller_leaves.py", "the caller who left has no log line"), ("test_slow_first_model.py", "assert [0.02] == [0.022")])
def test_each_example_passes_and_fails_with_its_own_one_line_change(name, says, tmp_path):
    whole = (ROOT / "examples" / name).read_text(encoding="utf-8")
    put, find = re.search(r"See it fail before you trust it: put `(.*?)` in place of `(.*?)`", whole).groups()
    top, code = whole[:whole.index("import json")], whole[whole.index("import json"):]
    assert code.count(find) == 1
    (tmp_path / "test_with_it.py").write_text(whole)
    (tmp_path / "test_without_it.py").write_text(top + code.replace(find, put))
    shutil.copy(ROOT / "ten-builds" / "judge" / "stand_in.py", tmp_path)  # beside the file, as in a reader's own repo
    for file, wanted in (("test_with_it.py", "1 passed"), ("test_without_it.py", "1 failed")):
        said = subprocess.run([sys.executable, "-m", "pytest", file, "-q", "-p", "no:cacheprovider"], cwd=tmp_path, capture_output=True, text=True, timeout=120).stdout
        assert wanted in said and (says in said) == ("failed" in wanted), said


def bill(tmp_path, log):
    page = (ROOT / "docs" / "compare-with-the-bill.md").read_text(encoding="utf-8")
    (tmp_path / "calls.jsonl").write_bytes(log)
    code = re.search(r"python3 - calls\.jsonl <<'PY'\n(.*?)PY\n", page, re.S)[1]
    r = subprocess.run([sys.executable, "-c", code, "calls.jsonl"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_the_bills_script_counts_what_it_cant_add_up(tmp_path):
    call = b'{"time": "2026-12-01T18:00:00Z", "model": "m", "cost_usd": %s}\n'
    odd = b'INFO: started\n\n2026\nnull\n{"event": "ready"}\n{"time": "2026-12-01T18:00:00Z", "model": null}\n\xff\xfe\n{"time": "2026-12-01T18:00:0'
    assert bill(tmp_path, call % b"0.5" + call % b"null" + b'{"time": "2026-12-01T18:00:00Z", "model": "m"}\n' + call % b"0" + odd) == [
        "2026-12-01 m $0.5000 and 2 with no cost", "lines with no cost: 2", "lines left out, not JSON or with no time or model: 8"]
    assert bill(tmp_path, b"") == ["lines with no cost: 0", "lines left out, not JSON or with no time or model: 0"]
