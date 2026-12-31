#!/usr/bin/env python3
"""The one line `if got.candidates and got.candidates[0].finish_reason == "STOP":` against every way an answer ends here. Calls no model, costs $0.

    ../drops-venv/bin/python ten-builds/drops/stop_only.py        from the repo's top folder

A real google-genai client asks the judge's stand-in. A plain call is checked on its answer, a stream on its last chunk.
"""
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "judge"))
import half_answers  # noqa: E402
import stand_in  # noqa: E402
from google import genai  # noqa: E402

WHOLE, CUT = "The three steps are: first, open the console, then make the new key, and last, delete the old one.", "The three steps are: first, open the"
WAYS = ("whole", "cut", "safety", "drops", "dies", "blocks")


class NoReason(half_answers.Halfway):
    """A plain answer has no stream to drop. This is the nearest thing: a whole body whose answer names no finish reason."""

    def dropped(self, data):
        body = json.loads(data)
        del body["candidates"][0]["finishReason"], body["usageMetadata"]
        return json.dumps(body).encode()


class Dies(half_answers.Halfway):
    """The connection closes in the middle of the plain answer's JSON, or in the middle of the stream's last event."""

    def __init__(self, http):
        super().__init__(http, "dies")

    def write(self, data):
        if any(end in data for end in half_answers.ENDS):
            data = data[:len(data) // 2]
        self.http.wfile.write(data)


class StandIn(stand_in.StandIn):
    def answer(self, http, model, stream, question):
        way = question.split()[0]
        http = (half_answers.Halfway if stream else NoReason)(http, way) if way in ("drops", "safety") else Dies(http) if way == "dies" else http
        super().answer(http, model, stream, question)


def kept(got):
    if got.candidates and got.candidates[0].finish_reason == "STOP":
        return True
    return False


def main():
    os.environ.pop("GOOGLE_GENAI_USE_VERTEXAI", None)
    google = StandIn()
    client = genai.Client(api_key="no-key", http_options={"base_url": google.url})
    right = True
    for way in WAYS:
        for how in ("plain", "stream"):
            q = "%s %s: how do I rotate a key?" % (way, how)
            plan = {"whole": (0.0, "answers", WHOLE), "blocks": (0.0, "blocks", "")}.get(way, (0.0, "cut", CUT))
            google.plans[q] = lambda model, nth, plan=plan: plan
            words, got, trouble = "", None, ""
            try:
                if how == "plain":
                    got = client.models.generate_content(model=stand_in.FIRST, contents=q)
                    words = got.text or ""
                else:
                    for got in client.models.generate_content_stream(model=stand_in.FIRST, contents=q):
                        words += got.text or ""
            except Exception as e:
                trouble = "the library raised %s" % type(e).__name__
            keeps = False if trouble else kept(got)
            reason = getattr(got.candidates[0].finish_reason, "value", None) if got and got.candidates else "no candidate"
            right &= keeps == (way == "whole")
            print("%-7s %-7s %-10s reason: %-13s last words: %-22r %s" % (way, how, "KEPT" if keeps else "not kept", reason, words[-18:], trouble))
    print("right on every row: %s" % ("yes" if right else "NO"))
    sys.exit(not right)


if __name__ == "__main__":
    main()
