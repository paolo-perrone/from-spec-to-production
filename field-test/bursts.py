"""Do the lost requests come one by one or in bursts? Counted from the order of the log lines. Calls no model.

python field-test/bursts.py

The lines stand in the order the gateway wrote them, 5 requests at a time, so neighbours ended close together. When failures
have nothing to do with each other, shuffling a run's lines leaves about as many failed neighbours as the log has.

The last lines ask another thing of the same log: did the answers with more tokens, thinking included, take longer? The tokens
are worked out from each answer's cost, and a call that failed has none.
"""
import json
import pathlib
import random
import statistics
import sys

HERE = pathlib.Path(__file__).parent
SHUFFLES = 10_000
BLOCK = 40
STRETCHES = ((206, 245), (321, 378))          # picked after looking at the blocks, so they are a description and no test
PRICE_OUT = {"gemini-4-hydrogen": 7.5, "gemini-4-neon": 15}      # USD per million tokens, the runs' own


def neighbours(failed):
    return sum(a and b for a, b in zip(failed, failed[1:]))


def main():
    lines = [json.loads(x) for x in open(HERE / "lines.jsonl", encoding="utf-8")]
    run_of = {q["request_id"]: q["run"] for q in map(json.loads, open(HERE / "questions.jsonl", encoding="utf-8"))}
    runs = [run_of[r["request_id"]] for r in lines]
    failed = [r["status"] != 200 for r in lines]
    ended_on = [[e["reason"][-3:] for e in r["errors"]] if f else [] for r, f in zip(lines, failed)]
    inside = [any(a <= n <= b for a, b in STRETCHES) for n in range(1, len(lines) + 1)]

    rng, shuffled = random.Random(7), []
    for _ in range(SHUFFLES):                  # inside each run, so a bad run stays a bad run
        mixed = []
        for run in (1, 2, 3):
            part = [f for f, r in zip(failed, runs) if r == run]
            rng.shuffle(part)
            mixed += part
        shuffled.append(neighbours(mixed))

    twice = [n for n, e in enumerate(ended_on) if e == ["504", "504"]]
    reach = [n + 1 for n, e in enumerate(ended_on) if e == ["429", "429"] and lines[n]["latency_ms"] < 60_000]
    near = [n for n in reach if reach[0] <= n < reach[0] + 14]

    def pace(model, where):
        """Milliseconds a token of the answers that came on the first call, the tokens worked out from the cost."""
        each = [r["latency_ms"] / (r["cost_usd"] / PRICE_OUT[model] * 1e6) for r, i in zip(lines, inside)
                if i == where and r["status"] == 200 and not r["errors"] and r["model"] == model]
        return f"{statistics.median(each):.0f} ms a token on {len(each)} answers"

    def tokens_against_seconds(model):
        """Do an answer's tokens and its time go up together? 1 is always, 0 is not at all. And the short answers that were slow."""
        pairs = [(r["cost_usd"] / PRICE_OUT[model] * 1e6, r["latency_ms"] / 1000) for r in lines
                 if r["status"] == 200 and not r["errors"] and r["model"] == model]
        mean_t, mean_s = (statistics.mean(x) for x in zip(*pairs))
        both = sum((t - mean_t) * (s - mean_s) for t, s in pairs)
        r = both / (sum((t - mean_t) ** 2 for t, _ in pairs) * sum((s - mean_s) ** 2 for _, s in pairs)) ** 0.5
        slow = sum(t < 200 and s > 50 for t, s in pairs)
        return f"{r:.2f} on {len(pairs)} answers; {slow} of under 200 tokens took over 50 seconds"

    said = [
        f"failed requests right after another one: {neighbours(failed)}",
        f"  with each run's lines shuffled {SHUFFLES:,} times: {statistics.mean(shuffled):.1f} on average, {max(shuffled)} at most",
        "",
        f"failed requests in each {BLOCK} lines, in the order logged:",
        "  " + " ".join(str(sum(failed[i:i + BLOCK])) for i in range(0, len(lines), BLOCK)),
        "",
        f"lines {' and '.join(f'{a} to {b}' for a, b in STRETCHES)}, {sum(inside)} of {len(lines)}, hold {sum(f and i for f, i in zip(failed, inside))} of the {sum(failed)} failed requests",
        f"  and {sum(inside[n] for n in twice)} of the {len(twice)} whose 2 calls both ran out of time",
        *(f"  {m}: {pace(m, True)} there, {pace(m, False)} elsewhere" for m in PRICE_OUT),
        "",
        f"of the {len(reach)} requests a third call could reach, {len(near)} stand in lines {near[0]} to {near[-1]}: "
        f"the last {sum(runs[n - 1] == 1 for n in near)} at the end of run 1, the other {sum(runs[n - 1] == 2 for n in near)} at the start of run 2",
        "",
        "tokens against seconds, on the answers that came on the first call (1: they go up together, 0: they don't):",
        *(f"  {m}: {tokens_against_seconds(m)}" for m in PRICE_OUT),
    ]
    print("\n".join(said))
    return said


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("this reads our 661 lines and no other file: for a log of yours, see docs/debug-from-logs.md, step 4")
    main()
