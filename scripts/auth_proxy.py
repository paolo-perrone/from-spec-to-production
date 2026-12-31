"""Reach a private Cloud Run service from this machine: every request gets a fresh Google identity token.

    python scripts/auth_proxy.py 8090 https://llm-gateway-....run.app      then use http://localhost:8090

gcloud run services proxy stops answering about an hour after it starts (its token is never renewed), so this one asks
gcloud for a new identity token every 30 minutes. It needs gcloud, signed in: gcloud auth login. It stops at its start,
and says why, when gcloud gives no token. A request it can't deliver gets a 599 with the reason, and the reason goes to
stderr too.

A streamed answer (text/event-stream) goes on to you piece by piece, as the service sends it. Any other answer is
read whole first.

Your own headers go through both ways, X-Request-ID among them, so an id a script sends is the one Cloud Run's logs
record. When a request already holds an Authorization of its own, the token goes in X-Serverless-Authorization, which
Cloud Run checks first; we have not tried that on a live service.
"""
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import httpx

RENEW_S = 1800
# These describe one connection, or the length and packing of a body httpx has already unpacked.
NOT_PASSED = {"host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
              "transfer-encoding", "upgrade", "content-length", "content-encoding", "accept-encoding"}


class NoToken(Exception):
    """gcloud gave no identity token."""


class Token:
    def __init__(self):
        self.value, self.at, self.lock = None, 0.0, threading.Lock()

    def get(self):
        with self.lock:
            if not self.value or time.time() - self.at > RENEW_S:
                try:
                    out = subprocess.run(["gcloud", "auth", "print-identity-token"], capture_output=True, text=True)
                except FileNotFoundError:
                    raise NoToken("gcloud is not installed: https://cloud.google.com/sdk/docs/install") from None
                if out.returncode or not out.stdout.strip():
                    raise NoToken("gcloud gave no identity token: " + (out.stderr.strip() or "no message")
                                  + " (sign in with: gcloud auth login)")
                self.value, self.at = out.stdout.strip(), time.time()
            return self.value


def handler(target, token, client):
    class Handler(BaseHTTPRequestHandler):
        def forward(self):
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in NOT_PASSED}
            own = any(k.lower() == "authorization" for k in headers)
            try:
                headers["X-Serverless-Authorization" if own else "Authorization"] = "Bearer " + token.get()
                with client.stream(self.command, target + self.path, content=body or None, headers=headers) as r:
                    back = [(k, v) for k, v in r.headers.items() if k.lower() not in NOT_PASSED | {"date", "server"}]
                    if r.headers.get("content-type", "").startswith("text/event-stream"):
                        return self.pass_on(r, back)  # a streamed answer: each piece goes on as it arrives
                    status, data = r.status_code, r.read()
            except (NoToken, httpx.HTTPError) as exc:  # a lost request: the benchmark counts it as an error
                why = str(exc) if isinstance(exc, NoToken) else f"{type(exc).__name__}: {exc}"
                print(f"599 {self.command} {self.path}: {why}", file=sys.stderr, flush=True)
                status, data, back = 599, json.dumps({"error": why}).encode(), [("content-type", "application/json")]
            self.send_response(status)
            for k, v in back:
                self.send_header(k, v)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def pass_on(self, r, back):
            """Send a stream on piece by piece. Held until it was whole, a streamed answer would reach the caller
            all at once, and its first words would be timed as its last."""
            self.send_response(r.status_code)
            for k, v in back:
                self.send_header(k, v)
            self.send_header("connection", "close")  # no length is known: the end of the connection ends the answer
            self.end_headers()
            self.close_connection = True
            try:
                for piece in r.iter_bytes():
                    self.wfile.write(piece)
                    self.wfile.flush()
            except (httpx.HTTPError, OSError) as exc:  # the stream broke after its start: the caller sees it end early
                print(f"stream cut {self.command} {self.path}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = forward

        def log_message(self, *args):
            pass

    return Handler


def main(argv):
    if len(argv) != 2 or not argv[0].isdigit():
        sys.exit("usage: python scripts/auth_proxy.py PORT URL")
    port, target = int(argv[0]), argv[1].rstrip("/")
    if urlsplit(target).scheme not in ("http", "https") or not urlsplit(target).netloc:
        sys.exit(f"the URL is {argv[1]!r}, and it must be the service's, such as https://llm-gateway-....run.app. Empty means "
                 "gcloud run services describe found no such service: check --project and --region")
    token = Token()
    try:
        token.get()
    except NoToken as exc:
        sys.exit(str(exc))
    server = ThreadingHTTPServer(("127.0.0.1", port), handler(target, token, httpx.Client(timeout=300.0)))
    print(f"http://localhost:{port} reaches {target}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
