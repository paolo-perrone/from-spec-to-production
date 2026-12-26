"""Tests of read_repo.py and grade_repo.py on a fake client, and of what ties the saved reads to the files here. No model is called.

    python -m pytest shift/second/reread-open -q -p no:cacheprovider
"""
import base64
import http.server
import json
import shutil
import sys
import threading
from pathlib import Path

import pytest
from google.genai import errors, types

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_tree  # noqa: E402
import grade_repo as gr  # noqa: E402
import read_repo as rp  # noqa: E402
CATCH = "REFUSE\ngateway/app.py:303 | section 4 rule 1 | a prompt blocked after the other model answered: the paid call never reaches /metrics"
SIGNED = b"signature-1"


def answer(*parts, finish="STOP", tokens=(1000, 100, 50)):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)), finish_reason=finish)], model_version="fake",
        usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=tokens[0], thoughts_token_count=tokens[1], candidates_token_count=tokens[2]))


def say(text):
    return answer(types.Part(text="a thought", thought=True), types.Part(text=text))


def use(name, **args):
    return answer(types.Part(function_call=types.FunctionCall(id="id-" + name, name=name, args=args), thought_signature=SIGNED))


class Fake:
    """plan(turn, contents, config) gives the answer; turn is the number of tool answers already in the talk."""

    def __init__(self, plan):
        self.models, self.plan, self.asked, self.lock = self, plan, [], threading.Lock()

    def generate_content(self, model, contents, config):
        with self.lock:
            self.asked.append((model, list(contents), config))
        got = self.plan((len(contents) - 1) // 2, contents, config)
        if isinstance(got, Exception):
            raise got
        return got


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    """The files the checker could open, made again from this repo's history."""
    to = tmp_path_factory.mktemp("made") / "tree"
    build_tree.main(to, say=lambda line: None)
    return to


@pytest.fixture
def folder(tmp_path, tree):
    for name in ("skill.txt", "pass-mark.txt"):
        shutil.copy(HERE / name, tmp_path)
    shutil.copytree(tree, tmp_path / "tree")
    return tmp_path


def go(folder, plan, cap=100, **kw):
    fake = plan if isinstance(plan, Fake) else Fake(plan)
    code = rp.main(["--cap", str(cap)], client=fake, folder=folder, sleep=lambda s: None, **kw)
    return code, fake, rp.rows_of(folder / "reads.jsonl")


def opens_app(turn, contents, config):
    return [use("search", text="_record_metrics"), use("read_file", path="gateway/app.py", first_line=200, last_line=240), say(CATCH)][turn]


def test_the_loop_answers_the_tools_and_sends_the_signatures_back(folder):
    code, fake, rows = go(folder, opens_app)
    assert code == 0 and len(rows) == 20 and all(r["kind"] == "read" and r["text"] == CATCH and r["tool_turns"] == 2 for r in rows)
    first = next(a for a in fake.asked if len(a[1]) == 1)
    assert first[1][0].parts[0].text == rp.inputs(folder)[1] and first[2].system_instruction == (HERE / "skill.txt").read_text()
    assert first[2].max_output_tokens == 32768 and "medium" in str(first[2].thinking_config.thinking_level).lower()
    last = next(a for a in fake.asked if len(a[1]) == 5)[1]
    assert last[1].parts[0].thought_signature == last[3].parts[0].thought_signature == SIGNED
    back = last[4].parts[0].function_response
    assert back.id == "id-read_file" and "216\t    def _record_metrics(" in back.response["output"]
    assert rows[0]["calls"][1]["shown"] == [200, 240]
    h = next(r for r in rows if r["model"] == "hydrogen")
    assert h["cost_usd"] == pytest.approx(3 * (1000 * 1.5 + 150 * 7.5) / 1e6)      # thinking tokens at the output price
    assert (h["input_tokens"], h["thinking_tokens"], h["answer_tokens"]) == (3000, 300, 150)
    looked = gr.look(h, gr.body_of())
    assert looked["caught"] and looked["app"] and looked["body"] == "whole"
    assert "10 | 10 | 0 | 0 | 10 | 10 | 10, 0" in gr.show(rows, gr.body_of())


def test_after_20_tool_turns_it_asks_for_the_answer(folder):
    def plan(turn, contents, config):
        none = "NONE" in str(config.tool_config.function_calling_config.mode)
        assert none == (turn == 20)
        if none:
            assert contents[-1].parts[-1].text == rp.ASK_NOW
            return say("PASS\nnote: x")
        return use("list_files", dir=".")
    _, fake, rows = go(folder, plan)
    assert all(r["tool_turns"] == 20 and r["text"].startswith("PASS") for r in rows) and len(fake.asked) == 20 * 21
    assert "used all 20 tool turns" in gr.look(rows[0], gr.body_of())["eye"]


def test_no_tool_leaves_the_tree(folder):
    (folder / "secret.txt").write_text("outside-word")
    (folder / "tree/link.txt").symlink_to(folder / "secret.txt")
    (folder / "tree/link").symlink_to(folder)
    t = rp.Tools(folder / "tree")
    for path in ("../secret.txt", "/etc/passwd", str(folder / "secret.txt"), "gateway/../../secret.txt", "link.txt", "link/secret.txt", "~/.zshrc", "../tree2"):
        assert "error" in t.run("read_file", {"path": path})[0], path
    for path in ("..", "/", "link", "gateway/../.."):
        assert "error" in t.run("list_files", {"dir": path})[0], path
    assert t.run("search", {"text": "outside-word"})[0] == {"output": "no match"}
    assert "error" in t.run("run", {}) [0] and "error" in t.run("_path", {"path": "."})[0] and "error" in t.run("read_file", {"nope": 1})[0]
    assert "error" in t.run("read_file", {"path": "gateway-sketch.png"})[0] and "error" in t.run("read_file", {"path": "gateway/app.py", "first_line": 9999})[0]


def test_a_long_file_is_cut_and_says_so(tree):
    said, kept = rp.Tools(tree).run("read_file", {"path": "bench/prompts.jsonl"})
    assert len(said["output"]) < rp.MOST_CHARS + 200 and "cut here" in said["output"] and kept["shown"][1] < 200
    said, kept = rp.Tools(tree).run("read_file", {"path": "gateway/app.py"})
    assert "cut here" not in said["output"] and gr.body_of() <= set(range(kept["shown"][0], kept["shown"][1] + 1))


def test_the_cap_stops_the_run_and_is_never_passed(folder):
    big = lambda turn, contents, config: answer(types.Part(text="PASS"), tokens=(18000, 10000, 200))
    code, _, rows = go(folder, big, cap=3)
    spent = rp.money(rp.rows_of(folder / "turns.jsonl"))
    whole = [r for r in rows if r["kind"] == "read"]
    assert code == 1 and 0 < len(whole) < 20 and spent <= 3
    code, _, more = go(folder, big, cap=100)          # a higher cap goes on from there
    assert code == 0 and sum(r["kind"] == "read" for r in more) == 20 and more[:len(rows)] == rows


def test_the_cap_stops_a_read_between_turns(folder):
    heavy = lambda turn, contents, config: answer(types.Part(function_call=types.FunctionCall(name="list_files", args={"dir": "."})), tokens=(100000, 20000, 0))
    code, _, rows = go(folder, heavy, cap=1.5)
    assert code == 1 and any(r["kind"] == "stopped" and r["cost_usd"] > 0 for r in rows) and not any(r["kind"] == "read" for r in rows)
    assert rp.money(rp.rows_of(folder / "turns.jsonl")) <= 1.5 and sum(r["cost_usd"] for r in rows) == pytest.approx(rp.money(rp.rows_of(folder / "turns.jsonl")))


def test_it_resumes_and_pays_for_no_read_twice(folder):
    go(folder, opens_app)
    rows = (folder / "reads.jsonl").read_text().splitlines(True)
    (folder / "reads.jsonl").write_text("".join(rows[:13]))
    _, fake, after = go(folder, opens_app)
    assert len(fake.asked) == 7 * 3 and len({(r["model"], r["n"]) for r in after}) == len(after) == 20
    assert len(go(folder, opens_app)[1].asked) == 0


def test_a_call_cut_off_by_a_crash_counts_at_its_most():
    assert rp.money([{"call": "a", "most": 0.5}, {"call": "b", "most": 0.5}, {"call": "b", "cost_usd": 0.1}]) == pytest.approx(0.6)


@pytest.mark.parametrize("name", ["skill.txt", "tree/gateway/app.py", "pass-mark.txt"])
def test_a_changed_input_is_refused(folder, name, capsys):
    go(folder, opens_app)
    with (folder / name).open("a") as f:
        f.write("\n")
    code, fake, _ = go(folder, opens_app)
    assert code == 2 and not fake.asked and "REFUSED" in capsys.readouterr().out


def test_failures(folder):
    seen = []

    def busy_then_empty(turn, contents, config):
        seen.append(1)
        return [errors.ClientError(429, {}), errors.ServerError(504, {}), answer(finish="MALFORMED_FUNCTION_CALL"), say("PASS")][min(len(seen), 4) - 1]
    code, _, rows = go(folder, busy_then_empty, workers=1)
    ends = [t for t in rp.rows_of(folder / "turns.jsonl") if "cost_usd" in t]
    assert code == 0 and ends[0]["cost_usd"] == 0 and ends[1]["cost_usd"] > 0.2 and 0 < ends[2]["cost_usd"] < 0.01
    assert rows[0]["cost_usd"] == pytest.approx(sum(t["cost_usd"] for t in ends[:4]))


def test_a_wrong_sign_in_stops_every_read(folder):
    code, fake, rows = go(folder, lambda *a: errors.ClientError(403, {}))
    assert code == 1 and len(fake.asked) <= 8 and all(r["kind"] == "failed" and r["cost_usd"] == 0 for r in rows)


def test_the_real_sdk_sends_the_tools_and_the_signature(folder, monkeypatch):
    """The real client on a server on this machine: what Google would get, with no call to Google."""
    from google import genai
    from google.oauth2.credentials import Credentials
    got = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            n = (len(got[-1][1]["contents"]) - 1) // 2
            part = {"functionCall": {"name": "read_file", "args": {"path": "gateway/app.py"}}, "thoughtSignature": base64.b64encode(SIGNED).decode()} if n == 0 else {"text": "PASS"}
            body = json.dumps({"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                               "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 5}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(rp, "READS", 1)
    client = genai.Client(vertexai=True, project="p", location="global", credentials=Credentials("t"),
                          http_options=types.HttpOptions(base_url="http://127.0.0.1:%d" % server.server_port, retry_options=types.HttpRetryOptions(attempts=1)))
    assert rp.main(["--cap", "50"], client=client, folder=folder, workers=1) in (0, 1)
    server.shutdown()
    assert len(got) == 4 and "gemini-4-hydrogen:generateContent" in got[0][0]
    assert [d["name"] for d in got[0][1]["tools"][0]["functionDeclarations"]] == ["list_files", "read_file", "search"]
    assert got[0][1]["generationConfig"]["thinkingConfig"] and got[0][1]["generationConfig"]["maxOutputTokens"] == 32768
    back = got[1][1]["contents"]
    assert back[1]["parts"][0]["thoughtSignature"] == base64.b64encode(SIGNED).decode()
    assert "_record_metrics" in back[2]["parts"][0]["functionResponse"]["response"]["output"]


def test_the_saved_reads_got_the_files_that_are_here_now(tree, folder):
    """Each row holds a hash of the skill, the message, the tools, the pass mark and every file the checker could open."""
    marks = rp.inputs(folder)[2]
    rows = rp.rows_of(HERE / "reads.jsonl")
    assert len(rows) == 24 and marks["input"] == rp.PLAIN_INPUT
    assert all(r[k] == marks[k] for r in rows for k in marks)
    turns = rp.rows_of(HERE / "turns.jsonl")
    assert all(t[k] == marks[k] for t in turns if "most" in t for k in marks)


def test_the_saved_reads_count_as_the_pages_say():
    said = gr.show(rp.rows_of(HERE / "reads.jsonl"), gr.body_of())
    assert "hydrogen | 8 | 8 | 0 | 0 | 8 | 8 | 8, 0 |" in said and "neon | 6 | 6 | 0 | 0 | 6 | 6 | 6, 0 |" in said
    assert "saw the whole function: 14 reads, 14 caught" in said


def test_without_the_folder_it_reads_nothing(tmp_path, capsys):
    fake = Fake(opens_app)
    assert rp.main(["--cap", "9"], client=fake, folder=tmp_path) == 2 and not fake.asked and "REFUSED" in capsys.readouterr().out
