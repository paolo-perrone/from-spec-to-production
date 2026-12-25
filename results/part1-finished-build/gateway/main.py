"""Production entrypoint factory (SPEC.md, section 8). Builds nothing on import."""
import os

from google import genai
from google.genai import types

from gateway.app import create_app
from gateway.config import GatewayConfig, from_env
from gateway.gemini import GeminiBackend


def build_backend(config: GatewayConfig, client) -> GeminiBackend:
    thinking = {
        config.fast_model: config.fast_thinking,
        config.strong_model: config.strong_thinking,
    }
    return GeminiBackend(
        client=client,
        timeout_s=config.model_timeout_s,
        thinking=thinking,
        thinking_allowance=config.thinking_allowance_tokens,
    )


def make_app():
    config = from_env(os.environ)
    client = genai.Client(
        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
    )
    return create_app(backend=build_backend(config, client), config=config)
