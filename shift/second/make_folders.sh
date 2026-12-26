#!/usr/bin/env bash
# Make the second shift's 2 folders from one commit of this repo: one for the builder and one for the checker, each with its own
# skill file and nothing that gives it an answer. The builder gets the 4 new tests in tests/, committed in its own local repo, and
# the 661 log lines its ticket names. The checker gets the ticket, the spec and, from the lead, the diff.
#
#   shift/second/make_folders.sh COMMIT NEW_FOLDER
set -euo pipefail
[ $# -eq 2 ] || { sed -n '2,6p' "$0" >&2; exit 2; }
commit="$1"; to="$2"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
[ ! -e "$to" ] || { echo "$to exists: name a new folder" >&2; exit 1; }
mkdir -p "$to"; to="$(cd "$to" && pwd)"

# What the builder's folder leaves out: the roles' tests, their skills, the shifts, our own answer to this ticket, and each page or record that
# judges Part 5's change or tells what a shift did.
left_out=(checker-test planner-test builder-test starter-test shift starter/checker .agents/skills .github docs/overnight.md
  docs/what-each-part-added.md docs/measurements.md results/part5-night-log.jsonl results/part5-finish-try3.json
  examples/second-call-at-81-seconds.patch examples/more-tests/test_rules_part_6_found.py measure/test_more_tests_part_6.py measure/second_call_replay.py measure/test_second_call_replay.py)

show() { git -C "$repo" show "$commit:$1"; }

without() {  # FILE TEXT: the file at that commit without those words, or a stop
  show "$1" | FILE="$1" CUT="$2" python3 -c '
import os, sys
text, cut = sys.stdin.read(), os.environ["CUT"]
if text.count(cut) != 1:
    sys.exit(os.environ["FILE"] + " does not hold the words to cut exactly once")
sys.stdout.write(text.replace(cut, ""))'
}
results() { python3 "$repo/shift/cut_results.py" "$1"; }  # PAGE: that page, piped in, without what a shift did, or a stop
spec() {  # the spec without Part 5's verdict on its change, and without what the shifts did, with the one sentence this shift's test needs
  without SPEC.md "; the night's change, not merged: with every call counted, an answer costs an estimated 11 to 17% more, over the 10% limit" | results SPEC.md | python3 -c '
import sys
text, at = sys.stdin.read(), "a fake Gemini client and a fake clock."
if text.count(at) != 1:
    sys.exit("SPEC.md does not hold the sentence on the fake clock exactly once")
# The repo keeps tests/test_second_call.py out of tests/, so its spec has no such sentence. The folders of this shift hold that test.
sys.stdout.write(text.replace(at, at + " One file is the exception on the clock:\n`tests/test_second_call.py` times real calls of 2 seconds at most, because a fake clock can\x27t time 2 calls that run at once."))'
}

# The builder: the repo at that commit, less the paths above.
b="$to/builder"
mkdir -p "$to/answers" "$b"
paths=(.)
for path in "${left_out[@]}"; do
  git -C "$repo" cat-file -e "$commit:$path" || { echo "$path is not in $commit: correct left_out" >&2; exit 1; }
  paths+=(":(exclude)$path")
done
git -C "$repo" archive "$commit" -- "${paths[@]}" | tar -x -C "$b"
mkdir -p "$b/.agents/skills/builder" "$b/gateway-logs"
show .agents/skills/builder/SKILL.md > "$b/.agents/skills/builder/SKILL.md"
spec > "$b/SPEC.md"
without README.md " The night's change is not merged, because of its price:
[docs/overnight.md](docs/overnight.md) opens on where that stands." | results README.md > "$b/README.md"
show starter/README.md | results starter/README.md > "$b/starter/README.md"
without examples/fake_gemini.py ": the judge keeps that change for the reason it won on our night" > "$b/examples/fake_gemini.py"
for n in 1 2 3; do show "planner-test/lines/run-$n.jsonl" > "$b/gateway-logs/run-$n.jsonl"; done
python3 "$repo/shift/cut_results.py" --check "$b"
show shift/second/test_second_call.py > "$b/tests/test_second_call.py"
{ show shift/second/tickets/2-cheaper-change.txt; show shift/second/tickets/2-for-the-builder.txt; } > "$b/ticket.txt"
(cd "$b" && git init -q -b main && git add -A && git -c user.name=shift -c user.email=shift@localhost commit -q -m "The shift's start, from $commit" \
  && git switch -q -c second-shift && python3 -m venv .venv && .venv/bin/pip install -q --disable-pip-version-check -e '.[test]')

# Stop here when the ticket can't be finished: its done command has to fail on today's code, on 1 test, and its log lines have to be there.
today="$(cd "$b" && VERIFY_LOG=/dev/null scripts/verify.sh 2>&1 || true)"
[[ "$today" == *"FAIL: 105 of 106 tests passed"* ]] || { echo "the done command does not fail on today's code as the ticket says:" >&2; tail -3 <<<"$today" >&2; exit 1; }
[ "$(cat "$b"/gateway-logs/run-*.jsonl | grep -c request_id)" -eq 661 ] || { echo "the builder's folder does not hold the 661 log lines" >&2; exit 1; }

# The checker: its skill, the spec and the ticket without the builder's part.
c="$to/checker"
mkdir -p "$c/read" "$c/.agents/skills/checker"
show .agents/skills/checker/SKILL.md > "$c/.agents/skills/checker/SKILL.md"
show shift/second/tickets/2-cheaper-change.txt > "$c/read/ticket.txt"
spec > "$c/read/SPEC.md"
python3 "$repo/shift/cut_results.py" --check "$c"

show shift/second/shift.txt | sed "s|SHIFT|$to|g" > "$to/shift.txt"
echo "made $to from $commit"
