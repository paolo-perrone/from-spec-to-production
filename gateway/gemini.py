"""Gemini backend wrapping the google.genai client (SPEC.md, sections 7 and 16)."""
from collections.abc import Iterator, Mapping
from enum import Enum

from google.genai import types

from gateway.backends import BackendError, BlockedError, Completion

_BLOCKED_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "RECITATION",
        "MODEL_ARMOR",
    }
)


def _reason_str(reason: object) -> str | None:
    if reason is None:
        return None
    if isinstance(reason, Enum):
        return str(reason.value)
    return str(reason)


def _format_backend_error(exc: Exception) -> str:
    code = getattr(exc, "code", None)
    if code is None:
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None)
    if isinstance(code, int) and not isinstance(code, bool) and code > 0:
        return f"{type(exc).__name__} {code}"
    return type(exc).__name__


def _extract_finish_reason(response: object) -> str | None:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    block_reason = _reason_str(getattr(prompt_feedback, "block_reason", None))
    if block_reason and block_reason != "BLOCKED_REASON_UNSPECIFIED":
        raise BlockedError(block_reason)

    candidates = getattr(response, "candidates", None) or []
    raw_finish_reason = (
        getattr(candidates[0], "finish_reason", None) if candidates else None
    )
    finish_reason = _reason_str(raw_finish_reason)
    if finish_reason in _BLOCKED_FINISH_REASONS:
        raise BlockedError(finish_reason)
    return finish_reason


def _extract_token_counts(usage: object) -> tuple[int, int]:
    if usage is None:
        return 0, 0
    input_tokens = getattr(usage, "prompt_token_count", None) or 0
    candidate_tokens = getattr(usage, "candidates_token_count", None) or 0
    thought_tokens = getattr(usage, "thoughts_token_count", None) or 0
    return input_tokens, candidate_tokens + thought_tokens


class GeminiBackend:
    """Backend adapter calling google.genai.Client.models."""

    def __init__(
        self,
        client,
        timeout_s: float,
        thinking: Mapping[str, str] | None = None,
        thinking_allowance: int = 0,
    ) -> None:
        self.client = client
        self.timeout_s = timeout_s
        self.thinking = dict(thinking) if thinking is not None else {}
        self.thinking_allowance = thinking_allowance

    def _build_config(self, model: str, max_tokens: int) -> types.GenerateContentConfig:
        thinking_level = self.thinking.get(model)
        thinking_config = (
            types.ThinkingConfig(thinking_level=thinking_level)
            if thinking_level is not None
            else None
        )
        return types.GenerateContentConfig(
            max_output_tokens=max_tokens + self.thinking_allowance,
            thinking_config=thinking_config,
            http_options=types.HttpOptions(timeout=int(round(self.timeout_s * 1000))),
        )

    def generate(self, model: str, prompt: str, max_tokens: int) -> Completion:
        """Generate a completion for ``prompt`` on ``model``."""
        config = self._build_config(model, max_tokens)
        try:
            response = self.client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
        except Exception as exc:
            raise BackendError(_format_backend_error(exc)) from exc

        finish_reason = _extract_finish_reason(response)

        text = getattr(response, "text", None)
        if not text:
            raise BackendError("empty_response")

        input_tokens, output_tokens = _extract_token_counts(
            getattr(response, "usage_metadata", None)
        )
        return Completion(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_version=getattr(response, "model_version", None),
            finish_reason=finish_reason,
        )

    def generate_stream(
        self, model: str, prompt: str, max_tokens: int
    ) -> Iterator[str | Completion]:
        """Yield answer text pieces for ``prompt`` on ``model``, then one ``Completion``."""
        config = self._build_config(model, max_tokens)
        pieces: list[str] = []
        finish_reason: str | None = None
        last_usage: object = None
        model_version: str | None = None

        try:
            stream = self.client.models.generate_content_stream(
                model=model,
                contents=prompt,
                config=config,
            )
            for chunk in stream:
                chunk_finish_reason = _extract_finish_reason(chunk)
                if chunk_finish_reason is not None:
                    finish_reason = chunk_finish_reason

                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage

                mv = getattr(chunk, "model_version", None)
                if mv is not None:
                    model_version = mv

                piece = getattr(chunk, "text", None)
                if piece:
                    pieces.append(piece)
                    yield piece
        except (BlockedError, BackendError):
            raise
        except Exception as exc:
            raise BackendError(_format_backend_error(exc)) from exc

        if not pieces:
            raise BackendError("empty_response")
        if finish_reason is None:
            raise BackendError("no_finish_reason")

        input_tokens, output_tokens = _extract_token_counts(last_usage)
        yield Completion(
            text="".join(pieces),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_version=model_version,
            finish_reason=finish_reason,
        )
