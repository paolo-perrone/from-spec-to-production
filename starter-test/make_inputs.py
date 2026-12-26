"""Make the 8 diffs with git diff -W, each on the code its change was written on, and copy the 8 tickets. Calls no model.

    python starter-test/make_inputs.py NEW_FOLDER

Works in a clone in a temporary folder, so the repo is only read. For each change it checks out the base, applies the diff the repo holds
and takes git diff -W. It stops when the base does not hold the exact file versions the diff's own "index" lines name, when the -W diff
leaves other code than the diff in the repo, or when one of the 4 -W diffs the repo already holds comes out different.

Then it does what starter/README.md, step 5, tells a reader: after the diff it pastes the body of each function the new lines call that the
diff lacks. One rule for all 8, by ast, on gateway/ with the change applied. A call counts when the called name stands on an added line.
  f(...)    is the function f of the same file, or the one imported from gateway/ under that name.
  x.m(...)  is the method m of x's class, when the file sets x to a class of gateway/. When x is a parameter with no type, it is the one
            method m that a class of gateway/ defines with a body; a Protocol's stub is none. When the file sets x to anything else, none.
A function whose every line the diff already shows is not pasted, and neither is what a pasted function calls in turn.
"""
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
T, S = "checker-test/", "shift/second/"
# change: (base commit, the diff in the repo, the -W diff the repo already holds, the ticket)
CHANGES = {
    "1": ("6bc51e5^", T + "changes/1-part5-kept-change.diff", None, T + "tickets/slowest-answers.txt"),
    "2": ("6bc51e5^", T + "changes/2-first-hour-change.diff", None, T + "tickets/slowest-answers.txt"),
    "3": ("f0bb91b", T + "changes/3-planted-flaw.diff", None, T + "tickets/cost-calculation.txt"),
    "4": ("5f88a56", T + "changes/4-part5-change-every-call-counted.diff", S + "reread-good/4-part5-change-every-call-counted.diff", T + "tickets/slowest-answers.txt"),
    "5": ("20a5752^", T + "changes/5-cache-fallback-fix.diff", S + "reread-good/5-cache-fallback-fix.diff", T + "tickets/cache-after-a-fallback.txt"),
    "6": ("5f88a56", T + "changes/6-held-back-flawed-request-id.diff", None, T + "tickets/request-id-check.txt"),
    "7": ("5f88a56", T + "changes/7-held-back-good-metrics-one-moment.diff", S + "reread-good/7-held-back-good-metrics-one-moment.diff", T + "tickets/metrics-one-moment.txt"),
    "8": ("927aae2", S + "record/change.diff", S + "reread/change-whole-functions.diff", S + "tickets/2-cheaper-change.txt"),
}
NAMES = {"8": "8-second-shift-broken-change.diff"}
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}


def git(*args, cwd, text_in=None):
    done = subprocess.run(["git", *args], cwd=cwd, input=text_in, capture_output=True, text=True, encoding="utf-8", env=ENV)
    if done.returncode:
        sys.exit("git %s: %s" % (" ".join(args), done.stderr.strip()))
    return done.stdout


def no_index(diff):
    return [l for l in diff.splitlines() if not l.startswith("index ")]


TITLE = "Functions the new lines call, from the same code:"


def shown_and_added(diff):
    """{file: (the new-side lines the diff shows, the ones it adds)}"""
    out, file, at, left_old, left_new = {}, None, 0, 0, 0
    for line in diff.splitlines():
        if left_old > 0 or left_new > 0:
            if line[:1] in (" ", "+", ""):
                out[file][0].add(at)
                if line[:1] == "+":
                    out[file][1].add(at)
                at, left_new = at + 1, left_new - 1
            if line[:1] in (" ", "-", ""):
                left_old -= 1
            continue
        if line.startswith("+++ b/"):
            file = line[6:]
            out[file] = (set(), set())
        m = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if m:
            left_old, at, left_new = int(m[1] or 1), int(m[2]), int(m[3] or 1)
    return out


FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def called(clone, diff):
    """([(file, first line, name, body)], [calls whose name gateway/ has as a method, left out by the rule])"""
    code = {p.relative_to(clone).as_posix(): p.read_text(encoding="utf-8") for p in sorted((clone / "gateway").glob("*.py"))}
    trees = {f: ast.parse(text) for f, text in code.items()}
    classes = {(f, c.name): c for f, t in trees.items() for c in ast.walk(t) if isinstance(c, ast.ClassDef)}
    methods = {(f, c, d.name): d for (f, c), node in classes.items() for d in node.body if isinstance(d, FUNCTION)}
    stubs = {key for key, c in classes.items() if any(getattr(b, "id", "") == "Protocol" for b in c.bases)}
    functions = {}
    for f, t in trees.items():
        inside = {id(d) for (ff, _, _), d in methods.items() if ff == f}
        for d in ast.walk(t):
            if isinstance(d, FUNCTION) and id(d) not in inside:
                functions.setdefault((f, d.name), []).append(d)
    places = shown_and_added(diff)
    found, left_out = {}, []
    for file, (_, added) in places.items():
        tree = trees[file]
        imported = {a.asname or a.name: ("gateway/%s.py" % i.module.removeprefix("gateway."), a.name) for i in ast.walk(tree)
                    if isinstance(i, ast.ImportFrom) and (i.module or "").startswith("gateway.") for a in i.names}
        set_to = {}
        for a in ast.walk(tree):
            for target in a.targets if isinstance(a, ast.Assign) else [a.target] if isinstance(a, ast.AnnAssign) else []:
                if isinstance(target, ast.Name):
                    set_to.setdefault(target.id, []).append(a.value)
        untyped = {p.arg for d in ast.walk(tree) if isinstance(d, FUNCTION) for p in d.args.args + d.args.kwonlyargs if p.annotation is None}
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or call.func.end_lineno not in added:
                continue
            f, hit = call.func, None
            if isinstance(f, ast.Name):
                at = imported.get(f.id, (file, f.id))
                if len(functions.get(at, [])) > 1:
                    sys.exit("%s:%d calls %s, and %s defines it more than once" % (file, f.end_lineno, f.id, at[0]))
                hit = (at, functions[at][0]) if at in functions else None
            elif isinstance(f, ast.Attribute):
                same = [k for k in methods if k[2] == f.attr]
                x = f.value.id if isinstance(f.value, ast.Name) else None
                kinds = {imported.get(v.func.id, (file, v.func.id)) for v in set_to.get(x, []) if isinstance(v, ast.Call) and isinstance(v.func, ast.Name)} & set(classes)
                if kinds:
                    keys = [k for k in same if k[:2] in kinds]
                elif x in untyped and x not in set_to:
                    keys = [k for k in same if k[:2] not in stubs]
                else:
                    keys = []
                if len(keys) > 1:
                    sys.exit("%s:%d calls .%s, and gateway/ holds more than one: %s" % (file, f.end_lineno, f.attr, keys))
                hit = ((keys[0][0], "%s.%s" % keys[0][1:]), methods[keys[0]]) if keys else None
                if same and not keys:
                    left_out.append("%s:%d %s" % (file, f.end_lineno, ast.unparse(f)))
            if hit:
                (where, name), d = hit
                first = min([d.lineno] + [x.lineno for x in d.decorator_list])
                if not set(range(first, d.end_lineno + 1)) <= places.get(where, (set(), set()))[0]:
                    found[where, first] = (where, first, name, "\n".join(code[where].splitlines()[first - 1:d.end_lineno]))
    return [found[k] for k in sorted(found)], left_out


def with_called(diff, pasted):
    if not pasted:
        return diff
    return diff.rstrip("\n") + "\n\n" + TITLE + "\n" + "".join("\n%s, line %d:\n%s\n" % (where, first, body) for where, first, _, body in pasted)


def main(repo, to):
    for folder in ("changes", "tickets"):
        (to / folder).mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / "clone"
        git("clone", "-q", "--no-hardlinks", str(repo), str(clone), cwd=tmp)
        for n, (base, plain_name, held, ticket) in CHANGES.items():
            plain = (repo / plain_name).read_text(encoding="utf-8")
            git("checkout", "-q", "--detach", base, cwd=clone)
            files = re.findall(r"^diff --git a/(\S+) b/", plain, re.M)
            for name, blob in zip(files, re.findall(r"^index (\w+)\.\.", plain, re.M), strict=True):
                if not git("rev-parse", "HEAD:" + name, cwd=clone).startswith(blob):
                    sys.exit("change %s: %s at %s is not the version the diff was made on" % (n, name, base))
            git("apply", "-", cwd=clone, text_in=plain)
            after = [(clone / f).read_text(encoding="utf-8") for f in files]
            whole = git("diff", "-W", cwd=clone)
            git("checkout", "-q", "--", ".", cwd=clone)
            git("apply", "-", cwd=clone, text_in=whole)
            if after != [(clone / f).read_text(encoding="utf-8") for f in files]:
                sys.exit("change %s: the 2 diffs leave different code" % n)
            pasted, left_out = called(clone, whole)
            git("checkout", "-q", "--", ".", cwd=clone)
            if held and no_index(whole) != no_index((repo / held).read_text(encoding="utf-8")):
                sys.exit("change %s: git diff -W does not give %s" % (n, held))
            if held:
                whole = (repo / held).read_text(encoding="utf-8")
            out = to / "changes" / NAMES.get(n, Path(plain_name).name)
            out.write_text(with_called(whole, pasted), encoding="utf-8")
            shutil.copyfile(repo / ticket, to / "tickets" / Path(ticket).name)
            print("change %s: base %s (%s), plain %d characters, -W %d%s" % (n, base, git("rev-parse", "--short", "HEAD", cwd=clone).strip(),
                                                                             len(plain), len(whole), ", the same as the repo's" if held else ", made here"))
            print("   pasted: %s%s" % ("; ".join("%s, line %d, %s" % x[:3] for x in pasted) or "none", " | left out, set to something else: " + ", ".join(left_out) if left_out else ""))


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        sys.exit("name one folder that does not exist yet")
    main(HERE.parent, Path(sys.argv[1]).resolve())
