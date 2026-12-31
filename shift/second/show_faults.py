"""Show the 3 faults of the second shift's change, the one its checker passed, on a stand-in backend. Calls no model.

    python shift/second/show_faults.py

It copies gateway/ from commit dc50941, the code the change was written on, to a folder of its own, applies
record/change.diff to one copy and leaves another as it was. A clone without that commit takes gateway/ from the tag
part-6, and without the tag from today's code: the change applies only to the code it was written on, or the script stops. Then it sends each copy the same requests, on a stand-in
backend whose 2 models take the time this script gives them, and prints what the log line and /metrics say. The
request asks for the fast model, the deadline is 1 second, and the changed code starts its second call at 0.85 seconds:
  1. the fast model is blocked at 1.5 seconds, after the strong one has answered;
  2. both models answer, the strong one first;
  3. the fast model answers at 1.5 seconds, and the strong one raises an error the backend doesn't know (a RuntimeError).
The third fault was in the change it is a cheaper version of too, Part 5's overnight change (examples/night-change.patch): the script applies
that one to a third copy and sends it the same request.
It ends on OK when all 3 faults show, and stops with a sentence and exit code 1 when one no longer does, so CI sees the
record and this script drift apart. Your repo's gateway/ is never touched.
"""
import dataclasses
import importlib
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[2]
CHANGE = REPO / "shift/second/record/change.diff"
OVERNIGHT = REPO / "examples/night-change.patch"  # Part 5's change, change 1 of checker-test/changes.txt
COMMIT = "dc50941"  # shift/second/record/README.txt: the shift's folders came from this commit
FAST, STRONG = "fast-model", "strong-model"
DEADLINE = 1.0  # model_timeout_s: the changed code starts the second call at 0.85 of it
SLOW, QUICK = 1.5, 0.02  # seconds: the fast model's call, then the strong model's


def build(folder, change=None):
    """gateway/ at COMMIT in folder, with that change applied, if any."""
    folder.mkdir()
    held = [c for c in (COMMIT, "part-6", "HEAD")
            if subprocess.run(["git", "-C", str(REPO), "cat-file", "-e", c + "^{commit}"], capture_output=True).returncode == 0]
    if not held:
        sys.exit("this folder is no git clone of the course repo, so the code the change was written on can't be taken from it. "
                 "A downloaded archive has no history: clone the repo")
    archive = subprocess.run(["git", "-C", str(REPO), "archive", held[0], "gateway"], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(folder)], input=archive, check=True)
    if change:
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)  # so git apply patches this folder and no other
        if subprocess.run(["git", "apply", str(change)], cwd=folder).returncode:
            sys.exit("%s does not apply to gateway/ at %s: that is not the code the change was written on. This clone lacks that code, commit %s: "
                     "fetch the repo's history with git fetch --unshallow --tags, or clone it again without --depth" % (change.name, held[0], COMMIT))


def load(folder):
    """The gateway modules of that folder, imported in place of any other copy."""
    for name in [n for n in sys.modules if n == "gateway" or n.startswith("gateway.")]:
        del sys.modules[name]
    sys.path.insert(0, str(folder))
    try:
        app, backends, config = (importlib.import_module("gateway." + m) for m in ("app", "backends", "config"))
    finally:
        sys.path.remove(str(folder))
    if Path(app.__file__).resolve().parent != (folder / "gateway").resolve():
        sys.exit("imported %s, not the copy in %s: run this from a shell where gateway/ is not installed elsewhere" % (app.__file__, folder))
    return app, backends, config


class Lines(logging.Handler):
    """Keeps the gateway's log lines instead of printing them."""

    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def ask(gateway, plan):
    """One request on a fresh app. plan: model -> (seconds, "answers", "is blocked" or "raises RuntimeError").
    Returns the reply's status, the request's log lines and /metrics."""
    import json
    from fastapi.testclient import TestClient

    app, backends, config = gateway

    class TimedBackend:
        def generate(self, model, prompt, max_tokens):
            seconds, how = plan[model]
            time.sleep(seconds)
            if how == "is blocked":
                raise backends.BlockedError("SAFETY")
            if how == "raises RuntimeError":
                raise RuntimeError("an error the backend doesn't turn into its own")
            return backends.Completion(text="ok", input_tokens=100, output_tokens=50, finish_reason="STOP")

    settings = config.GatewayConfig(
        fast_model=FAST, strong_model=STRONG, model_timeout_s=DEADLINE,
        prices={FAST: config.ModelPrice(1.0, 2.0), STRONG: config.ModelPrice(10.0, 20.0)})  # tests/conftest.py's prices
    log = logging.getLogger("gateway")
    for handler in list(log.handlers):
        log.removeHandler(handler)
    lines = Lines()
    log.addHandler(lines)
    log.propagate = False
    client = TestClient(app.create_app(backend=TimedBackend(), config=settings), raise_server_exceptions=False)
    status = client.post("/v1/generate", json={"prompt": "hi", "quality": "fast"}).status_code
    metrics = client.get("/metrics").json()
    log.removeHandler(lines)
    return status, [json.loads(line) for line in lines.lines], metrics


def main():
    price = {FAST: (100 * 1.0 + 50 * 2.0) / 1e6, STRONG: (100 * 10.0 + 50 * 20.0) / 1e6}
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp, "before"))
        build(Path(tmp, "after"), CHANGE)
        build(Path(tmp, "overnight"), OVERNIGHT)
        before, after = load(Path(tmp, "before")), load(Path(tmp, "after"))
        missing = []

        status, lines, m = ask(after, {FAST: (SLOW, "is blocked"), STRONG: (QUICK, "answers")})
        logged = lines[0]["cost_usd"] if lines else None
        print("fault 1 | the fast model is blocked after the strong one answered | status %d | cost_usd in the log line %s"
              " | cost_usd_total in /metrics %s" % (status, logged, m["cost_usd_total"]))
        if not (status == 400 and logged is not None and abs(logged - price[STRONG]) < 1e-9 and m["cost_usd_total"] == 0.0):
            missing.append("fault 1: the log line no longer holds the strong model's cost while /metrics holds $0")

        status, lines, m = ask(after, {FAST: (SLOW, "answers"), STRONG: (QUICK, "answers")})
        cost = {name: m["by_model"][name]["cost_usd"] for name in (FAST, STRONG)}
        print("fault 2 | both models answer, the strong one first | status %d | /metrics cost_usd: %s %.4f, %s %.4f"
              " | the 2 calls cost %s %.4f and %s %.4f" % (status, FAST, cost[FAST], STRONG, cost[STRONG], FAST, price[FAST], STRONG, price[STRONG]))
        if not (status == 200 and cost[FAST] == 0.0 and abs(cost[STRONG] - price[FAST] - price[STRONG]) < 1e-9):
            missing.append("fault 2: /metrics no longer files both calls' cost under the strong model")

        plan = {FAST: (SLOW, "answers"), STRONG: (QUICK, "raises RuntimeError")}
        for name, gateway in (("before the change", before), ("after the change", after)):
            status, lines, m = ask(gateway, plan)
            print("fault 3 | the strong model raises an error the backend doesn't know, the fast one answers | %s: status %d,"
                  " log lines %d" % (name, status, len(lines)))
            if name == "before the change" and not (status == 200 and len(lines) == 1):
                missing.append("fault 3: the code before the change no longer answers 200 with a log line")
            if name == "after the change" and not (status == 500 and not lines):
                missing.append("fault 3: the changed code no longer answers 500 with no log line")

        status, lines, m = ask(load(Path(tmp, "overnight")), plan)
        print("Part 5's overnight change | the same request as fault 3 | status %d, log lines %d" % (status, len(lines)))
        if not (status == 500 and not lines):
            missing.append("Part 5's overnight change no longer answers that request with a 500 and no log line")

    if missing:
        sys.exit("NOT SHOWN: " + "; ".join(missing) + ". The record in shift/second/record/README.txt and this script disagree.")
    print("OK: all 3 faults of shift/second/record/change.diff show, as shift/second/record/README.txt lists them.")


if __name__ == "__main__":
    main()
