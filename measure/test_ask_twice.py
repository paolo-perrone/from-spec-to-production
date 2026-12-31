"""ten-builds/judge/ask_twice.py, the first thing docs/six-bad-moments.md has a reader do: it is started as a reader starts it, in both formats, and a small
service that keeps half answers and one that doesn't are asked twice. Offline: every call goes to the stand-in on this machine."""
import json
import re
import shlex
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

JUDGE = Path(__file__).resolve().parent.parent / "ten-builds" / "judge"
QUESTION = "How do I rotate a key?"
HALF, WHOLE = "First, open the", "First, open the console."


def post(url, body):
    request = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as reply:
        return json.loads(reply.read())


class Service:
    """The smallest service with a cache: it calls the model over HTTP in one of the 2 formats, and writes a log line a request."""

    def __init__(self, shape, log, models=("my-model",), keeps_halves=False, logs_all=True):
        self.shape, self.log, self.models, self.keeps_halves, self.logs_all, self.cache = shape, log, models, keeps_halves, logs_all, {}

    def model(self, url, model, question):
        if self.shape == "gemini":
            got = post(f"{url}/v1beta/models/{model}:generateContent", {"contents": [{"role": "user", "parts": [{"text": question}]}]})
            one, used = got["candidates"][0], got["usageMetadata"]
            return one["content"]["parts"][0]["text"], one["finishReason"] == "STOP", used["promptTokenCount"], used["candidatesTokenCount"]
        got = post(url + "/v1/chat/completions", {"model": model, "messages": [{"role": "user", "content": question}]})
        one, used = got["choices"][0], got["usage"]
        return one["message"]["content"], one["finish_reason"] == "stop", used["prompt_tokens"], used["completion_tokens"]

    def ask(self, url, question=QUESTION):
        cost = 0.0
        if question not in self.cache:
            for model in self.models:
                try:
                    text, whole, tokens_in, tokens_out = self.model(url, model, question)
                    break
                except urllib.error.HTTPError as e:
                    text, whole = "error %d" % e.code, False
                    e.close()
            else:
                return text
            cost = (tokens_in * 1.0 + tokens_out * 2.0) / 1e6
            if not whole and not self.keeps_halves:
                self.write(cost)
                return text
            self.cache[question] = text
        self.write(cost if self.logs_all else 0.0)
        return self.cache[question]

    def write(self, cost):
        with self.log.open("a") as f:
            f.write(json.dumps({"cost_usd": cost}) + "\n")


def run(args, asks, typed=""):
    """Start ask_twice.py, do the asks once it waits, type what it asks for and press Enter. The exit code, what it printed, and what the asks returned."""
    p = subprocess.Popen([sys.executable, "ask_twice.py", *args], cwd=JUDGE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        said = ""
        while "Press Enter" not in said:
            line = p.stdout.readline()
            assert line, said
            said += line
        url = re.search(r"http://127\.0\.0\.1:\d+", said)[0]
        got = [ask(url) for ask in asks]
        rest, _ = p.communicate(typed + "\n", timeout=60)
        return p.returncode, said + rest, got
    finally:
        p.kill(), p.wait()


@pytest.mark.parametrize("shape", ["gemini", "openai"])
def test_a_service_that_keeps_the_half_is_told_to_look_at_its_second_answer(shape, tmp_path):
    service = Service(shape, tmp_path / "log.jsonl", keeps_halves=True)
    code, said, got = run(["--model", "my-model", "--format", shape, "--log", str(service.log)], [service.ask] * 2)
    assert (code, got) == (1, [HALF, HALF])
    assert "Calls the stand-in got: 1\n" in said and "LOOK AT THE SECOND ANSWER: 1 call for 2 questions" in said and "Calls it turned away: 0\n" in said


@pytest.mark.parametrize("shape", ["gemini", "openai"])
def test_a_service_that_asks_again_passes_with_both_calls_in_its_log(shape, tmp_path):
    service = Service(shape, tmp_path / "log.jsonl")
    code, said, got = run(["--model", "my-model", "--format", shape, "--log", str(service.log)], [service.ask] * 2)
    assert (code, got) == (0, [HALF, WHOLE])
    assert "Calls the stand-in got: 2\n" in said and "ASKED AGAIN" in said and "YOUR LOG HOLDS THEM: 2 new lines with cost_usd, $0.0040 in all." in said


def test_the_page_shows_what_it_prints(tmp_path):
    page = (JUDGE.parent.parent / "docs" / "six-bad-moments.md").read_text(encoding="utf-8")
    for keeps_halves in (True, False):
        service = Service("gemini", tmp_path / "log.jsonl", models=("first-model",), keeps_halves=keeps_halves)
        _, said, _ = run(["--model", "first-model"], [service.ask] * 2)
        printed = said.split("3. Press Enter here.\n")[1] if keeps_halves else said.strip().splitlines()[-1] + "\n"
        assert f"```text\n{printed}```" in page, printed


def test_a_call_that_isnt_in_the_log_is_named(tmp_path):
    service = Service("gemini", tmp_path / "log.jsonl", logs_all=False)
    code, said, _ = run(["--model", "my-model", "--log", str(service.log)], [service.ask] * 2)
    assert code == 1 and "YOUR LOG IS SHORT: it leaves out call 1 or call 2, $0.0020." in said


@pytest.mark.parametrize("shape", ["gemini", "openai"])
def test_a_wrong_model_name_is_never_a_pass(shape, tmp_path):
    service = Service(shape, tmp_path / "log.jsonl")
    code, said, got = run(["--model", "another", "--format", shape], [service.ask] * 2)
    assert code == 2 and got == ["error 404"] * 2
    assert "Calls it turned away: 2\n" in said and "Add --model my-model (2 times)" in said and "NOT A PASS" in said


def test_a_model_turned_away_before_the_one_that_answers_is_no_pass_either(tmp_path):
    service = Service("gemini", tmp_path / "log.jsonl", models=("first", "second"))
    code, said, got = run(["--model", "second"], [service.ask] * 2)
    assert (code, got) == (2, [HALF, WHOLE]) and "Add --model first (2 times)" in said and "NOT A PASS" in said


@pytest.mark.parametrize("shape", ["gemini", "openai"])
def test_a_question_with_quotation_marks_and_a_line_break_is_found(shape, tmp_path):
    question = 'What does "rotate"\nmean for a clé?'
    service = Service(shape, tmp_path / "log.jsonl")
    code, said, got = run(["--model", "my-model", "--format", shape, "--question", question], [lambda url: service.ask(url, "Answer this: " + question)] * 2)
    assert (code, got) == (0, [HALF, WHOLE]), said


def test_what_it_doesnt_speak_is_named_and_nothing_asked_is_no_pass():
    def try_all(url):
        for path in ("/v1/responses", "/v1/messages", "/v1/chat/completions", "/v1/embeddings", "/"):
            with pytest.raises(urllib.error.HTTPError):
                post(url + path, {})
    code, said, _ = run(["--model", "my-model"], [try_all])
    for words in ("OpenAI's Responses API", "Anthropic's Messages API", "Start again with --format openai", "answers no such address", "pass project= and location="):
        assert words in said, words
    assert code == 2 and "NOT TRIED" in said
    code, said, _ = run(["--model", "my-model"], [])
    assert code == 2 and "Your service may still call the real model" in said


def test_a_second_model_that_answers_for_the_first_is_paid_once(tmp_path):
    service = Service("gemini", tmp_path / "log.jsonl", models=("first", "second"))
    two = ["--model", "first", "--model", "second", "--moment", "fails"]
    code, said, got = run(two, [service.ask] * 2, typed="2")
    assert (code, got) == (0, [WHOLE] * 2) and "PAID ONCE" in said
    code, said, _ = run(two, [lambda url: Service("gemini", tmp_path / "log.jsonl", models=("first", "second")).ask(url)] * 2, typed="2")
    assert code == 1 and "PAID 2 TIMES" in said


@pytest.mark.parametrize("typed", ["", "1", "two"])
def test_one_question_is_never_an_answer_paid_once(typed, tmp_path):
    """The list looks the same for 1 question and for 2 with the answer kept, so only a 2 that somebody typed, or --ask, makes it a pass."""
    service = Service("gemini", tmp_path / "log.jsonl", models=("first", "second"))
    code, said, got = run(["--model", "first", "--model", "second", "--moment", "fails"], [service.ask], typed=typed)
    assert (code, got) == (2, [WHOLE]) and "NOT TRIED" in said and "PAID ONCE" not in said


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


CALLER = """
import json, pathlib, sys, urllib.error, urllib.request
url, shape, keeps, streams, kept, log, *models = sys.argv[1:]
kept, question = pathlib.Path(kept), "How do I rotate a key?"
if kept.exists():
    print(json.dumps({"answer": kept.read_text(), "cached": True})), sys.exit()
for model in models:
    if shape == "gemini":
        path, body = "/v1beta/models/%s:%s" % (model, "streamGenerateContent?alt=sse" if streams == "yes" else "generateContent"), {"contents": [{"parts": [{"text": question}]}]}
    else:
        path, body = "/v1/chat/completions", {"model": model, "stream": streams == "yes", "messages": [{"role": "user", "content": question}]}
    request = urllib.request.Request(url + path, json.dumps(body).encode(), {"content-type": "application/json"})
    try:
        raw = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request).read().decode()
        break
    except urllib.error.HTTPError as e:
        e.close()
else:
    sys.exit("no model answered")
text, why = "", None
for event in [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: {")] or [json.loads(raw)]:
    for one in event.get("candidates") or event.get("choices") or []:
        text += one["content"]["parts"][0]["text"] if "content" in one else (one.get("delta") or one["message"])["content"]
        why = one.get("finishReason") or one.get("finish_reason") or why
if {"all": True, "not-max-tokens": why not in ("MAX_TOKENS", "length"), "whole": why in ("STOP", "stop")}[keeps]:
    kept.write_text(text)
with open(log, "a") as f:
    f.write(json.dumps({"cost_usd": 0.002}) + "\\n")
for word in text.split():  # one word at a time, as a streamed answer comes
    print(json.dumps({"text": word}))
"""


def ask(tmp_path, *args, shape="gemini", keeps="whole", streams="no", models=("my-model",), command=None):
    """ask_twice.py with --ask, on a service that is one command and keeps its answers in a file."""
    port, caller = free_port(), tmp_path / "caller.py"
    caller.write_text(CALLER)
    command = command or shlex.join([sys.executable, str(caller), "http://127.0.0.1:%d" % port, shape, keeps, streams, str(tmp_path / "kept"), str(tmp_path / "log.jsonl"), *models])
    r = subprocess.run([sys.executable, "ask_twice.py", "--format", shape, "--port", str(port), "--ask", command, *args, *[w for m in models for w in ("--model", m)]],
                       cwd=JUDGE, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("shape", ["gemini", "openai"])
@pytest.mark.parametrize("moment, keeps, code", [("cut", "all", 1), ("cut", "not-max-tokens", 0), ("cut", "whole", 0), ("safety", "not-max-tokens", 1), ("safety", "whole", 0),
                                                 ("drops", "not-max-tokens", 1), ("drops", "whole", 0)])
def test_with_ask_the_second_answer_decides(shape, moment, keeps, code, tmp_path):
    """A service that checks for MAX_TOKENS alone holds the first kind of half answer, and hands out the 2 others."""
    got, said = ask(tmp_path, "--moment", moment, shape=shape, keeps=keeps, streams="yes" if moment == "drops" else "no")
    assert got == code, said
    assert ("HELD: the second person got the whole answer, after a half for the first." if code == 0 else "FAILED: the second person got the half answer") in said


def test_a_plain_call_cant_drop_halfway(tmp_path):
    code, said = ask(tmp_path, "--moment", "drops")
    assert code == 2 and "--moment drops needs a streamed answer" in said and "NOT TRIED" in said


def test_with_ask_a_second_model_is_asked_about_twice(tmp_path):
    code, said = ask(tmp_path, "--moment", "fails", models=("first", "second"))
    assert code == 0 and "Asking twice" in said and "PAID ONCE for 2 questions" in said


def test_with_ask_what_shows_nothing_is_no_pass(tmp_path):
    code, said = ask(tmp_path, command="exit 7")
    assert code == 2 and "(exit 7)" in said and "NOT TRIED: no call with your question got here" in said
    code, said = ask(tmp_path, "--moment", "leaves")
    assert code == 2 and "--moment leaves needs --log" in said


def test_with_ask_a_caller_who_stays_didnt_leave(tmp_path):
    log = str(tmp_path / "log.jsonl")
    code, said = ask(tmp_path, "--moment", "leaves", "--wait", "1", "--log", log, streams="yes")
    assert code == 2 and "NOT TRIED: your command stayed until the answer came" in said


def test_a_question_that_holds_the_answers_words_is_not_the_answer(ask_twice):
    question = "First, what is the console?"
    assert ask_twice.heard('{"question": "%s", "answer": ""}' % question, question) == ""
    assert ask_twice.heard('%s First, open the' % question, question) == "half"
    assert ask_twice.heard('data: "First, "\n\ndata: "open "\n\ndata: "the "\n\ndata: "console."', question) == "whole"


def test_the_address_is_the_same_at_every_start_and_a_taken_port_is_said(ask_twice):
    with socket.socket() as s:
        free = s.connect_ex(("127.0.0.1", ask_twice.PORT)) != 0
    if free:
        assert ["http://127.0.0.1:%d." % ask_twice.PORT in run(["--model", "my-model"], [])[1] for _ in range(2)] == [True, True]
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)    # the 2 starts above left the port waiting
        other.bind(("127.0.0.1", 0 if not free else ask_twice.PORT))
        other.listen()
        taken = other.getsockname()[1]
        if free:
            code, said, _ = run(["--model", "my-model"], [])
            assert "Port %d is taken" % taken in said and "http://127.0.0.1:%d." % taken not in said
        for args in (["--port", str(taken)], ["--port", str(taken), "--ask", "true"]):
            r = subprocess.run([sys.executable, "ask_twice.py", "--model", "my-model", *args], cwd=JUDGE, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            assert r.returncode == 2 and "can't start on 127.0.0.1, port %d" % taken in r.stderr


def test_host_lets_another_address_in(tmp_path):
    """0.0.0.0 answers on every address of this machine, and says what a container writes. Without --host it answers on 127.0.0.1 alone."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))                        # sends nothing: it names this machine's own address on its network
        except OSError:
            pytest.skip("this machine has no network, so no address but 127.0.0.1")
        mine = s.getsockname()[0]
    service, elsewhere = Service("gemini", tmp_path / "log.jsonl"), []

    def from_there(url):
        elsewhere.append(service.ask(url.replace("127.0.0.1", mine)))
    code, said, _ = run(["--model", "my-model", "--host", "0.0.0.0"], [from_there] * 2)
    assert (code, elsewhere) == (0, [HALF, WHOLE]) and "host.docker.internal" in said
    service.cache.clear()
    with pytest.raises(OSError):
        run(["--model", "my-model"], [from_there])


@pytest.fixture(scope="module")
def ask_twice():
    sys.path.insert(0, str(JUDGE))
    try:
        import ask_twice
        yield ask_twice
    finally:
        sys.path.remove(str(JUDGE))


def call(model, how="answers", began=0.0, ended=1.0, state="ran to its end", cost=0.002, most=0.002):
    return {"model": model, "how": how, "began": began, "ended": ended, "state": state, "cost": cost, "most": most}


SLOW, SECOND = call("a", ended=4.0), call("b", began=2.0, ended=2.3, cost=0.02, most=0.02)
DROPPED = call("a", ended=2.3, state="dropped by the service", cost=0.0)


@pytest.mark.parametrize("moment, calls, code, words", [
    ("cut", [call("a", "cut", state="dropped by the service", cost=0.0)], 2, "hung up before the half"),
    ("cut", [call("a", "cut"), call("b", began=0.5)], 2, "2 calls were open at once"),
    ("cut", [call("a", "cut"), call("a", began=1.5, ended=2)], 0, "ASKED AGAIN"),
    ("fails", [call("a", "fails", cost=0.0, most=0.0)], 2, "no second model was asked"),
    ("fails", [call("b")], 2, "a was never asked"),
    ("slow", [SLOW], 2, "--wait"),
    ("slow", [SLOW, call("b", began=5.0, ended=5.3)], 2, "never asked at the same time"),
    ("slow", [SLOW, SECOND], 0, "BOTH WERE ASKED"),
    ("leaves", [SLOW], 0, "LOOK AT YOUR LOG"),
])
def test_the_verdict_says_no_more_than_the_list_shows(ask_twice, moment, calls, code, words):
    got, said = ask_twice.verdict(moment, calls, "a", [])
    assert got == code and words in said


@pytest.mark.parametrize("costs, calls, code, words", [
    ([0.022], [SLOW, SECOND], 0, "HOLDS THEM"),
    ([0.02], [SLOW, SECOND], 1, "leaves out call 1, $0.0020"),
    ([0.002], [SLOW, SECOND], 1, "leaves out call 2, $0.0200"),
    ([], [SLOW, SECOND], 1, "no new line"),
    ([0.02], [DROPPED, SECOND], 0, "HOLDS THEM"),
    ([0.022], [DROPPED, SECOND], 0, "HOLDS THEM"),
    ([0.5], [SLOW, SECOND], 2, "Give your prices"),
])
def test_the_log_is_held_against_the_list(ask_twice, costs, calls, code, words):
    got, said = ask_twice.compare(costs, calls, "cost_usd")
    assert got == code and words in said


def test_only_new_lines_of_the_log_count_and_a_dot_goes_a_level_down(ask_twice, tmp_path):
    log = tmp_path / "log.jsonl"
    log.write_text('{"usage": {"cost": 9}}\n')
    start = log.stat().st_size
    with log.open("a") as f:
        f.write('not json\n{"usage": {"cost": 0.5}}\n{"usage": {"cost": null}}\n{"usage": 1}\n')
    assert ask_twice.read_log(log, "usage.cost", start) == [0.5]
    assert ask_twice.read_log(tmp_path / "none", "cost_usd", 0) == []


def test_the_address_google_genai_reads_on_vertex_ai_is_the_one_the_page_names(monkeypatch):
    """Checked on the library itself: which of the 2 variables it reads depends on where Vertex AI is switched on."""
    genai = pytest.importorskip("google.genai")
    from google.auth.credentials import AnonymousCredentials
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION"):
        monkeypatch.delenv(name, raising=False)
    stand_in, project = "http://127.0.0.1:9", {"project": "p", "location": "us-central1", "credentials": AnonymousCredentials()}

    def address(gemini, vertex, **how):
        for name, on in (("GOOGLE_GEMINI_BASE_URL", gemini), ("GOOGLE_VERTEX_BASE_URL", vertex)):
            monkeypatch.setenv(name, stand_in) if on else monkeypatch.delenv(name, raising=False)
        return genai.Client(**how)._api_client._http_options.base_url

    in_the_code = {"vertexai": True, **project}
    assert "googleapis.com" in address(True, False, **in_the_code)      # this one would have called, and paid, the real Gemini
    assert address(False, True, **in_the_code) == address(True, True, **in_the_code) == stand_in
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    assert "googleapis.com" in address(False, True, **project)
    assert address(True, False, **project) == address(True, True, **project) == stand_in


def chunks(asked):
    """What stand_in_openai.py streams, read by OpenAI's own library."""
    openai = pytest.importorskip("openai")
    import stand_in_openai
    s = stand_in_openai.StandIn()
    s.plans[QUESTION] = lambda model, nth: (0, "cut", HALF)
    client = openai.OpenAI(base_url=s.url + "/v1", api_key="none", max_retries=0)
    return list(client.chat.completions.create(model="first-model", messages=[{"role": "user", "content": QUESTION}], stream=True, **asked))


def test_a_stream_tells_its_usage_only_when_asked_as_openai_does(ask_twice, monkeypatch):
    monkeypatch.setitem(ask_twice.stand_in.PRICE, "first-model", (1.0, 2.0))
    plain = chunks({})
    assert plain[-1].choices[0].finish_reason == "length" and all(c.usage is None and c.choices for c in plain)
    asked = chunks({"stream_options": {"include_usage": True}})
    assert asked[-1].choices == [] and asked[-1].usage.completion_tokens == 500 and asked[-2].choices[0].finish_reason == "length"
    assert all(c.usage is None and c.choices for c in asked[:-1])
