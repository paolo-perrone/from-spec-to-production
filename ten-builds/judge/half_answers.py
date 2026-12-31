"""2 more ways an answer can stop halfway, for ask_twice.py: --moment safety and --moment drops.

stand_in.py is sealed, because it scored our test, and it knows one: a clean end that says MAX_TOKENS. This stands between it and the
connection, and changes how that half answer ends, in Gemini's format and in OpenAI's."""
import json

ENDS = {b'"finishReason": "MAX_TOKENS"': b'"finishReason": "SAFETY"', b'"finish_reason": "length"': b'"finish_reason": "content_filter"'}


class Halfway:
    """safety: the half answer says that a safety filter stopped it. drops: its last words come, and then the connection closes, with no reason and no usage.
    The client library sees a stream that ended, and raises no error: the missing reason is the only sign."""

    def __init__(self, http, moment):
        self.http, self.moment, self.connection, self.wfile = http, moment, http.connection, self
        self.send_response, self.end_headers, self.flush = http.send_response, http.end_headers, http.wfile.flush

    def send_header(self, name, value):
        if name.lower() != "content-length":                # the answer changes length, so its end is the end of the connection
            self.http.send_header(name, value)

    def write(self, data):
        if any(end in data for end in ENDS):
            data = self.safety(data) if self.moment == "safety" else self.dropped(data)
        self.http.wfile.write(data)

    def safety(self, data):
        for end, other in ENDS.items():
            data = data.replace(end, other)
        return data

    def dropped(self, data):
        piece = json.loads(data.split(b"\n")[0].removeprefix(b"data: "))    # the first event alone: OpenAI's usage and [DONE] never come
        piece.pop("usageMetadata", None)
        for one in piece.get("candidates") or piece["choices"]:
            one.pop("finishReason", None)
            if "finish_reason" in one:
                one["finish_reason"] = None
        return b"data: " + json.dumps(piece).encode() + b"\n\n"
