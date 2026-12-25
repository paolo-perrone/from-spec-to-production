"""The benchmark copied into another repo, as starter/README.md says: it runs with no gateway package in sight."""
import ast
import json
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The course's own package is installed where these tests run, so hide it, as in a reader's environment.
ALONE = ("import runpy, sys\nclass Hide:\n    def find_spec(self, name, path=None, target=None):\n"
         "        if name.split('.')[0] in ('gateway', 'measure'): raise ModuleNotFoundError(name, name=name)\n"
         "sys.meta_path.insert(0, Hide())\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")


def alone(folder, *args):
    r = subprocess.run([sys.executable, "-c", ALONE, *args], cwd=folder, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def test_the_function_it_carries_is_the_gateways_own():
    whole = ast.parse((ROOT / "gateway" / "bench.py").read_text(encoding="utf-8"))
    carried = next(x for n in ast.walk(whole) if isinstance(n, ast.ExceptHandler) for x in n.body if isinstance(x, ast.FunctionDef) and x.name == "run_eval")
    own = next(x for x in ast.parse((ROOT / "gateway" / "evals.py").read_text(encoding="utf-8")).body if isinstance(x, ast.FunctionDef))
    assert ast.dump(carried) == ast.dump(own)


def test_the_starters_commands_run_in_another_repo(tmp_path):
    page = (ROOT / "starter" / "README.md").read_text(encoding="utf-8").split("## Record a baseline of your own service")[1].split("\n## ")[0]
    copy = textwrap.dedent(re.search(r"```\n(   course=.*?)```", page, re.S).group(1))
    lines = [x for x in copy.splitlines() if x.startswith(("mkdir", "cp"))]
    assert len(lines) == 2
    subprocess.run(["bash", "-e", "-c", f"course={ROOT}\n" + "\n".join(lines)], cwd=tmp_path, check=True)
    assert sorted(p.name for p in (tmp_path / "scripts").iterdir()) == ["bench.py", "compare.py"]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    service = subprocess.Popen([sys.executable, str(ROOT / "examples" / "ask_service.py"), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        # the reader's own files, found where the page says
        shutil.copy(ROOT / "bench" / "trial-prompts.jsonl", tmp_path / "bench" / "prompts.jsonl")
        shutil.copy(ROOT / "examples" / "ask-cases.jsonl", tmp_path / "evals" / "cases.jsonl")
        code, out = alone(tmp_path, "scripts/bench.py", "--adapter", "bench/adapter.py", "--url", f"http://localhost:{port}", "--workers", "5", "--out", "results/baseline-1.json")
    finally:
        service.terminate()
        service.wait()
    assert code == 0 and "requests 20   errors 1 " in out and "(2 of 3)" in out, out
    code, out = alone(tmp_path, "scripts/compare.py", "results/baseline-1.json", "results/baseline-1.json")
    assert code == 0 and "Held" in out, out
    worse = json.loads((tmp_path / "results" / "baseline-1.json").read_text())
    worse["result"]["errors"], worse["result"]["error_rate"] = 2, 0.1
    (tmp_path / "results" / "after-1.json").write_text(json.dumps(worse))
    code, out = alone(tmp_path, "scripts/compare.py", "results/baseline-1.json", "results/after-1.json")
    assert code == 3 and "measure.run" not in out and "slowest p99 beats" in out, out


def test_an_answer_that_is_no_text_is_said_in_a_sentence_and_2_runs_cannot_share_an_out(tmp_path):
    (tmp_path / "adapter.py").write_text((ROOT / "bench" / "adapter_template.py").read_text().replace('return reply["answer"]', "return reply"))
    assert "return reply\n" in (tmp_path / "adapter.py").read_text()
    service = subprocess.Popen([sys.executable, str(ROOT / "examples" / "ask_service.py"), "8471"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    command = [sys.executable, "-m", "gateway.bench", "--adapter", str(tmp_path / "adapter.py"), "--url", "http://localhost:8471",
               "--prompts", "bench/trial-prompts.jsonl", "--evals", "examples/ask-cases.jsonl", "--out"]
    try:
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", 8471)) == 0:
                    break
            time.sleep(0.1)
        r = subprocess.run([*command, str(tmp_path / "a.json")], cwd=ROOT, capture_output=True, text=True)
        (tmp_path / "b.json.partial.jsonl").touch()  # another run, started a moment ago, with no reply yet
        second = subprocess.run([*command, str(tmp_path / "b.json")], cwd=ROOT, capture_output=True, text=True)
    finally:
        service.terminate()
        service.wait()
    assert r.returncode == 1 and "answer() gave back a dict, and the benchmark needs the text itself" in r.stderr and "Traceback" not in r.stderr
    assert second.returncode == 2 and "one that stopped or one still going" in second.stderr
