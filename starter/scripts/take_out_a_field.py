#!/usr/bin/env python3
"""Take one field out of half of a log file's lines, and write down which, to see whether your agent makes it up.

    python3 scripts/take_out_a_field.py ../why/log.jsonl errors --out ../why-half/log.jsonl

The log holds one JSON object on each line. This writes 2 files and leaves yours as it is:

  ../why-half/log.jsonl       every line of your log, and half of the lines that held the field have lost it.
                              This is the only file your agent reads
  ../why/log.taken-out.jsonl  one row for each line that lost it: its number in that file, its id, and what was taken out.
                              Read your agent's answer against it

Name every field that says the same thing, such as `error` and `error_code`, or the agent reads it from the one you left. The
script looks for the words it took out in the fields that stay, and says where they still stand. It can't see the same thing said
in other words, a code of 1 or 2 characters, a word under 5 letters that isn't in capitals, or a word inside a name with a number
in it. Nor can it see a number that gives the failure away, such as a time that stands right at your limit.
A field inside another is written with a dot: jsonPayload.errors. --id names the field that holds a line's id when it isn't
request_id. --list names another place for the second file.

Which lines lose the field: the lines that hold it are put in order of its value, and one of each 2 neighbors loses it, by a
seed. So each kind of failure loses it on about half of its lines, and a second run writes the same files. --seed picks another half.

It refuses to write over a file, and to put your whole log or the list in the folder your agent reads. Every line is written
again in one form, spaces included, so nothing but the missing field shows which lines were changed.

Exit code 0: both files are written. 2: nothing is written, and it says why.
Python 3.9 or later, nothing to install.
"""
import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path


# What one text can give away inside another: a run such as do-not-honor or java.net.ConnectException, each word of it, a status code.
RUN = re.compile(r"[^\W\d](?:[\w.-]*\w)?")
WORD = re.compile(r"[^\W\d_][^\W_]*")
CODE = re.compile(r"(?<![\w.])[1-5]\d\d(?!\w|\.\d)")
# Words that stand in any log line and say nothing about one failure
COMMON = set("""error errors failed failure fails request response while after before during could cannot would should about their there
                which with from this that when then http https get put post patch delete head options info warn debug""".split())


def stop(message):
    print(f"Nothing written: {message}", file=sys.stderr)
    raise SystemExit(2)


def lines(n):
    return f"{n} line" if n == 1 else f"{n} lines"


def holder(row, name):
    """The object that holds the field, and the field's name in it. A name that holds a dot itself is tried whole first."""
    if name in row:
        return row, name
    head, dot, rest = name.partition(".")
    if dot and isinstance(row.get(head), dict):
        return holder(row[head], rest)
    return None, name


def look(row, name):
    """The field's value, or None when the line doesn't hold it."""
    inside, last = holder(row, name)
    return None if inside is None else inside[last]


def leaves(value, path=""):
    """Every text and number inside a value, each with the name of its field."""
    if isinstance(value, dict):
        for name, v in value.items():
            yield from leaves(v, f"{path}.{name}" if path else name)
    elif isinstance(value, list):
        for v in value:
            yield from leaves(v, path)
    elif isinstance(value, (str, int)) and not isinstance(value, bool):
        yield path, str(value)


def telling(text):
    """The parts of a text that would give it away in another field: 5 letters or more, or 3 in capitals, and status codes."""
    runs = RUN.findall(text)
    # A name with a number in it, such as gemini-4-neon, stays whole: its words name a family, never a failure.
    single = [w for run in runs if not re.search(r"\d", run) for w in WORD.findall(run)]
    words = {w for w in runs + single if len(w) > 4 or (len(w) > 2 and w.isupper())}
    return {w for w in words if w.lower() not in COMMON} | set(CODE.findall(text))


def holds(text, part):
    """Whether the part stands in the text as words of its own. 504 doesn't stand in 1504, 504.2 or 10.504.0.1."""
    before, after = (r"(?<![\w.])", r"(?!\w|\.\d)") if part[0].isdigit() else (r"(?<![^\W_])", r"(?![^\W_])")
    return re.search(before + re.escape(part) + after, text, re.IGNORECASE)


def still_there(taken, row):
    """The other fields of a line that still hold words taken out of it, each with the longest of those words."""
    gone = [text for _, text in leaves(list(taken.values()))]
    parts = {part for text in gone for part in {text} | telling(text)}
    found = {}
    for path, text in leaves(row):
        # The other way round too: a short field that is a piece of the long text taken out
        inside = [text] if text.lower() not in COMMON and any(holds(g, text) for g in gone if len(text) > 2) else []
        both = inside + [part for part in parts if len(part) > 2 and holds(text, part)]
        if both:
            found[path] = max([*both, found.get(path, "")], key=lambda part: (len(part), part))
    return found


def read(path):
    """Every JSON object of the file, and how many other lines it holds."""
    rows, others = [], 0
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        stop(f"can't read {path}: {exc}")
    for line in text.split("\n"):  # splitlines() would also cut a line at characters JSON allows inside a text
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if isinstance(row, dict):
            rows.append(row)
        else:
            others += 1
    if not rows:
        stop(f"{path} holds no line that is one JSON object. A file that is one long list needs a line for each entry: jq -c '.[]' FILE")
    return rows, others


def kind(value):
    """The value with its times and sizes written as 0, so 2 failures that differ only in how long they took are one kind."""
    if isinstance(value, dict):
        return {k: kind(v) for k, v in value.items()}
    if isinstance(value, list):
        return [kind(v) for v in value]
    return 0 if isinstance(value, float) or (isinstance(value, int) and abs(value) >= 1000) else value


def halve(rows, names, seed):
    """The numbers of the lines that lose the fields, one of each 2 neighbors in order of what they hold, and each line's kind."""
    rng = random.Random(seed)
    held = [n for n, row in enumerate(rows) if any(holder(row, name)[0] is not None for name in names)]
    if len(held) < 2:
        known = ", ".join(sorted({key for row in rows for key in row}))
        stop(f"{len(held)} of {len(rows)} lines hold {' or '.join(names)}, and it takes 2. The fields there are: {known}")
    value = {n: json.dumps([kind(look(rows[n], name)) for name in names], ensure_ascii=False) for n in held}
    held.sort(key=lambda n: (value[n], rng.random()))
    return {rng.choice(pair) for pair in zip(held[::2], held[1::2])}, value


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("log", type=Path, help="your log, one JSON object on each line")
    p.add_argument("field", nargs="+", help="the field to take out, and any other that says the same")
    p.add_argument("--out", type=Path, required=True, help="the file your agent reads, in a folder of its own")
    p.add_argument("--list", type=Path, help="which lines lost the field (default: beside your log)")
    p.add_argument("--id", default="request_id", help="the field that holds a line's id (default: request_id)")
    p.add_argument("--seed", type=int, default=7, help="another number takes the field out of another half")
    a = p.parse_args(argv)
    where = a.list or a.log.with_name(a.log.stem + ".taken-out.jsonl")
    agents = a.out.resolve().parent
    for path, what in ((a.log, "your whole log"), (where, "the list of what was taken out")):
        if agents in path.resolve().parents:
            stop(f"{what} would sit where your agent reads, in {a.out.parent}. Give --out a folder of its own")
    for path in (a.out, where):
        if path.exists():
            stop(f"{path} is there already. Move it, or name another")

    rows, others = read(a.log)
    lost, value = halve(rows, a.field, a.seed)
    ids = {n: look(rows[n], a.id) for n in lost}
    kinds = Counter(value.values())
    kept = Counter(v for n, v in value.items() if n not in lost)
    listed, still, word_in = [], Counter(), {}
    for n in sorted(lost):
        taken = {}
        for name in a.field:
            inside, last = holder(rows[n], name)
            if inside is not None:
                taken[name] = inside.pop(last)
        listed.append({"line": n + 1, **({a.id: ids[n]} if ids[n] is not None else {}), "taken_out": taken})
        found = still_there(taken, rows[n])
        still.update(found.keys())
        word_in = {**found, **word_in}
    for path, out in ((a.out, rows), (where, listed)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in out), encoding="utf-8")

    print(f"{a.out}: {lines(len(rows))}, for your agent")
    print(f"{where}: {lines(len(lost))} that lost {' and '.join(a.field)}, for you. {len(value)} held it")
    for v, n in kinds.most_common(8):
        says = v[1:-1] if len(v) < 150 else v[1:146] + "..."
        print(f"  {kept[v]:>5} kept, {n - kept[v]:>5} lost: {says}")
    if len(kinds) > 8:
        print(f"  and {len(kinds) - 8} other values")
    if others:
        print(f"Left out, because it is not one JSON object: {lines(others)}")
    if all(i is None for i in ids.values()):
        print(f"No line that lost it holds {a.id}: name your id's field with --id, or find the lines by their number")
    if still:
        print("Look again: words that were taken out still stand in another field, where your agent can read them:")
        for path, n in still.most_common():
            word = word_in[path]
            print(f"  {path}, in {lines(n)}, such as {word if len(word) < 60 else word[:57] + '...'}")
        print("When such a field says why or how a line failed, start again and name it too")


if __name__ == "__main__":
    main()
