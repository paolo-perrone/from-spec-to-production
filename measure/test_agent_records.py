"""The 2 agent runs of 2026-12-25: Part 1's finished build still passes Part 1's check, and the script reads the agent's file of breaks."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_build_one_agent_finished_passes_part_1s_check(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", "part-1"], cwd=repo, check=True, capture_output=True)
    shutil.copy(ROOT / "examples" / "more-tests" / "test_rules_the_52_tests_miss.py", repo / "tests")
    subprocess.run(["git", "add", "tests"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "the 24"], cwd=repo, check=True)
    shutil.copytree(ROOT / "results" / "part1-finished-build" / "gateway", repo / "gateway", dirs_exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    r = subprocess.run(["scripts/verify.sh"], cwd=repo, capture_output=True, text=True, env={**env, "PYTHON": sys.executable})
    assert r.stdout.rstrip().endswith("OK: all 76 tests passed, tests/ unchanged."), r.stdout + r.stderr


def test_the_script_reads_the_agents_94_breaks_as_they_are():
    spec = importlib.util.spec_from_file_location("replay_breaks", ROOT / "starter" / "scripts" / "replay_breaks.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    path = ROOT / "results" / "part2-breaks-2.json"
    assert len(script.read_breaks(path)) == 94
    code = subprocess.run(["git", "show", "part-2:gateway/app.py"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    for b in json.loads(path.read_text(encoding="utf-8")):
        assert b["file"] == "gateway/app.py"
        assert all(code.count(c["find"]) == 1 for c in script.edits_of(b)), b["rule"]
