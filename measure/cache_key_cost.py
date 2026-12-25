"""What the wrong cache key costs: the 6 model calls against 2 of Part 2's issue, counted again.

The agent's first build filed an answer under the model that gave it, and cache rule 1 (SPEC.md, section 3) files it
under the model the request routes to. This makes the fast model fail, sends one request 3 times, and counts the model
calls: once on the gateway as it is, once with the agent's first cache.put line put back. The models are the tests' fake
one, so no API key and no cost.

    python -m measure.cache_key_cost

Part 2 counted them on 2026-12-04 with a working cache of ours in the agent's build, because the build's own cache was
still a placeholder. Here the cache is the one Part 3's agent wrote.
"""
import importlib.util
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXED = "cache.put(cache_key, completion.text)"
FIRST = "cache.put((body.prompt, body.max_tokens, answering_model), completion.text)"


def app_module(name, source):
    spec = importlib.util.spec_from_loader(name, loader=None)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = name
    sys.modules[name] = module
    exec(compile(source, name, "exec"), module.__dict__)
    return module


def calls_for_3_requests(create_app):
    from fastapi.testclient import TestClient

    from gateway.backends import BackendError, Completion
    from gateway.config import GatewayConfig, ModelPrice

    asked = []

    class FastModelFails:
        def generate(self, model, prompt, max_tokens):
            asked.append(model)
            if model == "fast-model":
                raise BackendError("fast-model unavailable")
            return Completion(text="an answer", input_tokens=1, output_tokens=1, finish_reason="STOP")

    price = ModelPrice(input_per_m=1.0, output_per_m=1.0)
    config = GatewayConfig(fast_model="fast-model", strong_model="strong-model",
                           prices={"fast-model": price, "strong-model": price})
    client = TestClient(create_app(backend=FastModelFails(), config=config))
    for _ in range(3):
        reply = client.post("/v1/generate", json={"prompt": "same question", "quality": "fast"})
        assert reply.status_code == 200, reply.text
    return len(asked)


def main():
    logging.disable(logging.CRITICAL)  # the gateway's log line per request would hide the 2 results
    source = (ROOT / "gateway" / "app.py").read_text(encoding="utf-8")
    if source.count(FIXED) != 1:
        sys.exit("gateway/app.py no longer holds the line this swaps: " + FIXED)
    first = calls_for_3_requests(app_module("app_first_build", source.replace(FIXED, FIRST)).create_app)
    fixed = calls_for_3_requests(app_module("app_fixed", source).create_app)
    print(f"filed under the model that answered:  {first} model calls for 3 requests")
    print(f"filed under the routed model:         {fixed} model calls for 3 requests")
    return first, fixed


if __name__ == "__main__":
    main()
