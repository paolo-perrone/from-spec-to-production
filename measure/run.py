"""Every number the course prints is recorded here before an issue is drafted.

Each subcommand writes results/<id>.json with what was measured and how: the time, the commit, the
Python version and the exact command. Prose is written from these files, never from memory.

  python -m measure.run tests --id part1-one-line-run --repo ../one-line-gateway
  python -m measure.run ownership --id part3-routing --base part-2 --head routing-agent --owns gateway/routing.py
  python -m measure.run verify-log --id part2-loop
  python -m measure.run note --id part1-plan-comments --text "comment 1: ..."
  python -m measure.run bench-history --id part8-month
  python -m measure.run screen-evals --id build1-eval-screen --url URL --candidates evals/candidates.jsonl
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


def passes(answer, must_contain):
    """The eval rule (SPEC.md, section 5): the expected text appears in the answer, ignoring case."""
    return must_contain.lower() in (answer or "").lower()


def select_cases(screened, runs, hard=10, easy=10):
    """Keep the cases that make the eval drop when routing gets worse (SPEC.md, section 5).

    A hard case is one "auto" sends to the strong model, the fast model fails every run and the strong
    model passes every run. An easy case is one both models pass every run. Everything else is dropped.
    """
    stable = [c for c in screened if c.get("stable", True)]
    hard_cases = [c for c in stable if c["auto_to_strong"] and c["fast_passes"] == 0 and c["strong_passes"] == runs]
    easy_cases = [c for c in stable if c["fast_passes"] == runs and c["strong_passes"] == runs]
    keep = [{"prompt": c["prompt"], "must_contain": c["must_contain"]} for c in hard_cases[:hard] + easy_cases[:easy]]
    return {"cases": keep, "hard_found": len(hard_cases), "easy_found": len(easy_cases),
            "short_by": max(0, hard - len(hard_cases)) + max(0, easy - len(easy_cases))}


def accept_rule(old_runs, new_runs, cost_ceiling=1.10):
    """Part 5's rule (SPEC.md, section 10): keep a change only when the slowest new run's p99 beats the
    fastest old run's, and neither guard breaks."""
    if len(old_runs) < 5 or len(old_runs) != len(new_runs):
        raise ValueError("needs at least 5 old runs and the same number of new runs")
    mean = lambda rows, k: sum(r[k] for r in rows) / len(rows)
    slowest_new = max(r["p99_ms_uncached"] for r in new_runs)
    fastest_old = min(r["p99_ms_uncached"] for r in old_runs)
    evals_held = mean(new_runs, "eval_pass_rate") >= mean(old_runs, "eval_pass_rate")
    cost_held = mean(new_runs, "cost_usd_per_request") <= cost_ceiling * mean(old_runs, "cost_usd_per_request")
    errors_held = mean(new_runs, "error_rate") <= mean(old_runs, "error_rate")
    return {"kept": slowest_new < fastest_old and evals_held and cost_held and errors_held,
            "slowest_new_p99_ms": slowest_new, "fastest_old_p99_ms": fastest_old, "eval_guard_held": evals_held,
            "cost_guard_held": cost_held, "error_guard_held": errors_held}


def _bench_rows(paths):
    rows = []
    for f in paths:
        data = json.loads(Path(f).read_text())
        rows.append(data.get("result", data))
    return rows


def screen(url, candidates, runs, post, max_tokens=256, workers=1):
    """Ask the gateway for each candidate on each model, `runs` times, plus once on "auto".

    Only a clean answer counts: HTTP 200 with no fallback, so an answer the other model gave never
    counts for the model asked. A candidate with any other run is marked unstable and never kept.
    Each run uses a different max_tokens just below the bench's, so every run misses the cache
    (SPEC.md, section 3) and calls the model.
    """
    def one(c):
        counts, clean, models = {}, True, {}
        for quality in ("fast", "best"):
            counts[quality] = 0
            for i in range(runs):
                status, body = post(url, c["prompt"], quality, max_tokens - i)
                if status != 200 or body.get("fallback"):
                    clean = False
                    continue
                models[quality] = body.get("model")
                counts[quality] += passes(body.get("text"), c["must_contain"])
        status, body = post(url, c["prompt"], "auto", max_tokens - runs)
        if status != 200 or body.get("fallback"):
            clean = False
        return {"prompt": c["prompt"], "must_contain": c["must_contain"], "fast_passes": counts["fast"],
                "strong_passes": counts["best"], "stable": clean and "best" in models,
                "auto_to_strong": clean and body.get("model") == models.get("best")}
    if workers <= 1:
        return [one(c) for c in candidates]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, candidates))  # keeps the candidates' order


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
        if a.dry_run:
            calls = len(candidates) * (2 * a.runs + 1)
            return write(a.id, {"log": log, "would_call": a.url, "candidates": len(candidates), "model_calls": calls}, True)
        out = Path(a.cases_out)
        if out.exists():
            sys.exit(f"{out} exists; the eval set is picked once, move it aside to screen again")
        screened = screen(a.url, candidates, a.runs, _post, workers=a.workers)
        chosen = select_cases(screened, a.runs)
        if chosen["short_by"] == 0:
            out.parent.mkdir(exist_ok=True)
            out.write_text("".join(json.dumps(c) + "\n" for c in chosen["cases"]))
        else:
            print(f"short by {chosen['short_by']} cases: nothing written to {out}; add candidates and screen again")
        return write(a.id, {"log": log, "result": {**chosen, "screened": screened}}, False)
    if a.cmd == "accept":
        return write(a.id, {"log": log, "old": a.old, "new": a.new,
                            "result": accept_rule(_bench_rows(a.old), _bench_rows(a.new))}, a.dry_run)


if __name__ == "__main__":
    main()
