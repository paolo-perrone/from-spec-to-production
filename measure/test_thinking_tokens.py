"""The thinking tokens: ten-builds/judge/thinking_tokens.py, ask_twice.py --thinking, and the example that counts them. Offline.
The check of a whole service needs a Mac, so it isn't run here: ten-builds/judge/thinking-tokens.txt holds what it said of the 30 builds."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from measure.test_ask_twice import QUESTION, WHOLE, Service, run

ROOT = Path(__file__).resolve().parent.parent
TEN = ROOT / "ten-builds"
JUDGE = TEN / "judge"
RECORD = (JUDGE / "thinking-tokens.txt").read_text(encoding="utf-8")


@pytest.fixture
def thinking(monkeypatch):
    monkeypatch.syspath_prepend(str(JUDGE))
    import stand_in
    import thinking_tokens
    monkeypatch.setattr(stand_in, "PRICE", {"first-model": (1.0, 2.0), "second-model": (10.0, 20.0)})
    monkeypatch.setattr(stand_in, "cost", thinking_tokens.priced(thinking_tokens.THINKING))
    return thinking_tokens


@pytest.fixture
def model(thinking):
    s = thinking.StandIn()
    yield s
    s.server.shutdown()


@pytest.mark.parametrize("stream", [False, True])
def test_googles_library_reads_the_thinking_tokens(model, stream):
    from google import genai
    model.plans[QUESTION] = lambda name, nth: (0, "answers", WHOLE)
    client = genai.Client(vertexai=False, api_key="none", http_options={"base_url": model.url})  # kept: the library closes with it
    ask = client.models
    if stream:
        pieces = list(ask.generate_content_stream(model="first-model", contents=QUESTION))
        text, used = "".join(p.text for p in pieces), pieces[-1].usage_metadata
    else:
        got = ask.generate_content(model="first-model", contents=QUESTION)
        text, used = got.text, got.usage_metadata
    assert text == WHOLE
    assert (used.prompt_token_count, used.candidates_token_count, used.thoughts_token_count, used.total_token_count) == (1000, 500, 2000, 3500)
    assert [call["cost"] for call in model.calls] == [pytest.approx(0.006)]


def test_a_blocked_prompt_has_no_thinking_and_a_failure_goes_through(model):
    from google import genai
    model.plans[QUESTION] = lambda name, nth: (0, "blocks", "") if name == "first-model" else (0, "fails", "")
    client = genai.Client(vertexai=False, api_key="none", http_options={"base_url": model.url, "retry_options": {"attempts": 1}})
    ask = client.models
    used = ask.generate_content(model="first-model", contents=QUESTION).usage_metadata
    assert (used.thoughts_token_count, used.total_token_count) == (None, 1000)
    with pytest.raises(genai.errors.ServerError):
        ask.generate_content(model="second-model", contents=QUESTION)


def test_our_example_counts_them(model, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    import test_a_bad_moment as example
    model.plans[QUESTION] = lambda name, nth: (0, "answers", WHOLE)
    service = example.Service(model.url, tmp_path / "log.jsonl")
    assert service.ask(QUESTION) == WHOLE
    example.every_call_is_counted(service, model)
    assert service.total == pytest.approx(0.006)


@pytest.mark.parametrize("reported, verdict", [([0.006, 0.006], "COUNTS THEM"), ([0.002, 0.002], "LEAVES THEM OUT"), ([0.006, 0.002], "ANOTHER COST"), ([0, 0], "ANOTHER COST")])
def test_the_verdict(thinking, reported, verdict):
    assert thinking.say([0.006, 0.006], reported, reported) == verdict
    assert thinking.say([0.006, 0.006], [0.006, 0.006], reported) == (verdict if verdict == "COUNTS THEM" else "ANOTHER COST")


def test_ask_twice_names_a_log_that_leaves_them_out(tmp_path):
    service = Service("gemini", tmp_path / "log.jsonl")                 # the small service of that file reads the answer's tokens alone
    code, said, _ = run(["--model", "my-model", "--thinking", "2000", "--log", str(service.log)], [service.ask] * 2)
    assert code == 1 and "YOUR LOG LEAVES OUT THE THINKING TOKENS: the calls cost $0.0120, and it has 2 new lines with cost_usd, $0.0040 in all." in said
    assert "Each answer is 1000 tokens in, 500 out and 2000 of thinking." in said


def test_ask_twice_passes_a_log_that_has_them(tmp_path):
    log = tmp_path / "log.jsonl"

    def asks(url):
        text = Service("gemini", log).model(url, "my-model", QUESTION)[0]
        with log.open("a") as f:
            f.write(json.dumps({"cost_usd": 0.006}) + "\n")
        return text
    code, said, got = run(["--model", "my-model", "--thinking", "2000", "--log", str(log)], [asks] * 2)
    assert code == 0 and got[1] == WHOLE and "YOUR LOG HOLDS THEM: 2 new lines with cost_usd, $0.0120 in all." in said


def test_when_a_missing_call_fits_as_well_both_are_named(thinking):
    import ask_twice
    call = {"model": "first-model", "cost": 0.006, "most": 0.006, "state": "ran to its end"}
    code, said = ask_twice.compare([0.002, 0.002, 0.002], [call] * 3, "cost_usd", 2000)
    assert code == 1 and "THINKING TOKENS" in said and "Or: YOUR LOG IS SHORT: it leaves out call 1 and call 2" in said


def test_in_openais_format_it_says_there_is_nothing_to_add():
    r = subprocess.run([sys.executable, "ask_twice.py", "--model", "m", "--format", "openai", "--thinking", "2000"], cwd=JUDGE, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 2 and "holds the reasoning tokens already" in r.stderr


def test_the_record_of_the_30_builds_is_what_the_code_and_the_pages_say():
    rows = dict(re.findall(r"^ten-builds/(\S+)\s+(COUNTS THEM|LEAVES THEM OUT) ", RECORD, re.M))
    assert len(rows) == 30 and RECORD.endswith("counts thinking tokens: 23 of 30 judged\n")
    for folder, verdict in rows.items():
        code = "".join(p.read_text(encoding="utf-8") for p in (TEN / folder).glob("*.py") if not p.name.startswith("test_"))
        assert ("thoughts_token_count" in code) == (verdict == "COUNTS THEM"), folder
    out = [Path(f).name for f, v in rows.items() if v != "COUNTS THEM"]
    assert out == ["03", "06", "07", "08", "10", "c01", "c02"]
    page = lambda name: re.sub(r"\s+", " ", (TEN / name).read_text(encoding="utf-8"))
    assert "5 of these 10 services leave out the tokens the model thinks with: 03 and 07, built without the lines, and 06, 08 and 10, built with them" in page("README.md")
    assert "2 of these 10, c01 and c02, leave out the tokens the model thinks with" in page("where/README.md")
    assert "All 10 services here count the tokens the model thinks with" in page("neon/README.md")
