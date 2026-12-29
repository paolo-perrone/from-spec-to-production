"""Look up, in the other run, the question of each request whose 2 calls both ran out of time.

python field-test/other_run.py

The benchmark sends the same questions every run. questions.jsonl holds the question each request
id carried, for the 3 runs. The first lines look each request of all 3 runs up in both other runs. The rest
compares runs 2 and 3 with each other, the count pass-marks.txt was written on. A question that got an answer inside the limit in one run and none in the other did not need a longer limit.
"""
import json
import pathlib
import statistics
import sys

HERE = pathlib.Path(__file__).parent


def main():
    key = {k["request_id"]: k for k in map(json.loads, open(HERE / "key.jsonl", encoding="utf-8"))}
    lines = {r["request_id"]: r for r in map(json.loads, open(HERE / "lines.jsonl", encoding="utf-8"))}
    asked = [json.loads(x) for x in open(HERE / "questions.jsonl", encoding="utf-8")]
    by = {}
    for q in asked:
        by.setdefault((q["run"], q["prompt"]), q["request_id"])
    out = []
    for q in asked:
        k = key.get(q["request_id"])
        if k and k["class"] == "both ran out of time" and q["run"] in (2, 3):
            other = lines[by[(5 - q["run"], q["prompt"])]]
            out.append((q, k, other))
    answered = [(q, k, o) for q, k, o in out if o["status"] == 200 and not o["errors"]]
    secs = sorted(o["latency_ms"] / 1000 for _, _, o in answered)
    every, clean = [k for k in key.values() if k["class"] == "both ran out of time"], []
    asked_as = {q["request_id"]: q["prompt"] for q in asked}
    for k in every:
        others = [lines[by[(run, asked_as[k["request_id"]])]] for run in (1, 2, 3) if run != k["run"]]
        clean.append([o["latency_ms"] / 1000 for o in others if o["status"] == 200 and not o["errors"]])
    whole = [f"all 3 runs: {len(every)} requests whose 2 calls both ran out of time",
             f"  the same question answered with no failed call in at least 1 of the 2 other runs: {sum(1 for c in clean if c)}",
             f"  in both other runs: {sum(1 for c in clean if len(c) == 2)}",
             f"  middle time of those {sum(map(len, clean))} answers: {statistics.median(s for c in clean for s in c):.1f} seconds; the slowest: {max(s for c in clean for s in c):.1f}", ""]
    said = whole + [
        f"requests whose 2 calls both ran out of time, runs 2 and 3: {len(out)}",
        f"  the same question answered in the other run, with no failed call: {len(answered)}",
        f"    middle time of those answers: {statistics.median(secs):.1f} seconds; under 45 seconds: {sum(1 for s in secs if s < 45)}",
        f"  answered in the other run after a failed call: {sum(1 for _, _, o in out if o['status'] == 200 and o['errors'])}",
        f"  no answer in either run: {sum(1 for _, _, o in out if o['status'] != 200)}",
        "",
        "one of them:",
    ]
    q, k, o = min(answered, key=lambda x: len(x[0]["prompt"]))
    said += [f"  {q['prompt']!r}", f"  run {q['run']}: no answer after {k['seconds']} seconds; run {5 - q['run']}: answered in {o['latency_ms'] / 1000:.1f} seconds"]
    print("\n".join(said))
    return said


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("this reads our 661 lines and no other file: for a log of yours, see docs/debug-from-logs.md, step 5")
    (HERE / "other-run.txt").write_text("\n".join(main()) + "\n", encoding="utf-8")
