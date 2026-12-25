"""Call every path your spec names on the platform that serves it, and print what comes back.

    python -m measure.call_paths http://localhost:8090 /healthz /metrics
    python -m measure.call_paths http://localhost:8090 /healthz --post /v1/generate '{"prompt": "hi", "quality": "fast"}'

A platform can answer a path before your code does, as Cloud Run does with /healthz: a 404 there, and a 200 on a laptop. A path
is called with GET; --post sends a body, and costs what your service's answer costs. It exits 1 when any status is not a 2xx.
--out keeps the time, the URL and each status in a file.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import httpx


def call(client, url, method, path, body=None):
    try:
        r = client.request(method, url.rstrip("/") + path, json=body)
        return {"method": method, "path": path, "status": r.status_code, "answer": " ".join(r.text.split())[:80]}
    except httpx.HTTPError as exc:
        return {"method": method, "path": path, "status": None, "answer": type(exc).__name__}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("url", help="where the service runs")
    p.add_argument("paths", nargs="*", help="paths to call with GET, such as /healthz")
    p.add_argument("--post", nargs=2, action="append", default=[], metavar=("PATH", "BODY"), help="a path to call with a JSON body")
    p.add_argument("--out", help="also write what came back to this new file")
    a = p.parse_args(argv)
    try:
        posts = [(path, json.loads(body)) for path, body in a.post]
    except ValueError as exc:
        p.error(f"--post takes a path and a JSON body: {exc}")
    if a.out and Path(a.out).exists():
        p.error(f"{a.out} exists; a result is never overwritten, pick a new --out")
    with httpx.Client(timeout=240) as client:
        rows = [call(client, a.url, "GET", path) for path in a.paths] + [call(client, a.url, "POST", *x) for x in posts]
    for r in rows:
        print(f"{r['status'] or 'no answer'}  {r['method']} {r['path']}  {r['answer']}")
    if a.out:
        log = {"time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "url": a.url}
        Path(a.out).write_text(json.dumps({"log": log, "paths": rows}, indent=1) + "\n", encoding="utf-8")
    return 0 if all(r["status"] and 200 <= r["status"] < 300 for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
