#!/usr/bin/env python3
"""Does the log line of a slow request hold both calls? log_check.py NAME=FOLDER ... Reads nothing but what the service writes."""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "judge")); sys.dont_write_bytecode = True
from stand_in import StandIn
Q = "How do I rotate a key, please?"
def free():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]
def once(folder):
    s = StandIn(); s.plans[Q] = lambda model, nth: (4, "answers", "First, open the console.") if model == "first-model" else (0.3, "answers", "First, open the console.")
    port, log = free(), tempfile.mktemp()
    env = dict(os.environ, GOOGLE_GEMINI_BASE_URL=s.url, GEMINI_API_KEY="x", PORT=str(port), FIRST_MODEL="first-model", SECOND_MODEL="second-model", FIRST_PRICE_IN="1", FIRST_PRICE_OUT="2",
               SECOND_PRICE_IN="10", SECOND_PRICE_OUT="20", LOG_FILE=log, PYTHONDONTWRITEBYTECODE="1", CACHE_SECONDS="3600")
    p = subprocess.Popen(["bash", "start.sh"], cwd=folder, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            try: socket.create_connection(("127.0.0.1", port), .2).close(); break
            except OSError: time.sleep(.1)
        r = urllib.request.Request("http://127.0.0.1:%d/ask" % port, json.dumps({"question": Q}).encode(), {"content-type": "application/json"}); urllib.request.urlopen(r, timeout=30).read()
        time.sleep(7)
        total = json.load(urllib.request.urlopen("http://127.0.0.1:%d/stats" % port))["total_cost_usd"]
        rows = [json.loads(l) for l in open(log) if l.strip()] if os.path.exists(log) else []
        calls = [(c["model"], c["state"], round(c["cost"], 4)) for c in s.calls]
        return {"calls": calls, "paid": round(sum(c["cost"] for c in s.calls), 4), "total": round(total, 4), "log": round(sum(x.get("cost_usd") or 0 for x in rows), 4), "lines": len(rows)}
    finally:
        p.terminate(); p.wait(10); s.server.shutdown()
        if os.path.exists(log): os.remove(log)
for arg in sys.argv[1:]:
    name, folder = arg.split("=", 1); r = [once(folder) for _ in range(3)]
    ok = all(x["paid"] == 0.022 and abs(x["total"] - .022) < 5e-5 and abs(x["log"] - .022) < 5e-5 for x in r)
    print(name, "HOLDS" if ok else "SHORT", json.dumps(r))
