"""What our other logs say on 2 guesses of the agents. Calls no model.

python field-test/close_guesses.py

1. Is it our own time limit that stops a call, or a limit of Google's? The same failure under 2 settings of ours answers that: results/
   holds a run from when the limit was 20 seconds, and lines.jsonl the 3 runs at 90.
2. Do the questions that ran out of time twice always need more than the limit? benchmark-run/ holds one later run of the same questions,
   which no agent of ours was given. Each of its rows is tied to its question by its place in the benchmark's own files.
"""
import json
import pathlib
import statistics
import sys

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent
PRICE_OUT = {"gemini-4-hydrogen": 7.5, "gemini-4-neon": 15}      # USD per million tokens, the runs' own
DEADLOCK = "3468d88177d0469fa847fdbf6aeb8701"


def rows(path):
    return [json.loads(x) for x in open(path, encoding="utf-8")]


def a_call(lines):
    """How long one call ran, in seconds, in each request whose 2 calls both ended on a 504: half of the request's time."""
    return [r["latency_ms"] / 2000 for r in lines if r["status"] != 200 and [e["reason"] for e in r["errors"]] == ["ServerError 504"] * 2]


def tokens(lines, model):
    """The middle answer's tokens, thinking included, worked out from its cost."""
    return statistics.median(r["cost_usd"] / PRICE_OUT[model] * 1e6 for r in lines if r["status"] == 200 and not r["errors"] and r["model"] == model)


def main():
    lines, later = rows(HERE / "lines.jsonl"), {r["request_id"]: r for r in rows(HERE / "benchmark-run" / "log.jsonl")}
    said = ["requests whose 2 calls both ended on a 504, and how long each call ran:"]
    for limit, some in ((20, rows(ROOT / "results" / "build1-screening-1-log.jsonl")), (90, lines)):
        ran = a_call(some)
        said.append(f"  with our limit at {limit} seconds: {len(ran)} requests, {min(ran):.1f} to {max(ran):.1f} seconds a call, {statistics.median(ran):.1f} in the middle")

    sent = {"prompt": rows(ROOT / "bench" / "prompts.jsonl"), "eval": rows(ROOT / "evals" / "cases.jsonl")}
    bench = json.loads((HERE / "benchmark-run" / "bench.json").read_text(encoding="utf-8"))
    answer_to = {sent[r["kind"]][r["index"]]["prompt"]: later[r["request_id"]] for r in bench["rows"]}
    asked = {q["request_id"]: q["prompt"] for q in rows(HERE / "questions.jsonl")}
    twice = [k["request_id"] for k in rows(HERE / "key.jsonl") if k["class"] == "both ran out of time"]
    got = [answer_to[asked[i]] for i in twice]
    first = [r["latency_ms"] / 1000 for r in got if r["status"] == 200 and not r["errors"]]
    said += ["", f"the {len(twice)} requests that ran out of time twice, {len({asked[i] for i in twice})} questions, asked again on 2026-12-25:",
             f"  answered by the first call: {len(first)}, the middle one in {statistics.median(first):.1f} seconds, the slowest in {max(first):.1f}",
             f"  the deadlock question: {answer_to[asked[DEADLOCK]]['latency_ms'] / 1000:.1f} seconds",
             "  tokens in the middle answer, thinking included, in the 3 runs and in the later one:",
             *(f"    {m}: {tokens(lines, m):,.0f} and {tokens(list(later.values()), m):,.0f}" for m in PRICE_OUT)]
    print("\n".join(said))
    return said


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("this reads our own logs and no other file")
    main()
