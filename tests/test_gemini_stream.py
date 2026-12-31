"""Part 8: the Gemini backend's stream, against a fake client (SPEC.md, sections 7 and 16)."""
from types import SimpleNamespace

import pytest

from gateway.backends import BackendError, BlockedError, Completion


def chunk(*parts, finish_reason=None, usage=None, block_reason=None, model_version="fast-model-002"):
    """One chunk of a stream. Each part is (text, is_a_thought). `text` is what the real chunk's own property gives: no thoughts."""
    return SimpleNamespace(
        text="".join(text for text, thought in parts if not thought) or None,
        candidates=[SimpleNamespace(
            content=SimpleNamespace(parts=[SimpleNamespace(text=text, thought=thought) for text, thought in parts]),
            finish_reason=finish_reason,
        )],
        usage_metadata=usage,
        model_version=model_version,
        prompt_feedback=SimpleNamespace(block_reason=block_reason) if block_reason else None,
    )


USAGE = SimpleNamespace(prompt_token_count=12, candidates_token_count=30, thoughts_token_count=8)
SO_FAR = SimpleNamespace(prompt_token_count=12, candidates_token_count=2, thoughts_token_count=8)  # a count on an earlier chunk


class ClientError(Exception):
    code = 429


class FakeStreamModels:
    def __init__(self, chunks, error_after=None, error=None):
        self.chunks, self.error_after, self.calls = chunks, error_after, []
        self.error = error or TimeoutError("read timed out")

    def generate_content_stream(self, **kwargs):
        self.calls.append(kwargs)
        for sent, one in enumerate(self.chunks):
            if self.error_after == sent:
                raise self.error
            yield one


def fake_client(chunks, error_after=None, error=None):
    return SimpleNamespace(models=FakeStreamModels(chunks, error_after, error))


def test_a_stream_yields_the_answer_text_without_the_thoughts_then_one_completion():
    from gateway.gemini import GeminiBackend

    client = fake_client([
        chunk(("planning the answer", True)),
        chunk(("hi ", False), usage=SO_FAR),
        chunk(("there", False), finish_reason="STOP", usage=USAGE),
    ])
    out = list(GeminiBackend(client, timeout_s=20).generate_stream("fast-model", "hello", 64))
    assert out[:-1] == ["hi ", "there"]
    last = out[-1]
    assert isinstance(last, Completion)
    assert last.text == "hi there"
    assert last.input_tokens == 12
    assert last.output_tokens == 38
    assert last.model_version == "fast-model-002"
    assert last.finish_reason == "STOP"


def test_a_stream_passes_the_model_the_same_limit_thinking_and_timeout_as_a_plain_call():
    from gateway.gemini import GeminiBackend

    client = fake_client([chunk(("hi", False), finish_reason="STOP", usage=USAGE)])
    backend = GeminiBackend(client, timeout_s=20, thinking={"fast-model": "medium"}, thinking_allowance=8192)
    list(backend.generate_stream("fast-model", "hello", 64))
    call = client.models.calls[0]
    assert call["model"] == "fast-model"
    assert call["contents"] == "hello"
    assert call["config"].max_output_tokens == 64 + 8192
    assert str(call["config"].thinking_config.thinking_level).upper().endswith("MEDIUM")
    assert call["config"].http_options.timeout == 20000


def test_a_failure_in_the_middle_of_a_stream_or_a_stream_with_no_text_becomes_a_backend_error():
    from gateway.gemini import GeminiBackend

    client = fake_client([chunk(("hi ", False)), chunk(("there", False))], error_after=1)
    stream = GeminiBackend(client, timeout_s=20).generate_stream("fast-model", "hello", 64)
    assert next(stream) == "hi "
    with pytest.raises(BackendError, match="^TimeoutError$"):
        next(stream)

    cut_off = GeminiBackend(fake_client([chunk(("half an ", False), usage=SO_FAR)]), timeout_s=20).generate_stream("fast-model", "hello", 64)
    assert next(cut_off) == "half an "
    with pytest.raises(BackendError, match="^no_finish_reason$"):  # no end mark: half an answer, never a whole one
        next(cut_off)

    # refused before any text: the code stays in the name, because the third call looks for it, and nothing is asked again here
    refused = fake_client([chunk(("hi", False))], error_after=0, error=ClientError("hello"))
    with pytest.raises(BackendError, match="^ClientError 429$"):
        next(GeminiBackend(refused, timeout_s=20).generate_stream("fast-model", "hello", 64))
    assert len(refused.models.calls) == 1

    only_thoughts = fake_client([chunk(("planning", True)), chunk(finish_reason="STOP", usage=USAGE)])
    with pytest.raises(BackendError, match="^empty_response$"):
        next(GeminiBackend(only_thoughts, timeout_s=20).generate_stream("fast-model", "hello", 64))


def test_a_block_on_the_first_chunk_is_a_blocked_error_before_any_text():
    from gateway.gemini import GeminiBackend

    client = fake_client([chunk(block_reason="JAILBREAK")])
    with pytest.raises(BlockedError, match="JAILBREAK"):
        next(GeminiBackend(client, timeout_s=20).generate_stream("fast-model", "hello", 64))


def test_a_block_after_the_first_text_is_a_blocked_error_once_that_text_is_out():
    from gateway.gemini import GeminiBackend

    client = fake_client([chunk(("hi ", False)), chunk(finish_reason="RECITATION")])
    stream = GeminiBackend(client, timeout_s=20).generate_stream("fast-model", "hello", 64)
    assert next(stream) == "hi "
    with pytest.raises(BlockedError, match="RECITATION"):
        next(stream)
