"""Bad moment 4 of docs/six-bad-moments.md: the first model is slow, so the second is asked too. Calls no model, costs $0, about 10 seconds.

    python -m measure.slow_model

What has to hold: the cost the gateway counts holds every call it started, the one whose answer nobody used included. It sends one request
to 2 versions of the gateway, on the stand-in of shift/second/show_faults.py: the code Part 5's overnight change was written on, which asks
one model, and that code with the change (examples/night-change.patch), which asks the second one when the first is slow. Then it waits for
every call to end and sets their cost beside what the log line and /metrics say.
It ends on OK when the overnight change still leaves a call out, and stops with a sentence and exit code 1 when it no longer does. Your
repo's gateway/ is never touched.
"""
import json
import logging
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shift" / "second"))
import show_faults  # noqa: E402

FAST, STRONG = show_faults.FAST, show_faults.STRONG
DEADLINE = 4.0  # model_timeout_s: the overnight change asks the second model after 45% of it, 1.8 seconds
SECONDS = {FAST: 2.5, STRONG: 0.02}  # slow, and still inside the deadline
PRICE = {FAST: (100 * 1.0 + 50 * 2.0) / 1e6, STRONG: (100 * 10.0 + 50 * 20.0) / 1e6}  # of one answer, 100 tokens in and 50 out


def ask(gateway):
    """One request on a fresh app: what it answered, what it started, what ran to its end, and what it says it cost."""
    from fastapi.testclient import TestClient

    app, backends, config = gateway
    started, ended = [], []

    class Slow:
        def generate(self, model, prompt, max_tokens):
            started.append(model)
            time.sleep(SECONDS[model])
            ended.append(model)
            return backends.Completion(text="ok", input_tokens=100, output_tokens=50, finish_reason="STOP")

    settings = config.GatewayConfig(fast_model=FAST, strong_model=STRONG, model_timeout_s=DEADLINE,
                                    prices={FAST: config.ModelPrice(1.0, 2.0), STRONG: config.ModelPrice(10.0, 20.0)})
    log, lines = logging.getLogger("gateway"), show_faults.Lines()
    for handler in list(log.handlers):
        log.removeHandler(handler)
    log.addHandler(lines)
    log.propagate = False
    client = TestClient(app.create_app(backend=Slow(), config=settings), raise_server_exceptions=False)
    body = client.post("/v1/generate", json={"prompt": "hi", "quality": "fast"}).json()
    until = time.monotonic() + 30
    while len(ended) < len(started) and time.monotonic() < until:  # the call nobody waited for runs on to its end
        time.sleep(0.05)
    total = client.get("/metrics").json()["cost_usd_total"]
    log.removeHandler(lines)
    logged = json.loads(lines.lines[0])["cost_usd"] if lines.lines else None
    return {"answered by": body.get("model"), "started": started, "ended": ended, "paid": sum(PRICE[m] for m in ended), "logged": logged, "total": total}


def missing(before, overnight):
    """Why this no longer shows the fault, one sentence each; empty when it does."""
    same = lambda a, b: a is not None and abs(a - b) < 1e-9
    out = []
    if not (before["ended"] == [FAST] and same(before["logged"], before["paid"]) and same(before["total"], before["paid"])):
        out.append("the code before the change no longer makes 1 call and counts it")
    if sorted(overnight["ended"]) != sorted([FAST, STRONG]):
        out.append("the overnight change no longer runs both calls to their end")
    elif not (same(overnight["logged"], PRICE[STRONG]) and same(overnight["total"], PRICE[STRONG])):
        out.append("the overnight change no longer leaves the slow call out of its count")
    return out


def main():
    with tempfile.TemporaryDirectory() as tmp:
        show_faults.build(Path(tmp, "before"))
        show_faults.build(Path(tmp, "overnight"), show_faults.OVERNIGHT)
        found = {name: ask(show_faults.load(Path(tmp, name))) for name in ("before", "overnight")}
    for name, says in (("before", "before the change"), ("overnight", "with the overnight change")):
        r = found[name]
        print(f"{says}: {r['answered by']} answered | calls that ran to their end {len(r['ended'])}, for ${r['paid']:.4f} | "
              f"the log line says ${r['logged'] or 0:.4f} | /metrics says ${r['total']:.4f}")
    if missing(**found):
        sys.exit("NOT SHOWN: " + "; ".join(missing(**found)))
    print("OK: with the overnight change, the slow call is paid for and in no count")


if __name__ == "__main__":
    main()
