"""Which thinking level goes into the new version, low or medium? A rule in 3 parts, written before any call.

    python -m measure.level_rule results/first-words-1.json results/first-words-2.json

It reads the 40 calls of measure/first_words.py, 20 questions at low and at medium. Low only when all 3 hold:

1. The service's owner said yes to shorter answers, after hearing what they cost (OWNERS_YES below).
2. At least 9 of the 10 long test questions came back at low, and every one that came back is right.
3. Low started sooner than medium on 15 or more of the 20 questions. A question that lost a call at either level counts
   as not sooner. A coin gives 15 or more of 20 about 2 times in 100.

A run that stopped early is continued once, from the next call, under a new name (first_words.py prints the command), and
all its files are read together. A failed call stays failed, whatever made it fail, an expired sign-in included: it is
never asked again, so the calls are the same 40 and cost no extra money. A run that would need a second continuation gets
no answer. Written on 2026-12-25, before any call: decided after a result was seen, it would be a way to pick.

An answer counts as it came only when Google says it ended by itself: "finish" in its row is STOP. A stream can end with no
error and no such word, and then a cut answer looks like a wrong one. So the rule gives no answer while a row's finish is
anything else, a failed call's included, and nobody has read that row by hand. The reader adds one field to it:

    "read_by_hand": "lost: the answer stops in the middle of step 12"     it counts as a call that didn't come back
    "read_by_hand": "whole: it ends on its last line, nothing is missing"  it counts as it came, its mark included

A failed or empty call can only be lost, and a row whose finish is STOP takes no such field.

Otherwise medium, with the part that failed. The last line is the answer, low or medium, and the exit code is 0 for both.
It refuses, with exit code 2 and no answer, calls it can't judge: some missing or made twice, a stand-in's, another
model's, calls made under another rule or on other questions, a mark that no longer fits its answer, a run stopped twice,
or a row that waits for its reading. Until it says low, the new version runs at medium.

It can't say whether half of all answers start within 10 seconds: half of these questions are long, against 1 in 5 in
the benchmark.
"""
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

from measure import first_words
from measure.right_answer import right

OWNERS_YES = ("2026-12-25, after hearing that answers come out over a quarter shorter and that one known fact came out right "
              "8 times in 22 against 13 in 21")
CAME_BACK, SOONER = 9, 15
LEVELS = ("low", "medium")
READING = re.compile(r"(whole|lost): *\S")


class Refused(Exception):
    pass


def ended(row):
    """Google's own word that the answer is over. Its library writes it as FinishReason.STOP."""
    return str(row["finish"]).split(".")[-1] == "STOP"


def came(row):
    """The call came back whole: no failure, and nobody who read it by hand found it cut."""
    return first_words.answered(row) and not (row.get("read_by_hand") or "").startswith("lost")


def load(paths, root=first_words.ROOT):
    """{(question, level): row}, or Refused."""
    rows, stops, unread = {}, 0, []
    read = lambda name: [json.loads(line) for line in (root / name).read_text().splitlines() if line.strip()]
    planned = first_words.calls(first_words.questions(read("evals/cases.jsonl"), [r["prompt"] for r in read("bench/prompts.jsonl")]), LEVELS)
    for path in paths:
        try:
            data = json.loads(Path(path).read_text())
            log, mine = data["log"], data["rows"]
            if log["dry_run"]:
                raise Refused(f"{path} holds a stand-in's answers, no model's")
            if log["model"] != first_words.MODEL or tuple(log["levels"]) != LEVELS:
                raise Refused(f"{path} asked {log['model']} at {', '.join(log['levels'])}")
            for name in first_words.COMMITTED:
                if log["sha256"][name] != hashlib.sha256((root / name).read_bytes()).hexdigest():
                    raise Refused(f"{name} changed after {path} was made")
            short = log["stopped"] or len(mine) < log["asked_for"]
            stops += bool(short) and not any(row["index"] == len(planned) - 1 for row in mine)
            for row in mine:
                key = row["question"], row["level"]
                if key in rows:
                    raise Refused(f"question {key[0]} at {key[1]} was asked twice")
                plan = planned[row["index"]]
                if (plan["question"], plan["level"], plan["kind"], plan["prompt"][:60]) != (*key, row["kind"], row["prompt"]):
                    raise Refused(f"call {row['index']} is not the one that was planned")
                if row["kind"] == "long" and first_words.answered(row) and right(plan["case"], row["answer"]) != row["right"]:
                    raise Refused(f"the mark of question {key[0]} at {key[1]} doesn't fit its answer")
                said = row.get("read_by_hand")
                if said is None:
                    if not ended(row):
                        unread.append(f"question {key[0]} at {key[1]} ({row['finish']})")
                else:
                    if ended(row):
                        raise Refused(f"question {key[0]} at {key[1]} takes no reading by hand: its finish is STOP")
                    if not READING.match(said):
                        raise Refused(f"the reading of question {key[0]} at {key[1]} has to open with whole: or lost: and say why")
                    if said.startswith("whole") and not first_words.answered(row):
                        raise Refused(f"question {key[0]} at {key[1]} failed, so it can't be read as whole")
                rows[key] = row
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise Refused(f"{path} is no result of measure/first_words.py ({type(exc).__name__}: {exc})")
    if len(rows) != len(planned):
        raise Refused(f"{len(rows)} of the {len(planned)} calls are here")
    if stops > 1:
        raise Refused(f"the run stopped {stops} times before its last call, and a stopped run is continued once")
    if unread:
        raise Refused("read these by hand and write read_by_hand in each, because their finish is not STOP: " + ", ".join(unread))
    return rows


def decide(rows):
    """[(does it hold, the sentence)] for the 3 parts."""
    long = [r for (_, level), r in rows.items() if level == "low" and r["kind"] == "long"]
    back = [r for r in long if came(r)]
    wrong = [r for r in back if r["right"] is not True]
    pairs = [(rows[q, "low"], rows[q, "medium"]) for q in sorted({q for q, _ in rows})]
    sooner = sum(came(a) and came(b) and a["first_text_ms"] < b["first_text_ms"] for a, b in pairs)
    return [
        (bool(OWNERS_YES), f"shorter answers: the owner said yes, {OWNERS_YES}"),
        (len(back) >= CAME_BACK and not wrong,
         f"right answers at low: {len(back)} of the {len(long)} long test questions came back, {len(back) - len(wrong)} of them right"),
        (sooner >= SOONER, f"first words: low started sooner on {sooner} of the {len(pairs)} questions, and it takes {SOONER}"),
    ]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python -m measure.level_rule results/first-words-1.json results/first-words-2.json", file=sys.stderr)
        return 2
    try:
        rows = load(argv)
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    for level in LEVELS:
        good = [r for (_, l), r in rows.items() if l == level and came(r)]
        long = [r for r in good if r["kind"] == "long"]
        counted = [r["thoughts"] for r in good if r["thoughts"] is not None]
        middle = lambda values: f"{statistics.median(values):,.0f}" if values else "none"
        print(f"{level}: {len(good)} answers, typical length {middle([r['words'] for r in good])} words, thinking "
              f"{middle(counted)} tokens, {sum(r['right'] is True for r in long)} of {len(long)} long answers right")
    for (question, level), row in rows.items():
        if row.get("read_by_hand"):
            print(f"read by hand, question {question} at {level}, finish {row['finish']}: {row['read_by_hand']}")
    parts = decide(rows)
    for held, sentence in parts:
        print(("HOLDS   " if held else "FAILS   ") + sentence)
    print("low" if all(held for held, _ in parts) else "medium")
    return 0


if __name__ == "__main__":
    sys.exit(main())
