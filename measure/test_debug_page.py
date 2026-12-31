"""The blocks of docs/debug-from-logs.md that a reader edits for their own log, run as printed on our lines and on made-up ones. No model."""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "debug-from-logs.md").read_text(encoding="utf-8")
BLOCKS = [m.group(2) for m in re.finditer(r"^```(\w*)\n(.*?)^```$", PAGE, re.S | re.M) if not m.group(1)]  # the ones to run: output is ```text


def block(words):
    (found,) = [b for b in BLOCKS if words in b]
    return found


def run(script, folder):
    r = subprocess.run(["bash", "-c", script], cwd=folder, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def repo(tmp_path):
    """A folder with the log in it, so ../why lands in tmp_path."""
    folder = tmp_path / "repo"
    folder.mkdir()
    return folder


def pick(repo, statuses):
    """Step 2's block on a log with these statuses."""
    rows = [{"request_id": f"r{n}", "status": s} for n, s in enumerate(statuses)]
    (repo / "mine.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    run(block("mkdir ../why").replace("log=field-test/lines.jsonl", "log=mine.jsonl"), repo)
    return lines(repo.parent / "why" / "log.jsonl")


def test_step_2_picks_our_62_failed_lines_and_62_answered_ones_in_the_order_logged(repo):
    shutil.copytree(ROOT / "field-test", repo / "field-test")
    run(block("mkdir ../why"), repo)
    got, all_ids = lines(repo.parent / "why" / "log.jsonl"), [r["request_id"] for r in lines(ROOT / "field-test" / "lines.jsonl")]
    assert [r["status"] for r in got].count(502) == 62 and len(got) == 124
    places = [all_ids.index(r["request_id"]) for r in got]
    assert places == sorted(places)


@pytest.mark.parametrize("failed, answered, want", [(1, 9, (1, 1)), (62, 500, (62, 62)), (63, 189, (62, 62)), (314, 900, (62, 62)), (30, 10, (30, 10)), (0, 5, (0, 0))])
def test_step_2_keeps_62_failed_lines_at_most_and_as_many_answered(repo, failed, answered, want):
    got = [r["status"] for r in pick(repo, ([502] * failed + [200] * answered))]
    assert (got.count(502), got.count(200)) == want


@pytest.mark.skipif(not shutil.which("jq"), reason="jq is not installed")
def test_step_4_names_each_failed_request_the_answer_leaves_out(repo):
    pick(repo, [502] * 12 + [200] * 12)
    run(block("mv ../why/log.jsonl"), repo)  # the ids are line-1 to line-24 now, so one id is a piece of another
    ids = [r["request_id"] for r in lines(repo.parent / "why" / "log.jsonl") if r["status"] == 502]
    assert ids == [f"line-{n}" for n in range(1, 13)]
    check = "failed='\"status\": ?502'\n" + block("not in the answer")
    answer = repo.parent / "why-answer.md"
    for left_out in ([], ["line-1"], ["line-2", "line-12"]):
        answer.write_text("".join(f"{i} | both calls | PROVED | timed out | GUESS\n" for i in ids if i not in left_out), encoding="utf-8")
        assert run(check, repo).split("\n")[:-1] == [f"not in the answer: {i}" for i in left_out]


@pytest.mark.parametrize("script", ["other_run.py", "bursts.py", "second_call.py", "shorter_limit.py", "reach.py"])
def test_a_script_that_reads_our_lines_only_refuses_a_file_of_yours(script):
    r = subprocess.run(["python3", str(ROOT / "field-test" / script), "mine.jsonl"], capture_output=True, text=True)
    assert r.returncode == 1 and "reads our 661 lines and no other file" in r.stderr and r.stdout == ""


def test_the_page_prints_what_close_guesses_prints():
    said = subprocess.run(["python3", str(ROOT / "field-test" / "close_guesses.py")], capture_output=True, text=True, check=True).stdout.splitlines()
    page = [line.strip() for line in PAGE.splitlines()]
    assert all(line.strip() in page for line in said[:3])
    assert "  answered by the first call: 33, the middle one in 11.8 seconds, the slowest in 83.2" in said
    assert "  the deadlock question: 5.2 seconds" in said


def indented(words):
    """A block inside a numbered step, without the step's indent."""
    (found,) = [textwrap.dedent(b) for b in re.findall(r"^   ```\n(.*?)^   ```$", PAGE, re.S | re.M) if words in b]
    return found


def test_step_1_makes_a_folder_for_your_own_service(tmp_path):
    script = indented("around-the-failure").replace("mine=../my-failure", f"mine={tmp_path}/mine")
    assert script.count("version=part-4\n") == 1  # as the page prints it: today's code names a field first_token_ms, which the search below would count too
    run(script, ROOT)
    around = lines(tmp_path / "mine" / "logs" / "around-the-failure.jsonl")
    assert len(around) == 144 and around[43]["request_id"].startswith("3468d881") and around[43]["status"] == 502  # line 44, so 43 before it
    asked = {q["request_id"]: q["prompt"] for q in lines(tmp_path / "mine" / "logs" / "questions.jsonl")}
    same = [r for r in lines(tmp_path / "mine" / "logs" / "another-day.jsonl") if asked[r["request_id"]] == asked[around[43]["request_id"]]]
    assert [r["status"] for r in same] == [502, 200, 200]  # the look-up the issue is built on
    assert run("git status --porcelain && git log --oneline | wc -l", tmp_path / "mine").split() == ["1"]
    assert (tmp_path / "mine" / "gateway" / "gemini.py").is_file() and (tmp_path / "mine" / "deploy" / "cloud-run.sh").is_file()
    search = indented("bearer").replace("../my-failure", f"{tmp_path}/mine")
    found = run(search, ROOT).splitlines()  # what the page says of ours: names of service accounts and nothing else
    assert (len(found), sum("/deploy/" in x for x in found)) == (169, 1) and all(x.endswith("gserviceaccount.com") for x in found)
    bad = ["API_KEY=abc", "ask jo@example.com", 'x "password": "hunter2"', "SLACK_TOKEN=xoxb-1", "AKIAIOSFODNN7EXAMPLE", "postgres://app:pw@db/x", "Authorization: Bearer abcdefgh1",
           r'{"m": "{\"password\": \"hunter2\"}"}', "{'token': 'abc'}",  # JSON inside a JSON line, and a Python dict
           "SECRET_KEY=abc", "STRIPE_SECRET_KEY=abc", "DB_PASSWORD_PROD=abc", "PASSWORD        = abc", 'os.environ.get("API_KEY", "sk-' + "a1" * 10 + '")', "sk-" + "b2" * 10]
    (tmp_path / "mine" / "notes.txt").write_text("\n".join(bad + ["max_tokens=5", "nothing here", "a" * 300 + " late@example.com"]) + "\n", encoding="utf-8")
    found = run(search, ROOT)
    assert [n for n in range(1, len(bad) + 4) if f"notes.txt:{n}:" in found] == [*range(1, len(bad) + 1), len(bad) + 3] and "late@example.com" in found


@pytest.mark.skipif(not shutil.which("jq"), reason="jq is not installed")
def test_step_2_makes_a_file_of_a_cloud_logging_export():
    export = [{"timestamp": "t1", "severity": "ERROR", "jsonPayload": {"request_id": "a", "status": 502}},
              {"timestamp": "t2", "severity": "ERROR", "textPayload": "Traceback"},
              {"timestamp": "t3", "severity": "INFO", "httpRequest": {"status": 500, "remoteIp": "1.2.3.4", "userAgent": "x"}}]
    got = []
    for name in ("../day.jsonl", "../day-everything.jsonl"):
        jq = re.search(r"jq -c '([^']+)' > " + re.escape(name) + "$", PAGE, re.M).group(1)
        r = subprocess.run(["jq", "-c", jq], input=json.dumps(export), capture_output=True, text=True, check=True)
        got.append([json.loads(x) for x in r.stdout.splitlines()])
    assert got[0] == [{"timestamp": "t1", "severity": "ERROR", "request_id": "a", "status": 502}]
    assert got[1] == [{"timestamp": "t1", "severity": "ERROR", "line": {"request_id": "a", "status": 502}},
                      {"timestamp": "t2", "severity": "ERROR", "text": "Traceback"}, {"timestamp": "t3", "severity": "INFO", "request": {"status": 500}}]


def test_step_1_hashes_keep_the_look_ups_and_hide_the_questions(repo):
    shutil.copytree(ROOT / "field-test", repo / "field-test")
    run(indented("hmac.new"), repo)
    asked, hashed = lines(ROOT / "field-test" / "questions.jsonl"), lines(repo.parent / "questions-hashed.jsonl")
    assert [(q["run"], q["request_id"]) for q in asked] == [(h["run"], h["request_id"]) for h in hashed]
    pairs = {(q["prompt"], h["prompt"]) for q, h in zip(asked, hashed)}
    assert len(pairs) == len({q["prompt"] for q in asked}) == len({h["prompt"] for h in hashed})
    plain = {hashlib.sha256(q["prompt"].encode()).hexdigest() for q in asked}
    assert not plain & {h["prompt"] for h in hashed}


def second_call(path):
    spec = importlib.util.spec_from_file_location("second_call", ROOT / "field-test" / "second_call.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main(path)


def test_the_counts_of_the_second_call_on_our_lines():
    said = second_call(ROOT / "field-test" / "lines.jsonl")
    assert "  gemini-4-hydrogen: 85 of 511 asked first, 6 of 30 asked second" in said
    assert "model calls that ended on a 429: 56" in said
    assert "  it didn't: 39, of which 33 ran out of time again and 6 got a 429" in said
    assert "  by the model asked first: 57 gemini-4-hydrogen, 22 gemini-4-neon" in said


def test_the_second_call_is_counted_for_the_model_that_made_it(tmp_path):
    made_up = [(200, "a", []), (200, "b", [("a", "ServerError 504")]), (502, "b", [("a", "ServerError 504"), ("b", "ClientError 429")]),
               (200, "a", [("b", "ClientError 429")]), (502, "a", [("b", "ServerError 504"), ("a", "ServerError 504")])]
    path = tmp_path / "lines.jsonl"
    path.write_text("".join(json.dumps({"status": s, "model": m, "errors": [{"model": e, "reason": r} for e, r in errors]}) + "\n"
                            for s, m, errors in made_up), encoding="utf-8")
    said = second_call(path)
    assert said[1:3] == ["  a: 2 of 3 asked first, 1 of 2 asked second", "  b: 2 of 2 asked first, 1 of 2 asked second"]
    assert said[4] == "model calls that ended on a 429: 2"
    assert said[6:] == ["first calls that ran out of time: 3", "  the other model answered: 1",
                        "  it didn't: 2, of which 1 ran out of time again and 1 got a 429", "  by the model asked first: 2 a, 1 b"]


def test_what_we_wrote_down_quotes_each_run_in_its_own_words():
    folder = ROOT / "field-test" / "agent-debug"
    rows = re.findall(r"^\| ((?:marked-|nohint-|cut-)?(?:hydrogen|neon)-\d) \|(.*)$", (folder / "what-we-wrote-down.md").read_text(encoding="utf-8"), re.M)
    assert len(rows) == 14  # one a run, and 2 more on the time limit
    for name, row in rows:
        answer = lines(folder / f"{name}.jsonl")[-1]["content"].replace("**", "")
        for quote in re.findall(r'"([^"]+)"', row):
            assert quote in answer, (name, quote)


def test_the_22_records_are_10_on_the_lost_request_2_on_the_cut_answer_and_10_on_5_failures():
    folder = ROOT / "field-test" / "agent-debug"
    asked = {p.stem: lines(p)[0]["content"] for p in folder.glob("*.jsonl")}
    lost = {run for run, words in asked.items() if "Request 3468d88177d0469fa847fdbf6aeb8701 got no answer from our gateway." in words}
    cut = {run for run, words in asked.items() if (folder / "prompt-cut.txt").read_text(encoding="utf-8").strip() in words}
    marks = {f"marks-{n}-{model}" for n in range(1, 6) for model in ("hydrogen", "neon")}
    assert (len(lost), cut, set(asked) - lost - cut) == (10, {"cut-hydrogen-1", "cut-neon-1"}, marks)
    first_lines = re.findall(r"^\d\. (Request .*)$", (folder / "prompts-marks.txt").read_text(encoding="utf-8"), re.M)
    assert len(first_lines) == 5 and all(first_lines[int(run[6]) - 1] in asked[run] for run in marks)
    said = subprocess.run(["python3", str(folder / "read_run.py")], capture_output=True, text=True, check=True).stdout
    first, rest = said.split("\nanother request, whose answer came back cut off:\n")
    second, third = rest.split("\n5 failures, each with the marks we expected written down first:\n")
    assert all(f"\n{run:17} |" in first for run in lost) and all(f"\n{run:17} |" in "\n" + second for run in cut) and all(f"\n{run:17} |" in "\n" + third for run in marks)


def test_our_own_limit_cut_the_answer_the_2_agents_read():
    line = next(r for r in lines(ROOT / "field-test" / "lines.jsonl") if r["request_id"].startswith("17f48308"))
    assert (line["status"], line["truncated"], line["cost_usd"]) == (200, True, 0.1377)
    assert round(3660 * 3 / 1e6 + (256 + 8192) * 15 / 1e6, 6) == line["cost_usd"]
    code = {name: (ROOT / "gateway" / name).read_text(encoding="utf-8") for name in ("app.py", "gemini.py", "bench.py", "config.py")}
    assert code["app.py"].count('truncated = completion.finish_reason == "MAX_TOKENS"') == 1
    assert "max_output_tokens=max_tokens + self.thinking_allowance," in code["gemini.py"]
    assert '"max_tokens": 256' in code["bench.py"] and "thinking_allowance_tokens: int = 8192" in code["config.py"]


def test_the_7_commands_on_the_cut_answer_print_what_the_issues_recording_shows():
    said = [line.strip() for line in run(block("941ef755"), ROOT).splitlines()]  # a line of code may move to the right
    *first, last = [line.strip() for line in """\
 "truncated": true
 "status": 200
 "latency_ms": 79276.7050000839
{"run": 1, "request_id": "941ef7559bab4c2
{"run": 2, "request_id": "17f483087d9b4ba
{"run": 3, "request_id": "652c213d8c32413
 "truncated": true, "status": 200
 "truncated": true, "status": 200
 "truncated": false, "status": 502
        truncated = completion.finish_reason == "MAX_TOKENS"
            max_output_tokens=max_tokens + self.thinking_allowance,
    thinking_allowance_tokens: int = 8192
        {"prompt": prompt, "quality": "auto", "max_tokens": 256}
""".splitlines()]
    assert said[:-1] == first and last in said[-1]


def test_the_marks_of_the_10_runs_are_quoted_in_their_own_words_and_counted_right():
    folder = ROOT / "field-test" / "agent-debug"
    page = (folder / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (marks-\d-(?:hydrogen|neon)) \| (.*) \| (.*) \|$", page, re.M)
    assert len(rows) == 10
    total = {"PROVED": 0, "GUESS": 0}
    for name, *cells in rows:
        answer = lines(folder / f"{name}.jsonl")[-1]["content"].replace("**", "")
        for mark, cell in zip(total, cells):
            causes = [x.split(f" | {mark} | ")[0] for x in answer.splitlines() if f" | {mark} | " in x]
            quotes = re.findall(r'"([^"]+)"', cell)
            assert len(quotes) == len(causes) and all(q in c for q, c in zip(quotes, causes)), (name, mark, quotes, causes)
            total[mark] += len(causes)
    assert total == {"PROVED": 23, "GUESS": 19} and "They hold 23 PROVED and 19 GUESS" in page


def test_the_12_later_records_show_no_date_of_our_macs_file_lists():
    folder = ROOT / "field-test" / "agent-debug"
    later = [p for p in folder.glob("*.jsonl") if p.name.startswith(("cut-", "marks-"))]
    assert len(later) == 12
    for p in later:
        assert not re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) +\d{1,2} +(\d\d:\d\d|\d{4}) ", p.read_text(encoding="utf-8")), p.name
