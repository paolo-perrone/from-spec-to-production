"""Part 8's pages do what they print: the script of docs/compare-with-the-bill.md, starter/'s block, the test seen to fail, and the test expected to. Offline."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def page(name):
    return (ROOT / name).read_text(encoding="utf-8")


def pytest_in(folder, *files):
    r = subprocess.run([sys.executable, "-m", "pytest", *files, "-q", "-p", "no:cacheprovider"], cwd=folder, capture_output=True, text=True, timeout=300)
    return r.stdout + r.stderr


def test_the_bills_page_prints_what_its_script_prints(tmp_path):
    log, script, printed = re.findall(r"```(?:text)?\n(.*?)```", page("docs/compare-with-the-bill.md"), re.S)[:3]
    (tmp_path / "calls.jsonl").write_text(log)
    code = re.fullmatch(r"python3 - calls\.jsonl <<'PY'\n(.*)PY\n", script, re.S)[1]
    r = subprocess.run([sys.executable, "-c", code, "calls.jsonl"], cwd=tmp_path, capture_output=True, text=True)
    assert r.stdout == printed, r.stderr


def test_starters_block_copies_files_that_run_in_another_repo(tmp_path):
    block = page("starter/README.md").split("## Keep the bad moments as tests")[1].split("```\n")[1]
    assert block.startswith("course=../from-spec-to-production\n")
    subprocess.run(["bash", "-ec", block.replace("../from-spec-to-production", "'%s'" % ROOT, 1).replace("$course", '"$course"')], cwd=tmp_path, check=True)
    assert "5 passed" in pytest_in(tmp_path, "tests/test_a_bad_moment.py", "tests/test_charged_once.py")
    starts = tmp_path / "tests" / "test_it_starts.py"
    starts.write_text(starts.read_text().replace("gateway.main:make_app", "no_such_app:make_app"))  # a repo with no gateway: this environment has ours installed
    assert "the new version didn't start" in pytest_in(tmp_path, "tests/test_it_starts.py")


def test_the_half_answer_test_fails_as_the_page_shows(tmp_path):
    whole = page("examples/test_a_bad_moment.py")
    find, put = re.search(r"sed 's/(.*?)/(.*?)/' examples/test_a_bad_moment.py", page("docs/six-bad-moments.md")).groups()
    broken, times = re.subn(find, put, whole)
    assert times == 1
    (tmp_path / "test_without_the_if.py").write_text(broken)
    shutil.copy(ROOT / "ten-builds" / "judge" / "stand_in.py", tmp_path)
    said = pytest_in(tmp_path, "test_without_the_if.py")
    shown = re.search(r"```text\n(>       assert .*?)```", page("docs/six-bad-moments.md"), re.S)[1]
    assert "2 failed, 1 passed" in said and shown in said


def test_the_fault_the_gateway_still_has_turns_its_test_red_once_fixed(tmp_path):
    file = "examples/more-tests/test_rules_part_8_leaves_out.py"
    assert "1 xfailed" in pytest_in(ROOT, file)
    fixed = tmp_path / "examples" / "more-tests"
    fixed.mkdir(parents=True), (tmp_path / "measure").mkdir()
    shutil.copy(ROOT / file, fixed)
    (tmp_path / "measure" / "caller_leaves.py").write_text(
        'print("a caller who leaves before the first words, streamed: the model\'s call ran to its end | log lines 1 | its cost is in /metrics")\n')
    said = pytest_in(tmp_path, file)
    assert "1 failed" in said and "XPASS(strict)" in said


def test_the_2_lines_no_agent_got_are_in_no_request():
    block = re.search(r"```text\nNEVER GIVEN TO AN AGENT\n(.*?)```", page("ten-builds/where/README.md"), re.S)[1].splitlines()
    assert len(block) == 2
    for name in ("request-a.txt", "request-b.txt", "six-lines.txt", "where/request-b.txt", "where/six-lines.txt"):
        assert not [line for line in block if line in page("ten-builds/" + name)], name


def test_the_readmes_2_log_lines_have_every_field_the_gateway_writes(tmp_path):
    lines = [json.loads(line) for line in page("README.md").splitlines() if line.startswith('{"request_id"')]
    spec = page("SPEC.md")
    assert len(lines) == 2 and list(lines[0]) == list(lines[1])
    assert {"stream", "first_token_ms", "interrupted"} <= set(lines[0]) and all(f"`{name}`" in spec for name in lines[0])
