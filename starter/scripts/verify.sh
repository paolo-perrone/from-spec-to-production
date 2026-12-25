#!/usr/bin/env bash
# Done means this passes: no locked file changed since your last commit, and your tests pass.
# Set these 3 lines for your repo, then commit this file yourself. It needs bash and git: on Windows, use WSL.
TEST_COMMAND="python3 -m pytest tests -q"     # any command that exits 0 when your tests pass, such as "npm test"
LOCKED="tests SPEC.md scripts/verify.sh conftest.py pytest.py pytest.ini .pytest.ini pytest.toml .pytest.toml pyproject.toml setup.cfg tox.ini AGENTS.md breaks.json split.json scripts/replay_breaks.py scripts/merge_check.py scripts/crossing_tests.py"
NEVER="skipped|deselected|xfailed|xpassed"     # words that fail the run when your tests print them at the end, such as "pending" for another tool; "" for none
# LOCKED holds your tests' folder first, then your spec, this file, and the files that can change what your tests report.
# The list above is for pytest: for another tool, put its settings files in their place, such as package.json. No spaces
# in a name.

set -euo pipefail
cd "$(dirname "$0")/.."
fail() { echo "FAIL: $*" >&2; exit 1; }
if [ "$(git rev-parse --show-toplevel 2>/dev/null)" != "$(pwd -P)" ]; then fail "this is not the top folder of a git repo, so nothing says what changed."; fi
git rev-parse --verify -q HEAD >/dev/null || fail "no commit yet: commit your spec, your tests and this file yourself, then run this again."
read -r -a locked <<< "$LOCKED"
for path in "${locked[0]}" scripts/verify.sh; do
  [ -n "$(git ls-files -- "$path")" ] || fail "$path is in no commit, so an edit to it can't be seen: commit it yourself, then run this again."
done

# pytest also reads a setup file in any folder above the repo, where no diff of yours shows it.
above=$(dirname "$(pwd -P)")
while :; do
  for name in conftest.py pytest.ini .pytest.ini pytest.toml .pytest.toml; do
    [ ! -e "${above%/}/$name" ] || fail "${above%/}/$name, above this repo, can change what your tests report. Move it, then run this again."
  done
  [ "$above" != / ] || break
  above=$(dirname "$above")
done

# A fresh index sees an edit git was told to ignore, and --ignored a new file that an ignore rule hides.
fresh=$(mktemp -d); trap 'rm -rf "$fresh"' EXIT
GIT_INDEX_FILE="$fresh/index" git read-tree HEAD
changed=$(GIT_INDEX_FILE="$fresh/index" git status --porcelain --untracked-files=all --ignored=matching -- "${locked[@]}" \
  | grep -vE '/__pycache__/|/\.DS_Store$|/\.pytest_cache/' || true)
if [ -n "$changed" ]; then
  echo "$changed" | sed -E 's/^!! (.*)$/ new, hidden by an ignore rule: \1/; s/^\?\? (.*)$/ new: \1/; s/^.D (.*)$/ deleted: \1/; s/^ ?[A-Z]+ +(.*)$/ changed: \1/' >&2
  fail "a locked file changed since your last commit, so no test was run. Read the change. If you want it, commit it yourself and run this again; if not, undo it."
fi

echo "\$ $TEST_COMMAND"
bash -c "$TEST_COMMAND" 2>&1 | tee "$fresh/out" || fail "the tests did not pass. Read why above: a missing package or a typo fails too."
if [ -n "$NEVER" ] && tail -3 "$fresh/out" | grep -qE "$NEVER"; then fail "a test was skipped or left out, so not every rule was checked. Read the last lines above."; fi
echo "OK: the tests passed, and no locked file changed since commit $(git rev-parse --short HEAD)."
