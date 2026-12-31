"""A gateway log, or a benchmark's result file, as the file ready.py reads: one line per request.

    python -m measure.waits GATEWAY.log [MORE.log ...] > waits.jsonl
    python -m measure.waits results/new.json > waits.jsonl

{"first_s": seconds} for an answer, {"first_s": null} for a request that got none. The seconds are the wait for the
first words when the line holds it (first_token_ms, a streamed answer) and the wait for the whole answer when it does
not, because a caller that gets the answer whole reads its first word when the last one arrives.

A log holds the gateway's own clock, which starts once a request reaches the code. A result file holds the caller's
(first_wall_ms, or wall_ms when the answer came whole), a new instance's start included: that is the clock the bar is
read on. From a result file only the prompts count, never the eval cases. A line that is no request line is skipped. A
result file with an answer from the service's cache is refused: a cached answer is an earlier run's, and it looks fast.
"""
import json
import sys


def wait(entry):
    """One request line's wait in seconds, or None when the person got no answer."""
    if entry.get("status") != 200 or entry.get("interrupted"):
        return None
    first = entry.get("first_token_ms")
    return round((entry["latency_ms"] if first is None else first) / 1000.0, 3)


def waits(lines):
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "request_id" in entry and "status" in entry:
            yield {"first_s": wait(entry)}


def result_waits(result):
    """The prompts of one result file, on the clock of the machine that asked."""
    for row in result["rows"]:
        if row["kind"] == "prompt":
            first = row.get("first_wall_ms")
            lost = row["status"] != 200 or row.get("error")
            yield {"first_s": None if lost else round((row["wall_ms"] if first is None else first) / 1000.0, 3)}


def read(path):
    text = open(path).read()
    try:
        whole = json.loads(text)
    except ValueError:
        whole = None
    if isinstance(whole, dict) and "rows" in whole:
        if any(row.get("cached") for row in whole["rows"]):
            sys.exit(f"{path} holds answers that came from the service's cache, so its waits are partly an earlier run's")
        return result_waits(whole)
    return waits(text.splitlines())


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        sys.exit("usage: python -m measure.waits GATEWAY.log|RESULT.json [MORE ...] > waits.jsonl")
    for path in argv:
        for one in read(path):
            print(json.dumps(one))


if __name__ == "__main__":
    main()
