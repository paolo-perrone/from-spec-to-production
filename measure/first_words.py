"""How long until the first words, at low and at medium thinking, and are the long answers still right at low?

20 questions, each asked at both levels in turns, on the Gemini model that automatic questions go to: the 10 long test
questions of evals/cases.jsonl, whose answers we know, and the first 10 short questions of the benchmark, a long one
first. One call at a time, each a stream. It times the first piece of answer text: thinking comes first and is no answer
text, so it counts as waiting. The other settings are the gateway's: 256 tokens of answer and 8,192 on top for thinking,
a 90-second deadline, the global endpoint of Gemini Enterprise Agent Platform.

    gcloud auth login --update-adc
    python -m measure.first_words --levels low,medium --project YOUR_PROJECT_ID --first 5 --out results/first-words-1.json
    python -m measure.first_words --levels low,medium --project YOUR_PROJECT_ID --skip 5 --out results/first-words-2.json
    python -m measure.level_rule results/first-words-1.json results/first-words-2.json

Read the first 5 by hand before the other 35: each row says its level, its finish says STOP, its first 200 characters are
an answer and no thought, low thinks in fewer tokens than medium on the same question, the token counts came, and the long
answers are marked right. Which level goes into the new version is measure/level_rule.py's to say, by a rule committed before any call:
this script makes no paid call while the rule, the questions or the script itself differ from the last commit.

IT SPENDS MONEY: 40 calls. At Gemini Hydrogen's $1.50 and $7.50 per million tokens they can't pass $3, because each one
stops at 8,448 tokens; the first 5 can't pass $0.35. --dry-run makes no call: it runs the same code on a stand-in that
answers at known times. It stops after 3 failed calls in a row, and exits 1. It opens --out before the first call and
writes it again after each one, so a stopped run keeps what it paid for. It refuses to overwrite --out. A stopped run is
continued once, from the call after its last row, and its failed calls stay failed: the last line says with which --skip.
"""
import argparse
import datetime
import hashlib
import json
import math
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

from measure.right_answer import right

ROOT = Path(__file__).resolve().parent.parent
MODEL = "gemini-4-hydrogen"
MAX_TOKENS, ALLOWANCE, TIMEOUT_S, LONG_ABOVE = 256, 8192, 90, 2000
LEVELS = ("low", "medium", "high")
FAILURES = 3  # this many in a row and the run stops
QUESTIONS_EACH = 10
RULE = "measure/level_rule.py"
COMMITTED = (RULE, "measure/first_words.py", "measure/right_answer.py", "evals/cases.jsonl", "bench/prompts.jsonl", "bar.json")


def questions(cases, prompts, each=QUESTIONS_EACH):
    """The long test questions and the first short prompts, in turns, a long one first."""
    is_long = lambda text: math.ceil(len(text) / 4) > LONG_ABOVE
    long = [{"kind": "long", "prompt": c["prompt"], "case": c} for c in cases if is_long(c["prompt"])][:each]
    short = [{"kind": "short", "prompt": p, "case": None} for p in prompts if not is_long(p)][:each]
    return [q for pair in zip(long, short) for q in pair]


def calls(picked, levels):
    """Every question at every level, the levels in turns."""
    return [{"question": n, "level": level, **q} for n, q in enumerate(picked) for level in levels]


def time_one(stream_call, prompt, level, case=None, clock=time.perf_counter):
    """One streamed call: when its first answer text came, when it ended, what it counted, and whether it is right."""
    started = clock()
    row = {"first_text_ms": None, "total_ms": None, "pieces": 0, "thought_pieces": 0, "answer_chars": 0}
    usage = finish = None
    said = []
    try:
        for chunk in stream_call(prompt, level):
            candidates = getattr(chunk, "candidates", None) or []
            if candidates:
                finish = getattr(candidates[0], "finish_reason", None) or finish
                for part in getattr(getattr(candidates[0], "content", None), "parts", None) or []:
                    text = getattr(part, "text", None)
                    if text and getattr(part, "thought", False):
                        row["thought_pieces"] += 1
                    elif text:
                        if row["first_text_ms"] is None:
                            row["first_text_ms"] = round((clock() - started) * 1000)
                        row["pieces"] += 1
                        said.append(text)
            usage = getattr(chunk, "usage_metadata", None) or usage
    except Exception as exc:  # a failed call is a row, never a stopped measurement
        row["error"] = f"{type(exc).__name__} {getattr(exc, 'code', '')}".strip()
    row["total_ms"] = round((clock() - started) * 1000)
    row["finish"] = str(finish) if finish is not None else None
    for name, key in (("thoughts", "thoughts_token_count"), ("answer_tokens", "candidates_token_count"),
                      ("input", "prompt_token_count"), ("input_cached", "cached_content_token_count")):
        row[name] = getattr(usage, key, None) if usage is not None else None
    answer = "".join(said)
    row.update(answer_chars=len(answer), words=len(answer.split()), answer_start=answer[:200], answer=answer)
    if case is not None:  # the whole answer is kept above, so a mark can be checked by hand
        row.update(expected=case["must_contain"], right=right(case, answer) if answered(row) else None)
    return row


def answered(row):
    return row["first_text_ms"] is not None and "error" not in row


def summary(rows):
    out = {}
    for level in dict.fromkeys(r["level"] for r in rows):
        mine = [r for r in rows if r["level"] == level]
        good = [r for r in mine if answered(r)]
        middle = lambda key: round(statistics.median(r[key] for r in good)) if good and all(r[key] is not None for r in good) else None
        out[level] = {"asked": len(mine), "answered": len(good), "median_first_text_ms": middle("first_text_ms"),
                      "median_thinking_tokens": middle("thoughts"), "median_words": middle("words"),
                      "test_answers": sum(r.get("right") is not None for r in good),
                      "test_answers_right": sum(bool(r.get("right")) for r in good)}
    return out


def stand_in(prompt, level):
    """Known answers, no model call: a thought, then text after 20 ms at low and 40 ms at medium."""
    from types import SimpleNamespace as N
    part = lambda text, thought: N(candidates=[N(content=N(parts=[N(text=text, thought=thought)]), finish_reason=None)],
                                   usage_metadata=None)
    yield part("thinking", True)
    time.sleep(0.02 if level == "low" else 0.04)
    yield part("first words ", False)
    last = part("and the rest", False)
    last.candidates[0].finish_reason = "STOP"
    last.usage_metadata = N(thoughts_token_count=100 if level == "low" else 200, candidates_token_count=20, prompt_token_count=10)
    yield last


def not_committed(root=ROOT, paths=COMMITTED):
    """The files a paid call rests on that differ from the last commit, or that no commit holds."""
    git = lambda *args: subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout
    tracked = set(git("ls-tree", "-r", "--name-only", "--full-tree", "HEAD").splitlines())
    changed = {line[3:] for line in git("status", "--porcelain", "--", *paths).splitlines()}
    return [p for p in paths if p not in tracked or p in changed]


def gemini(project, location, model):
    """(the call that streams an answer at a level, the library's version)."""
    import google.genai as package
    from google import genai
    from google.genai import types

    client = genai.Client(vertexai=True, project=project, location=location,
                          http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))

    def stream_call(prompt, level):
        return client.models.generate_content_stream(model=model, contents=prompt, config=types.GenerateContentConfig(
            max_output_tokens=MAX_TOKENS + ALLOWANCE, thinking_config=types.ThinkingConfig(thinking_level=level),
            http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000)))

    return stream_call, package.__version__


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--levels", required=True, help="the thinking levels, asked in this order: low,medium")
    p.add_argument("--project")
    p.add_argument("--location", default="global")
    p.add_argument("--model", default=MODEL)
    p.add_argument("--out", required=True)
    p.add_argument("--first", type=int, metavar="N", help="make only the first N of the calls")
    p.add_argument("--skip", type=int, default=0, metavar="N", help="leave out the first N, the ones an earlier run made")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    levels = a.levels.split(",")
    if len(set(levels)) != len(levels) or any(level not in LEVELS for level in levels):
        p.error(f"--levels takes {', '.join(LEVELS)}, each once, with a comma and no space between: {a.levels!r}")
    if (a.first is not None and a.first < 1) or a.skip < 0:
        p.error("--first takes 1 or more, and --skip 0 or more")
    out = Path(a.out)
    if out.exists():
        sys.exit(f"{out} exists; measurements are never overwritten, pick a new --out")
    read = lambda name: [json.loads(line) for line in (ROOT / name).read_text().splitlines() if line.strip()]
    planned = calls(questions(read("evals/cases.jsonl"), [r["prompt"] for r in read("bench/prompts.jsonl")]), levels)
    picked = list(enumerate(planned))[a.skip:][:a.first]
    if not picked:
        p.error("no call is left to make")
    if a.dry_run:
        stream_call, route, version = stand_in, "a stand-in, no model call", None
    else:
        if not a.project:
            p.error("--project is required")
        loose = not_committed()
        if loose:
            sys.exit(f"no call was made: commit first, so the rule is older than its numbers: {', '.join(loose)}")
        stream_call, version = gemini(a.project, a.location, a.model)
        route = f"Gemini Enterprise Agent Platform, location {a.location}"
    sha = lambda name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
    rows, stopped = [], None
    log = {"time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "python": platform.python_version(), "google_genai": version, "route": route, "model": a.model,
           "max_tokens": MAX_TOKENS, "thinking_allowance": ALLOWANCE, "levels": levels, "timeout_s": TIMEOUT_S,
           "one_call_at_a_time": True, "dry_run": a.dry_run, "calls_planned": len(planned),
           "sha256": {name: sha(name) for name in COMMITTED}}

    def save():
        out.write_text(json.dumps({"log": {**log, "asked_for": len(picked), "stopped": stopped},
                                   "summary": summary(rows), "rows": rows}, indent=1, ensure_ascii=False) + "\n")

    try:
        save()  # before the first call: a name that can't be written costs nothing
    except OSError as exc:
        sys.exit(f"can't write the result, so no call was made: {exc}")
    for index, one in picked:
        rows.append({"index": index, "question": one["question"], "kind": one["kind"], "level": one["level"],
                     "prompt": one["prompt"][:60], **time_one(stream_call, one["prompt"], one["level"], one["case"])})
        if len(rows) >= FAILURES and not any(map(answered, rows[-FAILURES:])):
            stopped = f"{FAILURES} calls in a row gave no good answer"
        save()
        print(json.dumps({k: v for k, v in rows[-1].items() if k != "answer"}, ensure_ascii=False), flush=True)
        if stopped:
            break
    print(json.dumps(summary(rows)))
    if stopped:
        after, left = a.skip + len(rows), len(picked) - len(rows)
        more = f"--skip {after}" + (f" --first {left}" if a.first and left else "")
        sys.exit(f"stopped after {len(rows)} of {len(picked)} calls: {stopped}. What came back is in {out}. "
                 + (f"A run is continued once: {more} and a new --out, and the failed calls stay failed" if after < len(planned)
                    else "No call is left to make"))


if __name__ == "__main__":
    main()
