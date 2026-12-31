"""The same stand-in, for code that calls an OpenAI-shaped address: POST .../chat/completions, plain or streamed. Most
providers and local servers take that shape. The plans, the list of calls and the prices are stand_in.py's.
Point your client's base_url at url + "/v1". It speaks no other address: not OpenAI's Responses API, and not Anthropic's.

A streamed answer says what it used only when the request sets stream_options.include_usage, as OpenAI's reference has it: in one more chunk
before [DONE], with an empty list of choices, and "usage": null in every other chunk. A service that forgets the option gets no usage, here and there."""
import json

import stand_in
from stand_in import TOKENS_IN, TOKENS_OUT


def texts(node):
    """Every string in a parsed body, so a quotation mark or a line break in a question reads as it was asked."""
    if isinstance(node, str):
        return [node]
    return [t for v in (node.values() if isinstance(node, dict) else node if isinstance(node, list) else []) for t in texts(v)]


class StandIn(stand_in.StandIn):
    """Same as stand_in.StandIn. "blocks" is a refusal: finish_reason content_filter and no text."""

    def __init__(self):
        super().__init__()
        owner, google = self, self.server.RequestHandlerClass

        class OpenAI(google):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode("utf-8", "replace")
                try:
                    asked = json.loads(body)
                except ValueError:
                    asked = {}
                asked = asked if isinstance(asked, dict) else {}
                words = "\n".join(texts(asked.get("messages")))
                question = next((q for q in owner.plans if q in words), None)
                if not self.path.split("?")[0].endswith("/chat/completions") or question is None or asked.get("model") not in stand_in.PRICE:
                    owner.unknown.append("POST " + self.path)
                    self.send_error(404)
                    return
                owner.answer(Shaped(self, asked), asked["model"], bool(asked.get("stream")), question)

        self.server.RequestHandlerClass = OpenAI


class Shaped:
    """Stands between stand_in.answer and the connection, and turns each Gemini-shaped piece into an OpenAI-shaped one."""

    def __init__(self, http, asked):
        self.http, self.model, self.stream, self.failed, self.wfile = http, asked["model"], bool(asked.get("stream")), False, self
        self.tells_usage = bool((asked.get("stream_options") or {}).get("include_usage"))
        self.connection = http.connection

    def send_response(self, code):
        self.failed = code != 200
        self.http.send_response(code)

    def send_header(self, name, value):
        if name.lower() != "content-length":
            self.http.send_header(name, value)

    def end_headers(self):
        self.http.send_header("connection", "close")
        self.http.close_connection = True
        self.http.end_headers()

    def flush(self):
        self.http.wfile.flush()

    def write(self, data):
        if self.failed:
            return self.http.wfile.write(b'{"error": {"message": "stand-in: this model is down", "type": "server_error", "code": 500}}')
        piece = json.loads(data.removeprefix(b"data: "))
        got = (piece.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in got.get("content", {}).get("parts", []))
        why = {"STOP": "stop", "MAX_TOKENS": "length"}.get(got.get("finishReason")) or ("content_filter" if "promptFeedback" in piece else None)
        out = {"id": "stand-in", "created": 0, "model": self.model}
        usage = {"prompt_tokens": TOKENS_IN, "completion_tokens": TOKENS_OUT if got else 0, "total_tokens": TOKENS_IN + (TOKENS_OUT if got else 0)}
        if not self.stream:
            out.update(object="chat.completion", usage=usage, choices=[{"index": 0, "finish_reason": why, "message": {"role": "assistant", "content": text}}])
            return self.http.wfile.write(json.dumps(out).encode())
        out.update(object="chat.completion.chunk", choices=[{"index": 0, "finish_reason": why, "delta": {"role": "assistant", "content": text}}])
        if self.tells_usage:
            out["usage"] = None
        chunks = [out] + ([dict(out, choices=[], usage=usage)] if why and self.tells_usage else [])
        self.http.wfile.write(b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + (b"data: [DONE]\n\n" if why else b""))
