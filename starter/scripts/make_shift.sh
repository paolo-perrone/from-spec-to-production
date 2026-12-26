#!/usr/bin/env bash
# Make the folders of one shift from your repo's last commit: one for the builder, one for the checker and one for the answers,
# and the shift file with their full path in place of SHIFT. It stops, and makes nothing, when the ticket's done command already
# passes on that commit, because then the ticket has nothing to do, when that command can't start there, and when a file named in the
# ticket's "What users lose" part is not in the builder's folder. Commit the ticket's test before you run it.
#
#   make_shift.sh [--setup COMMAND] [--with FILE]... REPO TICKET RULES NEW_FOLDER
#
# The builder's folder holds the files of your last commit and nothing more: no .venv, no node_modules, no file git ignores.
# --setup installs what the done command needs there. In Python, start the done command with .venv/bin/python and give
#   --setup 'python3 -m venv .venv && .venv/bin/python -m pip install -q -e .'
# --with copies a file git doesn't track, such as a log, by its path from the top folder of your repo: --with logs/run.jsonl
#
# TICKET is on the form of starter/ticket.md: one line starts "Done command:", with the command in backticks, such as
#   Done command: `scripts/verify.sh tests/test_the_new_rule.py`
# Without backticks, the rest of that line is the command. It runs from the top folder of the repo.
# RULES is your rules.md, the one the checker reads. NEW_FOLDER must not exist yet.
set -euo pipefail
usage() { sed -n '2,/^set -euo/{/^#/p;}' "$0" >&2; exit 2; }
setup=""; extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --setup) [ $# -gt 1 ] || usage; setup="$2"; shift 2 ;;
    --with) [ $# -gt 1 ] || usage; extra+=("$2"); shift 2 ;;
    -*) usage ;;
    *) break ;;
  esac
done
[ $# -eq 4 ] || usage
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

for f in ${extra[@]+"${extra[@]}"}; do
  case "/$f/" in */../*|//*) echo "--with $f: give its path from the top folder of your repo" >&2; exit 1 ;; esac
  [ -f "$repo/$f" ] || { echo "--with $f: there is no such file in $repo" >&2; exit 1; }
done

copy() {  # FOLDER: the repo at its last commit and the --with files, as a git repo of its own with one commit on main
  mkdir -p "$1"
  git -C "$repo" archive HEAD | tar -x -C "$1"
  for f in ${extra[@]+"${extra[@]}"}; do mkdir -p "$1/$(dirname "$f")"; cp "$repo/$f" "$1/$f"; done
  (cd "$1" && git init -q -b main && git add -A && for f in ${extra[@]+"${extra[@]}"}; do git add -f -- "$f"; done && git -c user.name=shift -c user.email=shift@localhost commit -q -m "The shift's start, from $commit")
}

install() {  # FOLDER: the setup command there. What it leaves stays out of the builder's diff
  [ -n "$setup" ] || return 0
  (cd "$1" && bash -c "$setup" >&2 && git -c core.quotePath=false ls-files --others --exclude-standard --directory | sed 's/^/\//' >> .git/info/exclude) \
    || { echo "The setup command failed in $1: $setup" >&2; return 1; }
  [ -z "$(git -C "$1" status --porcelain)" ] || { echo "The setup command changed a file your repo holds: $(git -C "$1" status --porcelain | head -3)" >&2; return 1; }
}

# The files the ticket's loss rests on. A builder can't work from a log it can't open.
loss_files() {
  awk '/^What users lose/ {on = 1} /^(Job|Spec line|Done command):/ || /^Before an agent/ {on = 0} on' "$ticket" | sed -E 's#https?://[^ ]*##g' \
    | grep -oE '[A-Za-z0-9_./-]*/[A-Za-z0-9_.-]+\.[A-Za-z][A-Za-z0-9]*|[A-Za-z0-9_-]+\.(jsonl?|log|txt|csv)' | sort -u || true
}

# A Python that has your repo installed with pip install -e takes the code from your repo, wherever the test runs: the builder's
# fix would change nothing for the test. A done command that starts with .venv/bin/ uses the environment --setup makes, so it is safe.
own_code() {
  [[ "$done_command" == .venv/bin/* ]] && return 0
  local p code
  for p in python3 python; do
    command -v "$p" >/dev/null || continue
    code=0
    (cd / && "$p" - "$repo" 2>/dev/null <<'PY'
import importlib.metadata, json, os, sys
from urllib.parse import unquote, urlparse
repo = os.path.realpath(sys.argv[1])
for d in importlib.metadata.distributions():
    t = json.loads(d.read_text("direct_url.json") or "{}")
    if t.get("dir_info", {}).get("editable"):
        at = os.path.realpath(unquote(urlparse(t["url"]).path))
        if at == repo or at.startswith(repo + os.sep):
            sys.exit(3)
PY
    ) || code=$?
    [ $code -ne 3 ] || {
      echo "The $p you have active takes its code from $repo, so the done command would test your repo and never the builder's change." >&2
      echo "Leave that environment with deactivate, or start the done command with .venv/bin/python and make that .venv with --setup. Nothing was made." >&2
      return 1; }
  done
}

# Stop here when the done command passes today: it runs on a throwaway copy, so nothing it leaves behind reaches the builder.
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
copy "$tmp/today"
missing=""
while IFS= read -r f; do [ -z "$f" ] || [ -e "$tmp/today/$f" ] || missing="$missing $f"; done < <(loss_files)
if [ -n "$missing" ]; then
  echo "The ticket rests on a file the builder would not have:$missing" >&2
  echo "Write its path from the top folder of your repo. When git doesn't track it, copy it in with --with and that path. Nothing was made." >&2
  exit 1
fi
own_code
install "$tmp/today"
code=0; (cd "$tmp/today" && VERIFY_LOG=/dev/null bash -c "$done_command") > "$tmp/out" 2>&1 || code=$?
if [ $code -eq 126 ] || [ $code -eq 127 ] || grep -qE "No module named '?pytest'?" "$tmp/out"; then
  tail -3 "$tmp/out" >&2
  echo "The done command can't start in the builder's folder, so no change could make it pass: $done_command" >&2
  echo "That folder holds your last commit and nothing installed: give --setup the command that installs what it needs. Nothing was made." >&2
  exit 1
fi
if grep -qE "no tests ran|file or directory not found" "$tmp/out"; then
  tail -3 "$tmp/out" >&2
  echo "The done command runs no test: $done_command" >&2
  echo "Write the test it names so that it fails on today's code, commit it, and run this again. Nothing was made." >&2
  exit 1
fi
if [ $code -eq 0 ]; then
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
# With "diff=python" in .gitattributes, git diff -W stops at an inner function and leaves out the one around it. This line, in the
# builder's folder alone, has -W show the whole outer block, as in the reads we made with it.
echo '* !diff' > "$b/.git/info/attributes"
install "$b" || { echo "$to is half made: remove it before you run this again" >&2; exit 1; }

mkdir -p "$c/.agents/skills/checker" "$c/read" "$to/answers"
cp "$here/checker/SKILL.md" "$c/.agents/skills/checker/SKILL.md"
cp "$rules" "$c/rules.md"
cp "$ticket" "$c/read/ticket.txt"

# The shift file without its comment lines, and with this folder's full path in place of SHIFT.
python3 -c '
import sys
lines = open(sys.argv[1], encoding="utf-8").read().splitlines(keepends=True)
sys.stdout.write("".join(x for x in lines if not x.startswith("#")).replace("SHIFT", sys.argv[2]))' "$here/shift.txt" "$to" > "$to/shift.txt"

cp "$tmp/out" "$to/done-command-today.txt"
echo "The done command fails on $commit, as it must. Read that it fails on the test's own assertion:"
errors="$(grep -E '(Error|Exception|FAIL|assert|expected|no tests ran|not found)' "$tmp/out" | tail -8 || true)"
if [ -n "$errors" ]; then echo "$errors"; else tail -8 "$tmp/out"; fi
echo "Its whole output is in $to/done-command-today.txt."
echo "made $to from $commit. Hand $to/shift.txt to the agent that leads the shift."
