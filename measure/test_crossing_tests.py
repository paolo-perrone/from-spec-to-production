"""Tests of starter/scripts/crossing_tests.py: Part 3's 12 of 17 tests at the tag part-2, and what it says when it can't run."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "starter" / "scripts" / "crossing_tests.py"
SPLIT = ROOT / "starter" / "example" / "part-3-split.json"


def run(folder, *args):
    r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=folder, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


@pytest.fixture(scope="module")
def at_part_2(tmp_path_factory):
    folder = tmp_path_factory.mktemp("agents") / "repo"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(folder)], check=True, capture_output=True)
    subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", "part-2"], cwd=folder, check=True, capture_output=True)
    return folder


def test_part_3s_12_of_17_tests_are_listed_and_the_one_that_fails_shows_why(at_part_2):
    code, out = run(at_part_2, "--split", str(SPLIT))
    assert code == 0, out
    assert "routing: 6 of its 8 tests" in out and "cache: 6 of its 7 tests" in out and "evals: 0 of its 2 tests" in out
    assert "12 of 17 tests" in out
    assert out.count("<- look here first") == 1 and "is_a_miss   <- look here first: choose_model gave 2" in out
    waits = out.split("test_the_same_prompt_routed_to_the_other_model_is_a_miss")[1].split("\n   test_")[0]
    assert "gateway/routing.py: choose_model('best', 'same question', ...) answered 'fast-model'" in waits
    assert "no agent's: 3 more tests fail today" in out and out.count("   tests/test_observability.py::") == 3


def test_what_it_cannot_do_is_said_in_a_sentence(at_part_2, tmp_path):
    assert run(at_part_2)[0] == 2 and "there is no split.json" in run(at_part_2)[1]
    split = tmp_path / "split.json"
    for change, says in [({"agents": []}, "no agent in"), ({"agents": [{"name": "x", "owns": ["tests/test_nope.py"]}]}, "tests/test_nope.py"),
                         ({"tests": 3}, "not in the form"), ({"agents": [{"name": "x", "owns": ["gone.py", "tests/test_evals.py"]}]}, "no test ran a file")]:
        split.write_text(json.dumps({**json.loads(SPLIT.read_text()), **change}))
        code, out = run(at_part_2, "--split", str(split))
        assert code == 2 and says in out and "Traceback" not in out, out


def test_a_test_that_fails_in_its_own_unbuilt_file_is_named_and_never_counted_as_clear(tmp_path):
    """The issue's own exercise: 2 files, one calls the other, and both are still to be built."""
    (tmp_path / "price.py").write_text("def price(item):\n    return 0\n")
    (tmp_path / "cart.py").write_text("from price import price\n\n\ndef total(items):\n    raise NotImplementedError\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_price.py").write_text("from price import price\n\n\ndef test_price():\n    assert price('tea') == 3\n")
    (tmp_path / "tests" / "test_cart.py").write_text("from cart import total\n\n\ndef test_total():\n    assert total(['tea']) == 3\n")
    (tmp_path / "split.json").write_text(json.dumps({"base": "main", "tests": ["tests/"], "agents": [
        {"name": n, "branch": n, "owns": [f"{n}.py", f"tests/test_{n}.py"]} for n in ("price", "cart")]}))
    code, out = run(tmp_path)
    assert code == 0 and "0 of 2 tests" in out
    assert "can't tell yet: 2 more fail today" in out and out.rstrip().endswith("tests/test_cart.py::test_total")
