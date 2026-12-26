#!/usr/bin/env python3
"""List the functions a change calls that its diff doesn't show, so you can paste them after it. It calls no model and changes no file.

    python3 scripts/called_functions.py change.diff --at COMMIT                            list them
    python3 scripts/called_functions.py change.diff --at COMMIT --bodies                   print the bodies to paste, and look at them
    python3 scripts/called_functions.py change.diff --at COMMIT --bodies >> change.diff    add them to the diff. One > would empty it

Run it inside your own git repo. COMMIT is the one that holds the change, because the script looks there for each function. Without
--at it looks in your files as they are now.

It takes the lines the diff adds and finds every name before an opening parenthesis. For each name the diff doesn't define, or defines
without its whole body, it prints the line that calls it and the 3 nearest places your repo defines it, those in tests last. Search your
repo for the name to see the others. A name your repo never defines, such as a built-in or a library's function, is only counted.

--bodies prints the whole body of each listed name that your repo defines once outside its tests, in the form our own reads used:

    Functions the new lines call, from the same code:

    gateway/app.py, line 121:
    def _record_metrics(...

Only that text goes to stdout. The names it leaves to you go to stderr, with their places: open them, and paste the right body under a
label of the same form, or none. When you run it again, it counts every pasted function as shown.

It reads text, one line at a time, and knows the common forms of Python, JavaScript, TypeScript, Go, Rust, Ruby, Java, C, C++ and C#.
We ran it on whole changes in Python only. For the other languages we tried single lines. It works by name alone, so it gets these wrong:

  - x.get() lists every get your repo defines, because the script can't tell what x is. A plain set() does the same when a class of
    yours has a set method. Read the places, and paste the right one or none.
  - When the diff shows one save, a plain save() counts as shown, and x.save() lists every other save. After you paste one, they all
    count as shown.
  - It never sees a call with no name before a parenthesis: getattr(x, "save")(), a function kept in a dict, one handed over to be
    called later, a decorator, a property.
  - A function defined in a form it doesn't know, or by a macro, is counted with the libraries. So is one behind a variable: after
    f = save, the call f() names no function of yours. An import under another name, such as import save as f, it follows.
  - It may take a word in a docstring or a long comment for a call.
  - It doesn't follow the calls inside a function you paste.
  - --bodies goes by name too. When your repo defines one get, a dict's x.get() prints it. It names each body printed for such a call, so
    you can check it. It finds the end of a function by indentation, and leaves you the ones that look cut short.
  - With a COMMIT that doesn't hold the change, a body may be the old one. It warns you when a changed file differs there.

Exit code 0: nothing is missing. 1: it lists something. 2: it could not judge, and says why.
Python 3.11 or later and git, nothing else to install.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

NOT_CODE = set(".md .rst .txt .json .jsonl .yaml .yml .toml .ini .cfg .lock .csv .svg .diff .patch".split())
HASH = set(".py .pyi .rb .sh .pl .r .ex .exs .jl".split())      # a comment starts with #; elsewhere with // or /*
JS = set(".js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte".split())
TYPED = set(".java .c .h .cc .cpp .cxx .hpp .hh .cs .m .mm .dart".split())     # int name(...) { defines a function
NO_CALL = set("""if elif else for foreach while until unless switch case when match catch except return yield await async with in not and or is
    assert del raise throw new delete typeof sizeof lambda function func fn def class""".split())
TITLE = "Functions the new lines call, from the same code:"      # what --bodies prints first
WORD = r"[^\W\d][\w$]*|\$[\w$]*"
MODIFIER = r"(?:(?:export|default|async|public|private|protected|internal|static|final|abstract|override|pub(?:\([^)]*\))?|unsafe|const|open|suspend|inline|data|sealed|partial|declare)\s+)*"
KEYWORD = re.compile(rf"\s*{MODIFIER}(?:(?:def[pm]?|class|function|func|fn|fun|sub|struct|interface|trait|enum|record|macro_rules!)(?=[\s*(])|#\s*define\s)"
                     rf"\*?\s*(?:\([^()]*\)\s*)?(?:[\w$]+(?:\.|::|:))*({WORD})")
ASSIGNED = re.compile(rf"\s*{MODIFIER}(?:(?:let|var)\s+)?(?:[\w$]+\.)*({WORD})\s*(?::[^=]*)?[:=]\s*(?:async\b|function\b|lambda\b|\([^()]*\)[^=]*=>|[\w$]+\s*=>)")
JS_METHOD = re.compile(rf"\s*(?:(?:async|static|get|set|public|private|protected|override)\s+)*\*?({WORD})\s*\(.*\)[^()]*\{{$")


def stop(message):
    print(f"Can't judge: {message}", file=sys.stderr)
    sys.exit(2)


def git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True)
    except FileNotFoundError:
        stop("git is not installed.")


def kind(path):
    return PurePosixPath(path).suffix.lower()


def is_test(path):
    """Whether the path is a test, or a fake that tests use."""
    return bool(re.search(r"(?:^|/)(?:(?:tests?|__tests__|fakes)(?:/|$)|(?:conftest|fakes)\.|test_)|(?:_test|\.test|\.spec)\.[^/]*$", path))


def defines(line, ext):
    """The name of the function or class that this line starts to define, or None."""
    line = line.rstrip()
    if m := KEYWORD.match(line):
        return m[1]
    m = ASSIGNED.match(line)
    if not m and ext in JS and "=>" not in line and not re.search(r"\bfunction\b", line):
        m = JS_METHOD.match(line)
    if m:
        return m[1] if m[1] not in NO_CALL else None
    if ext in TYPED and "(" in line and not line.endswith(";"):
        head = line.split("(")[0]
        words = re.findall(r"[\w$]+", head)
        if len(words) > 1 and re.fullmatch(r"[\w\s:<>,\[\]*&~.?@$]+", head) and not NO_CALL & {words[0], words[-1]} and re.search(r"\w$", head):
            return words[-1]
    return None


def code_only(line, ext):
    """The line without its comment and strings. What an f-string or a template runs between braces stays."""
    if ext not in HASH and re.match(r"\s*(?:/\*|\*\s|\*/)", line):
        return ""
    comment = r"#.*" if ext in HASH else r"//.*|/\*.*?(?:\*/|$)"
    single = r"'(?:\\.|[^'\\])'" if ext == ".rs" else r"'(?:\\.|[^'\\])*'"      # 'a is a lifetime in Rust
    text = r'"""(?:.*?)"""|' + r"'''(?:.*?)'''|" + r'"(?:\\.|[^"\\])*"|' + single + r"|`(?:\\.|[^`\\])*`"
    return re.sub(rf"({comment})|(\b[rRbBfFtT]{{1,2}})?({text})", lambda m: " " if m[1] else " ".join(
        ['""'] + (re.findall(r"\{([^{}]*)\}", m[3]) if "f" in (m[2] or "").lower() or m[3][0] == "`" else [])), line)


def calls(line, ext):
    """{name: whether it is called on something, as in x.name(), other than the object the code is in}"""
    gap = r"\s*" if ext in TYPED else ""        # foo (x) is a call in C; in a docstring it is a word and a remark
    code, own = code_only(line, ext), defines(line, ext)
    out = {}
    for m in re.finditer(rf"(?<![\w$])({WORD})!?(?:::)?(?:<[\w\s,.:\[\]|&<>]{{0,80}}>)?{gap}\(", code):
        before = code[max(0, m.start() - 9):m.start()]
        dot = re.search(r"(?:\.|->|::)$", before)
        if m[1] != own and (dot or m[1] not in NO_CALL):        # x.match() is a call, match (x) is not
            on_other = dot and not re.search(r"(?<![\w.])(?:self|this|cls)(?:\.|->|::)$", before)
            out[m[1]] = out.get(m[1], False) or bool(on_other)
    return out


def read_diff(path):
    """[(file, [(new line number, text, added)])], one for each hunk. Lines after the last hunk, such as pasted code, are one more, with no file."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        stop(f"{path} can't be read: {e.strerror}.")
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    if not text.strip():
        stop(f"{path} is empty. Check the commits you gave git diff.")
    hunks, loose, file, old, new, at = [], [], "", 0, 0, 0
    for line in re.sub(r"\x1b\[[\d;]*m", "", text).split("\n"):
        line = line.rstrip("\r")
        if old > 0 or new > 0:
            if line[:1] in (" ", "+", ""):
                hunks[-1][1].append((at, line[1:], line[:1] == "+"))
                at, new = at + 1, new - 1
            old -= line[:1] in (" ", "-", "")
        elif line.startswith("@@@"):
            stop(f"{path} is the combined diff of a merge. Name both ends: git diff -W <base> <head>")
        elif m := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            old, at, new = int(m[1] or 1), int(m[2]), int(m[3] or 1)
            hunks.append((file, []))
        elif line.startswith("+++ "):
            file = line[4:].split("\t")[0]
            if file[0] == '"':       # git writes a name with an accent in quotes, byte by byte
                file = file[1:-1].encode().decode("unicode_escape").encode("latin-1", "replace").decode("utf-8", "replace")
            file = re.sub(r"^[biwc]/", "", file)
        else:
            loose.append((0, line, False))
    if not hunks:
        stop(f"{path} holds no changed line in the form git diff prints.")
    return hunks + [("", loose)]


def body(lines, k):
    """(how many lines belong to the function that starts at line k, whether a line after them closes it). By indentation."""
    def indent(line):
        return len(line) - len(line.lstrip())
    size = 1
    for j in range(k + 1, len(lines)):
        text = lines[j].strip()
        if text and indent(lines[j]) <= indent(lines[k]):
            if text[0] not in "){":
                return size, True
        if text:
            size = j - k + 1
    return size, False


def to_paste(lines, k, ext):
    """(the first line, the whole function that starts at line k), with its decorators and closing brace. None when it looks cut short."""
    pad = lines[k][:len(lines[k]) - len(lines[k].lstrip())]
    end = k + body(lines, k)[0]
    text, rest = lines[k:end], [x for x in lines[end:] if x.strip()]
    if rest and (rest[0].startswith(pad + "}") or rest[0].rstrip() == pad + "end"):
        text.append(rest[0])
    elif re.match(pad + r"\s", next((x for x in rest if not x.lstrip().startswith(("#", "//"))), "")):
        return None         # a comment further left than the code cut it
    first = j = k
    while j and re.match(pad + r"(?:@|[)\]]|\s+\S)", lines[j - 1]):       # a decorator may take several lines
        j -= 1
        first = j if lines[j].startswith(pad + "@") else first
    text = "\n".join(lines[first:k] + text)
    if (any(text.count(a) != text.count(b) for a, b in ("()", "[]", "{}")) or any(text.count(q) % 2 for q in ('"""', "'''", "`"))
            or ext not in HASH and "{" not in text and "=>" not in text):
        return None
    return first + 1, text


def shown(hunks, tree, pasted_kind):
    """{name: {file: whether the diff shows its whole body there}}. Code pasted after the diff has no file, and is taken as whole."""
    out = {}
    for file, rows in hunks:
        lines = [text for _, text, _ in rows]
        for k, line in enumerate(lines):
            if not file and (label := re.fullmatch(r"(\S.*), line \d+:", line)):
                pasted_kind = kind(label[1])
            if not (name := defines(line, kind(file) if file else pasted_kind)):
                continue
            size, closed = body(lines, k)
            if not closed and file:     # the hunk ends inside the function, or right after it: the repo's file tells
                there = tree(file)
                same = [i for i in range(len(there)) if there[i:i + size] == lines[k:k + size]]
                closed = not same or any(body(there, i)[0] == size for i in same)
            places = out.setdefault(name, {})
            places[file] = places.get(file) or closed or not file
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("diff", help="the file git diff -W made")
    p.add_argument("--at", metavar="COMMIT", help="look for each function in this commit, not in your files as they are now")
    p.add_argument("--bodies", action="store_true", help="print the bodies to add at the end of the diff, and the rest to stderr")
    a = p.parse_args(argv)
    for out in (sys.stdout, sys.stderr):
        out.reconfigure(errors="replace")
    report = sys.stderr if a.bodies else sys.stdout
    hunks = read_diff(a.diff)
    top = git("rev-parse", "--show-toplevel")
    if top.returncode:
        stop("this folder is in no git repo. Run it from the top folder of the repo the change was made in.")
    top = top.stdout.decode().rstrip("\n")
    if a.at and git("rev-parse", "--verify", "--quiet", f"{a.at}^{{commit}}").returncode:
        stop(f"this repo has no commit {a.at}.")
    where, seen = a.at or "your files as they are now", {}

    def tree(file):
        if file not in seen:
            if a.at:
                got = git("show", f"{a.at}:{file}")
                data = None if got.returncode else got.stdout
            else:
                data = (Path(top) / file).read_bytes() if (Path(top) / file).is_file() else None
            seen[file] = None if data is None else [x.rstrip("\r") for x in data.decode("utf-8", errors="replace").split("\n")]
        return seen[file] or []

    files = list(dict.fromkeys(f for f, _ in hunks if f and f != "/dev/null"))
    if files and not any(tree(f) for f in files):
        stop(f"none of the files this diff changes is in {where}. Run it in the repo the change was made in, with --at and its commit.")
    called, on_other = {}, set()
    for file, rows in hunks:
        if not file or kind(file) in NOT_CODE:
            continue
        renamed = {m[2]: m[1] for line in [*tree(file), *(text for _, text, _ in rows)] for m in re.finditer(rf"({WORD})\s+as\s+({WORD})", line)}
        for at, line, added in rows:
            for name, other in calls(line, kind(file)).items() if added else []:
                real = name if other else renamed.get(name, name)       # from config import from_env as loader
                called.setdefault(real, []).append((file, at, line.strip()))
                on_other |= {name} if other else set()
    whole = shown(hunks, tree, next((kind(f) for f in files if kind(f) not in NOT_CODE), ""))
    # x.save() may be another save than the one the diff shows, unless you pasted one after the diff
    missing = {n: [] for n in called if not any(whole.get(n, {}).values()) or (n in on_other and "" not in whole[n])}
    if missing:
        names = [x for n in missing for x in ("-e", n)]
        got = git("-C", top, "grep", "-n", "-I", "-w", "-F", "--null", "--no-color", "--no-column", "--full-name", *names, *([a.at] if a.at else []), "--")
        if got.returncode > 1:
            stop(f"git grep failed: {got.stderr.decode(errors='replace').strip()}")
        for row in got.stdout.decode("utf-8", errors="replace").split("\n"):
            if row.count("\0") < 2:
                continue
            file, at, line = row.split("\0", 2)
            file = file.removeprefix(f"{a.at}:") if a.at else file
            if kind(file) not in NOT_CODE and (name := defines(line, kind(file))) in missing and not whole.get(name, {}).get(file):
                missing[name].append((file, int(at)))
    listed = {n: places for n, places in missing.items() if places}
    bodies = {}
    for name, places in listed.items():
        file, at, line = called[name][0]
        near = file.split("/")[:-1]
        places.sort(key=lambda x: (is_test(x[0]), x[0] != file, -len(os.path.commonprefix([near, x[0].split("/")[:-1]]))))     # the nearest to the call first
        real = [x for x in places if not is_test(x[0])]
        if a.bodies and len(real) == 1 and not any(ok and not is_test(f) for f, ok in whole.get(name, {}).items()):
            f, n = real[0]
            if got := to_paste(tree(f), n - 1, kind(f)):
                bodies[f, got[0]] = (name, got[1])
                continue
        more, hidden = len(called[name]) - 1, len(places) - 3
        print(name + ("" if name not in whole else f"   (the diff shows another {name})" if any(whole[name].values()) else "   (the diff shows only a part of it)"), file=report)
        print(f"   called at {file}:{at}: {line}" + (f"   and on {more} more line{'s' * (more > 1)}" if more else ""), file=report)
        print("\n".join(f"   defined at {f}:{n}" for f, n in places[:3]) + (f"\n   and {hidden} more place{'s' * (hidden > 1)}" if hidden > 0 else ""), file=report)
    print(f"{len(listed)} called name{'s' * (len(listed) != 1)} to look up, out of {len(called)}. {sum(n in whole for n in called if n not in listed)} the diff shows. "
          f"{sum(n not in whole for n in called if n not in listed)} this repo doesn't define, such as built-ins and libraries.", file=report)
    if skipped := [f for f in files if kind(f) in NOT_CODE]:
        print(f"Not read, because they hold no code: {', '.join(skipped)}", file=report)
    if listed and not a.bodies:
        print(f"The places are in {where}. Paste the bodies your checker needs at the end of {a.diff}. --bodies prints those with one place outside the tests.")
    if a.bodies:
        print(f"Bodies printed: {len(bodies)}. Left to you: {len(listed) - len(bodies)}. They are in {where}.", file=report)
        if check := [f"{name} at {f}:{n}" for (f, n), (name, _) in bodies.items() if name in on_other]:
            print(f"Called on an object, so check that it is the right one: {', '.join(check)}", file=report)
        if differs := sorted({f for f, rows in hunks if f in files for at, text, added in rows if added and tree(f)[at - 1:at] != [text]}):
            print(f"Not the code this diff leaves, so a body may be old and its line number off: {', '.join(differs)} in {where}", file=report)
    if bodies:
        sys.stdout.reconfigure(encoding="utf-8")
        print(f"\n{TITLE}\n" + "".join(f"\n{f}, line {n}:\n{text}\n" for (f, n), (_, text) in sorted(bodies.items())), end="")
    return 1 if listed else 0


if __name__ == "__main__":
    sys.exit(main())
