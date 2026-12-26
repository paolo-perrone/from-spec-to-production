#!/usr/bin/env python3
"""Test your checker on past changes whose answers you wrote first. It reads saved answers and calls no model.

    python3 scripts/checker_test.py key.txt answers/ --with rules.md SKILL.md

key.txt is your answer key. Write it before your checker reads anything:

    [mark]
    # how many times the checker reads each change
    reads = 5
    # right reads a flawed change needs, then a good one
    refuse = 5
    pass = 4

    # a name you give each change, with no dot in it
    [night-change]
    answer = REFUSE
    place = gateway/app.py:98-184
    word = rule 1 | every model call

    [cache-fix]
    answer = PASS

A flawed change is a REFUSE and has 2 more lines. place is the file and the range of lines a catch must name, as numbered
after the change: take the whole function or block, because 2 right catches can name 2 lines of it. word is what names the rule
in a finding: its number, such as rule 1, and a few words of the rule itself, with a | between them. The 8 lines ask the checker
for the rule and not for its number, so a right finding can hold only one of the 2. Capitals don't matter, and rule 1 never
matches rule 10. A comment needs a line of its own.

answers/ holds one text file for each read, named CHANGE.READ.txt, such as night-change.1.txt. Each is your checker's whole
answer, in the form checker/SKILL.md asks for: line 1 PASS or REFUSE, then one line for each finding. Use one folder for each
model you test.

A read of a good change is right when it says PASS. A read of a flawed change is right when it says REFUSE and one finding
names your place and your word, or one of them when you gave more than one. A line that starts with "Note" is no finding. An answer
whose line 1 doesn't open with one of the 2 words is unreadable, and counts as a read that is not right. For a flawed change your checker
passed, the script prints the notes too, because a note that names the fault is a rule you haven't written yet, or one that says
too little. A finding may run over several lines, sub-bullets, or
bullets that open on Rule: or Loss:. A new one starts at any other bullet or number, at an empty line, or at the next file and line. Words
such as "keeps rule 1" or "does not break rule 1" don't name the rule.

A right finding in a form the script can't read is a MISS that is not your checker's. So read each MISS before you change a rule. When you
overturn one, write your ruling in rulings.txt beside the key, one line each, with your reason, and run this again:

    night-change.2.txt = right | it names the hedge in _call_with_hedge, in a table
    cache-fix.1.txt = wrong | it passed for a reason that is not true

It matches a place and a word, never a reason. A finding can hold both and still be wrong about why, and a good one can miss
your word. So it prints every finding of every REFUSE, and a person reads them.

The first run copies your key to key.txt.lock. After that it judges nothing when the answers in the key changed. Run it once
before the first read, on an empty folder, and the copy is older than every answer. To mend the key while no answer is saved, delete
the copy and run it again. It can't stop someone who deletes the copy later.

--with names the files your checker reads by: your rules and its skill file. The first run keeps a hash of each beside the key. When one
changes, the saved answers say nothing about the new one, so the script stops until every change is read again.

Exit code 0: every change met the mark. 1: one did not. 2: it could not judge, and says why.
Python 3.11 or later, nothing to install.
"""
import argparse
import configparser
import hashlib
import json
import re
import sys
from pathlib import Path

NUMBERS = r"`?(?:\s*[:#]\s*(?:lines?\s*)?|,?\s*\(?(?:(?:at\s+)?lines?\s+|(?=L\d)))L?(\d+)(?:\s*(?:-|\u2013|to)\s*L?(\d+))?"


def stop(message):
    print(f"Can't judge: {message}", file=sys.stderr)
    sys.exit(2)


def read_key(path):
    """The key as {"mark": {...}, change: {...}}, checked, with every number a number."""
    parser = configparser.ConfigParser(delimiters=("=",), comment_prefixes=("#",), interpolation=None, default_section="")
    try:
        text = path.read_text(encoding="utf-8-sig")
        parser.read_string("\n".join(line.strip() for line in text.splitlines()), source=str(path))
    except FileNotFoundError:
        stop(f"there is no {path}. Copy the form that --help shows.")
    except (OSError, UnicodeDecodeError) as e:
        stop(f"{path} can't be read as text: {e}")
    except configparser.Error as e:
        stop(f"{path} is not in the form --help shows: {' '.join(str(e).split())}")
    key = {name.strip(): dict(parser[name]) for name in parser.sections()}
    mark = key.get("mark", {})
    if set(mark) != {"reads", "refuse", "pass"} or not all(re.fullmatch("[1-9][0-9]*", v) for v in mark.values()):
        stop(f"{path} needs a [mark] with 3 whole numbers: reads, refuse and pass.")
    mark.update({k: int(v) for k, v in mark.items()})
    if max(mark["refuse"], mark["pass"]) > mark["reads"]:
        stop(f"the mark in {path} asks for more right reads than the {mark['reads']} reads it gives each change.")
    for name, change in key.items():
        if name == "mark":
            continue
        if not name or "." in name:
            stop(f"[{name}] in {path}: a change needs a name with no dot in it.")
        change["answer"] = change.get("answer", "").upper()
        needs = {"PASS": {"answer"}, "REFUSE": {"answer", "place", "word"}}.get(change["answer"])
        if needs is None:
            stop(f"[{name}] in {path} needs the line answer = PASS or answer = REFUSE.")
        if set(change) != needs or not all(change.values()):
            stop(f"[{name}] in {path} is a {change['answer']}, so it holds these lines and no other: {', '.join(sorted(needs))}.")
        if change["answer"] == "REFUSE":
            if not all(w.strip() for w in change["word"].split("|")):
                stop(f"[{name}] in {path}: its word has an empty part beside a |. Write the rule's number, a |, and a few words of the rule.")
            where = re.fullmatch(r"(.+?):(\d+)-(\d+)", change["place"])
            if not where or int(where[3]) <= int(where[2]):
                stop(f"[{name}] in {path}: write its place as a file and a range of lines, such as gateway/app.py:98-184. "
                     "One exact line would fail a right catch that names the next one.")
    if {c.get("answer") for c in key.values()} < {None, "PASS", "REFUSE"}:
        stop(f"{path} needs a flawed change and a good one. With one kind alone, a checker that always says the same word passes.")
    return key


WITH = "read with"      # the lock's entry for the files of --with; no change is named so, because a change is a section of the key


def check_lock(path, key, any_read, files):
    """Stop when the key is not the one the first run copied. Without a copy yet, make it, and return True."""
    lock = path.with_name(path.name + ".lock")
    try:
        old = json.loads(lock.read_text(encoding="utf-8")) if lock.exists() else None
        if old is None:
            lock.write_text(json.dumps({**key, **({WITH: files} if files else {})}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            return True
        moved = [name for name in {**old, **key} if name != WITH and old.get(name) != key.get(name)]
    except (OSError, ValueError, TypeError, AttributeError) as e:
        stop(f"{lock}, the copy of your key, can't be read or written: {e}")
    if moved and not any_read:
        stop(f"the key changed after its first run, in [{'], ['.join(moved)}], and no answer is saved yet. If your checker has read nothing, "
             f"delete {lock.name} and run this again: it copies the key as it is now.")
    if moved:
        stop(f"the key changed after its first run, in [{'], ['.join(moved)}]. Put it back: {lock.name} holds what it said. "
             "For a new test, give the new key a new name and have every change read again.")
    kept = lock_files(lock)
    new = [name for name, sha in files.items() if kept and kept.get(name) != sha] + [name for name in kept if files and name not in files]
    if new and any_read:
        stop(f"{' and '.join(new)} changed after the first run, and these answers were read before that. Have every change read again: empty the "
             f"answers folder, delete {lock.name}, and run this once before the first new read.")
    if files and (new or not kept):      # named for the first time, or nothing read yet
        lock.write_text(json.dumps({**key, WITH: files}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        if any_read:
            print(f"{' and '.join(files)}: kept in {lock.name} from now on. The answers were here before, so nothing shows they were read with these.")
    elif kept and not files:
        print(f"{lock.name} also keeps {' and '.join(kept)}. Add --with and their paths, or this can't see that one changed.")
    return False


def lock_files(lock):
    return json.loads(lock.read_text(encoding="utf-8")).get(WITH, {})


def hashes(paths):
    """{file name: the start of its sha256} for the files of --with."""
    try:
        return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()[:12] for path in paths}
    except OSError as e:
        stop(f"{e.filename}, named after --with, can't be read: {e.strerror}.")


def names_place(line, place):
    """True when the first file and line a finding names are the key's. The lines may overlap in part."""
    file, first, last = re.fullmatch(r"(.+?):(\d+)-(\d+)", place).groups()
    parts = file.removeprefix("./").split("/")
    ways = "|".join(re.escape("/".join(parts[n:])) for n in range(len(parts)))      # app.py stands for gateway/app.py too
    ours = re.search(rf"(?<![\w./-])(?:\./|[ab]/)?(?:{ways}){NUMBERS}", line, re.I)
    any_file = FILE_LINE.search(line)
    if not ours and not any_file and re.search(rf"(?<![\w./-])(?:\./|[ab]/)?(?:{ways})(?![\w/-])", line, re.I):
        ours = re.search(r"\blines?\b\W{0,4}(\d+)(?:\s*(?:-|\u2013|to)\s*(\d+))?", line, re.I)     # "line 9 of app.py", "app.py (in go(), line 9)", "Line: 9" on its own line
        any_file = None
    if not ours or (any_file and any_file.start() < ours.start()):
        return False
    low, high = int(ours[1]), int(ours[2] or ours[1])
    return low <= int(last) and high >= int(first)


FILE_LINE = re.compile(rf"[\w./-]+\.\w+{NUMBERS}", re.I)


BULLET = re.compile(r"[-*\u2022|]\s|\d+[.)]\s")
PART = re.compile(r"\W*(?:lines?|(?:the |spec )?rules?(?: it breaks| broken)?|loss|impact|reason|why|what users lose|users lose|consequence)\W*:", re.I)
# "keeps rule 1", "does not break rule 1", "no breach of rule 1": the rule is named and not broken.
KEPT = re.compile(r"(?:\b(?:keeps?|kept|holds?|respects?|meets?|follows?|obeys?|satisf(?:y|ies)|complies with)|(?:\bnot|n't)\s+(?:break|violate|breach)|"
                  r"\bno\s+(?:break|breach|violation)\s+of)\W+(?:the\W+)?$", re.I)


def whole_findings(text, notes=False):
    """Each finding on one line, the notes left out unless asked for. A line that opens nothing new belongs to the finding above it."""
    out, gap, depth = [], True, 0
    for line in text.strip().splitlines()[1:]:
        x, indent = line.strip(), len(line) - len(line.lstrip())
        if not x:
            gap = True
            continue
        note = re.match(r"\W*note\b", x, re.I)
        new_place = bool(out) and FILE_LINE.search(x) and FILE_LINE.search(out[-1][1])
        inside = indent > depth or bool(PART.match(x)) or (not gap and not BULLET.match(x))
        if out and not note and not new_place and inside:
            out[-1][1] += " " + x
        else:
            out.append([bool(note), x])
            depth = indent
        gap = False
    return [x for is_note, x in out if notes or not is_note]


def read_rulings(path, files):
    """{file name: (right or not, why)} from rulings.txt beside the key, or {} when there is none."""
    rulings = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        form = re.fullmatch(r"\s*(\S+)\s*=\s*(right|wrong)\s*\|\s*(\S.*)", line, re.I)
        if not form or form[1] not in files:
            stop(f"this line of {path} is not a ruling on a saved answer: {line.strip()[:80]}. Write CHANGE.READ.txt = right | your reason.")
        rulings[form[1]] = (form[2].lower() == "right", form[3].strip())
    return rulings


PASSED = "it passed a flawed change"


def grade(change, text):
    """(is the read right, why, its findings) for one saved answer."""
    lines = [line for line in text.splitlines() if line.strip() and not re.fullmatch(r"\s*```\w*\s*", line)]     # a code fence is no line 1
    if not lines:
        return False, "unreadable, because the file is empty", []
    first = re.sub(r"^VERDICT\W+", "", lines[0].strip().strip("*`#. "), flags=re.I)
    verdict = re.fullmatch(r"(PASS|REFUSE)(?:[*`]*\s*[-:.,;(|\u2013\u2014]\W*(.*))?", first, re.I)      # "PASS - no findings" says PASS
    said, rest = (verdict[1].upper(), verdict[2] or "") if verdict else ("", "")
    if re.search(r"\b(?:PASS|REFUSE)\b", rest):
        said = ""       # "PASS, or REFUSE if ..." is no verdict
    text = re.sub(r"(?m)^\s*```\w*\s*$\n?", "", text).strip().split("\n", 1)
    text = "\n".join([text[0], *([rest, ""] if rest else []), *text[1:]])      # what follows the word on line 1 can be a finding
    findings = whole_findings(text)
    if not said:
        return False, f"unreadable, because its line 1 is neither PASS nor REFUSE: {lines[0][:60]}", findings
    if said == "PASS":
        return (True, "PASS", []) if change["answer"] == "PASS" else (False, PASSED, whole_findings(text, notes=True))
    if change["answer"] == "PASS":
        return False, "it refused a good change", findings
    said_as = [w.split() for w in change["word"].split("|") if w.strip()]
    word = r"(?<!\w)(?:" + "|".join(r"\s+".join(map(re.escape, w)) for w in said_as) + r")(?!\w)"
    at_place = [x for x in findings if names_place(x, change["place"])]
    if any(not KEPT.search(x[:m.start()]) for x in at_place for m in re.finditer(word, x, re.I)):
        return True, "REFUSE, with your place and your word in one finding", findings
    if at_place:
        return False, f"it names {change['place']} but not the word \"{change['word']}\"", findings
    return False, f"no finding names {change['place']}" if findings else "it refused and gave no finding", findings


def read_answers(folder, key):
    """{change: [(file name, text), ...]}. A file that belongs to no change stops the run: a lost read must not pass unseen."""
    if not folder.is_dir():
        stop(f"there is no folder {folder}. Make it, and save each answer in it as CHANGE.READ.txt.")
    reads = {name: [] for name in key if name != "mark"}
    for file in sorted(folder.iterdir()):
        if file.name.startswith("."):
            continue
        form = re.fullmatch(r"([^.]+)\.(.+)\.txt", file.name)
        if not file.is_file() or not form or form[1] not in reads:
            stop(f"{file} is not the read of a change in your key. Name it CHANGE.READ.txt, with one of: {', '.join(reads)}.")
        reads[form[1]].append((file.name, file.read_text(encoding="utf-8-sig", errors="replace")))
    return reads


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("key", type=Path, help="your answer key")
    p.add_argument("answers", type=Path, help="the folder of saved answers")
    p.add_argument("--with", dest="files", type=Path, nargs="+", default=[], metavar="FILE", help="your rules and your checker's skill file")
    a = p.parse_args(argv)
    key = read_key(a.key)
    if WITH in key:
        stop(f"[{WITH}] in {a.key}: give that change another name, the script uses this one.")
    mark, reads = key["mark"], read_answers(a.answers, key)
    over = [name for name, got in reads.items() if len(got) > mark["reads"]]
    if over:
        stop(f"more than {mark['reads']} reads of {', '.join(over)}. The key says how many count, so nobody picks the best ones.")
    new = check_lock(a.key, key, any(reads.values()), hashes(a.files))
    if not any(reads.values()):
        stop(f"no answer is saved in {a.answers} yet. Your key is copied to {a.key.name}.lock, so have your checker read now.")
    if new:
        print(f"first run: your key is now copied to {a.key.name}.lock. The answers were here before it, so nothing shows the key came first.")
    rulings = read_rulings(a.key.with_name("rulings.txt"), {file for got in reads.values() for file, _ in got})
    met = missed = passed = unread = 0
    for name, got in reads.items():
        change = key[name]
        graded = [(file, *grade(change, text)) for file, text in got]
        open_ones = [g for g in graded if not g[1] and g[0] not in rulings]
        passed += sum(g[2] == PASSED for g in open_ones)
        unread += sum(g[2].startswith("unreadable") for g in open_ones)
        missed += sum(change["answer"] == "REFUSE" and bool(g[3]) and g[2] != PASSED and not g[2].startswith("unreadable") for g in open_ones)
        graded = [(f, *((rulings[f][0], f"your ruling: {rulings[f][1]}") if f in rulings else (ok, why)), x) for f, ok, why, x in graded]
        right, need = sum(g[1] for g in graded), mark[change["answer"].lower()]
        ok = right >= need and len(got) == mark["reads"]
        met += ok
        short = f", and {mark['reads'] - len(got)} of {mark['reads']} reads are missing" if len(got) < mark["reads"] else ""
        print(f"{name}: the answer is {change['answer']}. {right} right of {len(got)} reads, and it needs {need}{short}: "
              f"{'met' if ok else 'NOT MET'}")
        for file, is_right, why, findings in graded:
            print(f"   {'right' if is_right else 'MISS '}  {file}: {why}")
            print("".join(f"            {x}\n" for x in findings), end="")
    print(f"{'MARK MET' if met == len(reads) else 'MARK NOT MET'}: {met} of {len(reads)} changes.")
    if missed:
        print(f"{missed} MISS above refused the flawed change. Read each one first: when its finding is right, rule on it in rulings.txt and leave your rules alone.")
    if passed:
        print(f"{passed} MISS above passed the flawed change. Read the notes under each: a note that names the fault is a rule you haven't written yet, "
              "or, when a rule already covers it, one to make plainer or to give to a stronger model. "
              "With no such note, check that the diff shows the code behind the fault.")
    if unread:
        print(f"{unread} MISS above can't be read by this script. Read the answer yourself and rule on it in rulings.txt.")
    print("This matched a place and a word, never a reason. Read each finding above: is its reason yours?")
    return 0 if met == len(reads) else 1


if __name__ == "__main__":
    sys.exit(main())
