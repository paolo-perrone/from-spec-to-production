"""Part 3, cache agent: repeated requests (SPEC.md, section 3)."""
from conftest import FAST, STRONG, generate


def test_a_first_request_is_not_cached(client):
    assert generate(client).json()["cached"] is False


def test_a_repeated_request_is_served_from_the_cache(client, backend):
    generate(client, "same question")
    body = generate(client, "same question").json()
    assert body["cached"] is True
    assert body["cost_usd"] == 0
    assert len(backend.calls) == 1


def test_a_different_max_tokens_is_a_miss(client, backend):
    generate(client, "same question", max_tokens=100)
    generate(client, "same question", max_tokens=200)
    assert len(backend.calls) == 2


def test_the_same_prompt_routed_to_the_other_model_is_a_miss(client, backend):
    generate(client, "same question", quality="fast")
    generate(client, "same question", quality="best")
    assert [call[0] for call in backend.calls] == [FAST, STRONG]


def test_an_entry_expires_after_the_ttl(client, backend, clock):
    generate(client, "same question")
    clock.advance(3601)
    body = generate(client, "same question").json()
    assert body["cached"] is False
    assert len(backend.calls) == 2


def test_a_failed_request_is_never_cached(client, backend):
    backend.failing = {FAST, STRONG}
    assert generate(client, "same question").status_code == 502
    backend.failing = set()
    r = generate(client, "same question")
    assert r.status_code == 200
    assert r.json()["cached"] is False


def test_the_cache_class_keeps_an_entry_until_its_ttl(clock):
    from gateway.cache import Cache

    cache = Cache(ttl_seconds=10, clock=clock)
    key = ("hi", 256, FAST)
    assert cache.get(key) is None
    cache.put(key, "hello")
    assert cache.get(key) == "hello"
    clock.advance(11)
    assert cache.get(key) is None
