"""Keep what the shifts did out of the folders make_folders.sh makes, so no role starts with the result of a shift.

    git show COMMIT:README.md | python3 shift/cut_results.py README.md     prints the page without its words on what a shift did
    python3 shift/cut_results.py --check FOLDER                            stops when a file there still tells one

Both make_folders.sh scripts use it. Each cut goes from the first words given here up to the second, which stay. It stops when the page
doesn't hold both exactly once, so reword a page and its line here together. A commit older than this file has a make_folders.sh of its own.
"""
import re
import sys
from pathlib import Path

CUTS = {"README.md": [("- See how much code a checker needs", "\n## The gateway\n"),
                      ("3. Run the change our checker wrongly passed", "\nThe rest of Part 6:\n"),
                      ("- [Part 6's checker passed", "\n## Where the numbers come from\n")],
        "SPEC.md": [("; the first shift's 2 tickets", " | the health test in")],
        "starter/README.md": [(": on one broken\n   change of ours", ". `git show <commit>`"),
                              (": with that line, our own change's diff", ". So list the functions the new"),
                              (" When the app's sandbox refused", " [Its skill file here]")]}
TELLS = re.compile(r"(first|second)\s+shift's|2\s+scheduled\s+shifts\s+left|0\s+of\s+19|18\s+of\s+18|came\s+back\s+with\s+no\s+change|second-call-at-81")


def cut(page, text):
    for first, then in CUTS[page]:
        if text.count(first) != 1 or text.count(then) != 1 or text.index(first) > text.index(then):
            sys.exit("%s does not hold the words to cut exactly once: correct CUTS in shift/cut_results.py" % page)
        text = text[:text.index(first)] + text[text.index(then):]
    return text


def told(folder):
    """The files of a folder that still tell what a shift did."""
    files = (p for p in sorted(Path(folder).rglob("*")) if p.is_file() and not {".git", ".venv"} & set(p.parts))
    return [str(p) for p in files if TELLS.search(p.read_text(encoding="utf-8", errors="replace"))]


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        found = told(sys.argv[2])
        sys.exit("these files tell a role what a shift did:\n" + "\n".join(found) if found else 0)
    if len(sys.argv) != 2 or sys.argv[1] not in CUTS:
        sys.exit(__doc__)
    sys.stdout.write(cut(sys.argv[1], sys.stdin.read()))
