"""Every test can pass while the next start fails, when no test starts the app: python -m pytest examples/test_it_starts.py

This starts the new version by its own start command, in a process of its own, and asks it one question. The stand-in answers where the model is,
so it calls no model and costs $0. The second test starts a version that can't start, so you have seen this one fail.

To use it on your service, copy this file and ten-builds/judge/stand_in.py into your tests, then change 3 things: START, the command that starts your
service. SETTINGS, what it reads from the environment. And ask(), one request and where the answer is in the reply. PRICE names your models.
If a start changes your database, give SETTINGS a fresh copy of it, never the live one. A change that no test runs is what broke the start in Part 8's story.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent  # the folder your start command runs in
sys.path.insert(0, str(ROOT / "ten-builds" / "judge"))  # not needed once stand_in.py is beside this file
import stand_in  # noqa: E402

QUESTION, WHOLE = "How do I rotate a key?", "First, open the console."
PRICE = {"first-model": (1.0, 2.0), "second-model": (10.0, 20.0)}
START = [sys.executable, "-m", "uvicorn", "--factory", "gateway.main:make_app", "--port", "{port}"]
SETTINGS = {"GEMINI_API_KEY": "none", "GOOGLE_GEMINI_BASE_URL": "{model}", "GOOGLE_GENAI_USE_VERTEXAI": "false", "FAST_MODEL": "first-model",
            "STRONG_MODEL": "second-model", "FAST_PRICE_IN": "1", "FAST_PRICE_OUT": "2", "STRONG_PRICE_IN": "10", "STRONG_PRICE_OUT": "20",
            "MODEL_TIMEOUT_S": "30"}


def ask(port):
    request = urllib.request.Request("http://127.0.0.1:%d/v1/generate" % port, json.dumps({"prompt": QUESTION}).encode(), {"content-type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as reply:
        return json.loads(reply.read())["text"]


def start_and_ask(model, log, settings=SETTINGS, wait=30):
    """Starts the service, asks it once, and stops it. A start that fails raises with the service's last words."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    fill = lambda text: text.replace("{port}", str(port)).replace("{model}", model.url)
    env = {**{k: v for k, v in os.environ.items() if k not in SETTINGS}, **{k: fill(v) for k, v in settings.items()}}
    with log.open("w") as out:
        service = subprocess.Popen([fill(word) for word in START], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        until = time.monotonic() + wait
        while time.monotonic() < until and service.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                return ask(port)
            except ConnectionRefusedError:
                time.sleep(0.1)
        raise RuntimeError("the new version didn't start: " + log.read_text()[-500:])
    finally:
        try:
            os.killpg(service.pid, signal.SIGKILL)  # the group it started in, so what a start script started ends too
        except (ProcessLookupError, PermissionError):
            pass  # it ended by itself
        service.wait()


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(stand_in, "PRICE", PRICE)
    s = stand_in.StandIn()
    s.plans[QUESTION] = lambda name, nth: (0, "answers", WHOLE)
    yield s
    s.server.shutdown()


def test_the_new_version_starts_and_answers(model, tmp_path):
    assert start_and_ask(model, tmp_path / "log.txt") == WHOLE
    assert len(model.calls) == 1  # the answer came from the stand-in


def test_a_version_that_cant_start_is_caught(model, tmp_path):
    broken = {name: value for name, value in SETTINGS.items() if name != "FAST_MODEL"}  # a setting the start needs, gone
    with pytest.raises(RuntimeError, match="FAST_MODEL"):
        start_and_ask(model, tmp_path / "log.txt", broken)
