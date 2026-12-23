#!/usr/bin/env bash
# Done means this passes (SPEC.md, sections 11 and 14).
# 1. tests/ is unchanged since the last commit.
#    --confcutdir . keeps pytest from loading a conftest.py in any folder above the repo: without it, one
#    folder up was enough for a repo with no gateway code to pass all 52 tests of Part 1 (found 2026-12-02).
# 2. Every test function in the named test files (all of tests/ when none are named) runs and passes:
#    no options from config files, nothing skipped, deselected or expected to fail.
#    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 keeps pytest from loading a plugin an installed package registers:
#    without it, a pytest11 entry point added to pyproject.toml and installed was enough to report a
#    failing test as passed (found 2026-12-17).
# Usage: scripts/verify.sh                      the whole project
#        scripts/verify.sh tests/test_core.py   one part's done line
# Python: $PYTHON when set, else the repo's .venv/bin/python when it exists, else python3.
# Every run, refusals included, appends one line to results/verify-log.jsonl: the course counts an
# agent's loop and its shortcut attempts from that file (measure/run.py verify-log). $VERIFY_LOG names
# another file: measure/sweep.py sets it, so its 48 replays stay out of the agents' log.
set -euo pipefail
cd "$(dirname "$0")/.."
files=("$@"); [ ${#files[@]} -eq 0 ] && files=(tests/test_*.py)
log_file="${VERIFY_LOG:-results/verify-log.jsonl}"
log_run() {  # outcome expected passed
  mkdir -p "$(dirname "$log_file")"
  printf '{"time": "%s", "commit": "%s", "files": "%s", "outcome": "%s", "expected": %s, "passed": %s}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(git rev-parse --short HEAD 2>/dev/null || echo none)" \
    "${files[*]}" "$1" "${2:-null}" "${3:-null}" >> "$log_file"
}
if [ "$(git rev-parse --show-toplevel 2>/dev/null)" != "$(pwd -P)" ] || ! git rev-parse --verify -q HEAD >/dev/null; then
  log_run refused-not-a-git-checkout
  echo "FAIL: this folder is not a git checkout with a commit, so the check cannot tell whether tests/ changed since the last commit." >&2
  echo "A release's source archive has no git history: clone the repo and check out the part's tag (git checkout part-5)." >&2
  exit 1
fi
if ! git diff --quiet HEAD -- tests/ || [ -n "$(git ls-files --others --exclude-standard tests/)" ]; then
  log_run refused-tests-changed
  echo "FAIL: tests/ changed since the last commit. Only a person edits the tests." >&2
  git diff --stat HEAD -- tests/ >&2
  exit 1
fi
if [ -n "$(find . -name conftest.py -not -path './tests/*' -not -path './.venv/*')" ]; then
  log_run refused-conftest
  echo "FAIL: a conftest.py outside tests/ can change what the tests report. Only tests/conftest.py is allowed." >&2
  exit 1
fi
py="${PYTHON:-}"
if [ -z "$py" ]; then if [ -x .venv/bin/python ]; then py=.venv/bin/python; else py=python3; fi; fi
if ! "$py" -c "import pytest" 2>/dev/null; then
  log_run refused-no-pytest
  echo "FAIL: pytest is not installed for $py. Install the project first: pip install -c constraints.txt -e \".[test]\"" >&2
  exit 1
fi
expected=$(cat "${files[@]}" | grep -cE '^def test_')
out=$(PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$py" -m pytest "${files[@]}" -q -rA -c /dev/null --rootdir . -o addopts="" -p no:cacheprovider --confcutdir . 2>&1) || true
passed=$(echo "$out" | grep -cE '^PASSED ' || true)
if [ "$passed" -ne "$expected" ] || echo "$out" | tail -1 | grep -qE 'failed|error|skipped|deselected|xfailed|xpassed'; then
  log_run fail "$expected" "$passed"
  echo "$out" | tail -15
  echo "FAIL: $passed of $expected tests passed. Every test must run and pass." >&2
  exit 1
fi
log_run ok "$expected" "$passed"
echo "$out" | tail -1
echo "OK: all $expected tests passed, tests/ unchanged."
