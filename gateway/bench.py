"""The benchmark runner and summary (SPEC.md, section 9)."""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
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


_ROW_FIELDS = ("latency_ms", "model", "fallback", "cached", "truncated", "cost_usd", "request_id", "error")


def _row(kind, index, status, body, wall_ms):
    """One request as the result file keeps it: what the gateway answered and how long this machine waited."""
    body = body if isinstance(body, dict) else {}
    return {"kind": kind, "index": index, "status": status, "wall_ms": round(wall_ms, 1),
            **{key: body.get(key) for key in _ROW_FIELDS}}


def run(post, prompts, eval_cases, workers=1, answers=None, rows=None):
    """Send every prompt and eval case through ``post(body) -> (status, json)`` and summarise.

    ``workers`` prompts go out at once (1 sends them one after another), and a new one goes out only when
    one of them has its answer. Each request's latency is the gateway's own ``latency_ms``, so a later run
    compares only when it uses the same ``workers``. ``rows``, a list, receives one row per request, the
    prompts in their order and then the eval cases, with ``wall_ms``, the time this machine waited.
    A list passed as ``answers`` gets one ``{"prompt", "text"}`` per prompt, ``text`` None when it failed.
    """
    prompt_list = list(prompts)
    requests = len(prompt_list)
    errors = 0
    ok_bodies = []

    def send(prompt):
        started = time.perf_counter()
        status, body = post({"prompt": prompt, "quality": "auto", "max_tokens": 256})
        return status, body, (time.perf_counter() - started) * 1000.0

    if workers <= 1:
        replies = [send(prompt) for prompt in prompt_list]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            replies = list(pool.map(send, prompt_list))
    for index, (status, body, wall_ms) in enumerate(replies):
        if rows is not None:
            rows.append(_row("prompt", index, status, body, wall_ms))
        if status == 200 and isinstance(body, dict):
            ok_bodies.append(body)
        else:
            errors += 1
    if answers is not None:
        answers.extend({"prompt": prompt, "text": body.get("text") if status == 200 and isinstance(body, dict) else None}
                       for prompt, (status, body, _) in zip(prompt_list, replies))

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
    typical_words = int(_nearest_rank_percentile(sorted(len((b.get("text") or "").split()) for b in ok_bodies), 50))
    with_code = sum("```" in (b.get("text") or "") for b in ok_bodies) / ok_count if ok_count else 0.0

    def _eval_generate(prompt: str, quality: str) -> str | None:
        started = time.perf_counter()
        status, body = post({"prompt": prompt, "quality": quality, "max_tokens": 256})
        if rows is not None:
            row = _row("eval", sum(r["kind"] == "eval" for r in rows), status, body,
                       (time.perf_counter() - started) * 1000.0)
            row["text"] = body.get("text") if isinstance(body, dict) else None
            rows.append(row)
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
        "typical_words": typical_words,
        "with_code": with_code,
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


def _recorded_path(path: Path) -> str:
    """A file as the repo names it (bench/prompts.jsonl), so runs from 2 checkouts compare by name."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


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


def _client_clock(post):
    """Wrap ``post`` so each answer's ``latency_ms`` is this machine's clock around the request.

    The reply's own ``latency_ms`` is ignored, so the code being measured can't set its own stopwatch (Part 5).
    A 200 with a missing or empty answer counts as an error, as it does through an adapter.
    """

    def _post(body: dict):
        started = time.perf_counter()
        status, data = post(body)
        if status == 200 and isinstance(data, dict):
            text = data.get("text")
            if not isinstance(text, str) or not text.strip():
                return status, None
            data = dict(data, latency_ms=(time.perf_counter() - started) * 1000.0)
        return status, data

    return _post


def _load_adapter(path: Path):
    """Load a reader's adapter file (bench/adapter_template.py shows its shape)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("bench_adapter", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load adapter {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("request_body", "answer"):
        if not callable(getattr(module, name, None)):
            raise ValueError(f"adapter {path} has no {name}() function")
    return module


def _make_adapter_post(url: str, client: httpx.Client, adapter, timing: dict):
    """Build a ``post(body)`` that speaks the reader's service through ``adapter``.

    It returns what ``run`` reads from the gateway: the answer text, ``latency_ms`` (the service's own when
    the adapter reads one, else this machine's clock, counted in ``timing``), ``cost_usd`` and ``cached``.
    A reply that is not a 200, or whose answer is missing or empty, counts as an error, as the gateway's
    own 502 does.
    """
    endpoint = url.rstrip("/") + getattr(adapter, "PATH", "")
    headers = dict(getattr(adapter, "HEADERS", None) or {})
    read_latency = getattr(adapter, "latency_ms", None)
    read_cost = getattr(adapter, "cost_usd", None)
    read_cached = getattr(adapter, "cached", None)
    import threading

    lock = threading.Lock()  # --workers sends from several threads at once

    def _post(body: dict):
        started = time.perf_counter()
        try:
            response = client.post(endpoint, json=adapter.request_body(body["prompt"], body["max_tokens"]),
                                   headers=headers)
        except httpx.HTTPError as exc:
            return 0, {"error": type(exc).__name__}
        client_ms = (time.perf_counter() - started) * 1000.0
        if response.status_code != 200:
            return response.status_code, None
        try:
            data = response.json()
            text = adapter.answer(data)
            latency = read_latency(data) if read_latency else None
            cost = read_cost(data) if read_cost else None
            cached = bool(read_cached(data)) if read_cached else False
        except Exception:  # the reply is not the shape the adapter reads
            return response.status_code, None
        if not text:
            return response.status_code, None
        with lock:
            timing["client" if latency is None else "service"] += 1
            timing["no_cost"] += cost is None
        return 200, {"text": text, "latency_ms": client_ms if latency is None else float(latency),
                     "cost_usd": 0.0 if cost is None else float(cost), "cached": cached}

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
    parser.add_argument(
        "--adapter",
        default=None,
        help="Your own service: a copy of bench/adapter_template.py, filled in (default: the gateway)",
    )
    parser.add_argument(
        "--client-clock",
        action="store_true",
        help="Time each request on this machine and ignore the latency_ms the service reports",
    )
    parser.add_argument(
        "--answers",
        default=None,
        help="Also write each prompt and the text that came back, one JSON line each (python -m measure.side_by_side)",
    )

    args = parser.parse_args(argv)

    adapter = None
    if args.adapter:
        try:
            adapter = _load_adapter(Path(args.adapter))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    price_given = any(getattr(args, flag.lstrip("-").replace("-", "_")) is not None or env.get(name)
                      for _, flag, name in _PRICE_SPECS)
    if adapter is not None and not price_given:
        prices = {}  # your service's prices are its own; the gateway's do not apply
    else:
        try:
            prices = _resolve_prices(args, env)
        except ValueError as exc:
            parser.error(str(exc))

    out_path = Path(args.out)
    if out_path.exists():
        parser.error(f"{out_path} exists; a result is never overwritten, pick a new --out")
    answers_path = Path(args.answers) if args.answers else None
    if answers_path is not None and answers_path.exists():
        parser.error(f"{answers_path} exists; answers are never overwritten, pick a new --answers")

    prompts_path = Path(args.prompts)
    evals_path = Path(args.evals)
    if not prompts_path.is_file():
        parser.error(f"prompts file not found: {prompts_path}")
    if not evals_path.is_file():
        parser.error(f"eval cases file not found: {evals_path}")

    prompts = _load_prompts(prompts_path)
    eval_cases = _load_eval_cases(evals_path)

    # Longer than two model calls at the gateway's 90-second limit, so the gateway answers first.
    timing = {"service": 0, "client": 0, "no_cost": 0}
    with httpx.Client(timeout=240.0) as client:
        post = _make_post(args.url, client) if adapter is None else _make_adapter_post(args.url, client, adapter, timing)
        if args.client_clock:
            post = _client_clock(post)
        answers = [] if answers_path is not None else None
        rows = []
        result = run(post, prompts, eval_cases, workers=args.workers, answers=answers, rows=rows)
    if adapter is not None and timing["no_cost"]:
        result["cost_usd_per_request"] = None  # some answer carried no cost, so no cost is recorded

    payload = {
        "log": {
            "time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": _commit(),
            "python": platform.python_version(),
            "url": args.url,
            "prompts": _recorded_path(prompts_path),
            "evals": _recorded_path(evals_path),
            "prompts_sha256": hashlib.sha256(prompts_path.read_bytes()).hexdigest(),
            "evals_sha256": hashlib.sha256(evals_path.read_bytes()).hexdigest(),
            "workers": args.workers,
            **({} if adapter is None else {
                "adapter": str(args.adapter),
                "latency_from": "no answer came back" if not timing["service"] + timing["client"]
                else "service" if not timing["client"] else "client" if not timing["service"]
                else f"service for {timing['service']} answers, this machine's clock for {timing['client']}",
            }),
            **({"latency_from": "client"} if args.client_clock else {}),
            **({} if answers_path is None else {"answers": str(answers_path)}),
        },
        "prices": prices,
        "result": result,
        "rows": rows,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if answers_path is not None:
        answers_path.parent.mkdir(parents=True, exist_ok=True)
        answers_path.write_text("".join(json.dumps(one, ensure_ascii=False) + "\n" for one in answers), encoding="utf-8")
    print(f"wrote {out_path}")
    for line in summary_lines(result, len(eval_cases)):
        print(line)


if __name__ == "__main__":
    main()
