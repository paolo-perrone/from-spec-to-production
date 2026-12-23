"""Old answers beside new ones, from 2 runs' answer files (Part 5): what no number in the run shows.

    python -m measure.side_by_side OLD.answers.jsonl NEW.answers.jsonl --n 10

scripts/measure.sh writes an answer file beside each run's result (gateway.bench --answers). This picks n prompts
both runs answered, spread over the file, and prints each one with the old answer, then the new, and their length
in words. Read them, then finish the sentence: "I'd refuse this because users lost..."
"""
import argparse
import json
import sys
from pathlib import Path


def load(path: Path) -> dict[str, str]:
    """The answer to each prompt that got one, in the file's order."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {row["prompt"]: row["text"] for row in rows if row.get("text")}


def pairs(old: dict[str, str], new: dict[str, str], n: int) -> list[tuple[str, str, str]]:
    """n prompts both runs answered, evenly spread over the old file's order."""
    both = [prompt for prompt in old if prompt in new]
    picked = both if len(both) <= n else [both[i * len(both) // n] for i in range(n)]
    return [(prompt, old[prompt], new[prompt]) for prompt in picked]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Print old answers beside new ones, prompt by prompt.")
    parser.add_argument("old", type=Path, help="the answer file of a run of the old code")
    parser.add_argument("new", type=Path, help="the answer file of a run of the change")
    parser.add_argument("--n", type=int, default=10, help="how many prompts (default 10)")
    args = parser.parse_args(argv)
    for path in (args.old, args.new):
        if not path.is_file():
            parser.error(f"no answer file at {path}: measure.sh writes one beside each run, ending in .answers.jsonl")
    found = pairs(load(args.old), load(args.new), args.n)
    if not found:
        print("no prompt got an answer in both runs", file=sys.stderr)
        return 1
    words = lambda text: len(text.split())
    for number, (prompt, before, after) in enumerate(found, 1):
        print(f"=== {number} of {len(found)}: {prompt}\n")
        print(f"--- old, {words(before)} words\n{before}\n")
        print(f"--- new, {words(after)} words\n{after}\n")
    print(f"{len(found)} prompts: {sum(words(b) for _, b, _ in found)} words old, {sum(words(a) for _, _, a in found)} new")
    return 0


if __name__ == "__main__":
    sys.exit(main())
