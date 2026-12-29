# Build the endpoints, then fix the rule the tests missed

Part 2, "How to Make Coding Agents Prove Their Work". The request that built the gateway's 3 endpoints in 1 minute and 47
seconds, and the one message that fixed them. We sent both to Gemini 4 Hydrogen in Google Antigravity on 2026-12-03.

The agent starts from Part 1, where nothing is built and 7 tests of the endpoints fail. Give it a clone of its own that
holds Part 1 and nothing later, outside the course repo's folder, or it can read the finished gateway from the later tags.
Run this in the course repo's folder:

```
course=$PWD
git clone --no-tags --single-branch --branch part-1 https://github.com/paolo-perrone/from-spec-to-production ~/gateway-build
cd ~/gateway-build && git remote remove origin && git switch -c build
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -c constraints.txt -e ".[test]"
```

First message, with the folder's path in place of ours:

```text
The repo is the folder <full path of gateway-build>. Build the gateway's endpoints in SPEC.md so that the 7 tests in tests/test_core.py pass. The work is done when scripts/verify.sh tests/test_core.py prints OK.
```

When it reports, run `scripts/verify.sh tests/test_core.py` yourself, read the diff and commit it. Then look at the line of
`gateway/app.py` that calls `cache.put`: which model does it file the answer under after a fallback? Ours used the one that
answered, against cache rule 1. Add the test that catches it to `tests/test_core.py`, and commit that too:

```python
def test_a_fallback_answer_is_cached_under_the_routed_model(client, backend, monkeypatch):
    keys = []
    monkeypatch.setattr("gateway.cache.Cache.put", lambda self, key, text: keys.append(key))
    backend.failing = {FAST}
    assert generate(client, "same question", quality="fast").status_code == 200
    assert keys == [("same question", 256, FAST)]
```

If your agent's code fails it, send the second message in the same conversation:

```text
I committed your work and added one test to tests/test_core.py. scripts/verify.sh tests/test_core.py now fails. Make it pass.
```

The 3 states are in the course repo's history, not in that clone: our agent's build with the wrong key (`245015e`), the build with our test, where 7
of 8 pass (`c7596b6`), and the agent's fix (`20a5752`). In your full
clone of the course, with its .venv active, `git switch --detach c7596b6 && scripts/verify.sh tests/test_core.py` shows the
failure, and `git switch main` brings you back.
