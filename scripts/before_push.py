#!/usr/bin/env python3
"""Stop what must never go public here: a path of somebody's Mac, and a page that still has a gap in it.

    python3 scripts/before_push.py            search the last commit
    python3 scripts/before_push.py COMMIT     search that one
    git config core.hooksPath .githooks       once in the folder you push from: git then runs it before every push

A path is /Users/ and a user's name, in any file, a picture's own text included. /Users/you is a placeholder and passes. A gap is an
opening bracket and the word GAP, the mark a page carries where a result or a link is still missing.

Before a push it looks further back, because a push sends every commit GitHub doesn't hold yet and GitHub keeps them all: it
searches each of those commits, and its message, for a path. A gap counts only in the last commit, since a page may have had one
on the way. A tag counts like a branch: one on an old commit would send that commit and all before it.

It prints one line a find, and exits 1 on any. CI runs it too, but CI starts when the commits are already public.
Python 3.9 or later, and git.
"""
import re
import subprocess
import sys

PATH = re.compile(r"\\?/Users\\?/(?!you\b)\w[\w.-]*")
GAP = re.compile(r"\[" + "GAP")
SEARCH = ["-e", "/Users/", "-e", r"\/Users\/"]
NOTHING = re.compile(r"^0+$")  # the commit git names when a push deletes a branch, or makes one


def git(*args, ok=(0,)):
    r = subprocess.run(["git", *args], capture_output=True)
    if r.returncode not in ok:
        sys.exit(f"before_push: git {' '.join(args[:2])} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode("utf-8", errors="replace")


def found(commit, wanted, *words):
    """file:line and the words around each find, in every file of a commit."""
    out = []
    for hit in git("grep", "-a", "-n", "-z", "-F", *words, commit, "--", ":/", ok=(0, 1)).split("\n"):
        parts = hit.split("\0")
        if len(parts) < 3:
            continue
        where, line, text = parts[0].split(":", 1)[-1], parts[1], "\0".join(parts[2:])
        m = wanted.search(text)
        if m:
            out.append(f"{where}:{line}: {text[max(0, m.start() - 30):m.end() + 50].strip()}")
    return out


def new_commits(lines, remote):
    """(the last commits a push sends, those and every other it sends that the remote doesn't hold), from what git hands the hook."""
    tips, new = [], []
    for line in lines:
        _, local, _, there = line.split()
        if NOTHING.match(local):
            continue  # a branch is deleted: nothing is sent
        held = [f"--remotes={remote}"] if remote in git("remote").split() else ["--remotes"]
        if not NOTHING.match(there) and subprocess.run(["git", "cat-file", "-e", there], capture_output=True).returncode == 0:
            held.append(there)
        sent = git("rev-list", local, "--not", *held).split()
        tips.append(git("rev-parse", local + "^{commit}").strip())
        new += [c for c in tips[-1:] + sent if c not in new]  # the last one always, even when the remote holds it already
    return list(dict.fromkeys(tips)), new


def main(args):
    pushing = args[:1] == ["--push"]
    if pushing:
        tips, commits = new_commits(sys.stdin.read().splitlines(), args[1] if len(args) > 1 else "origin")
    elif len(args) > 1 or args[:1] in (["-h"], ["--help"]):
        sys.exit(__doc__)
    else:
        tips = commits = [git("rev-parse", "--verify", (args or ["HEAD"])[0] + "^{commit}").strip()]
    paths, gaps, seen = [], [], set()
    for c in commits:
        said = git("log", "-1", "--format=%B", c)
        for find in found(c, PATH, *SEARCH) + [f"its message: {m.group(0)}" for m in [PATH.search(said)] if m]:
            if find not in seen:  # the same line in a later commit is one find
                seen.add(find)
                paths.append(f"  {c[:7]} {find}")
    for c in tips:
        gaps += [f"  {c[:7]} {find}" for find in found(c, GAP, "-e", "[" + "GAP")]
    for name, finds in (("a path of this Mac", paths), ("a gap", gaps)):
        if finds:
            print(f"{name}, in {len(finds)} line{'s' * (len(finds) != 1)}:", *finds, sep="\n")
    if paths or gaps:
        print("NOT READY: " + ("the push is stopped, and nothing was sent. " if pushing else "") + "Take these out, then try again."
              + (" A commit keeps what a later one takes out: send the last files as one new commit." if pushing and paths else ""))
        return 1
    print(f"OK: no path of a Mac and no gap in {len(commits)} commit{'s' * (len(commits) != 1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
