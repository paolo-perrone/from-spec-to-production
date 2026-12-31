"""The benchmark runner and summary (SPEC.md, section 9).

It also runs on its own: copy this file into your repo as scripts/bench.py, with measure/compare.py and
bench/adapter_template.py (starter/README.md, "Record a baseline of your own service"). It needs Python 3.11 or later and httpx.
"""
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

try:
    import httpx
except ImportError:
    sys.exit("the benchmark needs httpx: python3 -m pip install httpx")

try:
    from gateway.evals import run_eval
except ImportError:  # copied into another repo: the same function, which a test in measure/ compares with that file
    def run_eval(cases, generate):
        """Run eval cases with ``auto`` quality and return case count, passes, and pass rate."""
        case_list = list(cases)
        passed = 0
        for case in case_list:
            answer = generate(case["prompt"], "auto")
            if case["must_contain"].lower() in (answer or "").lower():
                passed += 1
        total = len(case_list)
        return {
            "cases": total,
            "passed": passed,
            "pass_rate": passed / total if total else 0.0,
        }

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


LOST = (0, 599)  # no connection, or scripts/auth_proxy.py could not deliver the request
_ROW_FIELDS = ("latency_ms", "first_wall_ms", "model", "fallback", "cached", "truncated", "cost_usd", "request_id", "error")


def _row(kind, index, status, body, wall_ms):
    """One request as the result file keeps it: what the gateway answered and how long this machine waited."""
    body = body if isinstance(body, dict) else {}
    return {"kind": kind, "index": index, "status": status, "wall_ms": round(wall_ms, 1),
            **{key: body.get(key) for key in _ROW_FIELDS}}


def run(post, prompts, eval_cases, workers=1, answers=None, rows=None, lost_apart=False, stream=False):
    """Send every prompt and eval case through ``post(body) -> (status, json)`` and summarise.

    ``workers`` prompts go out at once (1 sends them one after another), and a new one goes out only when
    one of them has its answer. Each request's latency is the gateway's own ``latency_ms``, so a later run
    compares only when it uses the same ``workers``. ``rows``, a list, receives one row per request, the
    prompts in their order and then the eval cases, with ``wall_ms``, the time this machine waited.
    With ``lost_apart`` a request that never reached the service is counted in ``lost`` and in no error of the service.
    A list passed as ``answers`` gets one ``{"prompt", "text"}`` per prompt, ``text`` None when it failed.
    With ``stream=True``, requests ask for ``stream: true`` and ``p50_first_ms`` / ``p99_first_ms`` summarise
    each answer's ``first_wall_ms`` on the caller's clock.
    """
    prompt_list = list(prompts)
    requests = len(prompt_list)
    errors = lost = 0
    ok_bodies = []
    waited = []

    def send(prompt):
        started = time.perf_counter()
        body = {"prompt": prompt, "quality": "auto", "max_tokens": 256}
        if stream:
            body["stream"] = True
        status, reply = post(body)
        return status, reply, (time.perf_counter() - started) * 1000.0

    if workers <= 1:
        replies = [send(prompt) for prompt in prompt_list]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            replies = list(pool.map(send, prompt_list))
    for index, (status, body, wall_ms) in enumerate(replies):
        if rows is not None:
            rows.append(_row("prompt", index, status, body, wall_ms))
        if status == 200 and isinstance(body, dict) and "error" not in body:
            ok_bodies.append(body)
        elif lost_apart and status in LOST:
            lost += 1
            continue
        else:
            errors += 1
        waited.append(wall_ms)
    if answers is not None:
        answers.extend({"prompt": prompt, "text": body.get("text") if status == 200 and isinstance(body, dict) else None}
                       for prompt, (status, body, _) in zip(prompt_list, replies))

    error_rate = errors / (requests - lost) if requests > lost else 0.0
    ok_count = len(ok_bodies)

    latencies = sorted(float(b["latency_ms"]) for b in ok_bodies)
    uncached_latencies = sorted(
        float(b["latency_ms"]) for b in ok_bodies if not b.get("cached")
    )

    p50_ms = _nearest_rank_percentile(latencies, 50)
    p90_ms = _nearest_rank_percentile(latencies, 90)
    p99_ms = _nearest_rank_percentile(latencies, 99)
    p99_ms_uncached = _nearest_rank_percentile(uncached_latencies, 99)
    if stream:
        first_waits = sorted(float(b["first_wall_ms"]) for b in ok_bodies if b.get("first_wall_ms") is not None)
        p50_first_ms = _nearest_rank_percentile(first_waits, 50)
        p99_first_ms = _nearest_rank_percentile(first_waits, 99)
    else:
        p50_first_ms = None
        p99_first_ms = None
    cache_hit_rate = (
        sum(1 for b in ok_bodies if b.get("cached")) / ok_count if ok_count else 0.0
    )
    cost_usd_per_request = (
        sum(float(b.get("cost_usd") or 0.0) for b in ok_bodies) / ok_count if ok_count else 0.0
    )
    typical_words = int(_nearest_rank_percentile(sorted(len((b.get("text") or "").split()) for b in ok_bodies), 50))
    with_code = sum("```" in (b.get("text") or "") for b in ok_bodies) / ok_count if ok_count else 0.0

    no_answer = eval_cached = 0

    def _eval_generate(prompt: str, quality: str) -> str | None:
        nonlocal no_answer, eval_cached
        started = time.perf_counter()
        req = {"prompt": prompt, "quality": quality, "max_tokens": 256}
        if stream:
            req["stream"] = True
        status, body = post(req)
        if rows is not None:
            row = _row("eval", sum(r["kind"] == "eval" for r in rows), status, body,
                       (time.perf_counter() - started) * 1000.0)
            row["text"] = body.get("text") if isinstance(body, dict) else None
            rows.append(row)
        text = body.get("text") if status == 200 and isinstance(body, dict) else None
        no_answer += not text
        eval_cached += bool(text and body.get("cached"))
        return text

    eval_summary = run_eval(eval_cases, _eval_generate)

    return {
        "requests": requests,
        "errors": errors,
        "lost": lost,
        "error_rate": error_rate,
        "answered": ok_count,
        "fallbacks": sum(1 for b in ok_bodies if b.get("fallback")),
        "p50_ms": p50_ms,
        "p90_ms": p90_ms,
        "p99_ms": p99_ms,
        "p99_wall_ms": _nearest_rank_percentile(sorted(waited), 99),
        "p99_ms_uncached": p99_ms_uncached,
        "stream": bool(stream),
        "p50_first_ms": p50_first_ms,
        "p99_first_ms": p99_first_ms,
        "cache_hit_rate": cache_hit_rate,
        "cost_usd_per_request": cost_usd_per_request,
        "typical_words": typical_words,
        "with_code": with_code,
        "eval_pass_rate": eval_summary["pass_rate"],
        "eval_no_answer": no_answer,
        "eval_cached": eval_cached,
    }


def summary_lines(result: dict, eval_cases: int) -> list[str]:
    """The 2 lines a run ends on, the ones the issue and the README print."""
    passed = round(result["eval_pass_rate"] * eval_cases)
    cost = result.get("cost_usd_per_request")
    lost = result.get("eval_no_answer")
    return [
        f"requests {result['requests']}   errors {result['errors']}   "
        + (f"lost on the way {result['lost']}   " if result.get("lost") else "")
        + f"p50 {result['p50_ms'] / 1000:.1f} s   p99 {result['p99_ms'] / 1000:.1f} s   "
        f"uncached p99 {result['p99_ms_uncached'] / 1000:.1f} s",
        ("cost per request not recorded" if cost is None else f"cost per request ${cost:.4f}")
        + f"   eval pass rate {result['eval_pass_rate']:.2f} ({passed} of {eval_cases}"
        + (f", {lost} with no answer)" if lost else ")"),
    ]


def behind_the_p99(result: dict) -> str:
    """How much the p99 rests on: with 200 answers or fewer it is the time of one of the 3 slowest."""
    n = result["answered"]
    place = n - max(0, math.ceil(0.99 * n) - 1)
    which = {1: "the slowest", 2: "the 2nd slowest", 3: "the 3rd slowest"}.get(place, f"the {place}th slowest")
    return (f"p90 {result['p90_ms'] / 1000:.1f} s   {n} answer{'' if n == 1 else 's'} behind the p99, which is {which} of them\n"
            f"waited here, failures included, p99 {result['p99_wall_ms'] / 1000:.1f} s   fallbacks {result['fallbacks']}")


def failures_by_status(rows: list[dict]) -> str | None:
    """What the prompts that failed came back with, or None when none did."""
    from collections import Counter

    def what(row):
        if row["status"] in LOST:
            return "never reached the service"
        return "with an answer that is empty or can't be read" if row["status"] == 200 else f"with status {row['status']}"
    failed = Counter(what(r) for r in rows if r["kind"] == "prompt" and (r["status"] != 200 or r["error"] or r["latency_ms"] is None))
    return "failed: " + ", ".join(f"{n} {x}" for x, n in failed.most_common()) if failed else None


def _commit() -> str | None:
    """The commit the benchmark runs from, so a result names its code (SPEC.md, section 12)."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return out.stdout.strip() or None


def _changed_files() -> bool:
    """True when a file git tracks differs from that commit, so the commit alone doesn't name the code."""
    try:
        out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        return False
    return bool(out.stdout.strip())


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


def _passes_on_the_question(cases) -> list[int]:
    """The cases, numbered from 1, whose expected text is in their own question: an answer that repeats it passes."""
    return [n for n, c in enumerate(cases, 1) if c["must_contain"].lower() in c["prompt"].lower()]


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
    try:
        spec.loader.exec_module(module)
    except KeyError as exc:
        raise ValueError(f"adapter {path} reads {exc}, which is not set: if that is an environment variable, export it") from exc
    except Exception as exc:
        raise ValueError(f"adapter {path} does not load: {type(exc).__name__}: {exc}") from exc
    for name in ("request_body", "answer"):
        if not callable(getattr(module, name, None)):
            raise ValueError(f"adapter {path} has no {name}() function")
    return module


def _unreachable(url: str):
    """Why nothing can answer at ``url``, else None. It only opens a connection: a request would start a new instance of
    a service left quiet for 15 minutes, and the first prompt must meet that wait."""
    import socket
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return "a URL starts with http:// or https:// and names a host"
        port = parts.port or (443 if parts.scheme == "https" else 80)
        socket.create_connection((parts.hostname, port), timeout=30).close()
    except (OSError, ValueError) as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


class Stopped(Exception):
    """The run can't go on: every later request would only add to the errors of a service that isn't measured."""


def _price_mismatch(body: dict, data: dict, prices: dict):
    """Why this reply's cost can't come from ``prices``, else None. The gateway reports no token counts, so this knows
    only the ends: an answer is at least one token a word, and at most its limit plus the 8,192 for thinking."""
    cost = data.get("cost_usd") if isinstance(data, dict) else None
    if not isinstance(cost, (int, float)) or data.get("cached") or not (data.get("text") or "").strip():
        return None
    low = min(prices["fast_output_per_m"], prices["strong_output_per_m"]) * len(data["text"].split()) / 1e6
    high = (max(prices["fast_input_per_m"], prices["strong_input_per_m"]) * (len(body["prompt"]) + 100)
            + max(prices["fast_output_per_m"], prices["strong_output_per_m"]) * (body["max_tokens"] + 8192)) / 1e6
    if low <= cost <= high:
        return None
    return (f"the service reported ${cost:.4f} for an answer of {len(data['text'].split())} words, and at the prices you "
            f"gave it costs ${low:.4f} to ${high:.4f}: give the prices the service was deployed with")


def _guarded(post, partial: Path, total: int, prices=None, max_usd=None, no_cached=False):
    """Wrap ``post``: each reply is written to ``partial`` as it lands, so a stopped run keeps the answers it paid for,
    and progress goes to stderr. It stops the run after 10 requests in a row that never reached the service, or that it
    turned away with a 401, 403 or 404; after 10 requests in a row that reached it and got no answer, whatever the status; when
    none of the first 5 answers' costs can come from ``prices``; once the answers cost ``max_usd``; and with ``no_cached``
    at the first answer that came from the service's cache."""
    import threading

    lock, state = threading.Lock(), {"done": 0, "lost": 0, "refused": 0, "failed": 0, "priced": 0, "usd": 0.0, "why": None}

    def stop(why):
        state["why"] = why
        raise Stopped(why)

    partial.parent.mkdir(parents=True, exist_ok=True)

    def _post(body: dict):
        if state["why"]:
            raise Stopped(state["why"])
        status, data = post(body)
        with lock:
            state["done"] += 1
            state["lost"] = state["lost"] + 1 if status in LOST else 0
            with partial.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"prompt": body["prompt"], "status": status, "reply": data}, ensure_ascii=False) + "\n")
            if state["done"] % 20 == 0:
                print(f"{state['done']} of {total} requests", file=sys.stderr, flush=True)
            state["refused"] = state["refused"] + 1 if status in (401, 403, 404) else 0
            error = data.get("error") if isinstance(data, dict) else None
            # A 429, a 422 or a redirect on every question measures nothing either. Only a prompt the model declines is an outcome.
            no_answer = error if status == 200 else (status not in (*LOST, 401, 403, 404) and (status, error) != (400, "blocked"))
            state["failed"] = state["failed"] + 1 if no_answer else 0
            if no_cached and status == 200 and isinstance(data, dict) and data.get("cached"):
                stop("an answer came from the service's cache, so this run would measure an earlier one: wait until the cache "
                     "forgets (an hour on this gateway), or start a new instance")
            if state["failed"] >= 10:
                stop(f"the last 10 requests reached the service and got no answer ({error or status})")
            if state["lost"] >= 10:
                stop(f"the last 10 requests never reached the service ({error})")
            if state["refused"] >= 10:
                stop(f"the service turned the last 10 requests away with a {status}: check the URL's path, and who may call it")
            if prices and status == 200 and state["priced"] < 5:
                wrong = _price_mismatch(body, data, prices)
                state["priced"] = 5 if wrong is None else state["priced"] + 1  # one answer that fits settles it
                if wrong and state["priced"] == 5:
                    stop(wrong)
            if max_usd is not None and status == 200 and isinstance(data, dict) and "error" not in data:
                if data.get("cost_usd") is None:
                    stop("--max-usd needs a cost, and the service reports none: leave --max-usd out, and give a new --out")
                state["usd"] += float(data["cost_usd"])
                if state["usd"] >= max_usd and state["done"] < total:
                    stop(f"the answers cost ${state['usd']:.2f} so far, and --max-usd is ${max_usd:.2f}")
        return status, data

    return _post


def _make_adapter_post(url: str, client: httpx.Client, adapter, timing: dict):
    """Build a ``post(body)`` that speaks the reader's service through ``adapter``.

    It returns what ``run`` reads from the gateway: the answer text, ``latency_ms`` (the service's own when
    the adapter reads one, else this machine's clock, counted in ``timing``), ``cost_usd`` and ``cached``.
    Any 2xx is an answer. Another status, or an answer that is missing or empty, counts as an error, as the
    gateway's own 502 does. ``HEADERS`` may be a function, called for each request, so a sign-in can be renewed.
    """
    endpoint = url.rstrip("/") + getattr(adapter, "PATH", "")
    headers = getattr(adapter, "HEADERS", None) or {}
    parse = getattr(adapter, "parse", None) or json.loads
    read_latency = getattr(adapter, "latency_ms", None)
    read_cost = getattr(adapter, "cost_usd", None)
    read_cached = getattr(adapter, "cached", None)
    read_model = getattr(adapter, "model", None)
    import threading

    lock = threading.Lock()  # --workers sends from several threads at once

    def _post(body: dict):
        try:
            request = adapter.request_body(body["prompt"], body["max_tokens"])
            signed = dict(headers() if callable(headers) else headers)
        except Exception as exc:
            raise Stopped(f"the adapter's request_body or HEADERS failed: {type(exc).__name__}: {exc}") from exc
        started = time.perf_counter()
        try:
            response = client.post(endpoint, json=request, headers=signed)
        except httpx.HTTPError as exc:
            return 0, {"error": type(exc).__name__}
        client_ms = (time.perf_counter() - started) * 1000.0
        if not response.is_success:
            return response.status_code, {"error": f"status {response.status_code}: {response.text[:200]}"}
        try:
            data = parse(response.text)
            text = adapter.answer(data)
            if text is not None and not isinstance(text, str):
                raise TypeError(f"answer() gave back a {type(text).__name__}, and the benchmark needs the text itself")
            latency = read_latency(data) if read_latency else None
            cost = read_cost(data) if read_cost else None
            cached = bool(read_cached(data)) if read_cached else False
            model = {"model": read_model(data)} if read_model else {}
        except Exception as exc:  # the reply is not the shape the adapter reads
            wrong = f"the adapter can't read this reply: {type(exc).__name__}: {exc}"
            with lock:
                timing["unread"] = timing.get("unread", 0) + 1
                if timing["unread"] >= 5 and not timing["service"] + timing["client"]:
                    raise Stopped(f"{wrong}. The reply was: {response.text[:300]}") from exc
            return 200, {"error": wrong}
        if not text or not text.strip():
            return 200, {"error": "the answer is empty"}
        with lock:
            timing["client" if latency is None else "service"] += 1
            timing["no_cost"] += cost is None
        return 200, {"text": text, "latency_ms": client_ms if latency is None else float(latency),
                     "cost_usd": None if cost is None else float(cost), "cached": cached, **model}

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
    parser.add_argument("--max-usd", type=float, default=None,
                        help="Stop once the answers cost this much; a call that failed counts as $0, though Google may bill it")
    parser.add_argument("--no-cached", action="store_true",
                        help="Stop at the first answer that comes from the service's cache, before the rest is paid for")
    parser.add_argument("--workers", type=int, default=1, help="Prompts sent at once; later runs must match it")
    parser.add_argument("--fast-model", default=None, help="Optional fast model id to record")
    parser.add_argument("--strong-model", default=None, help="Optional strong model id to record")
    parser.add_argument(
        "--adapter",
        default=None,
        help="Your own service: a copy of bench/adapter_template.py, filled in (default: the gateway)",
    )
    parser.add_argument(
        "--note",
        default=None,
        help="What is measured, kept in the result: the service's commit and settings (the commit recorded is this folder's)",
    )
    parser.add_argument(
        "--client-clock",
        action="store_true",
        help="Time each request on this machine and ignore the latency_ms the service reports",
    )
    parser.add_argument(
        "--answers",
        default=None,
        help="Also write each prompt and the text that came back, one JSON line each (in the course's repo, python -m measure.side_by_side reads 2 of them)",
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="Ask the gateway for streamed answers and record first_wall_ms for each request",
    )

    args = parser.parse_args(argv)

    if args.stream and args.adapter:
        parser.error("--stream cannot be used with --adapter")

    adapter = None
    if args.adapter:
        try:
            adapter = _load_adapter(Path(args.adapter))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    price_env = env if adapter is None else {}  # the 4 variables hold the gateway's prices, never your service's
    price_given = any(getattr(args, flag.lstrip("-").replace("-", "_")) is not None for _, flag, _ in _PRICE_SPECS)
    if adapter is not None and not price_given:
        prices = {}
    else:
        try:
            prices = _resolve_prices(args, price_env)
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

    repeated = len(prompts) - len(set(prompts))
    if repeated:
        print(f"warning: {repeated} of the {len(prompts)} prompts repeat an earlier one, so a cache can answer them and make the "
              "service look faster", file=sys.stderr)
    given_away = _passes_on_the_question(eval_cases)
    if given_away:
        print(f"warning: eval cases {', '.join(map(str, given_away))} hold their expected text in the question, so an answer that "
              "only repeats the question passes", file=sys.stderr)

    # Longer than two model calls at the gateway's 90-second limit, so the gateway answers first.
    timing = {"service": 0, "client": 0, "no_cost": 0}
    with httpx.Client(timeout=240.0) as client:
        if args.stream:
            from gateway.stream_client import make_stream_post
            post = make_stream_post(args.url, client)
        elif adapter is None:
            post = _make_post(args.url, client)
        else:
            post = _make_adapter_post(args.url, client, adapter, timing)
        if args.client_clock:
            post = _client_clock(post)
        unreachable = _unreachable(args.url)
        if unreachable:
            parser.error(f"nothing answers at {args.url}: {unreachable}")
        partial = out_path.with_name(out_path.name + ".partial.jsonl")
        try:  # made here and only here, so 2 runs started together can't share one --out
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.open("x").close()
        except FileExistsError:
            parser.error(f"{partial} holds the answers of another run, one that stopped or one still going; pick a new --out, or move that file")
        # On this machine's clock the service's word on itself isn't taken: scripts/measure.sh counts the cost its own way.
        post = _guarded(post, partial, len(prompts) + len(eval_cases), None if args.client_clock else prices,
                        args.max_usd, args.no_cached)
        answers = [] if answers_path is not None else None
        rows = []
        try:
            result = run(post, prompts, eval_cases, workers=args.workers, answers=answers, rows=rows,
                         lost_apart=not args.client_clock, stream=args.stream)
        except (Stopped, KeyboardInterrupt) as exc:
            kept = partial.stat().st_size > 0
            if not kept:
                partial.unlink()
            print(f"stopped: {exc or 'by you'}. No result was written" + (f"; the replies so far are in {partial}" if kept else ""), file=sys.stderr)
            sys.exit(1)
    if result["requests"] and not result["answered"]:
        from collections import Counter
        why = Counter(row["error"] or ("an empty answer" if row["status"] == 200 else f"status {row['status']}")
                      for row in rows if row["kind"] == "prompt").most_common(3)
        print("no answers: " + ", ".join(f"{n} of {result['requests']} requests failed with {x}" for x, n in why)
              + f". No result was written, because this measures no service; the replies are in {partial}", file=sys.stderr)
        sys.exit(1)
    if adapter is not None and timing["no_cost"]:
        result["cost_usd_per_request"] = None  # some answer carried no cost, so no cost is recorded

    payload = {
        "log": {
            "time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": _commit(),
            **({"files_changed_since_the_commit": True} if _changed_files() else {}),
            "python": platform.python_version(),
            "url": args.url,
            **({} if args.note is None else {"note": args.note}),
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
    partial.unlink(missing_ok=True)  # the result's rows hold the same requests
    if answers_path is not None:
        answers_path.parent.mkdir(parents=True, exist_ok=True)
        answers_path.write_text("".join(json.dumps(one, ensure_ascii=False) + "\n" for one in answers), encoding="utf-8")
    print(f"wrote {out_path}")
    cached = round(result["cache_hit_rate"] * result["answered"]) + result["eval_cached"]
    if cached:
        print(f"warning: {cached} of the {result['answered'] + len(eval_cases) - result['eval_no_answer']} answers came from the "
              "service's cache, so these numbers are partly an earlier run's. Start a new instance, or wait until the cache "
              "forgets, and run again", file=sys.stderr)
    if failures_by_status(rows):
        print(failures_by_status(rows))
    print(behind_the_p99(result))
    for line in summary_lines(result, len(eval_cases)):
        print(line)


if __name__ == "__main__":
    main()
