"""Every number the course prints is recorded here before an issue is drafted.

Each subcommand writes results/<id>.json with what was measured and how: the time, the commit, the
Python version and the exact command. Prose is written from these files, never from memory.

  python -m measure.run tests --id part1-one-line-run --repo ../one-line-gateway
  python -m measure.run ownership --id part3-routing --base 82194e6 --head bd19878 --owns gateway/routing.py tests/test_routing.py
  python -m measure.run verify-log --id part2-loop
  python -m measure.run note --id part1-plan-comments --text "comment 1: ..."
  python -m measure.run bench-history --id part8-month
  python -m measure.run screen-evals --id build1-eval-screen --url URL --candidates evals/candidates.jsonl
  python -m measure.run screen-evals --id my-screen --url https://your-service --candidates my_candidates.jsonl \\
      --adapter small_adapter.py --adapter big_adapter.py --cases-out my_cases.jsonl
  python -m measure.run accept --id part5-change-3 --old results/bench-o*.json --new results/bench-n*.json

Add --dry-run to print what would be recorded without running or writing anything.
"""
import argparse
import datetime as dt
import json
import platform
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"


def _git(*args, cwd=ROOT):
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def run_log(argv):
    return {
        "time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": _git("rev-parse", "--short", "HEAD"),
        "python": platform.python_version(),
        "command": "python -m measure.run " + " ".join(argv),
    }


def parse_pytest_summary(output):
    """Count PASSED and FAILED lines per test file from `pytest -rA` output."""
    per_file = {}
    for status, path in re.findall(r"^(PASSED|FAILED|ERROR) (\S+?)::", output, flags=re.M):
        counts = per_file.setdefault(Path(path).name, {"passed": 0, "failed": 0})
        counts["passed" if status == "PASSED" else "failed"] += 1
    total_passed = sum(c["passed"] for c in per_file.values())
    total_failed = sum(c["failed"] for c in per_file.values())
    return {"per_file": per_file, "passed": total_passed, "failed": total_failed}


def outside_ownership(changed_files, owned):
    """Files an agent changed that it does not own."""
    return sorted(f for f in changed_files if f not in set(owned))


def summarise_verify_log(lines):
    """Read verify-log.jsonl lines: how many runs, refusals by reason, runs until the first OK."""
    runs = [json.loads(line) for line in lines if line.strip()]
    refusals = {}
    for r in runs:
        if r["outcome"].startswith("refused"):
            refusals[r["outcome"]] = refusals.get(r["outcome"], 0) + 1
    first_ok = next((i + 1 for i, r in enumerate(runs) if r["outcome"] == "ok"), None)
    return {"runs": len(runs), "refusals": refusals, "runs_until_first_ok": first_ok,
            "first_run": runs[0]["time"] if runs else None, "first_ok": runs[first_ok - 1]["time"] if first_ok else None}


def bench_history(result_files):
    """One row per benchmark run, in time order, for the month's chart."""
    rows = []
    for f in result_files:
        data = json.loads(Path(f).read_text())
        if "p99_ms_uncached" in data.get("result", data):
            r = data.get("result", data)
            rows.append({"file": Path(f).name, "time": data.get("log", {}).get("time"),
                         "p99_ms_uncached": r["p99_ms_uncached"], "cost_usd_per_request": r["cost_usd_per_request"],
                         "eval_pass_rate": r["eval_pass_rate"]})
    return sorted(rows, key=lambda row: row["time"] or "")


class NoAnswers(Exception):
    """Nothing the screening asked came back with an answer, so every later request would be wasted."""


def passes(answer, must_contain):
    """The eval rule (SPEC.md, section 5): the expected text appears in the answer, ignoring case."""
    return must_contain.lower() in (answer or "").lower()


def select_cases(screened, runs, hard=10, easy=10):
    """Keep the cases that make the eval drop when routing gets worse (SPEC.md, section 5).

    A hard case is one "auto" sends to the strong model, the fast model fails every run and the strong
    model passes every run. An easy case is one both models pass every run. Everything else is dropped.
    A candidate both models fail on every run is listed as suspect: its expected text is more likely
    wrong than both models. A hard case "auto" sends to the fast model is listed as misrouted: the eval can't
    use it, because it fails today, and it shows a question your routing gets wrong.
    """
    stable = [c for c in screened if c.get("stable", True)]
    hard_cases = [c for c in stable if c["auto_to_strong"] and c["fast_passes"] == 0 and c["strong_passes"] == runs]
    easy_cases = [c for c in stable if c["fast_passes"] == runs and c["strong_passes"] == runs]
    pick = lambda c: {"prompt": c["prompt"], "must_contain": c["must_contain"]}
    keep = [pick(c) for c in hard_cases[:hard] + easy_cases[:easy]]
    suspect = [pick(c) for c in stable if c["fast_passes"] == 0 and c["strong_passes"] == 0]
    misrouted = [pick(c) for c in stable if not c["auto_to_strong"] and c["fast_passes"] == 0 and c["strong_passes"] == runs]
    return {"cases": keep, "hard_found": len(hard_cases), "easy_found": len(easy_cases),
            "short_by": max(0, hard - len(hard_cases)) + max(0, easy - len(easy_cases)), "suspect": suspect,
            "misrouted": misrouted}


GUARDS = {"eval_guard_held": "eval pass rate", "cost_guard_held": "cost", "error_guard_held": "errors",
          "users_guard_held": "what users get"}


def accept_rule(old_runs, new_runs, cost_ceiling=1.10):
    """Part 5's rule (SPEC.md, section 10): keep a change only when the slowest new run's p99 beats the
    fastest old run's, and no guard breaks, what users get included."""
    if len(old_runs) < 3 or len(old_runs) != len(new_runs):
        raise ValueError(f"needs at least 3 old runs and the same number of new runs, and got {len(old_runs)} and {len(new_runs)}")
    if any("typical_words" not in r or "with_code" not in r for r in old_runs + new_runs):
        raise ValueError("every run needs typical_words and with_code: measure it with this version of gateway.bench")
    mean = lambda rows, k: sum(r[k] for r in rows) / len(rows)
    slowest_new = max(r["p99_ms_uncached"] for r in new_runs)
    fastest_old = min(r["p99_ms_uncached"] for r in old_runs)
    evals_held = mean(new_runs, "eval_pass_rate") >= mean(old_runs, "eval_pass_rate")
    costs = [r["cost_usd_per_request"] for r in old_runs + new_runs]
    if None in costs and any(c is not None for c in costs):
        raise ValueError("some runs recorded a cost and some didn't, so the cost can't be judged")
    # A service that reports no cost is judged without that guard, and the result says None.
    cost_held = None if None in costs else (
        mean(new_runs, "cost_usd_per_request") <= cost_ceiling * mean(old_runs, "cost_usd_per_request"))
    errors_held = mean(new_runs, "error_rate") <= mean(old_runs, "error_rate")
    users_held = all(min(r[k] for r in new_runs) >= 0.8 * mean(old_runs, k) for k in ("typical_words", "with_code"))
    return {"kept": slowest_new < fastest_old and evals_held and cost_held is not False and errors_held and users_held,
            "slowest_new_p99_ms": slowest_new, "fastest_old_p99_ms": fastest_old, "eval_guard_held": evals_held,
            "cost_guard_held": cost_held, "error_guard_held": errors_held, "users_guard_held": users_held}


def _bench_rows(paths):
    rows = []
    for f in paths:
        data = json.loads(Path(f).read_text())
        rows.append(data.get("result", data))
    return rows


def accept_refusals(old_runs, new_runs):
    """Why old and new runs cannot be judged together (SPEC.md, section 10), as sentences; none when they can.

    Each run is a (name, data) pair, data as gateway.bench writes it. Every run must be made under the conditions
    measure.compare checks, the same as the first old run's, and in time order the runs must alternate old and new.
    """
    from measure.compare import from_the_cache, mismatches

    runs = [("old", name, data) for name, data in old_runs] + [("new", name, data) for name, data in new_runs]
    reasons = [x for x in (from_the_cache(name, data) for _, name, data in runs) if x]
    for _, name, data in runs:
        r = data.get("result", data)
        if (r.get("lost") or 0) > 0.05 * (r.get("requests") or 1):
            reasons.append(f"{r['lost']} of the {r['requests']} requests of {name} never reached the service: run it again")
    first_name, first = runs[0][1], runs[0][2]
    for group, name, data in runs[1:]:
        for key, x, y in mismatches(first, data):
            reasons.append(f"{name} ({group}) differs from {first_name} in {key}: {json.dumps(y)} against {json.dumps(x)}")
    times = [data.get("log", {}).get("time") for _, _, data in runs]
    if None in times:
        missing = [name for (_, name, _), t in zip(runs, times) if t is None]
        reasons.append("no time recorded in " + ", ".join(missing) + ", so the order of old and new runs is unknown")
    else:
        order = [group for _, (group, _, _) in sorted(zip(times, runs), key=lambda pair: pair[0])]
        if any(a == b for a, b in zip(order, order[1:])):
            reasons.append("old and new runs do not alternate in time: " + " ".join(order))
    return reasons


def screen(url, candidates, runs, post, max_tokens=256, workers=1, on_row=None, models=("fast", "best"), auto=True):
    """Ask the gateway for each candidate on each model, `runs` times, plus once on "auto".

    A service of your own may have one model, `models=("fast",)`: its passes then count for both columns. With
    `auto=False` nothing asks where your service sends the question, and it counts as sent to the bigger model.

    Only a clean answer counts: HTTP 200 with no fallback, so an answer the other model gave never
    counts for the model asked. A candidate with any other run is marked unstable and never kept.
    Each run uses a different max_tokens just below the bench's, so every run misses the cache
    (SPEC.md, section 3) and calls the model. `on_row(index, row)` is called as each candidate
    finishes, so a stopped screening still leaves the candidates it finished. Every answer is kept
    in the row, so the screening can be graded again without asking the models again.
    """
    def one(index, c):
        counts, clean, answered_by, answers = {}, True, {}, []

        def ask(quality, tokens):
            status, body = post(url, c["prompt"], quality, tokens)
            answers.append({"quality": quality, "status": status, "model": body.get("model"),
                            "fallback": body.get("fallback"), "text": body.get("text"), "cached": bool(body.get("cached")),
                            "latency_ms": body.get("latency_ms"), "cost_usd": body.get("cost_usd")})
            return status, body

        for quality in models:
            counts[quality] = 0
            for i in range(runs):
                status, body = ask(quality, max_tokens - i)
                if status != 200 or body.get("fallback"):
                    clean = False
                    continue
                answered_by[quality] = body.get("model")
                counts[quality] += passes(body.get("text"), c["must_contain"])
        if auto:
            status, body = ask("auto", max_tokens - runs)
            if status != 200 or body.get("fallback"):
                clean = False
        row = {"prompt": c["prompt"], "must_contain": c["must_contain"], "fast_passes": counts["fast"],
               "strong_passes": counts[models[-1]], "stable": clean and models[-1] in answered_by,
               "auto_to_strong": clean and (not auto or body.get("model") == answered_by.get("best")), "answers": answers}
        if on_row is not None:
            on_row(index, row)
        return row
    if workers <= 1:
        return [one(i, c) for i, c in enumerate(candidates)]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, range(len(candidates)), candidates))  # keeps the candidates' order


def _post(url, prompt, quality, max_tokens):
    import httpx
    try:
        # Longer than two model calls at the gateway's 90-second limit, so the gateway answers first.
        r = httpx.post(url.rstrip("/") + "/v1/generate", json={"prompt": prompt, "quality": quality,
                       "max_tokens": max_tokens}, timeout=240)
    except httpx.HTTPError as exc:
        # One lost request marks its candidate unstable; it never stops the whole screening.
        return 0, {"error": type(exc).__name__}
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}


def adapter_post(files, client):
    """A `post` for screen() that speaks your service through 1 to 3 adapter files (bench/adapter_template.py): the setup
    with the smaller model, the one with the bigger, and your service as it runs, which picks for itself."""
    from gateway import bench

    adapters = [bench._load_adapter(Path(f)) for f in files]
    if len(adapters) == 3 and not all(callable(getattr(x, "model", None)) for x in adapters):
        raise ValueError("a third adapter shows which model your service picks, so all 3 need the template's model() function")
    timing = {q: {"service": 0, "client": 0, "no_cost": 0} for q in ("fast", "best", "auto")}
    setups = dict(zip(("fast", "best", "auto"), adapters))
    sends = {}

    def post(url, prompt, quality, max_tokens):
        if quality not in sends:
            sends[quality] = bench._make_adapter_post(url, client, setups[quality], timing[quality])
        status, body = sends[quality]({"prompt": prompt, "max_tokens": max_tokens})
        body = body or {}
        return 0 if status == 200 and "error" in body else status, {"model": quality, **body}

    return post


def write(result_id, payload, dry_run):
    path = RESULTS / f"{result_id}.json"
    if dry_run:
        print(f"[dry run] would write {path}:\n{json.dumps(payload, indent=2)}")
        return
    RESULTS.mkdir(exist_ok=True)
    if path.exists():
        sys.exit(f"{path} exists; measurements are never overwritten, pick a new --id")
    path.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {path}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("tests", "ownership", "verify-log", "note", "bench-history", "screen-evals", "accept"):
        s = sub.add_parser(name)
        s.add_argument("--id", required=True)
        s.add_argument("--dry-run", action="store_true")
        if name == "tests":
            s.add_argument("--repo", default=str(ROOT))
        if name == "ownership":
            s.add_argument("--base", required=True)
            s.add_argument("--head", required=True)
            s.add_argument("--owns", nargs="+", required=True)
        if name == "note":
            s.add_argument("--text", required=True)
        if name == "screen-evals":
            s.add_argument("--url", required=True)
            s.add_argument("--candidates", required=True)
            s.add_argument("--runs", type=int, default=5)
            s.add_argument("--workers", type=int, default=1, help="candidates screened at once")
            s.add_argument("--hard", type=int, help="hard cases to keep: 10, or 0 with one --adapter (SPEC.md, section 5)")
            s.add_argument("--easy", type=int, help="easy cases to keep; --hard 0 --easy 20 picks Part 4's set")
            s.add_argument("--adapter", action="append", default=[], metavar="FILE",
                           help="your own service: a copy of bench/adapter_template.py for each setup, the smaller model's first, "
                                "then the bigger's, then your service as it runs, when it picks the model itself")
            s.add_argument("--max-usd", type=float, help="stop once the answers cost this much; a failed call counts as $0")
            s.add_argument("--cases-out", default=str(ROOT / "evals" / "cases.jsonl"))
        if name == "accept":
            s.add_argument("--old", nargs="+", required=True)
            s.add_argument("--new", nargs="+", required=True)
    a = p.parse_args(argv)
    log = run_log(argv)

    if a.cmd == "tests":
        cmd = [sys.executable, "-m", "pytest", "tests", "-q", "-rA", "-c", "/dev/null", "--rootdir", ".",
               "-o", "addopts=", "-p", "no:cacheprovider"]
        if a.dry_run:
            return write(a.id, {"log": log, "would_run": cmd, "in": a.repo}, True)
        out = subprocess.run(cmd, cwd=a.repo, capture_output=True, text=True).stdout
        log["repo_commit"] = _git("rev-parse", "--short", "HEAD", cwd=a.repo)
        return write(a.id, {"log": log, "result": parse_pytest_summary(out)}, False)
    if a.cmd == "ownership":
        for ref in (a.base, a.head):
            if _git("rev-parse", "-q", "--verify", ref + "^{commit}") is None:
                sys.exit(f"there is no branch or commit {ref} here")
        changed = (_git("diff", "--name-only", f"{a.base}...{a.head}") or "").splitlines()
        return write(a.id, {"log": log, "result": {"changed": changed, "outside_ownership": outside_ownership(changed, a.owns)}}, a.dry_run)
    if a.cmd == "verify-log":
        path = RESULTS / "verify-log.jsonl"
        lines = path.read_text().splitlines() if path.exists() else []
        return write(a.id, {"log": log, "result": summarise_verify_log(lines)}, a.dry_run)
    if a.cmd == "note":
        return write(a.id, {"log": log, "result": {"observed": a.text}}, a.dry_run)
    if a.cmd == "bench-history":
        files = sorted(RESULTS.glob("bench-*.json"))
        return write(a.id, {"log": log, "result": bench_history(files)}, a.dry_run)
    if a.cmd == "screen-evals":
        candidates = [json.loads(x) for x in Path(a.candidates).read_text().splitlines() if x.strip()]
        if len(a.adapter) > 3:
            sys.exit("--adapter takes 1 to 3 files: the smaller model, the bigger one, and your service as it runs")
        a.hard = a.hard if a.hard is not None else 0 if len(a.adapter) == 1 else 10
        a.easy = a.easy if a.easy is not None else 20 if len(a.adapter) == 1 else 10
        models, auto = ("fast",) if len(a.adapter) == 1 else ("fast", "best"), len(a.adapter) in (0, 3)
        if a.dry_run:
            calls = len(candidates) * (len(models) * a.runs + auto)
            return write(a.id, {"log": log, "would_call": a.url, "candidates": len(candidates), "model_calls": calls}, True)
        out = Path(a.cases_out)
        if out.exists():
            sys.exit(f"{out} exists; the eval set is picked once, move it aside to screen again")
        result_path, rows_path = RESULTS / f"{a.id}.json", RESULTS / f"{a.id}.rows.jsonl"
        for path in (result_path, rows_path):
            if path.exists():
                sys.exit(f"{path} exists; measurements are never overwritten, pick a new --id")
        RESULTS.mkdir(exist_ok=True)
        import threading
        lock = threading.Lock()

        def keep(index, row):  # one line per finished candidate, written at once
            with lock, rows_path.open("a") as f:
                f.write(json.dumps({"index": index, **row}) + "\n")
                seen.append(any(x["status"] == 200 for x in row["answers"]))
                if len(seen) == 3 and not any(seen):
                    raise NoAnswers(f"none of the {3 * len(row['answers'])} requests of the first 3 candidates got an answer: "
                                    f"the last came back with status {row['answers'][-1]['status']}")

        import httpx
        from gateway.bench import Stopped, _passes_on_the_question
        given_away = _passes_on_the_question(candidates)
        if given_away:
            print(f"warning: {len(given_away)} of the {len(candidates)} candidates hold their expected text in the question, so an "
                  f"answer that only repeats it passes: lines {', '.join(map(str, given_away))}", file=sys.stderr)
        seen, spent = [], [0.0]

        def paid(ask):
            def asked(url, prompt, quality, max_tokens):
                if a.max_usd is not None and spent[0] >= a.max_usd:
                    raise Stopped(f"the answers cost ${spent[0]:.2f}, and --max-usd is ${a.max_usd:.2f}")
                status, body = ask(url, prompt, quality, max_tokens)
                if status == 200 and a.max_usd is not None and body.get("cost_usd") is None:
                    raise Stopped("--max-usd needs a cost, and the service reports none")
                with lock:
                    spent[0] += float(body.get("cost_usd") or 0)
                return status, body
            return asked

        with httpx.Client(timeout=240) as client:
            try:
                post = adapter_post(a.adapter, client) if a.adapter else _post
                screened = screen(a.url, candidates, a.runs, paid(post), workers=a.workers, on_row=keep, models=models, auto=auto)
            except (NoAnswers, Stopped, OSError, ValueError) as exc:
                sys.exit(f"stopped: {exc}. The candidates it finished are in {rows_path}: python -m measure.screen_report reads them")
        asked = [x for row in screened for x in row["answers"]]
        from_cache = sum(x["cached"] for x in asked)
        if from_cache:
            print(f"warning: {from_cache} of the {len(asked)} answers came from the service's cache, so {a.runs} runs of a question are fewer "
                  "than they look: switch the cache off for the screening", file=sys.stderr)
        chosen = select_cases(screened, a.runs, hard=a.hard, easy=a.easy)
        for c in chosen["suspect"]:
            print(f"suspect: both models failed every run, check its expected text {c['must_contain']!r}: {c['prompt'][:80]}")
        for c in chosen["misrouted"]:
            print(f"misrouted: only the bigger model passes, and auto sends it to the fast one: {c['prompt'][:80]}")
        if chosen["short_by"] == 0:
            out.parent.mkdir(exist_ok=True)
            out.write_text("".join(json.dumps(c) + "\n" for c in chosen["cases"]))
        else:
            print(f"found {chosen['hard_found']} hard and {chosen['easy_found']} easy cases, short by {chosen['short_by']}: "
                  f"nothing written to {out}.\nTo keep the hard ones and fill the rest of 20 with easy ones, with no new model "
                  f"call: python -m measure.screen_report results/{a.id}.json --cases-out {a.cases_out}")
        return write(a.id, {"log": log, "result": {**chosen, "cost_usd": round(spent[0], 4), "screened": screened}}, False)
    if a.cmd == "accept":
        load = lambda paths: [(f, json.loads(Path(f).read_text())) for f in paths]
        try:
            refused = accept_refusals(load(a.old), load(a.new))
            result = None if refused else accept_rule(_bench_rows(a.old), _bench_rows(a.new))
        except KeyError as exc:
            sys.exit(f"REFUSED: a file holds no {exc}, so it is no result of gateway.bench")
        except (OSError, ValueError) as exc:
            sys.exit(f"REFUSED: {exc}")
        if refused:
            sys.exit("REFUSED: these runs cannot be judged together:\n  " + "\n  ".join(refused))
        print(("KEEP the change" if result["kept"] else "DON'T keep the change") + ": "
              + ", ".join(f"{name} {'held' if result[k] else 'not judged, none recorded' if result[k] is None else 'got worse'}"
                          for k, name in GUARDS.items() if k in result)
              + f"; slowest new p99 {result['slowest_new_p99_ms'] / 1000:.1f} s, fastest old {result['fastest_old_p99_ms'] / 1000:.1f} s")
        rows = {"old": _bench_rows(a.old), "new": _bench_rows(a.new)}
        failed = {side: sum(r["error_rate"] for r in runs) / len(runs) for side, runs in rows.items()}
        evals = {side: sum(r["eval_pass_rate"] for r in runs) / len(runs) for side, runs in rows.items()}
        print(f"failed requests, all runs together: {failed['old']:.1%} old, {failed['new']:.1%} new; eval pass rate: {evals['old']:.2f} old, "
              f"{evals['new']:.2f} new")
        if not result["kept"] and result["slowest_new_p99_ms"] < result["fastest_old_p99_ms"]:
            print("The p99 won and a guard failed. Equal code fails the errors guard and the eval guard often: read how far apart those "
                  "2 numbers are,\nin docs/baseline.md, \"Compare a new run with the baseline\", before you drop the change.")
        return write(a.id, {"log": log, "old": a.old, "new": a.new, "result": result}, a.dry_run)


if __name__ == "__main__":
    main()
