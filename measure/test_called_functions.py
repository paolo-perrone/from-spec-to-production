"""Tests of starter/scripts/called_functions.py: the functions we pasted after our 8 changes, the forms of a call and of a definition it
knows, and every diff or folder it refuses to judge."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "starter" / "scripts" / "called_functions.py"
sys.path[:0] = [str(ROOT / "starter-test"), str(SCRIPT.parent)]
import called_functions  # noqa: E402
import make_inputs  # noqa: E402

ZERO = ROOT / "shift" / "second"        # the $0 change


def run(folder, *args):
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    assert "Traceback" not in r.stderr, r.stderr
    return r.returncode, r.stdout + r.stderr


def listed(out):
    """{name: its places}"""
    return {m[1]: re.findall(r"defined at (\S+)", m[2]) for m in re.finditer(r"^([\w$]+)(?:   \(.*\))?\n((?:   .*\n)+)", out, re.M)}


def git(folder, *args):
    who = ["-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
    return subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True, text=True, encoding="utf-8").stdout


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "my repo"
    folder.mkdir()
    git(folder, "init", "-q")
    return folder


def change(repo, before, after, *flags):
    """Commit the files of before, then those of after, and save the diff between the 2 beside the repo."""
    for files in (before, after):
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "x")
    diff = repo.parent / "change.diff"
    diff.write_text(git(repo, "diff", *flags, "HEAD^", "HEAD"), encoding="utf-8")
    return diff


def test_the_plain_diff_of_the_0_dollar_change_lacks_record_metrics_and_the_whole_one_does_not():
    code, out = run(ROOT, ZERO / "record" / "change.diff", "--at", "927aae2")
    assert code == 1 and listed(out)["_record_metrics"] == ["gateway/app.py:121"], out
    assert "called at gateway/app.py:303: _record_metrics(latency_ms=latency_ms, cost_usd=cost_usd)" in out
    code, out = run(ROOT, ZERO / "reread" / "change-whole-functions.diff", "--at", "927aae2")
    assert code == 1 and "_record_metrics" not in listed(out), out


# what it lists beside the functions make_inputs.py pasted. clock is a function handed to create_app, and get a dict's
EXTRA = {"1": {"clock"}, "4": {"clock", "get"}, "8": {"clock"}}


@pytest.mark.parametrize("n", make_inputs.CHANGES)
def test_it_finds_every_function_we_pasted_after_our_8_changes(tmp_path, n):
    base, plain, _, _ = make_inputs.CHANGES[n]
    whole = ROOT / "starter-test" / "changes" / make_inputs.NAMES.get(n, Path(plain).name)
    diff, _, pasted = whole.read_text(encoding="utf-8").partition("\n" + make_inputs.TITLE)
    names = dict(re.findall(r"^\S+, line \d+:\n\s*def (\w+)()", pasted, re.M))
    assert len(names) == {"1": 4, "2": 1, "4": 5, "5": 1, "8": 5}.get(n, 0)
    (tmp_path / "change.diff").write_text(diff + "\n", encoding="utf-8")
    code, out = run(ROOT, tmp_path / "change.diff", "--at", base)
    assert set(listed(out)) == set(names) | EXTRA.get(n, set()) and code == bool(listed(out)), out
    code, out = run(ROOT, whole, "--at", base)      # with our pasted functions at the end, they count as shown
    assert set(listed(out)) == EXTRA.get(n, set()), out


def test_it_looks_in_the_commit_it_is_given_and_in_the_files_of_now_without_one(repo):
    diff = change(repo, {"a.py": "x = 1\n", "b.py": "def cost():\n    return 1\n"}, {"a.py": "x = cost()\n"})
    (repo / "b.py").write_text("\n\ndef cost():\n    return 1\n")
    assert listed(run(repo, diff, "--at", "HEAD")[1]) == {"cost": ["b.py:1"]}
    assert listed(run(repo, diff)[1]) == {"cost": ["b.py:3"]}
    (repo / "b.py").write_text("")
    code, out = run(repo, diff)
    assert code == 0 and "1 this repo doesn't define" in out
    (repo / "sub").mkdir()
    assert listed(run(repo / "sub", diff, "--at", "HEAD")[1]) == {"cost": ["b.py:1"]}


def test_a_function_the_diff_cuts_short_is_listed_and_a_whole_one_is_not(repo):
    helper = "def helper():\n    a = 1\n    b = 2\n    c = 3\n    d = 4\n    return a\n"
    before = {"a.py": "def f():\n    return 1\n\n\n" + helper}
    diff = change(repo, before, {"a.py": "def f():\n    return helper()\n\n\n" + helper}, "-W")
    assert "+    return helper()" in diff.read_text() and " def helper():" in diff.read_text() and "return a" not in diff.read_text()
    code, out = run(repo, diff)
    assert code == 1 and "helper   (the diff shows only a part of it)" in out
    diff.write_text(git(repo, "diff", "-U99", "HEAD^", "HEAD"))
    assert run(repo, diff)[0] == 0


def test_a_method_is_listed_when_the_diff_shows_another_function_of_its_name(repo):
    old = {"a.py": "class A:\n    def save(self):\n        return 1\n\n    def go(self, db):\n        return 1\n", "b.py": "class B:\n    def save(self):\n        return 2\n"}
    diff = change(repo, old, {"a.py": old["a.py"].replace("db):\n        return 1", "db):\n        return db.save()")}, "-W")
    code, out = run(repo, diff)
    assert code == 1 and "save   (the diff shows another save)" in out and listed(out) == {"save": ["b.py:2"]}
    diff.write_text(diff.read_text().replace("db.save()", "self.save()"))
    assert run(repo, diff)[0] == 0


def test_an_import_under_another_name_is_followed(repo):
    diff = change(repo, {"a.py": "from b import cost as c\n" + "\n" * 9 + "x = 1\n", "b.py": "def cost():\n    return 1\n"}, {"a.py": "from b import cost as c\n" + "\n" * 9 + "x = c()\n"})
    assert listed(run(repo, diff)[1]) == {"cost": ["b.py:1"]}


@pytest.mark.parametrize("name, before, after, called, place", [
    ("a.js", "const add = (a, b) => {\n  return a + b\n}\n", "run(`x ${add(1, 2)}`)\n", "add", 1),
    ("a.go", "func (s *Server) Load(id int) int {\n\treturn id\n}\n", "func main() {\n\ts.Load(1)\n}\n", "Load", 1),
    ("A.java", "class A {\n  static int cost(int a) {\n    return a;\n  }\n}\n", "    return cost(1);\n", "cost", 2),
])
def test_other_languages_roughly(repo, name, before, after, called, place):
    new = "new" + Path(name).suffix
    assert listed(run(repo, change(repo, {name: before}, {new: after}))[1]) == {called: [f"{name}:{place}"]}


def test_the_forms_of_a_definition():
    for ext, line, name in [
        (".py", "    async def g(", "g"), (".py", "class A(B):", "A"), (".py", "h = lambda x: x", "h"), (".py", "    return f(x)", None), (".py", "x = f(y)", None),
        (".js", "export default function main() {", "main"), (".js", "  render(x) {", "render"), (".js", "  it('x', () => {", None), (".js", "  if (foo(x)) {", None),
        (".ts", "  private async load(a: string): Promise<X[]> {", "load"), (".rs", "    pub(crate) fn go<'a>(x: &'a str) {", "go"), (".rb", "  def self.call(x)", "call"),
        (".c", "static int *parse(const char *s)", "parse"), (".c", "int parse(const char *s);", None), (".cpp", "void Foo::bar(int x) {", "bar"),
        (".cs", "  public async Task<int> Go(int x)", "Go"), (".java", "    return cost(a)", None), (".java", "    } else if (a) {", None),
    ]:
        assert called_functions.defines(line, ext) == name, line


def test_the_forms_of_a_call():
    for ext, line, names in [
        (".py", "x = f(a, 'g(', \"h(\")  # k(", {"f": False}), (".py", 'log(f"{cost(x)} it(s)")', {"log": False, "cost": False}),
        (".py", "self.put(a.get(1))", {"put": False, "get": True}), (".py", "the cost (in USD)", {}), (".py", "if not(a): return(b)", {}), (".py", "def f(x=g()):", {"g": False}),
        (".js", "this.go(); b.run() // no(", {"go": False, "run": True}), (".c", "  foo (x); p->bar(y); /* z( */", {"foo": False, "bar": True}),
        (".rs", "let v = Foo::new(1); it.collect::<Vec<u8>>()", {"new": True, "collect": True}),
    ]:
        assert called_functions.calls(line, ext) == names, line


def test_a_file_with_no_code_is_named_and_not_read(repo):
    code, out = run(repo, change(repo, {"a.md": "x\n", "b.py": "def cost():\n    return 1\n"}, {"a.md": "call cost() first\n"}))
    assert code == 0 and "0 called names" in out and "Not read, because they hold no code: a.md" in out


def test_a_diff_with_windows_line_ends_colors_or_utf_16_reads_the_same(repo):
    diff = change(repo, {"café.py": "x = 1\n", "b.py": "def cost():\n    return 1\n"}, {"café.py": "x = cost()\n"})
    text = diff.read_text(encoding="utf-8")
    assert '"b/caf\\303\\251.py"' in text
    for data in (text.encode(), text.replace("\n", "\r\n").encode(), text.replace("+x", "\x1b[32m+x\x1b[m").encode(), text.encode("utf-16")):
        diff.write_bytes(data)
        code, out = run(repo, diff)
        assert code == 1 and listed(out) == {"cost": ["b.py:1"]} and "called at café.py:1" in out, out


def test_it_says_in_one_line_why_it_cannot_judge(repo, tmp_path):
    diff = change(repo, {"a.py": "x = 1\n"}, {"a.py": "x = cost()\n"})
    for name, text in {"empty": "", "prose": "a letter\nwith cost() in it\n", "merge": "diff --cc a.py\n@@@ -1,1 -1,1 +1,1 @@@\n++x\n"}.items():
        (tmp_path / name).write_text(text)
    other = tmp_path / "other repo"
    other.mkdir()
    git(other, "init", "-q")
    outside = tmp_path / "no repo"
    outside.mkdir()
    for folder, args, why in [(repo, ["none.diff"], "none.diff can't be read"), (repo, [tmp_path / "empty"], "is empty"), (repo, [tmp_path / "prose"], "holds no changed line"),
                              (repo, [tmp_path / "merge"], "combined diff of a merge"), (outside, [diff], "in no git repo"),
                              (repo, [diff, "--at", "nowhere"], "has no commit nowhere"), (other, [diff], "none of the files this diff changes")]:
        code, out = run(folder, *args)
        assert code == 2 and out.startswith("Can't judge: ") and why in out and out.count("\n") == 1, out


def bodies(folder, *args):
    """(exit code, stdout, stderr, {name: (label, body)}) of --bodies"""
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args), "--bodies"], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    assert "Traceback" not in r.stderr, r.stderr
    return r.returncode, r.stdout, r.stderr, pasted_functions(r.stdout)


def pasted_functions(text):
    parts = re.split(r"^(\S+), line (\d+):\n", text, flags=re.M)[1:]
    return {re.search(r"(?:def|function) (\w+)", code)[1]: (f"{file}:{line}", code.strip("\n")) for file, line, code in zip(parts[::3], parts[1::3], parts[2::3])}


def test_bodies_prints_record_metrics_for_the_plain_diff_of_the_0_dollar_change():
    code, out, err, got = bodies(ROOT, ZERO / "record" / "change.diff", "--at", "927aae2")
    assert code == 1 and out.startswith("\n" + make_inputs.TITLE + "\n\ngateway/app.py, line 51:\ndef _compute_cost_usd(") and called_functions.TITLE == make_inputs.TITLE
    assert "\n\ngateway/app.py, line 121:\n    def _record_metrics(\n" in out and out.endswith("\n") and not out.endswith("\n\n")
    assert got["_record_metrics"][1].endswith('metrics["cost_usd_total"] += cost_usd')
    assert set(got) == {"_compute_cost_usd", "_log_request", "_json_response", "_record_metrics", "other_model"} and set(listed(err)) == {"generate", "clock"}
    assert "Bodies printed: 5. Left to you: 2." in err and "a body may be old and its line number off: gateway/app.py in 927aae2" in err


# of the functions make_inputs.py pasted, those --bodies leaves to the reader, because the repo defines the name more than once
LEFT = {"1": {"generate"}, "2": {"from_env"}, "4": {"generate"}, "8": {"generate"}}


@pytest.mark.parametrize("n", make_inputs.CHANGES)
def test_bodies_prints_the_same_text_we_pasted_after_our_8_changes(tmp_path, n):
    base, plain, _, _ = make_inputs.CHANGES[n]
    diff, _, pasted = (ROOT / "starter-test" / "changes" / make_inputs.NAMES.get(n, Path(plain).name)).read_text(encoding="utf-8").partition("\n" + make_inputs.TITLE)
    (tmp_path / "change.diff").write_text(diff + "\n", encoding="utf-8")
    _, out, err, got = bodies(ROOT, tmp_path / "change.diff", "--at", base)
    ours = pasted_functions(pasted)
    assert {name: code for name, (_, code) in got.items()} == {name: code for name, (_, code) in ours.items() if name not in LEFT.get(n, set())}
    assert set(listed(err)) == LEFT.get(n, set()) | EXTRA.get(n, set()) and bool(out) == bool(got)
    (tmp_path / "change.diff").write_text(diff + "\n" + out, encoding="utf-8")
    code, out, err, got = bodies(ROOT, tmp_path / "change.diff", "--at", base)
    assert out == "" and set(listed(err)) == LEFT.get(n, set()) | EXTRA.get(n, set())


def test_bodies_can_be_appended_to_the_diff_it_reads(repo):
    diff = change(repo, {"a.py": "x = 1\n", "b.js": "class A {\n  render(x) {\n    return 'é'\n  }\n}\n"}, {"a.py": "x = a.render(1)\n"})
    before, command = diff.read_text(encoding="utf-8"), f'"{sys.executable}" "{SCRIPT}" "{diff}" --bodies >> "{diff}"'
    r = subprocess.run(command, shell=True, cwd=repo, capture_output=True, text=True, encoding="utf-8")
    after = before + f"\n{called_functions.TITLE}\n\nb.js, line 2:\n  render(x) {{\n    return 'é'\n  }}\n"
    assert r.returncode == 1 and diff.read_text(encoding="utf-8") == after, r.stderr
    assert "Called on an object, so check that it is the right one: render at b.js:2" in r.stderr
    r = subprocess.run(command, shell=True, cwd=repo, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and diff.read_text(encoding="utf-8") == after and "1 the diff shows" in r.stderr


def test_bodies_come_from_the_commit_or_from_the_files_of_now(repo):
    diff = change(repo, {"a.py": "x = 1\n", "b.py": "def cost():\n    return 1\n"}, {"a.py": "x = cost()\n"})
    (repo / "b.py").write_text("\n\ndef cost():\n    return 2\n")
    assert bodies(repo, diff, "--at", "HEAD")[3] == {"cost": ("b.py:1", "def cost():\n    return 1")}
    _, _, err, got = bodies(repo, diff)
    assert got == {"cost": ("b.py:3", "def cost():\n    return 2")} and "may be old" not in err
    assert "may be old" in bodies(repo, diff, "--at", "HEAD^")[2]
    assert git(repo, "status", "--porcelain").split() == ["M", "b.py"]


def test_bodies_sets_tests_aside_and_leaves_two_definitions_to_the_reader(repo):
    one = "def cost():\n    return 1\n"
    diff = change(repo, {"a.py": "x = 1\n", "z/b.py": one, "tests/c.py": one}, {"a.py": "x = cost()\n"})
    assert bodies(repo, diff)[3] == {"cost": ("z/b.py:1", one.strip())}
    diff = change(repo, {"a.py": "x = 1\n", "y.py": one}, {"a.py": "x = cost()\n"})
    code, out, err, _ = bodies(repo, diff)
    assert code == 1 and out == "" and listed(err) == {"cost": ["y.py:1", "z/b.py:1", "tests/c.py:1"]}
    git(repo, "rm", "-q", "y.py", "z/b.py")
    code, out, err, _ = bodies(repo, diff)
    assert code == 1 and out == "" and listed(err) == {"cost": ["tests/c.py:1"]}
    old = {"a.py": "class A:\n    def save(self):\n        return 1\n\n    def go(self, db):\n        return 1\n", "b.py": "class B:\n    def save(self):\n        return 2\n"}
    diff = change(repo, old, {"a.py": old["a.py"].replace("db):\n        return 1", "db):\n        return db.save()")}, "-W")
    assert bodies(repo, diff)[1] == ""      # the diff shows one save, and b.py holds another


def test_the_listing_shows_the_3_nearest_places_and_counts_the_rest(repo):
    one = "def cost():\n    return 1\n"
    places = ["a/deep/other.py", "a/far/x.py", "b/x.py", "a/deep/test_x.py", "c/x.py"]
    diff = change(repo, {"a/deep/a.py": "x = 1\n", **dict.fromkeys(places, one)}, {"a/deep/a.py": "x = cost()\n"})
    code, out = run(repo, diff)
    assert listed(out) == {"cost": ["a/deep/other.py:1", "a/far/x.py:1", "b/x.py:1"]} and "\n   and 2 more places\n" in out
    git(repo, "rm", "-q", "c/x.py")
    assert "\n   and 1 more place\n" in run(repo, diff)[1]


def test_what_a_test_path_is():
    for path in ["test_a.py", "a/test_b.py", "a/b_test.go", "tests/a.py", "a/tests/b/c.py", "conftest.py", "a/fakes/b.py", "a/fakes.py", "a.spec.ts", "a/b.test.js", "src/test/A.java"]:
        assert called_functions.is_test(path), path
    for path in ["a.py", "latest/a.py", "contest.py", "a/attest_b.py", "checker-test/a.py", "spec.py", "testing.py"]:
        assert not called_functions.is_test(path), path


@pytest.mark.parametrize("ext, text, first, last", [
    (".py", "@cache\n@retry(\n    times=2,\n)\ndef f():\n    return 1\n\n\nx = 1", 1, 6), (".py", "x = 1\ndef f(\n    a,\n):\n    return a\ny = 2", 2, 5),
    (".js", "function f() {\n  return 1\n}\nx()", 1, 3), (".go", "func f() {\n\treturn\n}", 1, 3), (".rb", "def f\n  1\nend\nx", 1, 3), (".c", "int f(int a)\n{\n  return a;\n}\n", 1, 4),
    (".py", "def f():\n    a = 1\n# a remark\n    return a", 0, 0), (".py", 'def f():\n    return """a\nb"""\n', 0, 0), (".rs", "fn f<T>(a: T)\nwhere\n    T: X,\n{\n    a\n}", 0, 0),
])
def test_a_body_is_whole_or_left_to_the_reader(ext, text, first, last):
    lines = text.split("\n")
    k = next(i for i, line in enumerate(lines) if called_functions.defines(line, ext) == "f")
    assert called_functions.to_paste(lines, k, ext) == ((first, "\n".join(lines[first - 1:last])) if first else None)
