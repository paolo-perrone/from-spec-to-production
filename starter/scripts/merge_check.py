#!/usr/bin/env python3
"""Check the work of agents that ran side by side, before you merge it.

    python3 scripts/merge_check.py -- npm test             every branch, then all of them merged
    python3 scripts/merge_check.py --agent cache           one branch against its own files, for CI on its pull request

Run it from the top folder of your repo, once you have committed each agent's worktree yourself. It reads split.json
there, who owns what:

    {"base": "main",
     "tests": ["tests/"],
     "agents": [
       {"name": "routing", "branch": "w1", "owns": ["gateway/routing.py", "tests/test_routing.py"],
        "check": "python3 -m pytest tests/test_routing.py -q"},
       {"name": "cache", "branch": "w2", "owns": ["gateway/cache.py", "tests/test_cache.py"],
        "check": "python3 -m pytest tests/test_cache.py -q"}]}

A path that ends in / is a whole folder. "check" runs that agent's own tests; leave it out to skip that step. 2 more keys
are optional, beside "base": "setup", a command that installs your project in each throwaway folder, and "skips", how many
tests your suite skips today, 0 when it is left out.

For each branch it names the files it changed and doesn't own, and shows the lines it changed or removed in tests that
were there before. In Python test files it also names an old test that is defined again lower down, or switched off, and a new
fixture that changes what the old tests run on. In Python code it names a function whose arguments are no longer the ones the
other agents build against. Then it merges the branches in a throwaway worktree and:

  1. runs your test command on the merged code, and counts the tests that were skipped;
  2. puts a syntax error in one file of each agent and expects your tests to fail. When they still pass, they never load
     that file, or they run another copy of your code;
  3. runs each agent's own tests on its branch alone, and names the ones that fail there and pass merged: those need another
     agent's file. When it is the other way round, it says whose branch breaks them.

Your folder and your branches stay as they are.

Exit code 0: every step is clean. 1: one is not. 2: it could not judge, and says why.
Python 3.9 or later and git, nothing to install. On Windows, run it in WSL.
"""
import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlparse

# What a test tool prints for a test that did not run, as "18 skipped" or "skipped=18".
LEFT_OUT = r"(?:skipped|deselected|xfailed|xpassed|pending|todo|ignored|disabled)"
# Names that switch off tests of a whole Python file.
SWITCHES = ("pytestmark", "__test__", "collect_ignore", "collect_ignore_glob", "pytest_plugins")
NOT_CODE = (".md", ".txt", ".json", ".jsonl", ".yml", ".yaml", ".toml", ".csv", ".lock")
EDITABLE = """
import importlib.metadata, json
for d in importlib.metadata.distributions():
    t = json.loads(d.read_text("direct_url.json") or "{}")
    if t.get("dir_info", {}).get("editable"):
        print(t["url"])
"""


def stop(message):
    print(f"Can't judge: {message}", file=sys.stderr)
    sys.exit(2)


def git(*args, cwd=None, check=True):
    r = subprocess.run(["git", "-c", "core.quotePath=false", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        stop(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout if check else r


def owned(path, places):
    return any(path == p or (p.endswith("/") and path.startswith(p)) for p in places)


def texts(value):
    return isinstance(value, list) and bool(value) and all(isinstance(x, str) and x for x in value)


def read_split(path):
    try:
        split = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        stop(f"there is no {path} in this folder. Copy the form at the top of this script.")
    except ValueError as e:
        stop(f"{path} is not valid JSON: {e}")
    if not isinstance(split, dict) or not isinstance(split.get("base"), str) or not texts(split.get("tests")):
        stop(f'{path} needs a "base" branch and a list of "tests", the files or folders your tests are in.')
    if not isinstance(split.get("setup", ""), str) or type(split.get("skips", 0)) is not int:
        stop(f'in {path}, "setup" is a command in quotes and "skips" is a whole number.')
    agents = split.get("agents")
    if not isinstance(agents, list) or not agents:
        stop(f'{path} needs a list of "agents".')
    for n, a in enumerate(agents, 1):
        if not isinstance(a, dict) or not all(isinstance(a.get(k), str) and a[k] for k in ("name", "branch")) \
                or not texts(a.get("owns")) or not isinstance(a.get("check", ""), str):
            stop(f'agent {n} in {path} needs a "name", a "branch" and a list of the files it "owns".')
    for n, a in enumerate(agents):
        for b in agents[n + 1:]:
            for x in a["owns"]:
                for y in b["owns"]:
                    if x == y or owned(x, [y]) or owned(y, [x]):
                        stop(f"{a['name']} and {b['name']} both own {x if len(x) >= len(y) else y}. Give each file one owner.")
    return split


def here(ref):
    """The branch or commit as this clone names it: a CI checkout holds origin/main and no main."""
    for name in (ref, f"origin/{ref}"):
        if not git("rev-parse", "-q", "--verify", name + "^{commit}", check=False).returncode:
            return name
    stop(f"there is no branch or commit {ref} here. In CI, fetch the whole history: fetch-depth: 0.")


def refuse_uncommitted(agents):
    """A worktree of one of the branches that holds work nobody committed: the branch is not the agent's work yet."""
    folder = None
    for line in git("worktree", "list", "--porcelain").splitlines() + [""]:
        if line.startswith("worktree "):
            folder = line[len("worktree "):]
        for a in agents:
            if line == f"branch refs/heads/{a['branch']}" and Path(folder).is_dir():
                left = git("status", "--porcelain", cwd=folder)
                if left.strip():
                    stop(f"{a['name']}'s worktree, {folder}, holds work that isn't committed. Read it and commit it first:\n"
                         + left.rstrip())


def test_edits(start, branch, path):
    """(changed or removed lines, lines added in the middle) of a test file that was there before."""
    removed, inserted, last = [], [], len(git("show", f"{start}:{path}").splitlines())
    old = 0
    for line in git("diff", "-U0", "--no-renames", "--no-ext-diff", start, branch, "--", path).splitlines():
        if line.startswith("@@"):
            first, _, count = line.split()[1][1:].partition(",")
            old = int(first)
            pure = count == "0"
        elif line.startswith("-") and not line.startswith("---"):
            removed.append(line)
        elif line.startswith("+") and not line.startswith("+++") and line[1:].strip():
            if not pure:
                removed.append(line)
            elif old < last:
                inserted.append(line)
    return removed, inserted


def top_level(source):
    """{name: [each definition of it]} for a Python file: functions, classes, their methods, imports and assignments."""
    found = {}

    def walk(body, prefix=""):
        for node in body:
            if isinstance(node, ast.ClassDef):
                found.setdefault(prefix + node.name, []).append(ast.dump(ast.ClassDef(node.name, node.bases, node.keywords, [], node.decorator_list)))
                walk(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.setdefault(prefix + node.name, []).append(ast.dump(node))
                given = {k.arg: ast.unparse(k.value) for d in node.decorator_list if isinstance(d, ast.Call) for k in d.keywords}
                if given.get("name"):  # @pytest.fixture(name="client") is the client fixture, whatever the function is called
                    found.setdefault(given["name"].strip("'\""), []).append(ast.dump(node))
                if given.get("autouse") == "True":
                    found.setdefault(f"the fixture {node.name}, which every test in the file uses,", []).append("")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for x in node.names:
                    found.setdefault((x.asname or x.name).split(".")[0], []).append(f"{getattr(node, 'module', '')} {x.name}")
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete)):
                for target in getattr(node, "targets", None) or [node.target]:
                    for x in ast.walk(target):
                        if isinstance(x, ast.Name):
                            found.setdefault(prefix + x.id, []).append(ast.dump(node))
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                found.setdefault(f"the call {ast.unparse(node)[:60]}", []).append("")
            else:
                for part in ("body", "orelse", "finalbody", "handlers"):
                    walk(getattr(node, part, []) or [], prefix)

    walk(ast.parse(source).body)
    return found


def signatures(source):
    """{name: its arguments} for each function and method of a Python file that another file can call."""
    found = {}

    def walk(body, prefix=""):
        for node in body:
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                walk(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (not node.name.startswith("_") or node.name == "__init__"):
                found[prefix + node.name] = node

    walk(ast.parse(source).body)
    return found


def calls_changed(start, branch, path):
    """(functions of a file that take other arguments than before or are gone, functions where a type you wrote down is another now)."""
    try:
        old, new = (signatures(git("show", f"{ref}:{path}")) for ref in (start, branch))
    except (SyntaxError, ValueError) as e:
        return [f"this Python can't read {path}, so compare its calls yourself: {e}"], []
    says, types = [], []
    for name, was in old.items():
        now = new.get(name)
        if now is None:
            says.append(f"{name}({ast.unparse(was.args)}) is gone")
            continue
        line = f"{written(name, was)} is now {written(name, now)}"
        if shape(was) != shape(now):
            says.append(line)
        elif retyped(was, now):
            types.append(line)
    return says, types


def written(name, function):
    return f"{name}({ast.unparse(function.args)})" + (f" -> {ast.unparse(function.returns)}" if function.returns else "")


def shape(function):
    a = function.args
    names = [[x.arg for x in part] for part in (a.posonlyargs, a.args, a.kwonlyargs)]
    return names, a.vararg and a.vararg.arg, a.kwarg and a.kwarg.arg, [x and ast.dump(x) for x in (*a.defaults, *a.kw_defaults)]


def retyped(was, now):
    """A type that was written down and is another one now, in the arguments or in what comes back."""
    old, new = ([x.annotation for x in (*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs)] + [f.returns] for f in (was, now))
    return any(x is not None and (y is None or ast.dump(x) != ast.dump(y)) for x, y in zip(old, new))


def switched_off(start, branch, path):
    """What a Python test file does to its old tests from lines that change none of them."""
    try:
        old, new = (top_level(git("show", f"{ref}:{path}")) for ref in (start, branch))
    except (SyntaxError, ValueError) as e:
        return [f"this Python can't read {path}, so compare its old tests yourself: {e}"]
    again = [x for x in old if x in new and any(d not in old[x] for d in new[x])]
    says = [f"{x} is defined again or changed, so the old one no longer checks what it did" for x in again]
    says += [f"{x} is new at the top of the file, and it can switch off the old tests" for x in new
             if x not in old and (x in SWITCHES or x.startswith("the call "))]
    says += [f"{x} is new, so the old tests run on something else than before" for x in new if x not in old and x.startswith("the fixture ")]
    shared = {}
    for folder in Path(path).parents:
        for x in top_level(git("show", f"{start}:{(folder / 'conftest.py').as_posix()}", check=False).stdout):
            shared.setdefault(x, (folder / "conftest.py").as_posix())
    return says + [f"{x} is new here and takes the place of the one in {shared[x]}, for the old tests too" for x in new
                   if x not in old and x in shared and not all(d.startswith(("None ", "conftest ")) for d in new[x])]


def branch_is_clean(split, agent):
    """Print what one branch did outside its files and to the old tests; True when there is nothing to answer for."""
    start = git("merge-base", split["base"], agent["branch"]).strip()
    changed = [x for x in git("diff", "--name-only", "--no-renames", "-z", start, agent["branch"]).split("\0") if x]
    foreign = [x for x in changed if not owned(x, agent["owns"])]
    print(f"{agent['name']} ({agent['branch']}): {len(changed)} {'file' if len(changed) == 1 else 'files'} changed")
    for x in foreign:
        print(f"   not its own: {x}")
    before = set(git("ls-tree", "-r", "--name-only", "-z", start).split("\0"))
    now = set(git("ls-tree", "-r", "--name-only", "-z", agent["branch"]).split("\0"))
    edited = recalled = False
    for x in changed:
        if x.endswith(".py") and x in before and x in now and not owned(x, split["tests"]):
            says, types = calls_changed(start, agent["branch"], x)
            if types:
                print(f"   changed a type in a call, in {x}. Read it, because the other agents built against the old one:")
                print("\n".join("      " + line for line in types))
            if says:
                recalled = True
                print(f"   changed a call the other agents build against, in {x}:")
                print("\n".join("      " + line for line in says))
        if x not in before or not owned(x, split["tests"]):
            continue
        if x not in now:
            print(f"   deleted a test file: {x}")
            edited = True
            continue
        removed, inserted = test_edits(start, agent["branch"], x)
        if removed:
            edited = True
            print(f"   changed tests that were there before, in {x}:")
            print("\n".join("      " + line for line in removed))
        off = switched_off(start, agent["branch"], x) if x.endswith(".py") else []
        if off:
            edited = True
            print(f"   old tests that no longer run as they were, in {x}:")
            print("\n".join("      " + line for line in off))
        if inserted:
            print(f"   added lines between old tests, in {x}. Read them, because a skip hides there:")
            print("\n".join("      " + line for line in inserted))
    if not foreign and not edited:
        print("   only its own files, and no old test changed")
    return not foreign and not edited and not recalled


def run_setup(setup, folder):
    if not setup:
        return
    r = subprocess.run(setup, shell=True, cwd=folder, capture_output=True, text=True, errors="replace")
    if r.returncode:
        stop(f"the setup command failed: {setup}\n" + "\n".join((r.stdout + r.stderr).splitlines()[-15:]))


def passes(command, folder, shell=False):
    try:
        r = subprocess.run(command, shell=shell, cwd=folder, capture_output=True, text=True, errors="replace")
    except OSError as e:
        stop(f"the test command did not start: {e}")
    return r.returncode == 0, (r.stdout + r.stderr).rstrip().splitlines()


def merge(split, agents, tmp):
    """(a throwaway folder with these agents' branches merged onto the base, None), or (None, why they don't merge)."""
    folder = Path(tempfile.mkdtemp(dir=tmp)) / "repo"
    git("worktree", "add", "-q", "--detach", str(folder), split["base"])
    for a in agents:
        r = git("-c", "user.name=merge check", "-c", "user.email=merge-check@localhost", "-c", "commit.gpgsign=false",
                "merge", "--no-ff", "--no-verify", "-q", "-m", f"merge {a['branch']}", a["branch"], cwd=folder, check=False)
        if r.returncode:
            files = git("diff", "--name-only", "--diff-filter=U", cwd=folder).split()
            return None, f"{a['branch']} does not merge: {', '.join(files) or r.stderr.strip()}"
    return folder, None


def refuse_another_copy(command, folder):
    """Stop when the Python that runs the tests has this repo installed from another folder of it (pip install -e)."""
    if not re.fullmatch(r"python[\d.]*", Path(command[0]).name):
        return
    r = subprocess.run([command[0], "-c", EDITABLE], cwd=folder, capture_output=True, text=True)
    ours = [Path(x[len("worktree "):]).resolve() for x in git("worktree", "list", "--porcelain").splitlines() if x.startswith("worktree ")]
    for url in r.stdout.split():
        source = Path(unquote(urlparse(url).path)).resolve()
        if source != folder.resolve() and any(source == x or x in source.parents for x in ours):
            stop(f"{command[0]} has this project installed from {source} (pip install -e), so your tests could run that folder's\n"
                 "code in place of the merged code. Install the project in each throwaway folder: in split.json, beside \"base\", add\n"
                 "   \"setup\": \"python3 -m venv .venv && .venv/bin/python -m pip install -q -e .\",\n"
                 "with your own install command, and name .venv/bin/python in place of python3 in your test commands.")


def skipped(lines):
    """How many tests the last lines say did not run. Jest and Vitest count files too, on lines of their own."""
    last = " ".join(x for x in lines[-20:] if not x.lstrip().startswith(("Test Suites", "Test Files")))
    return sum(int(a or b) for a, b in re.findall(rf"\b(\d+) {LEFT_OUT}\b|\b{LEFT_OUT}=(\d+)", last))


def failed(lines):
    """The failing tests, by name, when the test tool prints them the way pytest does."""
    names = [x.split(" - ")[0][len("FAILED "):] for x in lines if x.startswith("FAILED ")]
    return f": {', '.join(names)}" if names else ""


def its_code(split, agent, folder):
    """One file the agent changed that holds code and no test."""
    start = git("merge-base", split["base"], agent["branch"]).strip()
    for x in git("diff", "--name-only", "--no-renames", "-z", start, agent["branch"]).split("\0"):
        if x and not owned(x, split["tests"]) and not x.endswith(NOT_CODE) and (folder / x).is_file():
            return x
    return None


def tests_run_this_copy(split, agent, command, folder):
    """Break the agent's file on purpose: tests that still pass don't run it."""
    name = its_code(split, agent, folder)
    if not name:
        return True
    path = folder / name
    whole = path.read_bytes()
    path.write_bytes(b")(\n" + whole)
    try:
        still, _ = passes(agent.get("check") or command, folder, shell=bool(agent.get("check")))
    finally:
        path.write_bytes(whole)
    if still:
        print(f"   {agent['name']}'s tests still pass with a syntax error in {name}: they never load it, or they run another copy of your code")
    return not still


def merged_is_clean(split, command, setup, tmp):
    agents = split["agents"]
    folder, conflict = merge(split, agents, tmp)
    if conflict:
        print(f"merged: {conflict}. No test was run.")
        return False
    print(f"merged: {len(agents)} branches onto {split['base']}, no conflict", flush=True)
    alone_in = {a["name"]: merge(split, [a], tmp)[0] for a in agents if a.get("check")}
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: run_setup(setup, x), [folder, *filter(None, alone_in.values())]))
    refuse_another_copy(command, folder)
    ok, lines = passes(command, folder)
    shown = [x for x in lines if not re.fullmatch(r"[.a-zA-Z]+ +\[ *\d+%\]", x)]  # pytest's rows of dots
    print("\n".join("   " + line for line in shown[-3 if ok else -15:]))
    left_out, allowed = skipped(lines), split.get("skips", 0)
    if not ok:
        print("   the merged code fails its tests")
    elif left_out > allowed:
        ok = False
        print(f"   {left_out} {'test' if left_out == 1 else 'tests'} did not run, and split.json allows {allowed}. Find who skipped them, or set \"skips\" when they are yours")
    else:
        ok = all([tests_run_this_copy(split, a, command, folder) for a in agents])
        if ok:
            print("   every test passes on the merged code, and fails when an agent's file is broken on purpose")
    for a in agents:
        if not a.get("check"):
            continue
        own = alone_in[a["name"]]
        alone, said = passes(a["check"], own, shell=True) if own else (False, [])
        together, said_merged = passes(a["check"], folder, shell=True)
        if together and not alone:
            print(f"   {a['name']}'s own tests fail on its branch and pass merged, so they need another agent's file{failed(said)}")
        elif not together and not alone:
            print(f"   {a['name']}'s own tests fail on its branch and merged{failed(said_merged)}")
        elif not together:
            others = [b for b in agents if b is not a]
            guilty = []
            for b in others:
                pair, _ = merge(split, [a, b], tmp)
                if pair:
                    run_setup(setup, pair)
                    if not passes(a["check"], pair, shell=True)[0]:
                        guilty.append(b["name"])
            print(f"   {a['name']}'s own tests pass on its branch and fail once merged with "
                  f"{' or '.join(guilty) or 'the others'}{failed(said_merged)}")
    return ok


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage="python3 scripts/merge_check.py [--split FILE] [--setup COMMAND] -- your test command")
    p.add_argument("--split", default="split.json", help="another file than split.json")
    p.add_argument("--setup", help="a command to run first in each throwaway worktree, such as 'npm ci', in place of the one in split.json")
    p.add_argument("--agent", help="check one agent's branch against its files, and run nothing")
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if git("rev-parse", "--is-inside-work-tree", check=False).returncode:
        stop("this folder is not a git repo.")
    split = read_split(Path(a.split))
    agents = split["agents"]
    if a.agent:
        agents = [x for x in agents if x["name"] == a.agent]
        if not agents:
            stop(f"{a.split} names no agent {a.agent}.")
    elif not command:
        stop("name your test command after --, such as: python3 scripts/merge_check.py -- npm test")
    refuse_uncommitted(agents)
    split["base"] = here(split["base"])
    for x in agents:
        x["branch"] = here(x["branch"])
    clean = [branch_is_clean(split, x) for x in agents]
    if not a.agent:
        tmp = tempfile.mkdtemp(prefix="merge-check-")
        try:
            clean.append(merged_is_clean(split, command, a.setup or split.get("setup"), tmp))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            git("worktree", "prune")
    print("clean" if all(clean) else "not clean: see above")
    print("Now read the tests each agent wrote, because they settle what your spec left open:")
    for x in agents:
        print(f"   git diff {split['base']}...{x['branch']} -- {' '.join(split['tests'])}")
    return 0 if all(clean) else 1


if __name__ == "__main__":
    sys.exit(main())
