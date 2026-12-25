"""Tests of measure/screen_report.py: Part 4's record gives the issue's counts, and a question only one model passes is said."""
import json
from pathlib import Path

import pytest

from measure.screen_report import counts, main, report

RECORD = Path(__file__).resolve().parent.parent / "results" / "build1-eval-screen-4.json"


def case(fast, strong, stable=True, auto=False):
    return {"fast_passes": fast, "strong_passes": strong, "stable": stable, "auto_to_strong": auto}


def test_part_4s_record_gives_the_numbers_the_issue_prints():
    n = counts(json.loads(RECORD.read_text())["result"]["screened"])
    assert n == {"screened": 150, "clean": 135, "runs": 5, "fast_every_run": 133, "strong_every_run": 133, "only_strong": 0,
                 "misrouted": 0, "auto_to_strong": 71, "not_asked": []}
    assert "No question here needed the bigger model, and auto sent 71 of 135 to it." in report(n)


def test_a_question_only_the_smart_model_passes_is_a_hard_case_and_an_unclean_one_counts_for_nobody():
    n = counts([case(0, 5, auto=True), case(5, 5), case(2, 5), case(0, 5, stable=False)])
    assert (n["screened"], n["clean"], n["only_strong"]) == (4, 3, 1)
    assert "1 of the questions needed the bigger model" in report(n)
    assert "says nothing about the models" in report(counts([case(0, 0, stable=False)]))


def test_a_file_that_is_no_screening_is_said_in_a_sentence(tmp_path):
    (tmp_path / "x.json").write_text("{}")
    with pytest.raises(SystemExit, match="is no screening's record"):
        main([str(tmp_path / "x.json")])
