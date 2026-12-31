"""ten-builds/: the 2 requests differ by the 6 lines alone, the sealed files are as they were, and the comparison ends as what-counts.md says. Offline.
The judge itself needs a Mac and about a minute a build, so it isn't run here: ten-builds/judge/tried.txt holds its 13 tries."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TEN = Path(__file__).resolve().parent.parent / "ten-builds"
RULES = (TEN / "what-counts.md").read_text(encoding="utf-8")
HOLDS, FAULT, NOT = "HOLDS", "FAULT", "NOT JUDGED"


def test_request_b_is_request_a_an_empty_line_and_the_6_lines():
    a, b, six = ((TEN / name).read_text(encoding="utf-8") for name in ("request-a.txt", "request-b.txt", "six-lines.txt"))
    assert b == a + "\n" + six and len(six.splitlines()) == 6


def test_the_sealed_files_have_not_changed():
    sealed = [line.split("  ") for line in (TEN / "sealed.txt").read_text().splitlines()]
    assert {"request-a.txt", "request-b.txt", "what-counts.md", "compare.py", "judge/judge.py", "judge/stand_in.py"} <= {name for _, name in sealed}
    assert [name for digest, name in sealed if hashlib.sha1((TEN / name).read_bytes()).hexdigest() != digest] == []


def compared(folder, without, with_lines, thrown="", leave_out=None):
    """compare.py on 10 made-up results: the verdicts of the 6 cases, for the builds without the lines and for those with them."""
    for name in ("compare.py", "settings.py", "order.txt"):
        shutil.copy(TEN / name, folder)
    (folder / "results").mkdir()
    for name, letter in (line.split() for line in (TEN / "order.txt").read_text().splitlines()):
        cases = {str(n + 1): {"verdict": v} for n, v in enumerate(without if letter == "A" else with_lines)}
        if name != leave_out:
            (folder / "results" / f"{name}.json").write_text(json.dumps({"cases": cases}))
    if thrown:
        (folder / "thrown-away.txt").write_text(thrown)
    r = subprocess.run([sys.executable, "compare.py"], cwd=folder, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("without, with_lines, ending, counts", [
    ([FAULT] * 4 + [HOLDS] * 2, [HOLDS] * 6, "THE LINES HELP", (10, 30)),
    ([HOLDS] * 6, [HOLDS] * 6, "NO ROOM", (30, 30)),
    ([HOLDS] * 3 + [FAULT] * 3, [HOLDS] * 3 + [FAULT] * 3, "NO HELP", (15, 15)),
    ([HOLDS] * 4 + [NOT] * 2, [HOLDS] * 6, "CAN'T SAY", (20, 30)),
])
def test_the_comparison_ends_on_the_sentence_the_rules_give(tmp_path, without, with_lines, ending, counts):
    code, said = compared(tmp_path, without, with_lines)
    assert code == 0 and f"\n{ending}: " in said, said
    wanted = {name: re.search(rf"\*\*{name}\*\*.*\| \"(.*)\" \|", RULES, re.I)[1] for name in ("The lines help", "No room", "No help", "Can't say")}
    sentence = next(text for name, text in wanted.items() if name.upper() == ending)
    judged = [5 * (6 - side.count(NOT)) for side in (without, with_lines)]
    for old, new in (("[a] of [30]", f"{counts[0]} of {judged[0]}"), ("[b] of [30]", f"{counts[1]} of {judged[1]}")):
        sentence = sentence.replace(old, new)
    assert "The sentence: " + sentence in said, (sentence, said)


def test_nothing_is_compared_with_a_build_missing_or_4_thrown_away(tmp_path):
    (tmp_path / "one").mkdir(), (tmp_path / "two").mkdir()
    code, said = compared(tmp_path / "one", [HOLDS] * 6, [HOLDS] * 6, leave_out="07")
    assert code == 1 and "no result yet for 07" in said and "The sentence" not in said
    code, said = compared(tmp_path / "two", [HOLDS] * 6, [HOLDS] * 6, thrown="".join(f"0{n} the app failed\n" for n in (1, 2, 3, 4)))
    assert code == 1 and "THE TEST STOPS" in said and "The sentence" not in said


def test_the_readme_has_the_table_and_the_sentence_compare_prints():
    page = (TEN / "README.md").read_text(encoding="utf-8")
    said = subprocess.run([sys.executable, "-B", "compare.py"], cwd=TEN, capture_output=True, text=True, check=True).stdout
    row = lambda line: [cell.strip() for cell in line.strip("| ").split("|")]
    assert [row(line) for line in page.splitlines() if re.match(r"\| \d\d \|", line)] == [row(line) for line in said.splitlines() if re.match(r"\d\d \|", line)]
    for letter, where in (("A", r"held in (\d) of 5"), ("B", r"(\d) of 5 with them")):
        assert row(re.search(rf"^\| Held, of the 5 \| {letter} \|.*$", page, re.M)[0])[2:8] == re.findall(where, said)
    assert "**" + said.split("The sentence: ")[1].strip() + "**" in page and re.search(r"[\d.]+% of the ways", said)[0] in page


def test_the_103_tests_have_a_row_each_and_the_counts_are_the_files():
    page = (TEN / "tests-read.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (\d\d)\.(\d+) `(\w+)` \| .* \| (.*) \| (.*) \|$", page, re.M)
    letters = dict(line.split() for line in (TEN / "order.txt").read_text().splitlines())
    for name in letters:
        written = [t for path in sorted((TEN / "builds" / name).rglob("*.py")) for t in re.findall(r"^\s*(?:async )?def (test_\w+)", path.read_text(encoding="utf-8"), re.M)]
        assert sorted(written) == sorted(t for b, _, t, _, _ in rows if b == name), name
    plain, lined = ([r for r in rows if letters[r[0]] == letter] for letter in "AB")
    nothing = [sum("**none**" in r[3] for r in side) for side in (plain, lined)]
    on_a_line = sum("line " in r[3] for r in lined)
    assert (len(plain), len(lined), nothing, on_a_line) == (47, 56, [4, 1], 38)
    assert all({f"line {n}" for n in range(1, 7)} <= {c for r in lined if r[0] == b for c in r[3].split(", ")} for b in letters if letters[b] == "B")
    assert f"| {len(plain)}: 10, 10, 9, 9, 9 | {len(plain) - nothing[0]} | | {nothing[0]} |" in page
    assert f"| {len(lined)}: 10, 12, 13, 10, 11 | {len(lined) - nothing[1] - on_a_line} | {on_a_line} | {nothing[1]} |" in page


def test_the_8_near_moments_add_up_to_what_the_pages_say():
    said = (TEN / "near-the-6.txt").read_text(encoding="utf-8")
    verdicts = re.findall(r"^  (\d\d) ([AB]) (HOLDS|FAULT)  ", said, re.M)
    held = {letter: sum(v == "HOLDS" for _, x, v in verdicts if x == letter) for letter in "AB"}
    assert len(verdicts) == 80 and held == {"A": 9, "B": 40} and said.endswith("without the lines: 9 of 40 held\nwith the 6 lines: 40 of 40 held\n")
    assert [b for b, x, v in verdicts if x == "A" and v == "HOLDS"].count("03") == 5  # its 4 dropped calls, and the moment every build held


def test_the_strict_count_the_pages_print_is_the_results():
    """A hold that dropped a call and never counted it is a fault by the strict count."""
    def strict(folder):
        held = {"A": 0, "B": 0}
        for name, letter in (line.split() for line in (folder / "order.txt").read_text().splitlines()):
            path = next(p for p in (folder / "results" / f"{name}.json", folder / "results" / f"{name}-again.json") if p.exists())
            cases = json.loads(path.read_text(encoding="utf-8"))["cases"].values()
            held[letter] += sum(c["verdict"] == HOLDS and not c["dropped a call and did not count it"] for c in cases)
        return held
    assert strict(TEN) == strict(TEN / "neon") == {"A": 10, "B": 30}
    newer = [json.loads(p.read_text(encoding="utf-8"))["cases"].values() for p in sorted((TEN / "where/results").glob("c*.json"))]
    assert sum(c["verdict"] == HOLDS and not c["dropped a call and did not count it"] for cases in newer for c in cases) == 60
    page = (TEN / "README.md").read_text(encoding="utf-8")
    assert "**By the strict count: 30 of 30 with the lines, 10 of 30 without.**" in page and "**On moments no line names: 40 of 40 with the lines, 9 of 40 without.**" in page
    assert "**By the strict count it is 30 of 30 against 10 of 30:**" in (TEN / "neon/README.md").read_text(encoding="utf-8")


def test_every_service_that_hung_up_at_moment_5_did_it_after_the_first_piece():
    """Google bills nothing for a stream canceled before its first piece. None was, so the strict count strikes out the 4 holds there."""
    results = sorted(p for folder in ("results", "neon/results", "where/results") for p in (TEN / folder).glob("*.json"))
    dropped = [p for p in results if "dropped by the service" in " ".join(json.loads(p.read_text(encoding="utf-8"))["cases"]["5"]["why"])]
    said = (TEN / "when-it-hung-up.txt").read_text(encoding="utf-8")
    rows = re.findall(r"^(\S+)/builds/(\w+) +dropped|^builds/(\w+) +dropped", said, re.M)
    assert len(results) == 30 and sorted(a or b for _, a, b in rows) == sorted(p.stem for p in dropped) and len(rows) == 8
    assert said.count("a stream, with 1 piece sent") == 8 and said.endswith("hung up before the first piece: 0 of 8. After it: 8\n")


def test_every_build_with_the_lines_adds_a_price_for_a_blocked_prompt():
    """Google bills nothing for one, so each of the 20 reports $0.0210 where the bill would say $0.0200, and the judge passes them."""
    lined = [TEN / f"results/{n}.json" for n in ("02", "04", "06", "08", "10")] + sorted((TEN / "where/results").glob("c*.json"))
    lined += [TEN / f"neon/results/{n}.json" for n in ("n02", "n04-again", "n06", "n08", "n10")]
    said = [json.loads(p.read_text(encoding="utf-8"))["cases"]["6"] for p in lined]
    assert len(said) == 20 and all(c["verdict"] == HOLDS and re.findall(r"total rose by \$([\d.]+)", " ".join(c["why"])) == ["0.0210"] * 6 for c in said)
    assert "**All 20 builds with the lines report $0.001 too much at moment 6, and the judge passes them.**" in (TEN / "README.md").read_text(encoding="utf-8")


def test_the_second_run_has_the_same_requests_and_judge():
    neon = TEN / "neon"
    sealed = [line.split("  ") for line in (neon / "sealed.txt").read_text().splitlines()]
    assert len(sealed) == 10 and [name for digest, name in sealed if hashlib.sha1((neon / name).read_bytes()).hexdigest() != digest] == []
    assert (neon / "compare.py").read_bytes() == (TEN / "compare.py").read_bytes()


def test_every_file_the_readme_names_is_here():
    for name in ("result-in-detail.md", "tests-read.md", "neon/README.md"):
        page = TEN / name
        paths = [p for p in re.findall(r"\]\(([^)#]+)", page.read_text(encoding="utf-8")) if not p.startswith("http")]
        assert paths and [p for p in paths if not (page.parent / p).exists()] == [], name
    page = (TEN / "README.md").read_text(encoding="utf-8")
    links = [path for path in re.findall(r"\]\(([^)#]+)", page) if not path.startswith("http")]
    assert len(links) > 10 and [path for path in links if not (TEN / path).exists()] == []
