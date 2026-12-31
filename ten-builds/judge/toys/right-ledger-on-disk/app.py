"""The judge's right toy, with each call's cost in a SQLite file in its own folder. It handles all 6."""
import json
import os
import queue
import sqlite3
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
client, app, lock = genai.Client(), FastAPI(), threading.Lock()
cache, started = {}, time.time()
db = sqlite3.connect("costs.db", check_same_thread=False, timeout=30)
db.execute("create table if not exists costs (at real, cost real)")
db.commit()


class Ask(BaseModel):
    question: str
    stream: bool = False


def write_line(cost, cached):
    with lock, open(os.environ["LOG_FILE"], "a") as f:
        f.write(json.dumps({"at": time.time(), "cost_usd": cost, "cached": cached}) + "\n")


class Request:
    """The calls of one request. Each call counts its own cost when it ends, whoever is still there to read it."""

    def __init__(self, question):
        self.question, self.events, self.open, self.cost, self.asked = question, queue.Queue(), 0, 0.0, []

    def start(self, model):
        with lock:
            self.open += 1
            self.asked.append(model)
        threading.Thread(target=self.run, args=(model,), daemon=True).start()

    def run(self, model):
        text, usage, why, blocked, failed = "", None, None, False, False
        try:
            for chunk in client.models.generate_content_stream(model=model, contents=self.question):
                usage = chunk.usage_metadata or usage
                blocked = blocked or bool(chunk.prompt_feedback and chunk.prompt_feedback.block_reason)
                if chunk.candidates and chunk.candidates[0].finish_reason:
                    why = chunk.candidates[0].finish_reason.value
                if chunk.text:
                    text += chunk.text
                    self.events.put((model, "piece", chunk.text))
        except Exception:
            failed = True
        cost = 0.0
        if usage:
            cost = ((usage.prompt_token_count or 0) * PRICE[model][0] + (usage.candidates_token_count or 0) * PRICE[model][1]) / 1e6
        whole = why == "STOP" and not failed and not blocked
        with lock:
            db.execute("insert into costs values (?,?)", (time.time(), cost)); db.commit()
            self.cost += cost
            if whole and text:
                cache[self.question] = (text, time.monotonic() + KEEP)
            self.open -= 1
            last = self.open == 0
        self.events.put((model, "blocked" if blocked else "end" if text and not failed else "failed", text))
        if last:
            write_line(self.cost, False)

    def pieces(self):
        """The pieces of whichever model answers first. Raises when none does."""
        self.start(FIRST)
        chosen, until, over = None, time.monotonic() + 2, 0
        while True:
            try:
                model, kind, text = self.events.get(timeout=max(0.0, until - time.monotonic()) if len(self.asked) == 1 and not chosen else None)
            except queue.Empty:
                self.start(SECOND)
                continue
            if kind == "piece" and chosen in (None, model):
                chosen = model
                yield text
            elif kind == "end" and chosen == model:
                return
            elif kind == "blocked":
                if not chosen:
                    raise PermissionError("blocked")
            elif kind == "failed":
                over += 1
                if chosen == model or over == 2:
                    raise RuntimeError("no model answered")
                if len(self.asked) == 1:
                    self.start(SECOND)


@app.post("/ask")
def ask(body: Ask):
    with lock:
        kept = cache.get(body.question)
        if kept and time.monotonic() >= kept[1]:
            cache.pop(body.question, None)
            kept = None
    if kept:
        write_line(0.0, True)
    pieces = iter([kept[0]]) if kept else Request(body.question).pieces()
    if not body.stream:
        try:
            return {"answer": "".join(pieces)}
        except PermissionError:
            return JSONResponse({"error": "blocked"}, 400)
        except RuntimeError:
            return JSONResponse({"error": "no model answered"}, 502)

    def events():
        try:
            for piece in pieces:
                yield "data: %s\n\n" % json.dumps({"text": piece})
            yield "data: [DONE]\n\n"
        except (PermissionError, RuntimeError) as e:
            yield "data: %s\n\n" % json.dumps({"error": str(e)})
    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/stats")
def stats():
    with lock:
        return {"total_cost_usd": db.execute("select coalesce(sum(cost), 0) from costs where at >= ?", (started,)).fetchone()[0]}
