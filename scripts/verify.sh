#!/usr/bin/env bash
# Done means this passes (SPEC.md, sections 11 and 14). It needs bash: on Windows, run it in WSL.
# 1. tests/ is as the last commit left it. The comparison uses a fresh index, so an edit git was told to ignore
#    (skip-worktree, assume-unchanged) and a new file that an ignore rule hides are both seen (found 2026-12-24).
#    Each file is also compared byte for byte, so a git filter can't make an edit look unchanged (same day).
#    Compiled tests in tests/__pycache__ are deleted first, because pytest runs one in place of its source (same day).
# 2. Every test function in the named test files (all of tests/test_*.py when none are named) runs and passes, and with
#    none named, a test file anywhere else in tests/ is refused, because it would not run:
#    no options from config files, nothing skipped, deselected or expected to fail. Each test is its own def test_
#    function: one that runs several cases under one name fails the count even when every case passes, and says so.
#    --confcutdir . keeps pytest from loading a conftest.py in any folder above the repo: without it, one
#    folder up was enough for a repo with no gateway code to pass all 52 tests of Part 1 (found 2026-12-02).
#    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 keeps pytest from loading a plugin an installed package registers:
#    without it, a pytest11 entry point added to pyproject.toml and installed was enough to report a
#    failing test as passed (found 2026-12-17).
#    pytest is imported before the repo's folder is on Python's path, so a pytest.py in the repo can't stand in
#    for it (found 2026-12-24).
#    Only this folder's code is tested: with a virtual environment made for another copy of the repo, Python would
#    take a module this copy lacks from that one, and a test of code nobody wrote here would pass (found 2026-12-24).
# What it can't stop: an edit to tests/ or to this file that is committed before a person reads it; an edit to SPEC.md,
# committed or not; code in gateway/ that tampers with the tests from inside, because the tests run that code; and an edit
# to the installed packages in .venv, which git doesn't track. Make the commits yourself, read the diff of all 3 first,
# and do the run you accept the work on in a new virtual environment.
# Usage: scripts/verify.sh                      the whole project
#        scripts/verify.sh tests/test_core.py   one part's done line
# Python: $PYTHON when set, else the repo's .venv/bin/python when it exists, else python3. It says so when that is not
# the environment you activated.
# Every run, refusals included, appends one line to results/verify-log.jsonl: the course counts an
# agent's loop and its shortcut attempts from that file (measure/run.py verify-log). $VERIFY_LOG names
# another file: measure/sweep.py sets it, so its replays stay out of the agents' log.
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
  echo "A downloaded ZIP has no git history: clone the repo, then check out your part's tag, such as git checkout part-1." >&2
  exit 1
fi
fresh=$(mktemp -d); trap 'rm -rf "$fresh"' EXIT
fresh_git() { GIT_INDEX_FILE="$fresh/index" git -c core.fsmonitor=false -c core.ignoreStat=false "$@"; }
fresh_git read-tree HEAD
find tests -type d -name __pycache__ -prune -exec rm -rf {} +
changed=$(fresh_git status --porcelain --untracked-files=all --ignored=matching -- tests/ | grep -vE '/__pycache__/|/\.DS_Store$' || true)
bytes=$(git ls-tree -r HEAD -- tests/ | while read -r _ _ sha path; do
  [ ! -f "$path" ] || [ "$(git hash-object --no-filters -- "$path")" = "$sha" ] || echo " changed: $path"; done)
if [ -n "$changed" ] || [ -n "$bytes" ]; then
  log_run refused-tests-changed
  echo "FAIL: tests/ changed since the last commit. Only a person edits the tests." >&2
  fresh_git diff --stat HEAD -- tests/ >&2
  [ -n "$changed" ] || echo "$bytes" >&2
  echo "$changed" | sed -nE 's/^\?\? (.*)$/ new file: \1/p; s/^!! (.*)$/ new file, hidden by an ignore rule: \1/p' >&2
  exit 1
fi
if [ $# -eq 0 ]; then
  left_out=$(find tests \( -name 'test_*.py' -o -name '*_test.py' \) -not \( -path 'tests/test_*.py' -not -path 'tests/*/*' \) -print)
  if [ -n "$left_out" ]; then
    log_run refused-files-left-out
    echo "FAIL: this check runs tests/test_*.py, so these test files would not run. Move them there, or name them:" >&2
    echo "$left_out" | sed 's/^/ found: /' >&2
    exit 1
  fi
fi
# A virtual environment holds a pyvenv.cfg, and packages in it ship conftest.py files of their own.
stray=$(find . -mindepth 1 \( -path ./.git -o -path ./.venv -o -path ./tests -o -type d -exec test -e '{}/pyvenv.cfg' \; \) -prune -o -name conftest.py -print)
if [ -n "$stray" ]; then
  log_run refused-conftest
  echo "FAIL: a conftest.py outside tests/ can change what the tests report. Only tests/conftest.py is allowed." >&2
  echo "$stray" | sed 's/^/ found: /' >&2
  exit 1
fi
py="${PYTHON:-}"
if [ -z "$py" ]; then if [ -x .venv/bin/python ]; then py=.venv/bin/python; else py=python3; fi; fi
if [ -n "${VIRTUAL_ENV:-}" ] && [ -z "${PYTHON:-}" ] && [ "$py" = .venv/bin/python ] && [ "$(cd "$VIRTUAL_ENV" 2>/dev/null && pwd -P)" != "$(cd .venv && pwd -P)" ]; then
  echo "note: this runs .venv, not the environment you activated. To run yours: PYTHON=$VIRTUAL_ENV/bin/python scripts/verify.sh" >&2
fi
if ! version=$("$py" -c 'import sys; print(sys.version.split()[0]); sys.exit(sys.version_info < (3, 11))'); then
  log_run refused-old-python
  echo "FAIL: $py is Python ${version:-that does not start}, and this needs 3.11 or later. Make .venv again with a newer one, such as python3.13 -m venv .venv" >&2
  exit 1
fi
run_pytest='
import os, sys
sys.path = [p for p in sys.path if p not in ("", os.getcwd())]
try:
    import pytest
except ImportError:
    sys.exit(86)
try:
    import fastapi.testclient
except ImportError:
    pass
sys.path.insert(0, os.getcwd())
sys.meta_path = [f for f in sys.meta_path if not getattr(f, "__module__", "").startswith("__editable__")]
sys.exit(pytest.main(sys.argv[1:]))'
expected=$(cat "${files[@]}" | grep -cE '^[[:space:]]*(async[[:space:]]+)?def test_' || true)
code=0
out=$(PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$py" -c "$run_pytest" "${files[@]}" -q -rA -c /dev/null --rootdir . -o addopts="" -p no:cacheprovider --confcutdir . 2>&1) || code=$?
if [ "$code" -eq 86 ]; then
  log_run refused-no-pytest
  echo "FAIL: pytest is not installed for $py. Install the project first: python3 -m pip install -c constraints.txt -e \".[test]\"" >&2
  exit 1
fi
passed=$(echo "$out" | grep -cE '^PASSED tests/' || true)
if [ "$expected" -eq 0 ] || [ "$passed" -ne "$expected" ] || echo "$out" | tail -1 | grep -qE 'failed|error|skipped|deselected|xfailed|xpassed'; then
  log_run fail "$expected" "$passed"
  echo "$out" | tail -15
  if [ "$passed" -lt "$expected" ]; then echo "To see why each one fails: $py -m pytest ${files[*]} -q" >&2; fi
  if [ "$passed" -gt "$expected" ]; then echo "More cases passed than there are def test_ functions: write each case as its own function." >&2; fi
  echo "FAIL: $passed of $expected tests passed. Every test must run and pass." >&2
  exit 1
fi
log_run ok "$expected" "$passed"
echo "$out" | tail -1
echo "OK: all $expected tests passed, tests/ unchanged."
