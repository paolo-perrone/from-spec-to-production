#!/usr/bin/env bash
# Make the shift's folders from one commit of this repo: one folder for each role, holding its own skill file and nothing that
# gives it an answer. No role gets the result of a shift, the checker's, planner's or builder's test, or another role's skill file.
# The checker gets 3 files for each change, and a spec without Part 5's verdict on the change it reads.
#
#   shift/make_folders.sh COMMIT NEW_FOLDER
set -euo pipefail
[ $# -eq 2 ] || { sed -n '2,6p' "$0" >&2; exit 2; }
commit="$1"; to="$2"
repo="$(cd "$(dirname "$0")/.." && pwd)"
[ ! -e "$to" ] || { echo "$to exists: name a new folder" >&2; exit 1; }
mkdir -p "$to"; to="$(cd "$to" && pwd)"   # the full path: each role reads it from its own folder
verdict="; the night's change, not merged: with every call counted, an answer costs an estimated 11 to 17% more, over the 10% limit"

results() { python3 "$repo/shift/cut_results.py" "$1"; }  # PAGE: that page, piped in, without what a shift did, or a stop

spec() {  # the spec without Part 5's verdict, or a stop
  git -C "$repo" show "$commit:SPEC.md" | VERDICT="$verdict" python3 -c '
import os, sys
text, cut = sys.stdin.read(), os.environ["VERDICT"]
if text.count(cut) != 1:
    sys.exit("SPEC.md does not hold the clause to cut exactly once")
sys.stdout.write(text.replace(cut, ""))' | results SPEC.md > "$1"
}

role() {  # a role's folder: the repo at that commit, one skill file, no answers
  mkdir -p "$to/$1"
  git -C "$repo" archive "$commit" | tar -x -C "$to/$1"
  (cd "$to/$1" && rm -rf checker-test planner-test builder-test starter-test shift starter/checker .github docs/overnight.md docs/what-each-part-added.md \
    docs/measurements.md examples/second-call-at-81-seconds.patch examples/more-tests/test_rules_part_6_found.py measure/test_more_tests_part_6.py measure/second_call_replay.py measure/test_second_call_replay.py)
  for skill in "$to/$1/.agents/skills"/*; do [ "$(basename "$skill")" = "$2" ] || rm -r "$skill"; done
  spec "$to/$1/SPEC.md"
  for page in README.md starter/README.md; do git -C "$repo" show "$commit:$page" | results "$page" > "$to/$1/$page"; done
  python3 "$repo/shift/cut_results.py" --check "$to/$1"
}

mkdir -p "$to/answers"
role planner planner
mkdir "$to/planner/gateway-logs"
for n in 1 2 3; do git -C "$repo" show "$commit:planner-test/lines/run-$n.jsonl" > "$to/planner/gateway-logs/run-$n.jsonl"; done
git -C "$repo" show "$commit:shift/job-list.txt" > "$to/planner/job-list.txt"

for n in 1 2; do
  role "builder-$n" builder
  ticket="$(git -C "$repo" ls-tree --name-only "$commit" shift/tickets/ | grep "/$n-.*\.txt$" | grep -v for-the-builder)"
  git -C "$repo" show "$commit:$ticket" > "$to/builder-$n/ticket.txt"
  extra="shift/tickets/$n-for-the-builder.txt"
  if git -C "$repo" cat-file -e "$commit:$extra" 2>/dev/null; then git -C "$repo" show "$commit:$extra" >> "$to/builder-$n/ticket.txt"; fi
  mkdir -p "$to/checker/read-$n"
  git -C "$repo" show "$commit:$ticket" > "$to/checker/read-$n/ticket.txt"
  spec "$to/checker/read-$n/SPEC.md"
  (cd "$to/builder-$n" && git init -q -b main && git add -A && git -c user.name=shift -c user.email=shift@localhost commit -q -m "The shift's start, from $commit" \
    && git switch -q -c "shift-$n" && python3 -m venv .venv && .venv/bin/pip install -q --disable-pip-version-check -e '.[test]')
done
mkdir -p "$to/checker/.agents/skills/checker"
git -C "$repo" show "$commit:.agents/skills/checker/SKILL.md" > "$to/checker/.agents/skills/checker/SKILL.md"
sed "s|SHIFT|$to|g" <(git -C "$repo" show "$commit:shift/shift.txt") > "$to/shift.txt"
echo "made $to from $commit"
