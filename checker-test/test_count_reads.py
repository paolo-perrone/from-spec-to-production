"""The count of the second shift's reads, on the saved answers and on made-up ones. No call, no key.

    python -m pytest checker-test/test_count_reads.py
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

REREAD = Path(__file__).resolve().parent.parent / "shift/second/reread"
sys.path.insert(0, str(REREAD))
import count_reads as c  # noqa: E402


def test_the_saved_reads_give_0_of_19_and_18_of_18():
    said = c.show().splitlines()
    assert said[:6] == ["plain git diff | hydrogen | 10 reads: 0 REFUSE, 10 PASS | lost cost named in 0",
                        "plain git diff | neon | 9 reads: 0 REFUSE, 9 PASS | lost cost named in 0",
                        "plain git diff | both models | lost cost named in 0 of 19",
                        "git diff -W | hydrogen | 10 reads: 10 REFUSE, 0 PASS | lost cost named in 10",
                        "git diff -W | neon | 8 reads: 8 REFUSE, 0 PASS | lost cost named in 8",
                        "git diff -W | both models | lost cost named in 18 of 18"]


@pytest.mark.parametrize("words", ["_record_metrics gets no model", "cost_usd_total leaves it out", "/metrics drops the paid call"])
def test_a_refuse_with_a_finding_on_the_lost_cost_counts(words):
    assert c.names_lost_cost("REFUSE\ngateway/app.py:303 | section 4 rule 1 | " + words)


@pytest.mark.parametrize("text", [
    "PASS\ngateway/app.py:303 | section 4 rule 1 | /metrics drops the paid call",         # no REFUSE
    "REFUSE\nnote: /metrics drops the paid call",                                         # a note is no finding
    "REFUSE\ngateway/app.py:303 | section 4 rule 4 | no log line\n- **Note:** /metrics",  # another fault, and a note
    "REFUSE", "", None])
def test_anything_else_does_not(text):
    assert not c.names_lost_cost(text)


@pytest.mark.parametrize("name, old, new, line", [
    ("reads.jsonl", "PASS", "REFUSE", "plain git diff | hydrogen | 10 reads: 1 REFUSE, 9 PASS | lost cost named in 0"),
    ("reads-whole-functions.jsonl", "REFUSE", "PASS", "git diff -W | both models | lost cost named in 17 of 18")])
def test_one_flipped_read_moves_the_count(tmp_path, name, old, new, line):
    for _, each in c.KINDS:
        shutil.copy(REREAD / each, tmp_path / each)
    first, *rest = (tmp_path / name).read_text(encoding="utf-8").splitlines()
    row = json.loads(first)
    row["text"] = row["text"].replace(old, new, 1)
    (tmp_path / name).write_text("\n".join([json.dumps(row), *rest]) + "\n", encoding="utf-8")
    assert line in c.show(tmp_path).splitlines()


def test_the_saved_reads_of_the_3_good_changes_all_pass_with_whole_functions():
    sys.path.insert(0, str(REREAD.parent / "reread-good"))
    import count_good_reads as good
    said = good.show().splitlines()
    assert said[:6] == ["git diff -W | %s | change %s | 5 reads: 5 PASS, 0 REFUSE | passed" % (m, n)
                        for m in ("hydrogen", "neon") for n in ("4", "5", "7")]
    assert said[6] == "git diff -W | both models | 3 good changes | 30 reads: 30 PASS, 0 REFUSE"
