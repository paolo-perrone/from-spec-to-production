#!/usr/bin/env bash
# Make the 3 folders of the streaming build from one commit of this repo: one agent, one ticket and one file to change in each.
# A folder holds its own ticket and the builder's skill file. It leaves out the other 2 agents' tickets and test files, so its plain
# scripts/verify.sh can print OK, and what other roles were tested with.
#
#   streaming-build/make_folders.sh COMMIT NEW_FOLDER
#
# It stops, and leaves what it made, when a ticket can't be finished: the retry of SPEC.md section 2, rule 5 isn't in COMMIT; a file, a
# test or a spec line a ticket names isn't in its folder; or a done command doesn't fail on today's code on its new tests alone.
# It fills in the counts of each ticket from what it saw. It runs the 3 done commands, and never the whole check.
set -euo pipefail
[ $# -eq 2 ] || { sed -n '6p' "$0" >&2; exit 2; }
repo="$(cd "$(dirname "$0")/.." && pwd)"; to="$2"
stop() { echo "STOP: $1" >&2; exit 1; }
commit="$(git -C "$repo" rev-parse --verify -q --short "$1^{commit}")" || stop "$1 is no commit of $repo"
[ ! -e "$to" ] || stop "$to exists: name a new folder"
for file in gateway/app.py gateway/config.py; do
  [[ "$(git -C "$repo" show "$commit:$file")" == *retry_within_s* ]] || stop "Part 7's retry is not in $file at $commit. Merge it first: rule 14 needs it"
done
[[ "$(git -C "$repo" show "$commit:SPEC.md")" == *"## 16. Streaming"* ]] || stop "SPEC.md at $commit has no section 16"

names=(endpoint gemini benchmark)
news=(tests/test_stream.py tests/test_gemini_stream.py tests/test_bench_stream.py)
left_out=(streaming-build checker-test planner-test builder-test builder-test-part-7 shift field-test starter/checker
  .agents/skills/planner .agents/skills/checker)
count() { cat "$@" | grep -cE '^[[:space:]]*(async[[:space:]]+)?def test_'; }
mkdir -p "$to"; to="$(cd "$to" && pwd)"
for i in 0 1 2; do
  name="${names[$i]}"; new="${news[$i]}"; folder="$to/$name"
  mkdir "$folder"
  paths=(.); for path in "${left_out[@]}"; do paths+=(":(exclude)$path"); done
  for other in "${news[@]}"; do [ "$other" = "$new" ] || paths+=(":(exclude)$other"); done
  git -C "$repo" archive "$commit" -- "${paths[@]}" | tar -x -C "$folder"
  cd "$folder"

  # The ticket: its counts filled in, then everything it names looked up in its own folder.
  ticket="$(git -C "$repo" show "$commit:streaming-build/tickets/$((i + 1))-$name.txt")"
  done_files="$(sed -n 's|^scripts/verify.sh \(tests/.*\)$|\1|p' <<<"$ticket")"
  [ -n "$done_files" ] || stop "$name: the ticket holds no done command"
  added="$(count "$new")"; all="$(count $done_files)"; whole="$(count tests/test_*.py)"
  sed "s/{NEW}/$added/g; s/{ALL}/$all/g; s/{TODAY}/$((all - added))/g; s/{WHOLE}/$whole/g" <<<"$ticket" > ticket.txt
  python3 - "$name" <<'PY' || stop "$name: the ticket names something its folder doesn't hold"
import pathlib, re, sys
def flat(text):
    return " ".join(text.split())
ticket, spec = pathlib.Path("ticket.txt").read_text(), pathlib.Path("SPEC.md").read_text()
missing = [path for path in re.findall(r"(?<![\w./])(?:SPEC\.md|(?:gateway|tests|measure|results|scripts)/[\w./-]*\w)", ticket)
           if not pathlib.Path(path).is_file()]
tests = "".join(path.read_text() for path in pathlib.Path("tests").glob("*.py"))
missing += [name for name in re.findall(r"\btest_\w+\b(?!\.py)", ticket) if f"def {name}(" not in tests]
lines = flat(ticket.split("Spec lines", 1)[1].split("\n\n", 1)[0])
quotes = re.findall(r'"([^"]+)"', lines)
missing += [quote for quote in quotes if quote not in flat(spec)] or ([] if quotes else ["a quoted line of the spec"])
rules = len(re.findall(r"^\d+\. ", spec.split("\n## 16. ", 1)[1], re.M))
missing += [f"section 16, rule {n}" for n in re.findall(r"section 16, rules? (\d+)", lines) if int(n) > rules]
missing += re.findall(r"\{[A-Z]+\}", ticket)
for one in missing:
    print(f"not in the folder {sys.argv[1]}: {one}", file=sys.stderr)
sys.exit(bool(missing))
PY

  git init -q -b main && git add -A
  git -c user.name=build -c user.email=build@localhost commit -q -m "The streaming build starts here, from $commit"
  git switch -q -c "stream-$name"
  python3 -m venv .venv && .venv/bin/pip install -q --disable-pip-version-check -c constraints.txt -e '.[test]'

  # Today's code: the done command fails, on the new tests and on nothing else.
  today="$(VERIFY_LOG=/dev/null scripts/verify.sh $done_files 2>&1 || true)"
  [[ "$today" == *"FAIL: $((all - added)) of $all tests passed."* ]] \
    || { tail -4 <<<"$today" >&2; stop "$name: the done command doesn't fail on today's code as its ticket says"; }
  fresh="$(.venv/bin/python -m pytest "$new" -q -p no:cacheprovider 2>&1 | tail -1 || true)"
  [[ "$fresh" == "$added failed"* ]] || stop "$name: not every new test fails on today's code: $fresh"
  echo "$name: ready. Its done command fails today, $((all - added)) of $all, on the $added new tests alone"
done
echo "made $to from $commit"
