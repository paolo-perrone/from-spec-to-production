"""Part 8: streaming an answer (SPEC.md, section 16)."""
import json
import logging
import threading

import pytest
from fastapi.testclient import TestClient

from conftest import FAST, STRONG, generate
from gateway.app import create_app
from test_retry import TURNED_AWAY, FakeSleep


def stream(client, prompt="hello", **body):
    return client.post("/v1/generate", json={"prompt": prompt, "stream": True, **body})


def events(response):
    """A stream's events in order, as (name, data) pairs."""
    assert response.headers["content-type"].startswith("text/event-stream")
    out = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((fields["event"], json.loads(fields["data"])))
    return out


def _log_entries(caplog):
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "gateway"]


def test_a_stream_sends_the_answer_in_pieces_and_then_done(client, backend):
    backend.pieces["hello"] = ["hi ", "there"]
    backend.first_left = threading.Event()  # the model's second piece comes only once the first has left the gateway

    async def watched(scope, receive, send):
        async def seen(message):
            if b"event: delta" in message.get("body", b""):
                backend.first_left.set()
            await send(message)
        await client.app(scope, receive, seen)

    r = stream(TestClient(watched), "hello")
    assert r.status_code == 200
    assert backend.on_event_loop is False  # rule 12: read in a thread, so a slow answer holds up no other request
    sent = events(r)
    assert [name for name, _ in sent] == ["delta", "delta", "done"]
    assert [data["text"] for name, data in sent if name == "delta"] == ["hi ", "there"]


def test_the_pieces_join_to_the_text_the_same_question_returns_without_stream(client, backend):
    backend.replies["hello"] = "hi there"
    backend.pieces["hello"] = ["hi ", "the", "re"]
    plain = generate(client, "hello", quality="best").json()["text"]
    sent = events(stream(client, "hello", quality="fast"))
    assert "".join(data["text"] for name, data in sent if name == "delta") == plain


def test_done_carries_what_a_plain_answer_carries_and_the_time_to_the_first_text(client, backend):
    backend.first_piece_s[FAST] = 2.0
    backend.latency_s[FAST] = 5.0
    r = stream(client, quality="fast")
    name, done = events(r)[-1]
    assert name == "done"
    assert r.headers["X-Request-ID"] == done["request_id"]
    assert done.keys() == {"model", "cached", "fallback", "truncated", "latency_ms", "first_token_ms",
                           "cost_usd", "request_id"}
    assert done["first_token_ms"] == pytest.approx(2000.0)
    assert done["latency_ms"] == pytest.approx(5000.0)


def test_a_streamed_answer_costs_what_its_last_chunk_counts(client):
    _, done = events(stream(client, quality="fast"))[-1]
    assert done["cost_usd"] == pytest.approx(100 * 1.0 / 1e6 + 50 * 2.0 / 1e6)


def test_a_stream_flag_that_is_no_boolean_is_rejected(client):
    assert stream(client, stream="maybe").status_code == 422


def test_a_blocked_prompt_is_still_a_400_and_no_stream_starts(client, backend):
    backend.blocked = {FAST, STRONG}
    r = stream(client, "same question", quality="fast")
    assert r.status_code == 400
    assert r.json()["error"] == "blocked"
    assert [call[0] for call in backend.stream_calls] == [FAST]
    backend.failing, backend.blocked = {FAST}, {STRONG}  # section 1: a block from either model is a 400
    assert stream(client, "another question", quality="fast").status_code == 400


def test_no_model_answering_is_still_a_502_and_no_stream_starts(client, backend):
    backend.failing = {FAST, STRONG}
    r = stream(client, quality="fast")
    assert r.status_code == 502
    assert r.json()["error"] == "upstream_unavailable"
    assert [call[0] for call in backend.stream_calls] == [FAST, STRONG]


def test_a_model_that_fails_before_its_first_text_falls_back(client, backend):
    backend.failing = {FAST}
    backend.first_piece_s = {FAST: 2.0, STRONG: 3.0}
    sent = events(stream(client, quality="fast"))
    name, done = sent[-1]
    assert name == "done"
    assert done["fallback"] is True
    assert done["model"] == STRONG
    assert done["first_token_ms"] == pytest.approx(5000.0)  # from the request, the failed call included
    assert [call[0] for call in backend.stream_calls] == [FAST, STRONG]
    assert generate(client, quality="fast").json()["cached"] is True  # section 3, rule 5: filed under the routed model


def test_a_model_that_fails_after_its_first_text_ends_the_stream_and_is_not_retried(client, backend):
    backend.pieces["hello"] = ["a", "b", "c"]
    backend.fail_after = {FAST: 1}
    r = stream(client, "hello", quality="fast")
    assert r.status_code == 200
    sent = events(r)
    assert sent[0] == ("delta", {"text": "a"})
    assert sent[-1][0] == "error"
    assert sent[-1][1]["error"] == "upstream_interrupted"
    assert sent[-1][1]["request_id"]
    assert len(sent) == 2
    assert [call[0] for call in backend.stream_calls] == [FAST]


def test_a_block_after_the_first_text_ends_the_stream_as_blocked_and_is_never_cached(client, backend, caplog):
    backend.pieces["hello"] = ["a", "b"]
    backend.block_after = {FAST: 1}
    with caplog.at_level(logging.INFO, logger="gateway"):
        sent = events(stream(client, "hello", quality="fast"))
    (entry,) = _log_entries(caplog)
    assert (entry["status"], entry["severity"], entry["interrupted"], entry["cost_usd"]) == (200, "WARNING", True, None)
    assert sent == [("delta", {"text": "a"}),
                    ("error", {"error": "blocked", "reason": "RECITATION", "request_id": sent[-1][1]["request_id"]})]
    assert client.get("/metrics").json()["cost_unknown_calls"] == 1  # rule 10: a block after text too
    backend.block_after = {}
    events(stream(client, "hello", quality="fast"))
    assert [call[0] for call in backend.stream_calls] == [FAST, FAST]


def test_an_interrupted_stream_is_never_cached(client, backend):
    backend.pieces["hello"] = ["a", "b"]
    backend.fail_after = {FAST: 1}
    stream(client, "hello", quality="fast")
    backend.fail_after = {}
    name, done = events(stream(client, "hello", quality="fast"))[-1]
    assert name == "done"
    assert done["cached"] is False
    assert len(backend.stream_calls) == 2


def test_a_cache_hit_streams_the_stored_answer_and_calls_no_model(client, backend):
    generate(client, "same question", quality="fast")
    r = stream(client, "same question", quality="fast")
    sent = events(r)
    assert sent[0] == ("delta", {"text": f"answer from {FAST}"})
    name, done = sent[-1]
    assert name == "done"
    assert done["cached"] is True
    assert done["cost_usd"] == 0
    assert done["first_token_ms"] is not None
    assert done["request_id"] == r.headers["X-Request-ID"]
    assert len(sent) == 2
    assert len(backend.calls) == 1
    assert backend.stream_calls == []


def test_a_streamed_answer_is_cached_whole_for_a_plain_request(client, backend):
    backend.pieces["same question"] = ["one ", "two"]
    events(stream(client, "same question", quality="fast"))
    body = generate(client, "same question", quality="fast").json()
    assert body["cached"] is True
    assert body["text"] == "one two"
    assert backend.calls == []
    assert len(backend.stream_calls) == 1


def test_a_stream_cut_off_at_the_cap_says_so_and_is_never_cached(client, backend):
    backend.finish_reason = "MAX_TOKENS"
    _, done = events(stream(client, "same question"))[-1]
    assert done["truncated"] is True
    _, again = events(stream(client, "same question"))[-1]
    assert again["cached"] is False
    assert len(backend.stream_calls) == 2


def test_a_stream_writes_one_log_line_with_the_time_to_the_first_text(client, backend, caplog):
    backend.first_piece_s[FAST] = 2.0
    backend.latency_s[FAST] = 5.0
    with caplog.at_level(logging.INFO, logger="gateway"):
        events(stream(client, quality="fast"))
    (entry,) = _log_entries(caplog)
    assert entry["stream"] is True
    assert entry["status"] == 200
    assert entry["first_token_ms"] == pytest.approx(2000.0)
    assert entry["interrupted"] is False


def test_a_plain_request_logs_that_it_did_not_stream(client, caplog):
    with caplog.at_level(logging.INFO, logger="gateway"):
        generate(client)
    (entry,) = _log_entries(caplog)
    assert entry["stream"] is False
    assert entry["first_token_ms"] is None


def test_an_interrupted_stream_logs_an_error_and_no_cost(client, backend, caplog):
    backend.reasons = [TURNED_AWAY]
    backend.first_piece_s = {FAST: 1.0, STRONG: 3.0}
    backend.pieces["hello"] = ["a", "b"]
    backend.fail_after = {STRONG: 1}
    with caplog.at_level(logging.INFO, logger="gateway"):
        stream(client, "hello", quality="fast")
    (entry,) = _log_entries(caplog)
    assert entry["status"] == 200
    assert entry["severity"] == "ERROR"
    assert entry["interrupted"] is True
    assert entry["cost_usd"] is None
    assert entry["errors"] == [{"model": FAST, "reason": TURNED_AWAY, "ms": 1000},
                               {"model": STRONG, "reason": f"{STRONG} interrupted", "ms": 3000}]  # each call's own time


def test_metrics_count_the_calls_whose_cost_nobody_reported(client, backend):
    backend.pieces["hello"] = ["a", "b"]
    backend.fail_after = {FAST: 1}
    stream(client, "hello", quality="fast")
    stream(client, "another question", quality="fast")
    m = client.get("/metrics").json()
    assert m["cost_unknown_calls"] == 1
    assert m["requests"] == 2
    assert m["cost_usd_total"] == pytest.approx(100 * 1.0 / 1e6 + 50 * 2.0 / 1e6)  # the answer that ended on done


def test_before_any_text_a_stream_makes_the_same_model_calls_as_a_plain_request(backend, config, clock, caplog):
    # refused once, refused by both models, refused 3 times, then a refusal too late: whatever a plain request gets, a stream gets
    sleep = FakeSleep(clock)
    client = TestClient(create_app(backend=backend, config=config, clock=clock, sleep=sleep))
    turned_away = [([TURNED_AWAY], 1.0, [FAST, STRONG]), ([TURNED_AWAY] * 2, 1.0, [FAST, STRONG, FAST]),
                   ([TURNED_AWAY] * 3, 1.0, [FAST, STRONG, FAST]), ([TURNED_AWAY] * 2, 40.0, [FAST, STRONG])]
    for number, (reasons, seconds, asked) in enumerate(turned_away):
        backend.latency_s = backend.first_piece_s = {FAST: seconds, STRONG: seconds}
        seen = []
        for ask in (generate, stream):
            backend.calls.clear(), backend.stream_calls.clear(), sleep.waits.clear(), caplog.clear()
            backend.reasons = list(reasons)
            with caplog.at_level(logging.INFO, logger="gateway"):
                status = ask(client, f"question {number}, {ask.__name__}", quality="fast").status_code
            (entry,) = _log_entries(caplog)
            calls = backend.calls if ask is generate else backend.stream_calls
            seen.append((status, [call[0] for call in calls], list(sleep.waits),
                         {key: entry[key] for key in ("status", "model", "fallback", "severity", "errors")}))
        assert seen[0][1] == asked
        assert seen[1] == seen[0]
    backend.latency_s = backend.first_piece_s = {}
    backend.reasons, backend.blocked = [TURNED_AWAY] * 2, {FAST}  # the third call is a block: a 400, as in section 1
    assert stream(client, "blocked at the third call", quality="fast").status_code == 400
