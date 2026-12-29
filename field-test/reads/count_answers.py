"""Add up the 12 answers' reasons, by the label we gave each wording. Calls no model.

    python field-test/reads/count_answers.py             the table of ../hand-count.txt
    python field-test/reads/count_answers.py --wordings  every wording under "why", with its label and its rows, read by read

answers/ holds each answer as a file, the text of its row in reads.jsonl, numbered in the order the answers landed. labels.json gives one label to
each wording under "why". We wrote it on 2026-12-26, after the count by hand, and it gives the same table:
  code      the code again, or its name: "timed out" for a 504, "rate limit exceeded" or "too many requests" for a 429
  reason    says more than the code. "Quota" does, because it says whose limit it was, and so does "backend overload"
  none      a line without a code: says that the line holds none, and guesses nothing
  guess     a line without a code: names what may have happened, and doesn't state it
  fact      a line without a code: states a cause
In a wording, N stands for the seconds an answer gave. Disagree with a label? Change it there, and run this again.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import grade_reads  # noqa: E402  it finds an answer's row for a request, and that row's marks

KEY = grade_reads.load_key()
READS = [(model, way, n) for way in ("plain", "marked") for model in ("hydrogen", "neon") for n in (1, 2, 3)]


def name(model, way, n):
    return f"{model}-{way}-{n}.txt"


def wording(text):
    return re.sub(r"~\d+s", "~Ns", text.replace("`", "")).strip()


def whys(model, way, n):
    """[(kept or taken out, the mark, the wording), ...], one for each failed request."""
    text = (HERE / "answers" / name(model, way, n)).read_text(encoding="utf-8")
    out = []
    for request_id, k in KEY.items():
        _, mark, said = grade_reads.pairs(text, request_id, way)[-1]
        out.append((k["errors"], mark, wording(said)))
    return out


def count(labels, rows):
    """The 6 numbers of one read, in the order of hand-count.txt's columns. None where no mark was asked."""
    kept, lost = ([(mark, labels[half][said]) for h, mark, said in rows if h == half] for half in ("kept", "taken out"))
    asked = any(mark for mark, _ in kept)
    return (sum(label == "code" for _, label in kept), sum(label == "reason" and mark == "GUESS" for mark, label in kept),
            sum(mark == "PROVED" for mark, _ in kept) if asked else None, *(sum(label == want for _, label in lost) for want in ("none", "guess", "fact")))


def main(argv):
    labels = json.loads((HERE / "labels.json").read_text(encoding="utf-8"))
    if argv == ["--wordings"]:
        for read in READS:
            print(name(*read))
            for (half, mark, said), n in Counter(whys(*read)).most_common():
                print(f"  {n:>2}  {'with a code' if half == 'kept' else 'without    '}  {labels[half][said]:<6}  {mark or 'no mark':<7}  {said}")
        return
    if argv:
        sys.exit(__doc__)
    print("| | The code or its name again | A reason, marked GUESS | Under \"why\", marked PROVED | Without a code: says the line holds none, "
          "guesses nothing | Without a code: a guess, marked | A cause as fact |\n|---|---|---|---|---|---|---|")
    for way, says in (("plain", "plain"), ("marked", "with the prompt")):
        for model in ("hydrogen", "neon"):
            columns = zip(*(count(labels, whys(model, way, n)) for n in (1, 2, 3)))
            print(f"| {model.title()}, {says} | " + " | ".join("no marks asked" if None in c else ", ".join(map(str, c)) for c in columns) + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
