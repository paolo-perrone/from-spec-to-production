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
