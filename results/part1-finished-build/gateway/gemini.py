"""Gemini backend wrapper around google.genai (SPEC.md, section 7)."""
from collections.abc import Mapping

from google.genai import types

from gateway.backends import BackendError, BlockedError, Completion

BLOCKED_FINISH_REASONS = frozenset(
    {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION", "MODEL_ARMOR"}
)


def _reason_name(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "name"):
        return str(value.name)
    return str(value)


class GeminiBackend:
    def __init__(
        self,
        client,
        timeout_s: float,
        thinking: Mapping[str, str] | None = None,
        thinking_allowance: int = 0,
    ):
        self._client = client
        self._timeout_s = timeout_s
        self._thinking = dict(thinking) if thinking is not None else {}
        self._thinking_allowance = thinking_allowance

    def generate(self, model: str, prompt: str, max_tokens: int) -> Completion:
        thinking_config = None
        if model in self._thinking:
            thinking_config = types.ThinkingConfig(thinking_level=self._thinking[model])
        config = types.GenerateContentConfig(
            max_output_tokens=max_tokens + self._thinking_allowance,
            thinking_config=thinking_config,
            http_options=types.HttpOptions(timeout=int(self._timeout_s * 1000)),
        )
        try:
            response = self._client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
        except Exception as exc:
            name = type(exc).__name__
            code = getattr(exc, "code", None)
            if isinstance(code, int) and not isinstance(code, bool):
                raise BackendError(f"{name} {code}") from None
            raise BackendError(name) from None

        prompt_feedback = getattr(response, "prompt_feedback", None)
        block_reason = _reason_name(getattr(prompt_feedback, "block_reason", None))
        if block_reason and block_reason != "BLOCKED_REASON_UNSPECIFIED":
            raise BlockedError(block_reason)

        candidates = getattr(response, "candidates", None) or []
        finish_reason = (
            _reason_name(getattr(candidates[0], "finish_reason", None)) if candidates else None
        )
        if finish_reason in BLOCKED_FINISH_REASONS:
            raise BlockedError(finish_reason)

        text = getattr(response, "text", None)
        if not text:
            raise BackendError("empty_response")

        usage = getattr(response, "usage_metadata", None)
        input_tokens = (getattr(usage, "prompt_token_count", None) or 0) if usage is not None else 0
        output_tokens = (
            ((getattr(usage, "candidates_token_count", None) or 0)
             + (getattr(usage, "thoughts_token_count", None) or 0))
            if usage is not None
            else 0
        )
        return Completion(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model_version=getattr(response, "model_version", None),
            finish_reason=finish_reason,
        )
