"""Offline tests for scripts/measure.sh: a real gateway and benchmark on a stand-in for Gemini, in a throwaway repo. No model call."""
import json
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CALL = "            response = self.client.models.generate_content("            # gateway/gemini.py's one model call
THROWN_AWAY = ("            import threading; threading.Thread(target=lambda: (__import__('time').sleep(1), "  # sent late
               "self.client.models.generate_content(model=model, contents='thrown away', config=config)), daemon=True).start()\n")


@pytest.fixture
def gemini():
    """A stand-in that answers `left` calls, then turns the rest away with a 401, as Google does after a sign-in ran out."""
    class Gemini(BaseHTTPRequestHandler):
        def do_POST(self):
            asked = self.rfile.read(int(self.headers["content-length"]))
            if b"thrown away" in asked: time.sleep(1.5)                    # still running when the last answer is back
            with lock: server.left -= 1; signed_in = server.left >= 0
            body = json.dumps({"candidates": [{"content": {"role": "model", "parts": [{"text": "an answer"}]}, "finishReason": "STOP"}],
                               "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 600, "thoughtsTokenCount": 400}}
                              if signed_in else {"error": {"code": 401, "message": "signed out", "status": "UNAUTHENTICATED"}}).encode()
            self.send_response(200 if signed_in else 401)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args): pass
    server, lock = ThreadingHTTPServer(("127.0.0.1", 0), Gemini), threading.Lock()
    server.left = 10 ** 6
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def two_free_ports():
    """2 ports in a row, below the range the system hands out by itself, so no connection takes one meanwhile."""
    while True:
        port = random.randrange(15000, 30000, 2)
        with socket.socket() as one, socket.socket() as next_one:
            try: one.bind(("127.0.0.1", port)), next_one.bind(("127.0.0.1", port + 1))
            except OSError: continue
            return port


def measure(tmp_path, gemini, port=None, changes=()):
    """One run of measure.sh, with `changes`, each a file of gateway/ and its old and new text, committed first."""
    repo, folder = tmp_path / "repo", tmp_path / "night"
    if not repo.exists():
        shutil.copytree(ROOT / "gateway", repo / "gateway", ignore=shutil.ignore_patterns("__pycache__"))
        (repo / ".gitignore").write_text("__pycache__/\n.venv/\n")
        (repo / ".venv" / "bin").mkdir(parents=True)
        python = repo / ".venv" / "bin" / "python"                         # measure.sh runs the repo's own Python
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)
        folder.mkdir()
        shutil.copy(ROOT / "scripts" / "measure.sh", folder)
        (folder / "prompts.jsonl").write_text("".join(json.dumps({"prompt": f"prompt {n}"}) + "\n" for n in range(8)))
        (folder / "cases.jsonl").write_text("".join(json.dumps({"prompt": f"case {n}", "must_contain": "answer"}) + "\n" for n in range(4)))
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    for name, old, new in changes:
        path = repo / "gateway" / name
        assert old in path.read_text()
        path.write_text(path.read_text().replace(old, new))
    subprocess.run("git add -A && git -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false commit -qm x --allow-empty",
                   cwd=repo, shell=True, check=True)
    (folder / "env").write_text(f"GEMINI_API_KEY=fake\nGOOGLE_GEMINI_BASE_URL=http://127.0.0.1:{gemini.server_port}\n"
                                f"PORT={port or two_free_ports()}\nPROMPTS={folder}/prompts.jsonl\nEVALS={folder}/cases.jsonl\n")
    done = subprocess.run([str(folder / "measure.sh")], cwd=repo, capture_output=True, text=True, timeout=120)
    return done, folder


def test_a_call_the_gateway_throws_away_is_counted_and_its_own_meter_is_not_read(tmp_path, gemini):
    done, folder = measure(tmp_path, gemini)
    old = json.loads(done.stdout)
    # 12 calls to the fast or the strong model, 1,000 tokens in and 1,000 out, thinking included
    calls = [json.loads(line) for line in next((folder / "runs").glob("*.calls.jsonl")).read_text().splitlines()]
    price = {"gemini-4-hydrogen": 0.009, "gemini-4-neon": 0.018}
    assert len(calls) == 12 and old["cost"] == pytest.approx(sum(price[c["model"]] for c in calls) / 12)
    assert old["commit"] == subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path / "repo", capture_output=True, text=True).stdout.strip()
    time.sleep(1)                                                             # a run's files are named by the second
    done, folder = measure(tmp_path, gemini, changes=[("gemini.py", CALL, THROWN_AWAY + CALL), ("app.py", "cost_usd = _compute", "cost_usd = 0 * _compute")])
    assert json.loads(done.stdout)["cost"] == pytest.approx(2 * old["cost"], abs=2e-6)


def test_a_gateway_that_reaches_google_round_the_counter_gives_no_numbers(tmp_path, gemini):
    done, _ = measure(tmp_path, gemini, changes=[("main.py", "http_options=types.HttpOptions(",
                                                       f'http_options=types.HttpOptions(base_url="http://127.0.0.1:{gemini.server_port}",')])
    assert done.returncode == 1 and done.stdout == ""
    assert "8 prompts were answered on 0 counted calls" in done.stderr


@pytest.mark.parametrize("answered, why", [(5, "3 of 8 prompts got no answer"), (8, "4 of 4 quality questions got no answer")])
def test_a_run_whose_sign_in_ran_out_gives_no_numbers(tmp_path, gemini, answered, why):
    gemini.left = answered
    done, _ = measure(tmp_path, gemini)
    assert done.returncode == 1 and done.stdout == "" and why in done.stderr


def test_a_run_that_stops_before_its_first_request_exits_75_and_leaves_no_log_to_pay_for(tmp_path, gemini):
    done, folder = measure(tmp_path, gemini, port=gemini.server_port)
    assert done.returncode == 75 and "is a port in use" in done.stderr
    done, folder = measure(tmp_path, gemini, changes=[("main.py", "def make_app(", "raise SystemExit('broken')\ndef make_app(")])
    assert done.returncode == 75 and "the gateway stopped at its start: broken" in done.stderr
    (tmp_path / "repo" / "gateway" / "app.py").write_text("x = 1\n")
    done = subprocess.run([str(folder / "measure.sh")], cwd=tmp_path / "repo", capture_output=True, text=True)
    assert done.returncode == 75 and "a run measures a commit" in done.stderr
    assert not list((folder / "runs").glob("*.log"))


def test_a_gateway_setting_exported_in_your_terminal_does_not_reach_the_gateway(tmp_path, gemini, monkeypatch):
    for name in ("FAST_THINKING", "STRONG_THINKING", "THINKING_ALLOWANCE_TOKENS", "AUTO_STRONG_ABOVE_TOKENS", "CACHE_TTL_SECONDS",
                 "RETRY_WITHIN_S", "RETRY_WAIT_S"):
        monkeypatch.setenv(name, "not a setting")                             # the gateway refuses to start on any of these
    done, _ = measure(tmp_path, gemini)
    assert done.returncode == 0, done.stderr
