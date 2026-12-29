"""Tests of starter/scripts/take_out_a_field.py, on log lines that are not the gateway's."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "starter" / "scripts" / "take_out_a_field.py"
SHOP = [{"trace": f"t{n}", "msg": "café", "took": 12.5 + n, "err": {"code": code, "ms": 9000 + n}}
        for n, code in enumerate(["db_timeout"] * 10 + ["card_refused"] * 6)] + [{"trace": "t99", "msg": "paid"}]


def run(tmp_path, *args, rows=SHOP, name="shop.jsonl"):
    log = tmp_path / name
    log.write_text("started\n" + "".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    r = subprocess.run([sys.executable, str(SCRIPT), str(log), *args], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def load(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_half_of_each_kind_loses_the_field_and_the_list_says_which(tmp_path):
    code, said = run(tmp_path, "err", "--id", "trace", "--out", str(tmp_path / "agent" / "log.jsonl"))
    out, listed = load(tmp_path / "agent" / "log.jsonl"), load(tmp_path / "shop.taken-out.jsonl")
    assert code == 0 and "Left out, because it is not one JSON object: 1 line" in said
    assert sorted(r["taken_out"]["err"]["code"] for r in listed) == ["card_refused"] * 3 + ["db_timeout"] * 5
    for row in listed:
        n = row["line"] - 1
        assert row["trace"] == SHOP[n]["trace"] and "err" not in out[n]
        assert {**out[n], **row["taken_out"]} == SHOP[n]
    lost = {r["line"] - 1 for r in listed}
    assert all(out[n] == SHOP[n] for n in range(len(SHOP)) if n not in lost)


def test_a_field_inside_another_is_named_with_a_dot(tmp_path):
    code, _ = run(tmp_path, "err.code", "--id", "trace", "--out", str(tmp_path / "agent" / "log.jsonl"))
    out = load(tmp_path / "agent" / "log.jsonl")
    assert code == 0 and sum("err" in r and "code" not in r["err"] for r in out) == 8 and all("ms" in r["err"] for r in out[:16])


def test_a_second_run_writes_the_same_files(tmp_path):
    for d in ("a", "b"):
        assert run(tmp_path, "err", "--out", str(tmp_path / d / "log.jsonl"), "--list", str(tmp_path / f"{d}.list"))[0] == 0
    assert (tmp_path / "a" / "log.jsonl").read_bytes() == (tmp_path / "b" / "log.jsonl").read_bytes()
    assert (tmp_path / "a.list").read_bytes() == (tmp_path / "b.list").read_bytes()


def test_it_writes_nothing_where_the_agent_could_read_the_answers(tmp_path):
    for args in (["--out", str(tmp_path / "log.jsonl")],
                 ["--out", str(tmp_path / "agent" / "log.jsonl"), "--list", str(tmp_path / "agent" / "list.jsonl")]):
        code, said = run(tmp_path, "err", *args)
        assert code == 2 and "where your agent reads" in said
    assert [p.name for p in tmp_path.rglob("*")] == ["shop.jsonl"]


def test_it_writes_over_no_file_and_names_the_fields_when_none_match(tmp_path):
    out = tmp_path / "agent" / "log.jsonl"
    code, said = run(tmp_path, "error", "--out", str(out))
    assert code == 2 and "The fields there are: err, msg, took, trace" in said and not out.exists()
    assert run(tmp_path, "err", "--out", str(out))[0] == 0
    before = out.read_bytes()
    assert run(tmp_path, "err", "--out", str(out))[0] == 2 and out.read_bytes() == before


def warned(said):
    """The other fields the script names, with the lines it counts in each."""
    return {x.strip().split(", in ")[0]: int(x.split(", in ")[1].split()[0]) for x in said.splitlines() if x.startswith("  ") and ", such as " in x}


def test_it_names_another_field_that_holds_the_same_text(tmp_path):
    rows = [{"request_id": str(n), "error": "timeout", "message": "upstream timeout"} for n in range(4)]
    assert warned(run(tmp_path, "error", "--out", str(tmp_path / "a" / "l"), rows=rows)[1]) == {"message": 2}
    code, said = run(tmp_path, "error", "message", "--out", str(tmp_path / "b" / "l"), "--list", str(tmp_path / "b.list"), rows=rows)
    assert code == 0 and "Look again" not in said and load(tmp_path / "b.list")[0]["taken_out"] == {"error": "timeout", "message": "upstream timeout"}


def test_it_looks_inside_an_object_and_inside_a_list(tmp_path):
    shop = [{"id": n, "err": {"code": "db_timeout", "retry": False}, "log": {"msg": "checkout failed: db_timeout"}} for n in range(6)]
    assert warned(run(tmp_path, "err", "--out", str(tmp_path / "a" / "l"), rows=shop)[1]) == {"log.msg": 3}
    ours = [{"id": n, "errors": [{"model": "fast", "reason": "ServerError 504"}], "message": "gave up after a 504"} for n in range(6)]
    assert warned(run(tmp_path, "errors", "--out", str(tmp_path / "b" / "l"), "--list", str(tmp_path / "b.list"), rows=ours)[1]) == {"message": 3}


def test_a_number_inside_another_number_or_an_address_is_no_warning(tmp_path):
    rows = [{"id": n, "status": 200, "ip": "10.200.3.4", "took": 200.5, "bytes": 12009, "size": 2001} for n in range(4)]
    assert "Look again" not in run(tmp_path, "status", "--out", str(tmp_path / "a" / "l"), rows=rows)[1]


@pytest.mark.parametrize("taken, left", [
    ("connect ETIMEDOUT 10.0.0.1:443", "charge failed: ETIMEDOUT"),
    ("dial tcp 10.0.0.4:5432: connect: connection refused", "connection refused"),
    ("java.net.SocketTimeoutException: Read timed out", "SocketTimeoutException"),
    ("SocketTimeoutException", "java.net.SocketTimeoutException: Read timed out"),
    ("card declined: do-not-honor (issuer)", "do-not-honor"),
    ("db_timeout", "timeout while talking to the db"),
])
def test_it_finds_a_piece_of_a_plain_text(tmp_path, taken, left):
    rows = [{"request_id": str(n), "level": "error", "error": taken, "msg": left} for n in range(4)]
    assert warned(run(tmp_path, "error", "--out", str(tmp_path / "a" / "l"), rows=rows)[1]) == {"msg": 2}


def test_a_word_of_any_log_line_or_of_a_models_family_is_no_warning(tmp_path):
    rows = [{"request_id": str(n), "level": "error", "msg": "request failed", "version": "gemini-4-hydrogen",
             "error": "request failed with an error on gemini-4-neon"} for n in range(4)]
    said = run(tmp_path, "error", "--out", str(tmp_path / "a" / "l"), rows=[{**r, "msg": "GET /pay, error"} for r in rows])[1]
    assert "Look again" not in said


def test_the_2_jq_counts_of_the_page_pass_over_a_line_that_is_not_json(tmp_path):
    page = (SCRIPT.parent.parent.parent / "docs" / "debug-from-logs.md").read_text(encoding="utf-8")
    counts = [x for x in page.splitlines() if x.startswith("jq -cR ")]
    log = tmp_path / "log"
    log.write_text("hookd 4.2 starting\n\n7\n" + (SCRIPT.parent.parent.parent / "field-test" / "lines.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
    if not shutil.which("jq"):
        pytest.skip("jq is not installed")
    got = [subprocess.run(["bash", "-c", x], env={**os.environ, "log": str(log)}, capture_output=True, text=True) for x in counts]
    assert [(r.stdout.strip(), r.stderr) for r in got] == [("96", ""), ("11", "")]
