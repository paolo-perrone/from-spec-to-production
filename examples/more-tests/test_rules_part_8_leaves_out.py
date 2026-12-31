"""A fault today's gateway still has, kept as a test that is expected to fail: a caller leaves a stream before the first words, and the request
leaves no log line and no cost (SPEC.md, section 13).

    python -m pytest examples/more-tests/test_rules_part_8_leaves_out.py

It ends on "1 xfailed" while the fault is there. The day it is fixed it ends on "1 failed", with XPASS(strict): then take the xfail mark out, and it is
a test like any other. Run it from here and don't copy it into tests/, because scripts/verify.sh takes no test that is expected to fail.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="nothing closes the model's call or records the request: SPEC.md, section 13")
def test_a_caller_who_leaves_a_stream_leaves_a_log_line_and_its_cost():
    said = subprocess.run([sys.executable, "-m", "measure.caller_leaves"], cwd=ROOT, capture_output=True, text=True, timeout=300).stdout
    rows = [line for line in said.splitlines() if line.startswith("a caller who leaves before the first words, streamed: ")]
    if len(rows) != 1:
        raise RuntimeError("measure.caller_leaves no longer prints this caller's row: " + said)
    assert "| log lines 1 | its cost is in /metrics" in rows[0]
