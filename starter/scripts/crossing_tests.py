#!/usr/bin/env python3
"""Find the tests that reach into another agent's file, before any agent starts. For Python repos tested with pytest.

    .venv/bin/python scripts/crossing_tests.py

Run it from the top folder of your repo, on the code the agents will start from, with the Python that has your project and
pytest installed. It reads split.json there, who owns what (scripts/merge_check.py shows the form).

It runs each agent's own tests on the placeholders and lists every call one of them makes into a file another agent owns,
with what the placeholder answered. Read each line with one question: will the finished file give the same answer? If not,
that test fails in its owner's worktree until the merge, whatever the owner builds. Name it in the request. A test where one
call got the same answer for 2 different questions comes first, because that is how a placeholder gives itself away.

A test can also fail today inside its own agent's unbuilt file, before it reaches another one. The script can't tell whether
that one waits for the merge, so it names it. Read what the finished file will call.

Tests no agent owns can wait for the merge as well. It runs those too, and lists the ones that fail today and call into an
agent's file.

It lists the Python functions a test ran, in the test's own process. 3 things aren't there: a call the placeholder's own answer kept
from happening, a constant read from another agent's file, and what a program started by the test does. So read the code the
test sends its request through as well. Exit code 0: the list is made. 2: it could not run, and says why.
"""
import argparse
import contextlib
import io
import json
import sys
import threading
from importlib.metadata import distributions
from pathlib import Path
from urllib.parse import unquote, urlparse


def stop(message):
    print(f"Can't list the tests: {message}", file=sys.stderr)
    sys.exit(2)


def owner(path, agents):
    return next((a["name"] for a in agents for p in a["owns"] if path == p or (p.endswith("/") and path.startswith(p))), None)


def only_this_folder(root):
    """An environment made with pip install -e in another copy of the repo would lend its files to this one: take it out."""
    records = [json.loads(d.read_text("direct_url.json") or "{}") for d in distributions()]
    sources = {Path(unquote(urlparse(r["url"]).path)).resolve() for r in records if r.get("dir_info", {}).get("editable")}
    if root not in sources:
        sys.meta_path[:] = [f for f in sys.meta_path if not getattr(f, "__module__", "").startswith("__editable__")]
        sys.path[:] = [p for p in sys.path if not any(Path(p).resolve() == s or s in Path(p).resolve().parents for s in sources)
                       or "site-packages" in p]


def short(value):
    """A value as it reads in code, cut to fit a line; "..." for an object, whose repr says little."""
    if isinstance(value, tuple):
        return f"({', '.join(short(x) for x in value)})"
    if not isinstance(value, (str, int, float, type(None))):
        return "..."
    text = repr(value)
    return text if len(text) <= 24 else f"{text[:12]}...{text[-1]}"


class Recorder:
    """A pytest plugin: for each test, the calls it makes into files that split.json gives to an agent."""

    def __init__(self, root, agents):
        self.root, self.agents, self.test, self.calls, self.known = root, agents, None, {}, {}
        self.failed, self.unread = set(), []

    def file(self, name):
        if name not in self.known:
            path = Path(name)
            inside = path.is_absolute() and self.root in path.resolve().parents
            self.known[name] = path.resolve().relative_to(self.root).as_posix() if inside else None
        return self.known[name]

    def profile(self, frame, event, arg):
        if event != "return" or self.test is None:
            return
        code = frame.f_code
        path = self.file(code.co_filename)
        if path is None or code.co_name.startswith("<") or owner(path, self.agents) is None:
            return
        given = [frame.f_locals.get(x) for x in code.co_varnames[:code.co_argcount] if x != "self"]
        shown = f"{code.co_name}({', '.join(short(x) for x in given)})"
        call = f"{shown}, which starts it" if code.co_name == "__init__" else f"{shown} answered {short(arg)}"
        # what is compared: a placeholder that answers None, or an object, says nothing here
        self.calls[self.test].setdefault(path, {})[call] = (code.co_name, short(arg)) if isinstance(arg, (str, int, float, tuple)) else None

    def pytest_runtest_logstart(self, nodeid):
        self.test = nodeid
        self.calls[nodeid] = {}

    def pytest_runtest_logfinish(self, nodeid):
        self.test = None

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.add(report.nodeid)

    def pytest_collectreport(self, report):
        if report.failed:
            self.unread.append(report.nodeid)


def same_answer(calls):
    """The function that gave one answer to 2 different questions in these calls, or None."""
    seen = set()
    for told in filter(None, (told for of_file in calls.values() for told in of_file.values())):
        if told in seen:
            return told[0]
        seen.add(told)
    return None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="split.json", help="another file than split.json")
    a = p.parse_args(argv)
    try:
        import pytest
    except ImportError:
        stop(f"{sys.executable} has no pytest. Run this with the Python your project is installed in, such as .venv/bin/python.")
    try:
        split = json.loads(Path(a.split).read_text(encoding="utf-8"))
        agents, places = split["agents"], split["tests"]
        files = [x for g in agents for x in g["owns"] if any(x == t or (t.endswith("/") and x.startswith(t)) for t in places)]
    except FileNotFoundError:
        stop(f"there is no {a.split} in this folder. Copy the form at the top of scripts/merge_check.py.")
    except (ValueError, KeyError, TypeError) as e:
        stop(f"{a.split} is not in the form scripts/merge_check.py shows: {e!r}")
    missing = [x for x in files if not Path(x).exists()]
    if missing or not files:
        stop(f"these tests are not here: {', '.join(missing)}" if missing else f"no agent in {a.split} owns a test file.")
    root = Path.cwd().resolve()
    only_this_folder(root)
    sys.path.insert(0, str(root))
    sys.dont_write_bytecode = True
    seen, said = Recorder(root, agents), io.StringIO()
    threading.setprofile(seen.profile)
    sys.setprofile(seen.profile)
    try:
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = pytest.main([*places, "-q", "-p", "no:cacheprovider", "--continue-on-collection-errors"], plugins=[seen])
    finally:
        sys.setprofile(None)
        threading.setprofile(None)
    lost = [x for x in seen.unread if owner(x.split("::")[0], agents)]
    if code not in (0, 1) or not seen.calls or lost:
        stop("pytest did not run:\n" + "\n".join(said.getvalue().splitlines()[-15:]))
    code_files = {f for calls in seen.calls.values() for f in calls if f not in files}
    if not code_files:
        stop("no test ran a file that an agent owns here. The tests may run another copy of your code: install this folder first.")
    total = owned = 0
    unsure = []
    for g in agents:
        mine = [t for t in seen.calls if owner(t.split("::")[0], agents) == g["name"]]
        cross = [(t, {f: c for f, c in seen.calls[t].items() if owner(f, agents) != g["name"]}) for t in mine]
        unsure += [t for t, c in cross if not c and t in seen.failed]
        cross = sorted(((t, c) for t, c in cross if c), key=lambda x: same_answer(x[1]) is None)
        total += len(cross)
        owned += len(mine)
        print(f"{g['name']}: {len(cross)} of its {len(mine)} tests call into another agent's file")
        for t, c in cross:
            same = same_answer(c)
            print(f"   {t.split('::', 1)[1]}" + (f"   <- look here first: {same} gave 2 different questions the same answer" if same else ""))
            for f, calls in c.items():
                print("\n".join(f"      {f}: {x}" for x in calls))
    print(f"{total} of {owned} tests. For each line: will the finished file answer the same? If not, that test fails until the merge.")
    if unsure:
        print(f"can't tell yet: {len(unsure)} more fail today before any call into another agent's file. Read what their own file will call:")
        print("\n".join(f"   {t}" for t in unsure))
    waiting = {t: [f for f in c if owner(f, agents)] for t, c in seen.calls.items() if t in seen.failed and not owner(t.split("::")[0], agents)}
    waiting = {t: f for t, f in waiting.items() if f}
    if waiting:
        print(f"no agent's: {len(waiting)} more tests fail today and call into an agent's file. Run them on the merged code:")
        print("\n".join(f"   {t}: {', '.join(f)}" for t, f in waiting.items()))
    left = [x for x in seen.unread if not owner(x.split("::")[0], agents)]
    if left:
        print(f"not read, because they don't load on this code: {', '.join(left)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
