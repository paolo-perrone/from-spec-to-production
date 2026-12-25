"""How the benchmark speaks to YOUR service. Copy this file, fill it in, and pass the copy with --adapter:

    cp bench/adapter_template.py my_adapter.py
    python -m gateway.bench --adapter my_adapter.py --url https://your-service --workers 5 \
        --prompts my_prompts.jsonl --evals my_cases.jsonl --out results/my-baseline-1.json

In a repo of your own, where this file is bench/adapter.py (starter/README.md), it is: python3 scripts/bench.py --adapter
bench/adapter.py --url https://your-service --workers 5 --out results/baseline-1.json

The example below is a made-up service: POST /api/ask with {"question": ..., "max_tokens": ...}, answering
{"answer": ...}. Replace it with your service's request and reply. Without --adapter the benchmark speaks
the course's gateway, as before.

The benchmark sends a POST with a JSON body and waits for the whole reply. Any 2xx status is an answer. A service that
streams its answer needs parse(), at the end of this file.
"""
import json
import os

# Appended to --url for every request.
PATH = "/api/ask"

# Sent with every request. A private service needs its sign-in here, read from the environment, never
# written in this file: {"Authorization": "Bearer " + os.environ["MY_SERVICE_TOKEN"]}. A run can last an hour: when your
# token lasts less, make HEADERS a function that returns the headers, and it is called for each request. A private Cloud
# Run service is easier through scripts/auth_proxy.py: point --url at the proxy, and what you put here still goes through.
HEADERS = {}


def request_body(prompt, max_tokens):
    """The JSON body your service takes for one prompt. max_tokens is the benchmark's limit, 256."""
    return {"question": prompt, "max_tokens": max_tokens}


def answer(reply):
    """Where the answer text sits in your service's JSON reply. A missing or empty answer counts as an error."""
    return reply["answer"]


# Optional. Delete any of the 3 below your service's reply does not carry:
# - with no latency_ms, the benchmark times each request on this machine and says so in the result
#   ("latency_from"), and that time includes the network and any wait for a new instance;
# - with no cost_usd, the result's cost per request is left empty;
# - with no cached, every answer counts as not served from a cache.

def latency_ms(reply):
    """The time your service spent on the request, in milliseconds, if it reports one."""
    return reply.get("latency_ms")


def cost_usd(reply):
    """What the request cost, in US dollars, if your service reports it."""
    return reply.get("cost_usd")


def cached(reply):
    """True when your service answered from a cache, if it says so."""
    return reply.get("cached", False)


# Optional, for python -m measure.run screen-evals with 3 adapters: which model answered, if your service says so.
#
# def model(reply):
#     return reply["model"]


# Optional, for a service whose reply is not one JSON object. It gets the whole reply as text and returns what the
# functions above read. This one joins the pieces of a stream of "data: {...}" lines; the time is then the last piece's, and
# the time to the first word, which a chat user waits for, is not measured.
#
# def parse(text):
#     pieces = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: {")]
#     return {"answer": "".join(piece.get("text", "") for piece in pieces)}
