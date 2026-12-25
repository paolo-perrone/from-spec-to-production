#!/usr/bin/env python3
"""See the issue's first pick happen: the gateway an agent wrote from one sentence serves a cut-off answer from its cache.

    python3 scripts/show-the-cached-answer.py

It runs the agent's own code (results/part1-one-sentence-gateway) with a fake model that stops every answer at the output
cap, and sends the same question twice. No API key.
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "results" / "part1-one-sentence-gateway" / "src"))

from gemini_gateway.config import GatewayConfig  # noqa: E402
from gemini_gateway.gateway import GeminiGateway  # noqa: E402
from gemini_gateway.models import GatewayRequest, TokenUsage  # noqa: E402
from gemini_gateway.provider import ProviderResult  # noqa: E402


class CutOff:
    calls = 0

    def generate(self, model, request):
        self.calls += 1
        return ProviderResult(text="The three steps are: first, open the", finish_reason="MAX_TOKENS",
                              usage=TokenUsage(prompt_tokens=20, output_tokens=256, total_tokens=276))


with tempfile.TemporaryDirectory() as tmp:
    model = CutOff()
    gateway = GeminiGateway(config=GatewayConfig(db_path=str(Path(tmp) / "gateway.db"), jsonl_log_path=None), provider=model)
    for n in (1, 2):
        r = gateway.generate(GatewayRequest(prompt="How do I rotate a key?"))
        print(f"request {n}: {r.text!r}  from the cache: {r.cache_hit}  finish_reason: {r.finish_reason}  "
              f"counted as saved: ${r.saved_cost_usd:.6f}")
    gateway.close()
    print(f"model calls: {model.calls}")
