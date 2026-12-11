"""Offline tests for Part 4's 2 measuring scripts: no gateway, no model call."""
from types import SimpleNamespace

import pytest

from measure import real_traffic, thinking_probe


def test_real_traffic_sends_part_a_in_order_then_the_fill_and_6_repeats_of_each():
    sent = []

    def post(prompt, phase):
        sent.append((phase, prompt))
        return {"phase": phase, "prompt": prompt}

    rows = real_traffic.traffic(post)
    assert len(rows) == 11 + 20 + 120
    assert [p for _, p in sent[:11]] == real_traffic.COLD
    assert [r["phase"] for r in rows[:2]] == ["cold-first", "cold-next"]
    repeats = [r["prompt"] for r in rows if r["phase"] == "cache-repeat"]
    assert all(repeats.count(p) == 6 for p in real_traffic.CACHE)


def test_thinking_probe_runs_every_prompt_with_and_without_the_allowance_and_keeps_failures():
    asked = []

    def generate(prompt, max_output_tokens, level):
        asked.append(max_output_tokens)
        if prompt == thinking_probe.PROMPTS[0]:
            raise TimeoutError()
        usage = SimpleNamespace(thoughts_token_count=256, candidates_token_count=None, prompt_token_count=50)
        cand = SimpleNamespace(finish_reason="MAX_TOKENS")
        return SimpleNamespace(usage_metadata=usage, candidates=[cand], text=None, model_version="m")

    rows = thinking_probe.probe(generate)
    assert len(rows) == 20 and sorted(set(asked)) == [256, 256 + 8192]
    assert "error" in rows[0] and rows[1]["text_chars"] == 0 and rows[1]["thoughts"] == 256


@pytest.mark.parametrize("script, args", [
    (real_traffic, ["--url", "http://127.0.0.1:9"]),
    (thinking_probe, ["--model", "gemini-4-hydrogen", "--project", "p"]),
])
def test_each_script_refuses_to_overwrite_a_result(tmp_path, script, args):
    out = tmp_path / "kept.json"
    out.write_text("{}")
    with pytest.raises(SystemExit) as stop:
        script.main(args + ["--out", str(out)])
    assert "never overwritten" in str(stop.value)
    assert out.read_text() == "{}"
