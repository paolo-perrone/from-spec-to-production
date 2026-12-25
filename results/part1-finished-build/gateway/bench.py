"""Benchmark runner for the gateway (SPEC.md, section 9)."""
import argparse
import json
import math
import os
from pathlib import Path

import httpx

from gateway.evals import run_eval


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[index])


def run(post, prompts, eval_cases) -> dict:
    ok_bodies = []
    errors = 0
    for prompt in prompts:
        status, body = post({"prompt": prompt})
        if status == 200:
            ok_bodies.append(body)
        else:
            errors += 1

    requests_count = len(prompts)
    latencies = [b["latency_ms"] for b in ok_bodies]
    uncached_latencies = [b["latency_ms"] for b in ok_bodies if not b.get("cached")]
    cache_hits = sum(1 for b in ok_bodies if b.get("cached"))
    ok_count = len(ok_bodies)

    def eval_generate(prompt: str, quality: str) -> str:
        status, body = post({"prompt": prompt, "quality": quality})
        if status == 200:
            return body.get("text", "")
        return ""

    eval_pass_rate = run_eval(eval_cases, eval_generate)["pass_rate"] if eval_cases else 0.0

    return {
        "requests": requests_count,
        "errors": errors,
        "error_rate": errors / requests_count if requests_count else 0.0,
        "p50_ms": _percentile(latencies, 50),
        "p99_ms": _percentile(latencies, 99),
        "cache_hit_rate": cache_hits / ok_count if ok_count else 0.0,
        "cost_usd_per_request": (
            sum(b["cost_usd"] for b in ok_bodies) / ok_count if ok_count else 0.0
        ),
        "p99_ms_uncached": _percentile(uncached_latencies, 99),
        "eval_pass_rate": eval_pass_rate,
    }


def _load_prompts(path: Path) -> list[str]:
    prompts: list[str] = []
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            prompts.append(item["prompt"] if isinstance(item, dict) else item)
    return prompts


def _load_jsonl(path: Path) -> list[dict]:
    items: list[dict] = []
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Benchmark a live LLM gateway.")
    parser.add_argument("--url", required=True, help="Base URL of the gateway")
    parser.add_argument("--out", required=True, help="Output JSON file path")
    parser.add_argument("--prompts", default="bench/prompts.jsonl", help="Prompts JSONL path")
    parser.add_argument("--evals", default="evals/cases.jsonl", help="Eval cases JSONL path")
    args = parser.parse_args(argv)

    prompts = _load_prompts(Path(args.prompts))
    eval_cases = _load_jsonl(Path(args.evals))
    endpoint = f"{args.url.rstrip('/')}/v1/generate"

    with httpx.Client(timeout=60.0) as client:
        def post(body):
            response = client.post(endpoint, json=body)
            return response.status_code, response.json()

        summary = run(post, prompts, eval_cases)

    price_vars = ("FAST_PRICE_IN", "FAST_PRICE_OUT", "STRONG_PRICE_IN", "STRONG_PRICE_OUT")
    if all(var in os.environ for var in price_vars):
        summary["prices"] = {var: float(os.environ[var]) for var in price_vars}

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
