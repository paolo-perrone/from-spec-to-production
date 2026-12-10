"""How the benchmark speaks to YOUR service. Copy this file, fill it in, and pass the copy with --adapter:

    cp bench/adapter_template.py my_adapter.py
    python -m gateway.bench --adapter my_adapter.py --url https://your-service --workers 5 \
        --prompts my_prompts.jsonl --evals my_cases.jsonl --out results/my-baseline-1.json

The example below is a made-up service: POST /api/ask with {"question": ..., "max_tokens": ...}, answering
{"answer": ...}. Replace it with your service's request and reply. Without --adapter the benchmark speaks
the course's gateway, as before.
"""
import os

# Appended to --url for every request.
PATH = "/api/ask"

# Sent with every request. A private service needs its sign-in here, read from the environment, never
# written in this file: {"Authorization": "Bearer " + os.environ["MY_SERVICE_TOKEN"]}. A private Cloud Run
# service is easier through scripts/auth_proxy.py: point --url at the proxy and leave this empty.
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
