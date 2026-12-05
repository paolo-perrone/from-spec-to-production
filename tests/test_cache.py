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


def test_a_different_prompt_is_a_miss(client, backend):
    backend.replies["first question"] = "first answer"
    backend.replies["second question"] = "second answer"
    first = generate(client, "first question").json()
    second = generate(client, "second question").json()
    assert first["cached"] is False
    assert second["cached"] is False
    assert second["text"] == "second answer"
    assert len(backend.calls) == 2


def test_the_cache_class_treats_a_different_model_as_a_miss(clock):
    from gateway.cache import Cache

    cache = Cache(ttl_seconds=60, clock=clock)
    cache.put(("same question", 256, FAST), "fast answer")
    assert cache.get(("same question", 256, STRONG)) is None
    assert cache.get(("same question", 256, FAST)) == "fast answer"


def test_a_different_case_prompt_is_a_miss(client, backend):
    backend.replies["Hello"] = "upper answer"
    backend.replies["hello"] = "lower answer"
    generate(client, "Hello")
    second = generate(client, "hello").json()
    assert second["cached"] is False
    assert second["text"] == "lower answer"
    assert len(backend.calls) == 2


def test_a_whitespace_different_prompt_is_a_miss(client, backend):
    backend.replies["same question"] = "trimmed answer"
    backend.replies[" same question "] = "padded answer"
    generate(client, "same question")
    second = generate(client, " same question ").json()
    assert second["cached"] is False
    assert second["text"] == "padded answer"
    assert len(backend.calls) == 2


def test_an_entry_remains_cached_until_just_before_the_ttl(client, backend, clock):
    generate(client, "same question")
    clock.advance(3599)
    body = generate(client, "same question").json()
    assert body["cached"] is True
    assert body["cost_usd"] == 0
    assert len(backend.calls) == 1
    clock.advance(2)
    expired = generate(client, "same question").json()
    assert expired["cached"] is False
    assert len(backend.calls) == 2


def test_reading_a_cached_entry_does_not_extend_its_ttl(clock):
    from gateway.cache import Cache

    cache = Cache(ttl_seconds=10, clock=clock)
    key = ("hi", 256, FAST)
    cache.put(key, "hello")
    clock.advance(6)
    assert cache.get(key) == "hello"
    clock.advance(5)
    assert cache.get(key) is None


def test_a_zero_ttl_never_serves_from_the_cache(clock):
    from gateway.cache import Cache

    cache = Cache(ttl_seconds=0, clock=clock)
    key = ("hi", 256, FAST)
    cache.put(key, "hello")
    assert cache.get(key) is None


def test_putting_an_existing_key_updates_its_value_and_ttl(clock):
    from gateway.cache import Cache

    cache = Cache(ttl_seconds=10, clock=clock)
    key = ("hi", 256, FAST)
    cache.put(key, "first")
    clock.advance(6)
    cache.put(key, "second")
    clock.advance(6)
    assert cache.get(key) == "second"
    clock.advance(11)
    cache.put(key, "third")
    assert cache.get(key) == "third"


def test_multiple_repeated_requests_stay_cached(client, backend):
    generate(client, "same question")
    second = generate(client, "same question").json()
    third = generate(client, "same question").json()
    assert second["cached"] is True
    assert second["cost_usd"] == 0
    assert third["cached"] is True
    assert third["cost_usd"] == 0
    assert len(backend.calls) == 1


def test_the_cache_class_preserves_an_empty_string_value(clock):
    from gateway.cache import Cache

    cache = Cache(ttl_seconds=10, clock=clock)
    key = ("empty reply", 256, FAST)
    cache.put(key, "")
    assert cache.get(key) == ""


def test_separate_cache_instances_do_not_share_entries(clock):
    from gateway.cache import Cache

    first = Cache(ttl_seconds=60, clock=clock)
    second = Cache(ttl_seconds=60, clock=clock)
    key = ("same question", 256, FAST)
    first.put(key, "from first")
    assert second.get(key) is None
    assert first.get(key) == "from first"
