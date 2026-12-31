"""Ask the gateway for a streamed answer and time its first words where the caller waits.

``make_stream_post(url, client)`` returns ``post(body) -> (status, json)``, the shape gateway.bench.run takes. For a
stream it returns the last event's fields, the answer's whole ``text`` and ``first_wall_ms``, the time on this machine
from sending the request to the first piece of answer text. A stream that ends on an error event returns that event,
so the benchmark counts a lost answer. A reply that is no stream (a 400, a 422, a 502) comes back as it is.
"""
import json
import time

import httpx


def make_stream_post(url, client, clock=time.perf_counter):
    endpoint = url.rstrip("/") + "/v1/generate"

    def post(body):
        started, first, pieces, event = clock(), None, [], None
        try:
            with client.stream("POST", endpoint, json=body) as response:
                if not response.headers.get("content-type", "").startswith("text/event-stream"):
                    response.read()
                    try:
                        data = response.json()
                    except ValueError:
                        data = {}
                    return response.status_code, data if isinstance(data, dict) else {}
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        event = line[len("event: "):]
                    elif line.startswith("data: "):
                        data = json.loads(line[len("data: "):])
                        if event == "delta":
                            if first is None:
                                first = (clock() - started) * 1000.0
                            pieces.append(data["text"])
                        elif event == "done":
                            return 200, {**data, "text": "".join(pieces), "first_wall_ms": first}
                        elif event == "error":
                            return 200, {**data, "first_wall_ms": first}
        except httpx.HTTPError as exc:
            return 0, {"error": type(exc).__name__}
        return 200, {"error": "stream_ended_early", "first_wall_ms": first}

    return post
