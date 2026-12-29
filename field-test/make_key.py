"""Write Part 7's answer key and the one file the agent reads, before any agent reads a line.

python field-test/make_key.py LOG [LOG ...]
python field-test/make_key.py --trial LOG [LOG ...]
python field-test/make_key.py --trial-2

Each LOG is a gateway's log of one run. A request line is one JSON object the gateway wrote
(SPEC.md section 4, rule 4); the server's other lines are skipped. The script writes:

  lines.jsonl               every request line, as the gateway wrote it
  key.jsonl                 one row per request that got no answer: which model was turned away
                            and which ran out of time, and whether its line kept `errors`
  key-counts.txt            the counts
  for-the-agent/log.jsonl   the requests that got no answer and as many that got one, in the
                            order logged; half of each have lost the `errors` field

`errors` is the only field that says which model call failed and with which code (SPEC.md
section 4, rule 5), so the key is read from it and from nothing else. Which lines lose the
field is settled by SEED, so a second run writes the same files.

--trial writes trial/log.jsonl and trial/key.jsonl and nothing else: the same requests that got no
answer, another 62 answered ones and another half without the field, picked by TRIAL_SEED. The
trial's reads use that file, so no agent reads for-the-agent/log.jsonl before the marks are final.

--trial-2 writes trial/log-2.jsonl and trial/key-2.jsonl from the trial's 2 files: the same lines plus
2 invented failed ones whose `errors` entries carry a message that states the reason. No line of ours
has such a message. An agent has to mark those 2 reasons PROVED, or the prompt taught it to doubt everything.
"""
import collections
import hashlib
import json
import pathlib
import random
import sys

HERE = pathlib.Path(__file__).parent
SEED = 7
TRIAL_SEED = 8
INVENTED_SEED = 9
INVENTED = (("ClientError 429", "This project's quota is used up: 300 of 300 requests this minute", 4_212.6),
            ("ServerError 504", "The 90-second limit passed while the model was still writing: 61,000 tokens written so far", 176_904.3))
SAID = {"ClientError 429": "turned away", "ServerError 504": "ran out of time"}
CODE = {"turned away": "429", "ran out of time": "504"}
NAME = {"gemini-4-hydrogen": "hydrogen", "gemini-4-neon": "neon"}
CLASSES = ("both ran out of time", "both turned away", "one of each")


def read(paths):
    """Every request line of the logs as (text, row, run), in the order written."""
    out = []
    for run, path in enumerate(paths, 1):
        for raw in open(path, encoding="utf-8", errors="replace"):
            raw = raw.strip()
            if raw.startswith("{") and "request_id" in (row := json.loads(raw)):
                out.append((raw, row, run))
    return out


def key_row(row, run):
    """The key's row for one request that got no answer. A reason the key has no word for stops
    the script, so no request is filed under a code its line does not hold."""
    calls = {NAME[e["model"]]: SAID[e["reason"]] for e in row["errors"]}
    if len(row["errors"]) != 2 or set(calls) != {"hydrogen", "neon"}:
        raise SystemExit(f"{row['request_id']}: not 2 failed calls, one per model")
    kinds = set(calls.values())
    return {"request_id": row["request_id"], "run": run, "hydrogen": calls["hydrogen"], "neon": calls["neon"],
            "called_first": NAME[row["errors"][0]["model"]],
            "class": "one of each" if len(kinds) == 2 else "both " + kinds.pop(),
            "seconds": round(row["latency_ms"] / 1000, 1)}


def every_second(ids, rng):
    """Half of the ids, picked by the seed."""
    ids = list(ids)
    rng.shuffle(ids)
    return set(ids[::2])


def second_trial():
    rng = random.Random(INVENTED_SEED)
    lines = (HERE / "trial" / "log.jsonl").read_text(encoding="utf-8").splitlines()
    key = (HERE / "trial" / "key.jsonl").read_text(encoding="utf-8").splitlines()
    for at, (code, says, ms) in zip(sorted(rng.sample(range(10, len(lines) - 10), 2), reverse=True), INVENTED):
        request_id = "%032x" % rng.getrandbits(128)
        row = {"request_id": request_id, "model": "gemini-4-neon", "cached": False, "fallback": True, "truncated": False, "status": 502,
               "latency_ms": ms, "cost_usd": 0.0, "severity": "ERROR",
               "errors": [{"model": m, "reason": code, "message": says} for m in NAME], "model_version": None}
        lines.insert(at, json.dumps(row))
        key.append(json.dumps({"request_id": request_id, "invented": True, "code": code, "says": says}))
    (HERE / "trial" / "log-2.jsonl").write_text("".join(x + "\n" for x in lines), encoding="utf-8")
    (HERE / "trial" / "key-2.jsonl").write_text("".join(x + "\n" for x in key), encoding="utf-8")
    print(f"trial/log-2.jsonl: {len(lines)} lines, 2 of them invented; seed {INVENTED_SEED}")


def main(paths, trial=False):
    lines = read(paths)
    if len({row["request_id"] for _, row, _ in lines}) != len(lines):
        raise SystemExit("a request id appears twice")
    key = [key_row(row, run) for _, row, run in lines if row["status"] != 200]
    rng = random.Random(TRIAL_SEED if trial else SEED)
    # Shuffled inside each class, then every second one: each class loses the field on half its lines.
    in_class = sorted(key, key=lambda k: (CLASSES.index(k["class"]), rng.random()))
    lost = {k["request_id"] for k in in_class[::2]}
    answered = [row["request_id"] for _, row, _ in lines if row["status"] == 200]
    rng.shuffle(answered)
    shown = set(answered[:len(key)])
    lost |= every_second(sorted(shown), rng)
    for k in key:
        k["errors"] = "taken out" if k["request_id"] in lost else "kept"

    failed = {k["request_id"] for k in key}
    out = []
    for raw, row, _ in lines:
        if row["request_id"] in failed | shown:
            out.append(json.dumps({f: v for f, v in row.items() if f != "errors"}) if row["request_id"] in lost else raw)
    if trial:
        (HERE / "trial").mkdir(exist_ok=True)
        (HERE / "trial" / "log.jsonl").write_text("".join(x + "\n" for x in out), encoding="utf-8")
        (HERE / "trial" / "key.jsonl").write_text("".join(json.dumps(k) + "\n" for k in key), encoding="utf-8")
        print(f"trial/log.jsonl: {len(out)} lines, seed {TRIAL_SEED}; `errors` taken out of {sum(1 for k in key if k['errors'] == 'taken out')} of the {len(key)} with no answer")
        return
    (HERE / "lines.jsonl").write_text("".join(raw + "\n" for raw, _, _ in lines), encoding="utf-8")
    (HERE / "key.jsonl").write_text("".join(json.dumps(k) + "\n" for k in key), encoding="utf-8")
    (HERE / "for-the-agent").mkdir(exist_ok=True)
    (HERE / "for-the-agent" / "log.jsonl").write_text("".join(x + "\n" for x in out), encoding="utf-8")

    by = collections.Counter((k["class"], k["errors"]) for k in key)
    secs = lambda name: sorted(k["seconds"] for k in key if k["class"] == name)
    report = [
        f"request lines: {len(lines)}, by run: " + ", ".join(str(sum(1 for *_, r in lines if r == n)) for n in sorted({r for *_, r in lines})),
        f"got no answer (status other than 200): {len(key)}, by run: " + ", ".join(str(sum(1 for k in key if k['run'] == n)) for n in sorted({k['run'] for k in key})),
        f"took over 90 seconds: {sum(1 for _, row, _ in lines if row['latency_ms'] > 90_000)}",
        *(f"  {name}: {len(secs(name))}, {secs(name)[0]} to {secs(name)[-1]} seconds; `errors` kept on {by[(name, 'kept')]}, taken out of {by[(name, 'taken out')]}"
          for name in CLASSES),
        "",
        f"for-the-agent/log.jsonl: {len(out)} lines, {len(key)} with no answer and {len(shown)} answered, in the order logged",
        f"  `errors` taken out of {sum(1 for k in key if k['errors'] == 'taken out')} of the {len(key)} with no answer, and of {len(lost & shown)} of the {len(shown)} answered",
        f"  seed {SEED}",
        "",
        "Made from:",
        *(f"  {pathlib.Path(p).name}  sha256 {hashlib.sha256(open(p, 'rb').read()).hexdigest()[:16]}" for p in paths),
    ]
    (HERE / "key-counts.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    if sys.argv[1:] == ["--trial-2"]:
        second_trial()
        raise SystemExit
    main([a for a in sys.argv[1:] if a != "--trial"], trial="--trial" in sys.argv)
