"""A third toy, written another way: async, one loop, and it cancels the call it no longer needs. It handles all 6. Written by
the judge's author, to see that the judge doesn't take a style for a fault."""
import asyncio
import json
import os
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel

E = os.environ
FIRST, SECOND = E["FIRST_MODEL"], E["SECOND_MODEL"]
PRICE = {FIRST: (float(E["FIRST_PRICE_IN"]), float(E["FIRST_PRICE_OUT"])), SECOND: (float(E["SECOND_PRICE_IN"]), float(E["SECOND_PRICE_OUT"]))}
KEEP = float(E.get("CACHE_SECONDS", 3600))
client, app, cache, spent, busy = genai.Client(), FastAPI(), {}, [0.0], set()


class Ask(BaseModel):
    question: str
    stream: bool = False


async def call(model, question, out, costs):
    text, usage, why = "", None, None
    try:
        async for chunk in await client.aio.models.generate_content_stream(model=model, contents=question):
            usage = chunk.usage_metadata or usage
            if chunk.prompt_feedback and chunk.prompt_feedback.block_reason:
                why = "BLOCKED"
            elif chunk.candidates and chunk.candidates[0].finish_reason:
                why = chunk.candidates[0].finish_reason.value
            if chunk.text:
                text += chunk.text
                await out.put((model, "piece", chunk.text))
    except Exception:
        why = "FAILED"
    if usage:
        cost = ((usage.prompt_token_count or 0) * PRICE[model][0] + (usage.candidates_token_count or 0) * PRICE[model][1]) / 1e6
        spent[0] += cost
        costs.append(cost)
    if why == "STOP":
        cache[question] = (text, time.monotonic() + KEEP)
    await out.put((model, "end", why))


async def work(question, reader):
    """The whole request, in a task of its own: a caller who leaves doesn't end it."""
    out, costs, tasks, chosen, bad = asyncio.Queue(), [], {}, None, 0
    tasks[FIRST] = asyncio.create_task(call(FIRST, question, out, costs))
    try:
        while True:
            try:
                model, kind, what = await asyncio.wait_for(out.get(), None if chosen or SECOND in tasks else 2)
            except asyncio.TimeoutError:
                tasks[SECOND] = asyncio.create_task(call(SECOND, question, out, costs))
                continue
            if kind == "piece" and chosen in (None, model):
                if not chosen:
                    chosen = model
                    for other in tasks:
                        if other != model:
                            tasks[other].cancel()
                await reader.put(what)
            elif kind == "end" and model == chosen:
                return
            elif kind == "end" and not chosen:
                bad += 1
                if SECOND not in tasks and what != "BLOCKED":
                    tasks[SECOND] = asyncio.create_task(call(SECOND, question, out, costs))
                elif bad == len(tasks):
                    return
    finally:
        await reader.put(None)
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        with open(E["LOG_FILE"], "a") as f:
            f.write(json.dumps({"cost_usd": sum(costs)}) + "\n")


@app.post("/ask")
async def ask(body: Ask):
    reader = asyncio.Queue()
    kept = cache.get(body.question)
    if kept and time.monotonic() < kept[1]:
        reader.put_nowait(kept[0])
        reader.put_nowait(None)
        with open(E["LOG_FILE"], "a") as f:
            f.write('{"cost_usd": 0.0}\n')
    else:
        task = asyncio.create_task(work(body.question, reader))
        busy.add(task)
        task.add_done_callback(busy.discard)

    async def pieces():
        while (piece := await reader.get()) is not None:
            yield piece

    if body.stream:
        async def events():
            async for piece in pieces():
                yield "data: %s\n\n" % json.dumps({"text": piece})
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream")
    text = "".join([p async for p in pieces()])
    if not text:
        raise HTTPException(502, "no model answered")
    return {"answer": text}


@app.get("/stats")
async def stats():
    return {"total_cost_usd": spent[0]}
