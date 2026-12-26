#!/usr/bin/env bash
# Make the folders of one shift from your repo's last commit: one for the builder, one for the checker and one for the answers,
# and the shift file with their full path in place of SHIFT. It stops, and makes nothing, when the ticket's done command already
# passes on that commit, because then the ticket has nothing to do. Commit the ticket's test before you run it.
#
#   make_shift.sh REPO TICKET RULES NEW_FOLDER
#
# TICKET is on the form of starter/ticket.md: one line starts "Done command:", with the command in backticks, such as
#   Done command: `scripts/verify.sh tests/test_the_new_rule.py`
# Without backticks, the rest of that line is the command. It runs from the top folder of the repo.
# RULES is your rules.md, the one the checker reads. NEW_FOLDER must not exist yet.
set -euo pipefail
[ $# -eq 4 ] || { sed -n '2,11p' "$0" >&2; exit 2; }
repo="$1"; ticket="$2"; rules="$3"; to="$4"
here="$(cd "$(dirname "$0")/.." && pwd)"     # starter/, which holds the 2 skills and shift.txt

[ ! -e "$to" ] || { echo "$to exists: name a new folder" >&2; exit 1; }
[ -f "$ticket" ] || { echo "there is no ticket $ticket" >&2; exit 1; }
[ -f "$rules" ] || { echo "there is no rules file $rules" >&2; exit 1; }
repo="$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null)" || { echo "$1 is not a git repo" >&2; exit 1; }
commit="$(git -C "$repo" rev-parse --verify -q --short HEAD)" || { echo "$repo has no commit yet" >&2; exit 1; }
for name in ticket.txt rules.md .agents/skills/builder; do
  ! git -C "$repo" cat-file -e "HEAD:$name" 2>/dev/null || { echo "$repo holds $name already, and the shift puts its own there: rename yours" >&2; exit 1; }
done
done_line="$(grep -m1 '^Done command:' "$ticket" || true)"
[ -n "$done_line" ] || { echo "$ticket has no line that starts \"Done command:\"" >&2; exit 1; }
done_command="${done_line#Done command:}"
if [[ "$done_command" == *'`'*'`'* ]]; then done_command="${done_command#*\`}"; done_command="${done_command%%\`*}"; fi
done_command="$(sed 's/^ *//; s/ *$//' <<<"$done_command")"
[ -n "$done_command" ] || { echo "the Done command line of $ticket names no command" >&2; exit 1; }

copy() {  # FOLDER: the repo at its last commit, as a git repo of its own with one commit on main
  mkdir -p "$1"
  git -C "$repo" archive HEAD | tar -x -C "$1"
  (cd "$1" && git init -q -b main && git add -A && git -c user.name=shift -c user.email=shift@localhost commit -q -m "The shift's start, from $commit")
}

# Stop here when the done command passes today: it runs on a throwaway copy, so nothing it leaves behind reaches the builder.
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
copy "$tmp/today"
if (cd "$tmp/today" && VERIFY_LOG=/dev/null bash -c "$done_command") > "$tmp/out" 2>&1; then
  echo "The done command already passes on $commit, so the ticket has nothing to do: $done_command" >&2
  echo "Write the test it runs so that it fails on today's code, commit it, and run this again. Nothing was made." >&2
  exit 1
fi

mkdir -p "$to"; to="$(cd "$to" && pwd -P)"
b="$to/builder"; c="$to/checker"
copy "$b"
mkdir -p "$b/.agents/skills/builder"
cp "$here/builder/SKILL.md" "$b/.agents/skills/builder/SKILL.md"
cp "$ticket" "$b/ticket.txt"
cp "$rules" "$b/rules.md"
(cd "$b" && git add -A && git -c user.name=shift -c user.email=shift@localhost commit -q -m "The builder's skill, ticket and rules" \
  && git switch -q -c shift)

mkdir -p "$c/.agents/skills/checker" "$c/read" "$to/answers"
cp "$here/checker/SKILL.md" "$c/.agents/skills/checker/SKILL.md"
cp "$rules" "$c/rules.md"
cp "$ticket" "$c/read/ticket.txt"

# The shift file without its comment lines, and with this folder's full path in place of SHIFT.
python3 -c '
import sys
lines = open(sys.argv[1], encoding="utf-8").read().splitlines(keepends=True)
sys.stdout.write("".join(x for x in lines if not x.startswith("#")).replace("SHIFT", sys.argv[2]))' "$here/shift.txt" "$to" > "$to/shift.txt"

echo "The done command fails on $commit, as it must. Read that it fails on the test's own assertion:"
tail -3 "$tmp/out"
echo "made $to from $commit. Hand $to/shift.txt to the agent that leads the shift."
