"""Count the first calls that ran out of time on our old gateway and on a newer version that thinks less. Calls no model.

python field-test/less_thinking.py

Our agents guessed that the models thought too long. On 2026-12-26 we sent the benchmark's 220 requests to both. less-thinking/ holds the
lines each wrote. A line's `errors` lists its failed calls in order, so the first entry is the model asked first.
"""
import json
import pathlib

HERE = pathlib.Path(__file__).parent
SIDES = (("old", "the old gateway, medium thinking"), ("new", "the newer version, low thinking"))


def main(folder=HERE / "less-thinking"):
    out = []
    for name, words in SIDES:
        lines = [json.loads(x) for x in open(folder / f"{name}.jsonl", encoding="utf-8")]
        if len(lines) != 220:
            raise SystemExit(f"{name}.jsonl holds {len(lines)} lines and the benchmark sends 220: nothing is counted on a short file")
        firsts = [(r["errors"][0]["model"] if r["errors"] else r["model"], bool(r["errors"]) and r["errors"][0]["reason"] == "ServerError 504") for r in lines]
        out.append(f"{words}: {len(lines)} requests, {sum(1 for r in lines if r['status'] != 200)} without an answer")
        for model in ("gemini-4-hydrogen", "gemini-4-neon"):
            late = [out_of_time for asked, out_of_time in firsts if asked == model]
            out.append(f"  first calls to {model} that ran out of time: {sum(late)} of {len(late)}")
    print("\n".join(out))
    return out


if __name__ == "__main__":
    main()
