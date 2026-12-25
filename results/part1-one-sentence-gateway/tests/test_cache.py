"""Tests for canonical cache keys, TTL expiry, and LRU eviction."""

from gemini_gateway.cache import ResponseCache, build_cache_key
from gemini_gateway.models import ChatMessage, GatewayRequest, TokenUsage


def test_cache_key_normalizes_equivalent_prompt_and_messages() -> None:
    req1 = GatewayRequest(
        prompt="Hello world  ",
        system_instruction="Be concise.\r\n",
    )
    req2 = GatewayRequest(
        messages=[
            ChatMessage(role="system", content="Be concise."),
            ChatMessage(role="user", content="  Hello world"),
        ]
    )
    assert build_cache_key(req1, "gemini-3.8-flash") == build_cache_key(req2, "gemini-3.8-flash")
    assert build_cache_key(req1, "gemini-3.8-flash") != build_cache_key(req1, "gemini-3.1-pro-preview")


def test_cache_ttl_expiration_and_clear() -> None:
    cache = ResponseCache(db_path=":memory:", ttl_seconds=60, max_entries=10)
    usage = TokenUsage(prompt_tokens=10, output_tokens=5, total_tokens=15)
    cache.set(
        "k1",
        model="gemini-3.8-flash",
        text="cached answer",
        usage=usage,
        finish_reason="STOP",
        original_cost_usd=0.0001,
        now=1000.0,
    )

    hit = cache.get("k1", now=1030.0)
    assert hit is not None
    assert hit.text == "cached answer"
    assert hit.hit_count == 1

    # Expired at t=1061
    assert cache.get("k1", now=1061.0) is None
    assert cache.stats(now=1061.0)["entries"] == 0
    cache.close()


def test_cache_lru_eviction() -> None:
    cache = ResponseCache(db_path=":memory:", ttl_seconds=300, max_entries=2)
    usage = TokenUsage(prompt_tokens=5, output_tokens=5, total_tokens=10)

    cache.set("k1", model="m", text="t1", usage=usage, finish_reason="STOP", original_cost_usd=0.01, now=100.0)
    cache.set("k2", model="m", text="t2", usage=usage, finish_reason="STOP", original_cost_usd=0.01, now=101.0)
    # Touch k1 so k2 becomes least-recently-used
    assert cache.get("k1", now=102.0) is not None
    # Insert k3 -> evicts k2
    cache.set("k3", model="m", text="t3", usage=usage, finish_reason="STOP", original_cost_usd=0.01, now=103.0)

    assert cache.get("k1", now=104.0) is not None
    assert cache.get("k2", now=104.0) is None
    assert cache.get("k3", now=104.0) is not None
    assert cache.clear() == 2
    cache.close()
