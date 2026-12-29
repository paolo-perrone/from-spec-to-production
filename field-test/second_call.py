"""Count how the second model call did after the first one failed, from the log lines. Calls no model.

python field-test/second_call.py

The gateway asks one model, and when that call fails it asks the other. A line's `errors` lists the failed calls in the order they
were made, so its first entry is the model asked first. A request with no entry was answered by the first call. It reads our 661
lines and no other file.
"""
import json
import pathlib
import sys
from collections import Counter

HERE = pathlib.Path(__file__).parent
TIMEOUT, TURNED_AWAY = "ServerError 504", "ClientError 429"


def main(lines_path=HERE / "lines.jsonl"):
    lines = [json.loads(x) for x in open(lines_path, encoding="utf-8")]
    models = sorted({e["model"] for r in lines for e in r["errors"]} | {r["model"] for r in lines})
    asked_first, failed_first, asked_second, failed_second = Counter(), Counter(), Counter(), Counter()
    for r in lines:
        first = r["errors"][0]["model"] if r["errors"] else r["model"]
        asked_first[first] += 1
        if r["errors"]:
            failed_first[first] += 1
            second = r["errors"][1]["model"] if len(r["errors"]) > 1 else r["model"]
            asked_second[second] += 1
            failed_second[second] += r["status"] != 200
    late = Counter(r["errors"][0]["model"] for r in lines if r["errors"] and r["errors"][0]["reason"] == TIMEOUT)
    calls = Counter(e["reason"] for r in lines for e in r["errors"])
    timed_out = [r for r in lines if r["errors"] and r["errors"][0]["reason"] == TIMEOUT]
    lost = Counter(r["errors"][1]["reason"] for r in timed_out if r["status"] != 200)
    said = [
        "model calls that failed, asked first or asked after the other model had failed:",
        *(f"  {m}: {failed_first[m]} of {asked_first[m]} asked first, {failed_second[m]} of {asked_second[m]} asked second" for m in models),
        "",
        f"model calls that ended on a 429: {calls[TURNED_AWAY]}",
        "",
        f"first calls that ran out of time: {len(timed_out)}",
        f"  the other model answered: {len(timed_out) - sum(lost.values())}",
        f"  it didn't: {sum(lost.values())}, of which {lost[TIMEOUT]} ran out of time again and {lost[TURNED_AWAY]} got a 429",
        "  by the model asked first: " + ", ".join(f"{late[m]} {m}" for m in models),
    ]
    print("\n".join(said))
    return said


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("this reads our 661 lines and no other file")
    main()
