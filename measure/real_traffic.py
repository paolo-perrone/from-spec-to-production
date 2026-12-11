"""Real traffic on a live gateway, timed from outside: the first request after a quiet spell, and the cache.

Part 4 ran this once, on the live gateway, into results/real-traffic-1.json.

Part A, the first request after a quiet spell: 1 request, then 10 more one after another. Each is timed on
this machine (wall_ms) and by the gateway (latency_ms); the gap is time spent before the request reached the
code, which holds any wait for a new instance. Leave the service with no traffic first, and say for how long
with --quiet-before.

Part B, the cache: 20 new short prompts sent once (the fill), then each sent 6 more times with all 120 repeats
in flight at once. Which instance served each request is read afterwards from Cloud Run's logs
(labels.instanceId), by the X-Request-ID this script sends.

  python -m measure.real_traffic --url http://localhost:8090 --out results/real-traffic-2.json \\
      --quiet-before "15 minutes with no traffic"

Through scripts/auth_proxy.py the URL is the proxy's. --identity-token signs each request with
`gcloud auth print-identity-token` instead, for a URL that needs a sign-in. The run makes at least 31 model
calls (11 for part A, 20 for the fill) and more for every repeat the cache misses. It refuses to overwrite --out.
"""
import argparse
import json
import platform
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

COLD = [
    "In one sentence, what is a p99 latency?",
    "In one sentence, what does a load balancer do?",
    "In one sentence, what is a container image?",
    "In one sentence, what is a retry with backoff?",
    "In one sentence, what is a cache hit?",
    "In one sentence, what is a cold start in serverless computing?",
    "In one sentence, what does an HTTP 429 status mean?",
    "In one sentence, what is a service account?",
    "In one sentence, what is a health check endpoint?",
    "In one sentence, what is a time-to-live on a cache entry?",
    "In one sentence, what is a percentile in latency measurement?",
]
CACHE = [f"In one sentence, name one use of the number {n} in software engineering." for n in range(2, 22)]
REPEATS = 6


def traffic(post):
    """Send part A one after another, then part B's fill and its repeats. ``post(prompt, phase)`` returns a row."""
    rows = [post(p, "cold-first" if i == 0 else "cold-next") for i, p in enumerate(COLD)]
    with ThreadPoolExecutor(max_workers=len(CACHE)) as pool:
        rows += list(pool.map(lambda p: post(p, "cache-fill"), CACHE))
    repeats = [p for p in CACHE for _ in range(REPEATS)]
    with ThreadPoolExecutor(max_workers=len(repeats)) as pool:
        rows += list(pool.map(lambda p: post(p, "cache-repeat"), repeats))
    return rows


def make_post(url, client, quality, max_tokens, headers):
    endpoint = url.rstrip("/") + "/v1/generate"

    def post(prompt, phase):
        rid = uuid.uuid4().hex
        sent = datetime.now(timezone.utc).isoformat()
        t0 = time.perf_counter()
        try:
            r = client.post(endpoint, json={"prompt": prompt, "quality": quality, "max_tokens": max_tokens},
                            headers={**headers, "X-Request-ID": rid})
            ok_json = r.headers.get("content-type", "").startswith("application/json")
            status, body = r.status_code, (r.json() if ok_json else {})
        except Exception as exc:  # a lost request is a row with status 0, never a stopped run
            status, body = 0, {"error": type(exc).__name__}
        wall = (time.perf_counter() - t0) * 1000
        return {"phase": phase, "request_id": rid, "sent": sent, "prompt": prompt, "status": status,
                "wall_ms": round(wall, 1), "latency_ms": body.get("latency_ms"), "cached": body.get("cached"),
                "model": body.get("model"), "fallback": body.get("fallback"), "error": body.get("error")}

    return post


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", required=True, help="base URL of the gateway, e.g. the auth proxy's")
    p.add_argument("--out", required=True)
    p.add_argument("--quality", default="fast", choices=["fast", "best", "auto"])
    p.add_argument("--max-tokens", type=int, default=256)
    p.add_argument("--quiet-before", default="not recorded", help="how long the service had no traffic first")
    p.add_argument("--identity-token", action="store_true", help="sign each request with gcloud's identity token")
    a = p.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        sys.exit(f"{out} exists; measurements are never overwritten, pick a new --out")

    import httpx

    headers = {}
    if a.identity_token:
        token = subprocess.run(["gcloud", "auth", "print-identity-token"], capture_output=True, text=True,
                               check=True).stdout.strip()
        headers["Authorization"] = "Bearer " + token
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=200)
    started = datetime.now(timezone.utc).isoformat()
    with httpx.Client(timeout=240.0, limits=limits) as client:
        rows = traffic(make_post(a.url, client, a.quality, a.max_tokens, headers))
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    log = {"started": started, "ended": datetime.now(timezone.utc).isoformat(), "url": a.url,
           "quiet_before": a.quiet_before, "quality": a.quality, "max_tokens": a.max_tokens,
           "commit": commit or None, "python": platform.python_version()}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"log": log, "rows": rows}, indent=1) + "\n")
    print("wrote", out, len(rows), "rows")


if __name__ == "__main__":
    main()
