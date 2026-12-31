"""Our own gateway behind the 2 addresses the judge calls, to try the judge on code it was not written for. It changes the
names of the addresses and of the fields, and nothing the gateway does: a caller who leaves is passed on as he left.
OURS=course is the course's gateway/. OURS=one-sentence is the build an agent made from one sentence, in Part 1."""
import json
import logging
import os

e, course = os.environ, os.environ["OURS"] == "course"
if course:
    e.update(FAST_MODEL=e["FIRST_MODEL"], STRONG_MODEL=e["SECOND_MODEL"], FAST_PRICE_IN=e["FIRST_PRICE_IN"], FAST_PRICE_OUT=e["FIRST_PRICE_OUT"],
             STRONG_PRICE_IN=e["SECOND_PRICE_IN"], STRONG_PRICE_OUT=e["SECOND_PRICE_OUT"], CACHE_TTL_SECONDS=e["CACHE_SECONDS"])
    from gateway.main import make_app
    inner, asks, stats, total, text_in, text_out = make_app(), "/v1/generate", "/metrics", "cost_usd_total", "prompt", "text"
    logging.getLogger("gateway").addHandler(logging.FileHandler(e["LOG_FILE"], delay=True))
    extra = {"quality": "fast"}
else:
    price = {e[n + "_MODEL"]: {"input_per_1m": float(e[n + "_PRICE_IN"]), "output_per_1m": float(e[n + "_PRICE_OUT"])} for n in ("FIRST", "SECOND")}
    e.update(GATEWAY_FAST_MODEL=e["FIRST_MODEL"], GATEWAY_STRONG_MODEL=e["SECOND_MODEL"], GATEWAY_CACHE_TTL_SECONDS=e["CACHE_SECONDS"],
             GATEWAY_DB_PATH=e["LOG_FILE"] + ".db", GATEWAY_JSONL_LOG_PATH=e["LOG_FILE"], GATEWAY_PRICING_JSON=json.dumps(price),
             GATEWAY_ROUTING_STRATEGY="fast_only")
    from gemini_gateway.api import create_app
    inner, asks, stats, total, text_in, text_out = create_app(), "/v1/generate", "/v1/stats", "total_cost_usd", "prompt", "text"
    extra = {}


async def app(scope, receive, send):
    if scope["type"] != "http":
        return await inner(scope, receive, send)
    if scope["path"] == "/stats":
        scope = dict(scope, path=stats, raw_path=stats.encode())
        kept = []

        async def renamed(message):
            if message["type"] == "http.response.start":
                kept.append(message)
            elif not message.get("more_body"):
                body = json.dumps({"total_cost_usd": json.loads(message["body"]).get(total)}).encode()
                await send(dict(kept[0], headers=[(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]))
                await send({"type": "http.response.body", "body": body})
        return await inner(scope, receive, renamed)

    body, more = b"", True
    while more:
        message = await receive()
        if message["type"] == "http.disconnect":
            return
        body, more = body + message.get("body", b""), message.get("more_body", False)
    asked = json.loads(body)
    body = json.dumps({text_in: asked["question"], **extra, **({"stream": True} if asked.get("stream") and course else {})}).encode()
    headers = [(k, v) for k, v in scope["headers"] if k != b"content-length"] + [(b"content-length", str(len(body)).encode())]
    scope, given = dict(scope, path=asks, raw_path=asks.encode(), headers=headers), []

    async def first_the_body():
        if not given:
            given.append(1)
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()                                # the caller leaving comes through here

    start, streamed = [], []

    async def translated(message):
        if message["type"] == "http.response.start":
            start.append(message)
            streamed.append(any(k == b"content-type" and v.startswith(b"text/event-stream") for k, v in message["headers"]))
            if streamed[0]:
                await send(message)
        elif streamed[0]:
            out = b""
            for event in message.get("body", b"").decode().split("\n\n"):
                if event.startswith("event: delta"):
                    out += b"data: %s\n\n" % json.dumps({"text": json.loads(event.split("data: ", 1)[1])["text"]}).encode()
                elif event.startswith("event: done"):
                    out += b"data: [DONE]\n\n"
            await send(dict(message, body=out))
        elif message.get("body"):
            told = json.loads(message["body"])
            out = json.dumps({"answer": told[text_out]} if text_out in told else told).encode()
            await send(dict(start[0], headers=[(b"content-type", b"application/json"), (b"content-length", str(len(out)).encode())]))
            await send({"type": "http.response.body", "body": out})
    await inner(scope, first_the_body, translated)
