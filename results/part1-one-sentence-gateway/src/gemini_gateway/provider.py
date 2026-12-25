"""Gemini model provider abstraction, Google GenAI SDK adapter, and mock provider."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Protocol

from google import genai
from google.genai import types

from gemini_gateway.models import GatewayRequest, TokenUsage
from gemini_gateway.router import estimate_token_count


class ProviderError(RuntimeError):
    """Raised when an upstream LLM provider call fails."""


@dataclass(frozen=True, slots=True)
class ProviderResult:
    """Normalized output and token metadata returned by a model provider."""

    text: str
    usage: TokenUsage
    finish_reason: str | None = None


class LLMProvider(Protocol):
    """Protocol implemented by Gemini and mock providers."""

    def generate(self, model: str, request: GatewayRequest) -> ProviderResult:
        """Execute a content generation request on the target model."""


class GoogleGenAIProvider:
    """Provider backed by the official google-genai Python SDK."""

    def __init__(self, api_key: str | None = None, client: genai.Client | None = None) -> None:
        self._api_key = api_key
        self._client = client

    def _get_client(self) -> genai.Client:
        if self._client is None:
            try:
                self._client = genai.Client(api_key=self._api_key) if self._api_key else genai.Client()
            except Exception as exc:
                raise ProviderError(
                    "Failed to initialize Google GenAI client. Set GEMINI_API_KEY or run with mock mode."
                ) from exc
        return self._client

    def generate(self, model: str, request: GatewayRequest) -> ProviderResult:
        client = self._get_client()
        system_instruction, turns = request.normalized_turns()

        contents = [
            types.Content(
                role=turn.role,
                parts=[types.Part.from_text(text=turn.content)],
            )
            for turn in turns
        ]

        config_kwargs: dict[str, Any] = {}
        if system_instruction is not None:
            config_kwargs["system_instruction"] = system_instruction
        if request.temperature is not None:
            config_kwargs["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            config_kwargs["max_output_tokens"] = request.max_output_tokens
        if request.top_p is not None:
            config_kwargs["top_p"] = request.top_p
        if request.response_mime_type is not None:
            config_kwargs["response_mime_type"] = request.response_mime_type
        if request.thinking_level is not None:
            config_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=request.thinking_level
            )

        gen_config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None

        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=gen_config,
            )
        except Exception as exc:
            raise ProviderError(f"Gemini API call failed for model {model!r}: {exc}") from exc

        text = self._extract_text(response)
        usage = self._extract_usage(response)
        finish_reason = self._extract_finish_reason(response)
        return ProviderResult(text=text, usage=usage, finish_reason=finish_reason)

    @staticmethod
    def _extract_text(response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text:
            return text
        candidates = getattr(response, "candidates", None) or []
        parts_text: list[str] = []
        for candidate in candidates:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or []:
                if getattr(part, "thought", False) is True:
                    continue
                part_text = getattr(part, "text", None)
                if part_text:
                    parts_text.append(part_text)
        return "".join(parts_text)

    @staticmethod
    def _extract_usage(response: Any) -> TokenUsage:
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return TokenUsage()
        prompt_tokens = int(getattr(meta, "prompt_token_count", None) or 0)
        cached_input_tokens = int(getattr(meta, "cached_content_token_count", None) or 0)
        output_tokens = int(getattr(meta, "candidates_token_count", None) or 0)
        thinking_tokens = int(getattr(meta, "thoughts_token_count", None) or 0)
        total_tokens = int(
            getattr(meta, "total_token_count", None)
            or (prompt_tokens + output_tokens + thinking_tokens)
        )
        return TokenUsage(
            prompt_tokens=prompt_tokens,
            cached_input_tokens=cached_input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            total_tokens=total_tokens,
        )

    @staticmethod
    def _extract_finish_reason(response: Any) -> str | None:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return None
        reason = getattr(candidates[0], "finish_reason", None)
        if reason is None:
            return None
        return str(getattr(reason, "value", reason))


class MockGeminiProvider:
    """Offline deterministic Gemini simulator for demos and integration testing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def generate(self, model: str, request: GatewayRequest) -> ProviderResult:
        combined = request.combined_user_text()
        self.calls.append((model, combined))

        prompt_tokens = max(4, estimate_token_count(combined))
        is_strong = "pro" in model.lower()
        digest = hashlib.sha256(f"{model}:{combined}".encode("utf-8")).hexdigest()[:8]

        if is_strong:
            text = (
                f"[mock:{model}] Deep analysis ({digest}) for prompt "
                f"({prompt_tokens} est. input tokens): {combined[:160]}"
            )
            thinking_tokens = 120
            output_tokens = max(24, estimate_token_count(text))
        else:
            text = f"[mock:{model}] Quick response ({digest}): {combined[:120]}"
            thinking_tokens = 0
            output_tokens = max(12, estimate_token_count(text))

        total_tokens = prompt_tokens + output_tokens + thinking_tokens
        return ProviderResult(
            text=text,
            usage=TokenUsage(
                prompt_tokens=prompt_tokens,
                cached_input_tokens=0,
                output_tokens=output_tokens,
                thinking_tokens=thinking_tokens,
                total_tokens=total_tokens,
            ),
            finish_reason="STOP",
        )
