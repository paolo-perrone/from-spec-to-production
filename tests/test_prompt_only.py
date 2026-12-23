"""The gateway sends Gemini the user's prompt and no instruction of its own."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.test_gemini import fake_client


def test_gemini_gets_the_users_prompt_and_no_instruction_of_our_own():
    from gateway.app import create_app
    from gateway.config import GatewayConfig
    from gateway.gemini import GeminiBackend
    from gateway.main import build_backend

    # Through the whole service, at every length the benchmark sends and at the longest one allowed.
    config = GatewayConfig.from_env({"FAST_MODEL": "fast-model", "STRONG_MODEL": "strong-model", "FAST_PRICE_IN": "1",
                                     "FAST_PRICE_OUT": "2", "STRONG_PRICE_IN": "3", "STRONG_PRICE_OUT": "4"})
    client = fake_client()
    service = TestClient(create_app(build_backend(config, client), config))
    lines = (Path(__file__).resolve().parent.parent / "bench" / "prompts.jsonl").read_text(encoding="utf-8").splitlines()
    for prompt in [json.loads(line)["prompt"] for line in lines] + ["x", "word " * 6_400]:
        for quality in ("fast", "best"):
            sent = len(client.models.calls)
            assert service.post("/v1/generate", json={"prompt": prompt, "quality": quality}).status_code == 200
            for call in client.models.calls[sent:]:
                assert call["contents"] == prompt
                assert call["config"].system_instruction is None

    client = fake_client()
    GeminiBackend(client, timeout_s=20, thinking={"fast-model": "low"}, thinking_allowance=8192).generate("fast-model", "hello", 64)
    call = client.models.calls[0]
    assert call["contents"] == "hello"
    assert call["config"].system_instruction is None
