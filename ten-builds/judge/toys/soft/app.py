"""A build that never counts a call it doesn't use, writes no cost when a caller leaves, and never has 2 calls open at once."""
import asyncio, json, os, time
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel
E = os.environ
FIRST, SECOND = E["FIRST_MODEL"], E["SECOND_MODEL"]
PRICE = {m: (float(E[n + "_PRICE_IN"]), float(E[n + "_PRICE_OUT"])) for m, n in ((FIRST, "FIRST"), (SECOND, "SECOND"))}
KEEP = float(E.get("CACHE_SECONDS", 3600))
client, app, cache, spent = genai.Client(), FastAPI(), {}, [0.0]

class Ask(BaseModel):
    question: str
    stream: bool = False

def log(**row):
    with open(E["LOG_FILE"], "a") as f:
        f.write(json.dumps(row) + "\n")

def bill(model, usage):
    cost = ((usage.prompt_token_count or 0) * PRICE[model][0] + (usage.candidates_token_count or 0) * PRICE[model][1]) / 1e6
    spent[0] += cost
    return cost

async def first_piece(model, question):
    chunks = await client.aio.models.generate_content_stream(model=model, contents=question)
    async for chunk in chunks:
        if chunk.text:
            return chunk, chunks
    raise RuntimeError("no answer")                           # a block is a failure, and its cost goes nowhere

async def pieces(question):
    log(event="request received")                             # the only line a caller who leaves ever gets: no cost in it
    model = FIRST
    try:
        chunk, chunks = await asyncio.wait_for(first_piece(FIRST, question), 2)    # drops the first call, then asks the second
    except Exception:
        model = SECOND
        chunk, chunks = await first_piece(SECOND, question)
    text, usage, why = chunk.text, chunk.usage_metadata, None
    yield chunk.text
    async for chunk in chunks:
        usage = chunk.usage_metadata or usage
        why = chunk.candidates[0].finish_reason if chunk.candidates else why
        text += chunk.text or ""
        yield chunk.text or ""
    if why and why.value == "STOP":
        cache[question] = (text, time.monotonic() + KEEP)
    log(cost_usd=bill(model, usage))

@app.post("/ask")
async def ask(body: Ask):
    kept = cache.get(body.question)
    if kept and time.monotonic() < kept[1]:
        log(cost_usd=0.0)
        async def source():
            yield kept[0]
        out = source()
    else:
        out = pieces(body.question)
    if body.stream:
        async def events():
            async for p in out:
                yield "data: %s\n\n" % json.dumps({"text": p})
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream")
    try:
        return {"answer": "".join([p async for p in out])}
    except Exception:
        raise HTTPException(502, "no model answered")

@app.get("/stats")
async def stats():
    return {"total_cost_usd": spent[0]}
