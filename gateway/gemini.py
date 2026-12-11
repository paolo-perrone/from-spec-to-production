"""Gemini backend wrapping the google.genai client (SPEC.md, section 7)."""
from collections.abc import Mapping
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


class GeminiBackend:
    """Backend adapter calling google.genai.Client.models.generate_content."""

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

    def generate(self, model: str, prompt: str, max_tokens: int) -> Completion:
        """Generate a completion for ``prompt`` on ``model``."""
        thinking_level = self.thinking.get(model)
        thinking_config = (
            types.ThinkingConfig(thinking_level=thinking_level)
            if thinking_level is not None
            else None
        )
        config = types.GenerateContentConfig(
            max_output_tokens=max_tokens + self.thinking_allowance,
            thinking_config=thinking_config,
            http_options=types.HttpOptions(timeout=int(round(self.timeout_s * 1000))),
        )
        try:
            response = self.client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
        except Exception as exc:
            raise BackendError(_format_backend_error(exc)) from exc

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

        text = getattr(response, "text", None)
        if not text:
            raise BackendError("empty_response")

        usage = getattr(response, "usage_metadata", None)
        input_tokens = (
            (getattr(usage, "prompt_token_count", None) or 0)
            if usage is not None
            else 0
        )
        candidate_tokens = (
            (getattr(usage, "candidates_token_count", None) or 0)
            if usage is not None
            else 0
        )
        thought_tokens = (
            (getattr(usage, "thoughts_token_count", None) or 0)
            if usage is not None
            else 0
        )
        return Completion(
            text=text,
            input_tokens=input_tokens,
            output_tokens=candidate_tokens + thought_tokens,
            model_version=getattr(response, "model_version", None),
            finish_reason=finish_reason,
        )
