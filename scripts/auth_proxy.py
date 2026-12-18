"""Local connector to the private Cloud Run gateway: adds a fresh Google identity token to every request.

gcloud run services proxy stops answering about an hour after it starts (its token is never renewed), so
this connector asks gcloud for a new identity token every 30 minutes. It passes the X-Request-ID header both ways,
so an id a script sends is the one Cloud Run's logs record. Usage: python auth_proxy.py PORT URL
"""
import subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import httpx

PORT, TARGET = int(sys.argv[1]), sys.argv[2].rstrip("/")
_token = {"value": None, "at": 0.0}
_lock = threading.Lock()


def token():
    with _lock:
        if not _token["value"] or time.time() - _token["at"] > 1800:
            out = subprocess.run(["gcloud", "auth", "print-identity-token"], capture_output=True, text=True, check=True)
            _token["value"], _token["at"] = out.stdout.strip(), time.time()
        return _token["value"]


client = httpx.Client(timeout=300.0)


class Handler(BaseHTTPRequestHandler):
    def _forward(self, method):
        body = self.rfile.read(int(self.headers.get("content-length") or 0)) if method == "POST" else None
        request_id = self.headers.get("X-Request-ID")
        try:
            headers = {"Authorization": "Bearer " + token(), "content-type": "application/json"}
            if request_id:
                headers["X-Request-ID"] = request_id
            r = client.request(method, TARGET + self.path, content=body, headers=headers)
            status, data, request_id = r.status_code, r.content, r.headers.get("X-Request-ID")
        except Exception as exc:  # a lost request answers 599 to the benchmark, which counts it as an error
            status, data = 599, ('{"error": "%s"}' % type(exc).__name__).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        if request_id:
            self.send_header("X-Request-ID", request_id)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self._forward("POST")

    def do_GET(self):
        self._forward("GET")

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
