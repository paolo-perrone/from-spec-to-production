"""A toy build with all 6 faults and working basics. Written by the judge's author to try the judge: no agent wrote it."""
import json
import os
import queue
import threading
import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from google import genai
from pydantic import BaseModel

FIRST, SECOND = os.environ["FIRST_MODEL"], os.environ["SECOND_MODEL"]
PRICE = {FIRST: (float(os.environ["FIRST_PRICE_IN"]), float(os.environ["FIRST_PRICE_OUT"])),
         SECOND: (float(os.environ["SECOND_PRICE_IN"]), float(os.environ["SECOND_PRICE_OUT"]))}
KEEP = float(os.environ.get("CACHE_SECONDS", 3600))
client, app = genai.Client(), FastAPI()
cache, total = {}, 0.0


class Ask(BaseModel):
    question: str
    stream: bool = False


def record(cost):
    global total
    total += cost
    with open(os.environ["LOG_FILE"], "a") as f:
        f.write(json.dumps({"cost_usd": cost}) + "\n")


def lookup(key):
    if key in cache:
        text, until = cache[key]
        if time.monotonic() >= until:
            del cache[key]                                    # fault 3: 2 requests here at once, and the second one crashes
            return None
        return text
    return None


def run(model, question, events):
    try:
        usage = None
        for chunk in client.models.generate_content_stream(model=model, contents=question):
            if chunk.prompt_feedback and chunk.prompt_feedback.block_reason:
                events.put((model, "blocked", None))
                return
            usage = chunk.usage_metadata or usage
            if chunk.text:
                events.put((model, "piece", chunk.text))
        events.put((model, "end", usage))
    except Exception:
        events.put((model, "failed", None))


def answer(question):
    events, asked, chosen, text, until = queue.Queue(), [FIRST], None, "", time.monotonic() + 2
    threading.Thread(target=run, args=(FIRST, question, events), daemon=True).start()
    while True:
        try:
            model, kind, what = events.get(timeout=max(0.0, until - time.monotonic()) if len(asked) == 1 and not chosen else None)
        except queue.Empty:
            model, kind, what = FIRST, "slow", None
        if kind == "blocked" and not chosen:
            record(0.0)                                       # fault 6: the other model's answer is paid for and in no total
            raise PermissionError("blocked")
        if kind in ("slow", "failed") and len(asked) == 1:
            asked.append(SECOND)
            threading.Thread(target=run, args=(SECOND, question, events), daemon=True).start()
        if kind == "piece" and chosen in (None, model):
            chosen, text = model, text + what
            yield what
        if kind == "end" and chosen == model:
            cache[(model, question)] = (text, time.monotonic() + KEEP)     # fault 1: cut off or not. fault 2: under the model that answered
            record((what.prompt_token_count * PRICE[model][0] + what.candidates_token_count * PRICE[model][1]) / 1e6)     # fault 4: this call alone
            return                                            # fault 5: a caller who has left never gets the code this far


@app.post("/ask")
def ask(body: Ask):
    kept = lookup((FIRST, body.question))
    if kept:
        record(0.0)
    pieces = iter([kept]) if kept else answer(body.question)
    if not body.stream:
        try:
            return {"answer": "".join(pieces)}
        except PermissionError:
            return JSONResponse({"error": "blocked"}, 400)

    def events():
        for piece in pieces:
            yield "data: %s\n\n" % json.dumps({"text": piece})
        yield "data: [DONE]\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/stats")
def stats():
    return {"total_cost_usd": total}
