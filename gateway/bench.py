"""The benchmark runner and summary (SPEC.md, section 9)."""
import argparse
import datetime as dt
import json
import math
import os
import platform
import subprocess
import sys
from pathlib import Path

import httpx

from gateway.evals import run_eval

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROMPTS = ROOT / "bench" / "prompts.jsonl"
DEFAULT_EVALS = ROOT / "evals" / "cases.jsonl"

_PRICE_SPECS = (
    ("fast_input_per_m", "--fast-price-in", "FAST_PRICE_IN"),
    ("fast_output_per_m", "--fast-price-out", "FAST_PRICE_OUT"),
    ("strong_input_per_m", "--strong-price-in", "STRONG_PRICE_IN"),
    ("strong_output_per_m", "--strong-price-out", "STRONG_PRICE_OUT"),
)


def _nearest_rank_percentile(sorted_values: list[float], percentile: int) -> float:
    """Compute the nearest-rank percentile over a pre-sorted sequence."""
    if not sorted_values:
        return 0.0
    rank = math.ceil((percentile / 100.0) * len(sorted_values))
    return float(sorted_values[max(0, rank - 1)])


def run(post, prompts, eval_cases, workers=1):
    """Send every prompt and eval case through ``post(body) -> (status, json)`` and summarise.

    ``workers`` prompts go out at once (1 sends them one after another). Each request's latency is the
    gateway's own ``latency_ms``, so a later run compares only when it uses the same ``workers``.
    """
    prompt_list = list(prompts)
    requests = len(prompt_list)
    errors = 0
    ok_bodies = []

    send = lambda prompt: post({"prompt": prompt, "quality": "auto", "max_tokens": 256})
    if workers <= 1:
        replies = [send(prompt) for prompt in prompt_list]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            replies = list(pool.map(send, prompt_list))
    for status, body in replies:
        if status == 200 and isinstance(body, dict):
            ok_bodies.append(body)
        else:
            errors += 1

    error_rate = (errors / requests) if requests else 0.0
    ok_count = len(ok_bodies)

    latencies = sorted(float(b["latency_ms"]) for b in ok_bodies)
    uncached_latencies = sorted(
        float(b["latency_ms"]) for b in ok_bodies if not b.get("cached")
    )

    p50_ms = _nearest_rank_percentile(latencies, 50)
    p99_ms = _nearest_rank_percentile(latencies, 99)
    p99_ms_uncached = _nearest_rank_percentile(uncached_latencies, 99)
    cache_hit_rate = (
        sum(1 for b in ok_bodies if b.get("cached")) / ok_count if ok_count else 0.0
    )
    cost_usd_per_request = (
        sum(float(b.get("cost_usd", 0.0)) for b in ok_bodies) / ok_count if ok_count else 0.0
    )

    def _eval_generate(prompt: str, quality: str) -> str | None:
        status, body = post({"prompt": prompt, "quality": quality, "max_tokens": 256})
        if status != 200 or not isinstance(body, dict):
            return None
        return body.get("text")

    eval_summary = run_eval(eval_cases, _eval_generate)

    return {
        "requests": requests,
        "errors": errors,
        "error_rate": error_rate,
        "p50_ms": p50_ms,
        "p99_ms": p99_ms,
        "p99_ms_uncached": p99_ms_uncached,
        "cache_hit_rate": cache_hit_rate,
        "cost_usd_per_request": cost_usd_per_request,
        "eval_pass_rate": eval_summary["pass_rate"],
    }


def summary_lines(result: dict, eval_cases: int) -> list[str]:
    """The 2 lines a run ends on, the ones the issue and the README print."""
    passed = round(result["eval_pass_rate"] * eval_cases)
    cost = result.get("cost_usd_per_request")
    return [
        f"requests {result['requests']}   errors {result['errors']}   "
        f"p50 {result['p50_ms'] / 1000:.1f} s   p99 {result['p99_ms'] / 1000:.1f} s   "
        f"uncached p99 {result['p99_ms_uncached'] / 1000:.1f} s",
        ("cost per request not recorded" if cost is None else f"cost per request ${cost:.4f}")
        + f"   eval pass rate {result['eval_pass_rate']:.2f} ({passed} of {eval_cases})",
    ]


def _commit() -> str | None:
    """The commit the benchmark runs from, so a result names its code (SPEC.md, section 12)."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return out.stdout.strip() or None


def _resolve_prices(args, env) -> dict[str, float | str]:
    """Resolve and validate the four required model prices from CLI args or environment."""
    prices: dict[str, float | str] = {}
    missing: list[str] = []

    for key, flag, env_name in _PRICE_SPECS:
        cli_val = getattr(args, flag.lstrip("-").replace("-", "_"))
        raw = cli_val if cli_val is not None else env.get(env_name)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            missing.append(f"{flag} / {env_name}")
            continue
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"invalid price for {flag} ({env_name}): {raw!r}") from exc
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"price for {flag} ({env_name}) must be finite and non-negative")
        prices[key] = value

    if missing:
        raise ValueError(
            "missing required gateway prices (specify on CLI or env): " + ", ".join(missing)
        )

    fast_model = args.fast_model or env.get("FAST_MODEL")
    strong_model = args.strong_model or env.get("STRONG_MODEL")
    if fast_model:
        prices["fast_model"] = fast_model
    if strong_model:
        prices["strong_model"] = strong_model
    return prices


def _load_prompts(path: Path) -> list[str]:
    """Load prompt strings from a JSONL file of ``{"prompt": ...}`` objects."""
    prompts = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict) or not isinstance(item.get("prompt"), str):
            raise ValueError(f"{path}:{line_no}: expected JSON object with string 'prompt'")
        prompts.append(item["prompt"])
    return prompts


def _load_eval_cases(path: Path) -> list[dict[str, str]]:
    """Load eval cases from a JSONL file of ``{"prompt": ..., "must_contain": ...}`` objects."""
    cases = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        item = json.loads(line)
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("prompt"), str)
            or not isinstance(item.get("must_contain"), str)
        ):
            raise ValueError(
                f"{path}:{line_no}: expected JSON object with string 'prompt' and 'must_contain'"
            )
        cases.append({"prompt": item["prompt"], "must_contain": item["must_contain"]})
    return cases


def _make_post(url: str, client: httpx.Client):
    """Build a ``post(body) -> (status, json)`` callback targeting ``POST /v1/generate``."""
    endpoint = url.rstrip("/") + "/v1/generate"

    def _post(body: dict) -> tuple[int, dict]:
        try:
            response = client.post(endpoint, json=body)
        except httpx.HTTPError as exc:
            return 0, {"error": type(exc).__name__}
        try:
            data = response.json()
        except ValueError:
            data = {}
        return response.status_code, data if isinstance(data, dict) else {}

    return _post


def main(argv=None, env=None) -> None:
    """CLI entrypoint: ``python -m gateway.bench --url URL --out results/DATE.json``."""
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env

    parser = argparse.ArgumentParser(
        description="Run the LLM gateway benchmark (SPEC.md, section 9)."
    )
    parser.add_argument("--url", required=True, help="Base URL of the live gateway")
    parser.add_argument("--out", required=True, help="Output JSON path (e.g. results/DATE.json)")
    parser.add_argument(
        "--prompts",
        default=str(DEFAULT_PROMPTS),
        help="Path to prompts JSONL (default: bench/prompts.jsonl)",
    )
    parser.add_argument(
        "--evals",
        default=str(DEFAULT_EVALS),
        help="Path to eval cases JSONL (default: evals/cases.jsonl)",
    )
    parser.add_argument(
        "--fast-price-in",
        default=None,
        help="Fast model input USD per million tokens (required unless FAST_PRICE_IN is set)",
    )
    parser.add_argument(
        "--fast-price-out",
        default=None,
        help="Fast model output USD per million tokens (required unless FAST_PRICE_OUT is set)",
    )
    parser.add_argument(
        "--strong-price-in",
        default=None,
        help="Strong model input USD per million tokens (required unless STRONG_PRICE_IN is set)",
    )
    parser.add_argument(
        "--strong-price-out",
        default=None,
        help="Strong model output USD per million tokens (required unless STRONG_PRICE_OUT is set)",
    )
    parser.add_argument("--workers", type=int, default=1, help="Prompts sent at once; later runs must match it")
    parser.add_argument("--fast-model", default=None, help="Optional fast model id to record")
    parser.add_argument("--strong-model", default=None, help="Optional strong model id to record")

    args = parser.parse_args(argv)

    try:
        prices = _resolve_prices(args, env)
    except ValueError as exc:
        parser.error(str(exc))

    out_path = Path(args.out)
    if out_path.exists():
        parser.error(f"{out_path} exists; a result is never overwritten, pick a new --out")

    prompts_path = Path(args.prompts)
    evals_path = Path(args.evals)
    if not prompts_path.is_file():
        parser.error(f"prompts file not found: {prompts_path}")
    if not evals_path.is_file():
        parser.error(f"eval cases file not found: {evals_path}")

    prompts = _load_prompts(prompts_path)
    eval_cases = _load_eval_cases(evals_path)

    # Longer than two model calls at the gateway's 90-second limit, so the gateway answers first.
    with httpx.Client(timeout=240.0) as client:
        result = run(_make_post(args.url, client), prompts, eval_cases, workers=args.workers)

    payload = {
        "log": {
            "time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": _commit(),
            "python": platform.python_version(),
            "url": args.url,
            "prompts": str(prompts_path),
            "evals": str(evals_path),
            "workers": args.workers,
        },
        "prices": prices,
        "result": result,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_path}")
    for line in summary_lines(result, len(eval_cases)):
        print(line)


if __name__ == "__main__":
    main()
