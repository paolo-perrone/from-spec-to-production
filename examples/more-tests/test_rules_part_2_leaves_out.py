"""2 rules of SPEC.md, section 1, that no test in tests/ checks and the agent's 47 breaks of Part 2 leave out.

Copy this file into your own copy's tests/, read it, and commit it yourself, as with the file beside it.
"""
from conftest import generate
from gateway.backends import BlockedError


def test_a_400_carries_the_reason_the_model_gave(client, backend, monkeypatch):
    def declines(model, prompt, max_tokens):
        raise BlockedError("RECITATION")

    monkeypatch.setattr(backend, "generate", declines)
    r = generate(client)
    assert (r.status_code, r.json()["reason"]) == (400, "RECITATION")


def test_only_an_answer_stopped_at_the_cap_is_marked_truncated(client, backend):
    backend.finish_reason = "OTHER"
    assert generate(client).json()["truncated"] is False
