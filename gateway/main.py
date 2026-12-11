"""Application wiring and Cloud Run entrypoint (SPEC.md, section 8)."""
import os

from fastapi import FastAPI
from google import genai
from google.genai import types

from gateway import config as gateway_config
from gateway.app import create_app
from gateway.config import GatewayConfig
from gateway.gemini import GeminiBackend


def _load_config() -> GatewayConfig:
    loader = getattr(gateway_config, "from_env", None) or getattr(
        GatewayConfig, "from_env", None
    )
    if loader is None:
        from gateway.config import from_env as loader
    return loader(os.environ)


def build_backend(config: GatewayConfig, client) -> GeminiBackend:
    """Build a GeminiBackend configured from ``config`` and ``client``."""
    return GeminiBackend(
        client=client,
        timeout_s=config.model_timeout_s,
        thinking={
            config.fast_model: config.fast_thinking,
            config.strong_model: config.strong_thinking,
        },
        thinking_allowance=config.thinking_allowance_tokens,
    )


def make_app() -> FastAPI:
    """Build the GenAI client, load config from env, and wire the FastAPI app."""
    config = _load_config()
    client = genai.Client(
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1)
        )
    )
    backend = build_backend(config, client)
    return create_app(backend=backend, config=config)
