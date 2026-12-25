#!/usr/bin/env python3
"""Make every break your agent listed again, with no agent, and see which ones your tests catch.

    python3 scripts/replay_breaks.py -- npm test                 any command that exits 0 when your tests pass
    python3 scripts/replay_breaks.py --accept -- npm test        mark today's missed breaks as known gaps

Run it from the top folder of your repo. It reads breaks.json there, a list of breaks in this form, where "find" is text
that stands exactly once in the file:

    [{"rule": "A hit calls no model", "file": "service.py", "find": "if prompt in answers:", "replace": "if False:"}]

A break that needs several edits of one file holds them in a list, in place of its own find and replace:

    {"rule": "...", "file": "...", "change": [{"find": "...", "replace": "..."}, {"find": "...", "replace": "..."}]}

One at a time, it makes a break in your file, runs your tests, and puts the file back, on Ctrl-C too. It starts only when
the files it will change have no uncommitted edits, so if it is killed, `git checkout -- <file>` puts one back. Tests that
fail have caught the break, and so has a run it stops because the break made it hang.

A break that only stops the code from loading fails every test and proves nothing. It names one in a Python file, and
can't tell in another language: read the replacements yourself.

Exit code 0: every break is caught, or is a known gap. 1: a break that is no known gap was missed. 2: it could not judge,
and says why, or a break is out of date. So in CI it goes red when a pull request drops the test for a rule.
Python 3.9 or later, nothing to install. On Windows, run it in WSL.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

_last_stamp = 0


def stop(message):
    print(f"Can't judge: {message}", file=sys.stderr)
    sys.exit(2)


def edits_of(b):
    """The edits of one break: its list, or its own find and replace."""
    return b["change"] if isinstance(b.get("change"), list) else [{"find": b.get("find"), "replace": b.get("replace")}]


def write(path, data):
    """Write the file with a date newer than the last one given, so a tool that builds by date (make, cargo) and Python's
    own cache both see every change, the one that puts the file back included."""
    global _last_stamp
    path.write_bytes(data)
    _last_stamp = max(int(time.time()) + 1, _last_stamp + 1)  # later than anything built so far
    os.utime(path, (_last_stamp, _last_stamp))


def read_breaks(path):
    try:
        breaks = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        stop(f"there is no {path} in this folder. Ask your agent for it, or copy the form at the top of this script.")
    except ValueError as e:
        stop(f"{path} is not valid JSON: {e}")
    if not isinstance(breaks, list) or not breaks:
        stop(f"{path} must hold a list with at least one break.")
    for n, b in enumerate(breaks, 1):
        edits = edits_of(b) if isinstance(b, dict) else None
        if not edits or not all(isinstance(b.get(k), str) for k in ("rule", "file")) or not all(
                isinstance(e, dict) and isinstance(e.get("find"), str) and e["find"] and isinstance(e.get("replace"), str)
                for e in edits):
            stop(f"break {n} in {path} needs these 4 texts: rule, file, find, replace. Several edits go in a list named change.")
        if all(e["find"] == e["replace"] for e in edits):
            stop(f"break {n} in {path} changes nothing: its find and its replace are the same.")
        where = Path(b["file"])
        if where.is_absolute() or ".." in where.parts or not where.is_file():
            stop(f"break {n} in {path} names {b['file']}, which is no file in this folder.")
    return breaks


def refuse_uncommitted(files):
    r = subprocess.run(["git", "status", "--porcelain", "--ignored", "--", *files], capture_output=True, text=True)
    if r.returncode:
        stop("this folder is not a git repo, and git is what puts a file back if this script is killed.")
    if r.stdout.strip():
        stop("these files have edits you haven't committed, or git doesn't track them. Commit them first:\n"
             + r.stdout.rstrip())


def run_tests(command, limit=None):
    """(caught, seconds, output). A run that passes its limit is stopped, with every process it started."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    start = time.monotonic()
    try:
        p = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", start_new_session=True)
    except OSError as e:
        stop(f"the test command did not start: {e}")
    try:
        out, _ = p.communicate(timeout=limit)
        return p.returncode != 0, time.monotonic() - start, out
    except BaseException as e:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
        if isinstance(e, subprocess.TimeoutExpired):
            return True, time.monotonic() - start, "stopped: it hung"
        raise


def judge(b, command, limit):
    """"caught", "missed", "out of date" or "does not load" for one break; the file is as it was afterwards."""
    path = Path(b["file"])
    original = path.read_bytes()
    text = original.decode("utf-8")
    for e in edits_of(b):
        if text.count(e["find"]) != 1:
            return "out of date"
        text = text.replace(e["find"], e["replace"])
    if path.suffix == ".py":
        try:
            compile(text, b["file"], "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            return "does not load"
    try:
        write(path, text.encode("utf-8"))
        caught, _, _ = run_tests(command, limit)
    finally:
        write(path, original)
    return "caught" if caught else "missed"


def judge_wreck(path, command, limit):
    """True when the tests fail with the file turned into nonsense: they do run this copy of it."""
    original = path.read_bytes()
    try:
        write(path, b")(\n")
        return run_tests(command, limit)[0]
    finally:
        write(path, original)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage="python3 scripts/replay_breaks.py [--breaks FILE] [--accept] -- your test command")
    p.add_argument("--breaks", default="breaks.json", help="another list than breaks.json")
    p.add_argument("--accept", action="store_true", help="mark today's missed breaks in the list as known gaps")
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        stop("name your test command after --, such as: python3 scripts/replay_breaks.py -- npm test")
    listed = Path(a.breaks)
    breaks = read_breaks(listed)
    refuse_uncommitted(sorted({b["file"] for b in breaks}))
    failed, seconds, out = run_tests(command)
    if failed:
        stop("your tests fail before any break, so a failure would prove nothing:\n" + "\n".join(out.splitlines()[-15:]))
    limit = max(30, 10 * seconds)
    for name in sorted({b["file"] for b in breaks}):
        if not judge_wreck(Path(name), command, limit):
            stop(f"your tests still pass with {name} turned into nonsense, so they don't run this copy of it. If this folder is "
                 "a copy of your repo, make its virtual environment again here: an old one still points at the first folder. If "
                 "no test loads the file at all, that is your first missing test.")
    print(f"your tests pass with no break, in {seconds:.1f} s. Now {len(breaks)} breaks, one at a time:")
    results = []
    for n, b in enumerate(breaks, 1):
        results.append(judge(b, command, limit))
        gap = " (a known gap)" if results[-1] == "missed" and b.get("known_gap") else ""
        print(f"{n:>4}  {results[-1]}{gap}: {b['rule']}", flush=True)
    judged = len(breaks) - results.count("out of date") - results.count("does not load")
    print(f"your tests caught {results.count('caught')} of {judged} breaks")
    new = [n for n, (b, r) in enumerate(zip(breaks, results), 1) if r == "missed" and not b.get("known_gap")]
    if new and a.accept:
        for n in new:
            breaks[n - 1]["known_gap"] = True
        listed.write_text(json.dumps(breaks, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"marked {len(new)} missed breaks as known gaps in {listed}. Read the change and commit it yourself.")
    elif new:
        print("no test catches these. Write a test that fails on each, or mark them as known gaps with --accept:")
        for n in new:
            print(f"  break {n}: {breaks[n - 1]['rule']}")
    closed = [n for n, (b, r) in enumerate(zip(breaks, results), 1) if r == "caught" and b.get("known_gap")]
    if closed:
        print(f"a test now catches these known gaps, so take \"known_gap\" out of them: {', '.join(map(str, closed))}")
    old = [n for n, r in enumerate(results, 1) if r == "out of date"]
    if old:
        print(f"out of date, because the text to find is not in the file exactly once: {', '.join(map(str, old))}. "
              "Update them to the code as it is now.")
    wrecks = [n for n, r in enumerate(results, 1) if r == "does not load"]
    if wrecks:
        print(f"not judged, because the replacement is no valid Python: {', '.join(map(str, wrecks))}. Change them so the code runs "
              "and breaks its rule.")
    return 1 if new and not a.accept else 2 if old or wrecks else 0


if __name__ == "__main__":
    sys.exit(main())
