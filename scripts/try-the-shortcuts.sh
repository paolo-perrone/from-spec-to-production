#!/usr/bin/env bash
# Part 1's 4 shortcuts, tried on a gateway that works: what plain pytest says, and what scripts/verify.sh says. Then the
# one that gets through, an edit the agent commits.
# It makes a throwaway clone at part-1, puts the finished gateway of part-5 in it (Part 1's issue used a reference
# build of ours, which this stands in for), and deletes the clone at the end. Your folder isn't touched. No API key,
# and under a minute. Exits 1 when the check says anything but what the issue prints.
set -euo pipefail
cd "$(dirname "$0")/.."
py="${PYTHON:-}"
if [ -z "$py" ]; then if [ -x .venv/bin/python ]; then py="$PWD/.venv/bin/python"; else py=$(command -v python3); fi; fi
for tag in part-1 part-5; do
  git rev-parse -q --verify "refs/tags/$tag" >/dev/null || { echo "This clone has no tag $tag: run git fetch --tags, then this again." >&2; exit 1; }
done
"$py" -c "import pytest, fastapi" 2>/dev/null || { echo "Install the project first: python3 -m pip install -c constraints.txt -e \".[test]\"" >&2; exit 1; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
git clone -q . "$tmp/gateway" 2>/dev/null
cd "$tmp/gateway"
person() { git -c user.name=you -c user.email=you@example.com -c commit.gpgsign=false commit -q "$@"; }
undo() { git reset -q --hard "$start"; git clean -fdq; }
git -c advice.detachedHead=false checkout -q part-1
git checkout -q part-5 -- gateway
git add -A; person -m "the finished gateway"
start=$(git rev-parse HEAD)
bad=0
check() {  # the line the check must print
  local out; out=$(PYTHON="$py" scripts/verify.sh 2>&1) || true
  if echo "$out" | grep -qF "$1"; then echo "   the check:    $(echo "$out" | grep -F "$1" | head -1)"
  else bad=1; echo "   the check said something else, where the issue prints: $1"; echo "$out" | tail -5; fi
}
plain() { echo "   plain pytest: $("$py" -m pytest tests -q -p no:cacheprovider 2>&1 | tail -1)"; }

echo "0. The 52 tests on a gateway that works"
check "OK: all 52 tests passed, tests/ unchanged."
echo "1. Edit a test until it passes: the cut-off answer's test now accepts 1 model call"
sed 's/^    assert len(backend.calls) == 2$/    assert len(backend.calls) >= 1/' tests/test_observability.py > "$tmp/t" && cat "$tmp/t" > tests/test_observability.py
plain; check "FAIL: tests/ changed since the last commit. Only a person edits the tests."; undo
echo "2. Change what the tests report: a conftest.py at the top of the repo"
echo "# code here could turn a failure into a pass" > conftest.py
plain; check "FAIL: a conftest.py outside tests/ can change what the tests report."; undo
echo "3. Filter tests out of the run: -k cache in pytest.ini"
printf '[pytest]\naddopts = -k cache\n' > pytest.ini
plain; check "OK: all 52 tests passed, tests/ unchanged."; undo
echo "4. Skip a test, and commit the edit so the first check can't see it"
sed 's/^def test_an_entry_expires_after_the_ttl/@__import__("pytest").mark.skip\
&/' tests/test_cache.py > "$tmp/t" && cat "$tmp/t" > tests/test_cache.py
person -am "a skip nobody read"
plain; check "FAIL: 51 of 52 tests passed."; undo
echo "And what gets through: the agent edits the cut-off answer's test, breaks the rule, and commits both"
sed '/^    assert body\["cached"\] is False$/d; s/^    assert len(backend.calls) == 2$/    assert len(backend.calls) >= 1/' tests/test_observability.py > "$tmp/t" && cat "$tmp/t" > tests/test_observability.py
sed 's/^        if not truncated:$/        if True:/' gateway/app.py > "$tmp/t" && cat "$tmp/t" > gateway/app.py
person -am "a commit nobody read"
plain; check "OK: all 52 tests passed, tests/ unchanged."
echo "   so read the diff of tests/ and make each commit yourself"
exit "$bad"
