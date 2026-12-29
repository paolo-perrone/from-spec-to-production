"""Part 7's 22 runs in the Antigravity app: how one agent looked for the reason one request failed. 10 runs on a lost request, 2 on a cut-off answer, 10 on 5 failures.

python field-test/agent-debug/read_run.py                every run, in 3 tables, then 4 counts the agents gave, made again from our 661 lines
python field-test/agent-debug/read_run.py hydrogen-1     that run, step by step: each command and file with its second, then the last answer

It calls no model. Python 3.9 or later, nothing to install.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = ["hydrogen-1", "hydrogen-2", "neon-1", "neon-2", "marked-hydrogen-1", "marked-hydrogen-2", "marked-neon-1", "marked-neon-2",
        "nohint-neon-1", "nohint-neon-2"]
CUT = ["cut-hydrogen-1", "cut-neon-1"]  # another request, 17f48308: it got an answer, and the answer was cut off
MARKS = {f"marks-{n}-{model}": words for n, words in enumerate(("17f48308, cut off", "a7396cde, cut off", "6d95ba6e, cut off", "addf770c, 429 and 429", "d62ef59a, 504 and 429"), 1)
         for model in ("hydrogen", "neon")}  # 5 failures whose marks we wrote down first, in key-marks.md
OTHER_2 = ("009e97f991d240e2b7e5835f8fa59b34", "80ce171728b14580aa30f78ac259fc5a")  # the same question in runs 2 and 3
NEON = "gemini-4-neon"


def steps(run):
    """The run's rows, each with the seconds since the request was sent."""
    rows = [json.loads(line) for line in (HERE / f"{run}.jsonl").read_text(encoding="utf-8").splitlines()]
    at = [datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) for r in rows]
    return [(int((t - at[0]).total_seconds()), r) for t, r in zip(at, rows)]


def calls(rows):
    return [(second, call["name"], call["args"]) for second, r in rows for call in r.get("tool_calls", [])]


def first(rows, *words):
    """The second at which the output of a command or a file first held all these words."""
    return next(second for second, r in rows if r["type"] == "GENERIC" and all(w in r["content"] for w in words))


def marks(answer):
    """The cause lines at the end of a marked answer: the cause | mark | what shows it."""
    found = re.findall(r"\| (PROVED|GUESS) \|", answer)
    return f"{found.count('PROVED')} PROVED, {found.count('GUESS')} GUESS" if found else "none asked"


def table():
    print("run               | commands | files read | saw the other 2 answers | saw the 90-second limit | began its last answer | marks")
    for run in RUNS:
        rows = steps(run)
        made = [name for _, name, _ in calls(rows)]
        end, last = rows[-1]
        said = last["content"].replace(",", "")
        assert "35.1" in said or "35066.0" in said or "35065.997" in said, run  # the 2 times, in every answer
        assert "28.9" in said or "28874.4" in said, run
        print(f"{run:17} | {made.count('run_command'):8} | {made.count('read_file'):10} | {first(rows, *OTHER_2, '35065.99'):>21} s | "
              f"{first(rows, 'MODEL_TIMEOUT_S:-90'):>21} s | {end:>19} s | {marks(last['content'])}")


def cut_table():
    print("\nanother request, whose answer came back cut off:")
    print("run               | commands | files read | saw the same cut in run 1 | saw the 8,192 tokens | began its last answer | marks")
    for run in CUT:
        rows = steps(run)
        made = [name for _, name, _ in calls(rows)]
        end, last = rows[-1]
        assert "256 + 8192" in last["content"] and "8,448" in last["content"], run  # our limit, in both answers
        print(f"{run:17} | {made.count('run_command'):8} | {made.count('read_file'):10} | {first(rows, '941ef7559bab4c20b263d4418159dba0', '72133.75'):>23} s | "
              f"{first(rows, 'thinking_allowance_tokens: int = 8192'):>18} s | {end:>19} s | {marks(last['content'])}")


def marks_table():
    print("\n5 failures, each with the marks we expected written down first:")
    print("run               | request, and what went wrong | commands | files read | began its last answer | marks")
    for run, words in MARKS.items():
        rows = steps(run)
        made = [name for _, name, _ in calls(rows)]
        end, last = rows[-1]
        assert f"Request {words[:8]}" in rows[0][1]["content"], run
        print(f"{run:17} | {words:28} | {made.count('run_command'):8} | {made.count('read_file'):10} | {end:>19} s | {marks(last['content'])}")


def counts():
    lines = [json.loads(line) for line in (HERE.parent / "lines.jsonl").read_text(encoding="utf-8").splitlines()]
    failed = [[e["model"] for e in r["errors"]] for r in lines]
    chosen = [(f[0] if f else r["model"]) for f, r in zip(failed, lines)]
    asked_first = [f for f, model in zip(failed, chosen) if model == NEON]
    as_fallback = [f for f, model in zip(failed, chosen) if model != NEON and f]
    cut = [r['model'] for r in lines if r['truncated']]
    twice = [r for r in lines if [e["reason"] for e in r["errors"]] == ["ServerError 504"] * 2]
    print(f"\nfrom our {len(lines)} lines, the counts the agents gave:")
    print(f"  requests whose 2 calls both ended on a 504: {len(twice)}")
    print(f"  Gemini Neon asked first: {len(asked_first)} calls, {sum(1 for f in asked_first if f)} failed")
    print(f"  Gemini Neon asked after Gemini Hydrogen had failed: {len(as_fallback)} calls, {sum(1 for f in as_fallback if len(f) == 2)} failed")
    print(f"  answers cut off at our output limit: {len(cut)}, {'all' if set(cut) == {NEON} else 'not all'} by Gemini Neon")


def show(run):
    rows = steps(run)
    for second, name, args in calls(rows):
        if name == "run_command":
            print(f"[{second:3} s] $ {args['CommandLine']}")
        elif name == "read_file":
            print(f"[{second:3} s] reads {args['Path'].split('/llm-gateway/')[-1]}")
        elif name != "update_focus":  # a line the agent writes for the app's screen
            print(f"[{second:3} s] {name} {json.dumps(args)}")
    end, last = rows[-1]
    print(f"[{end:3} s] answers:\n\n{last['content']}")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        table()
        cut_table()
        marks_table()
        counts()
    elif sys.argv[1:] and sys.argv[1] in [*RUNS, *CUT, *MARKS] and len(sys.argv) == 2:
        show(sys.argv[1])
    else:
        sys.exit("name one of the 22 runs: " + ", ".join([*RUNS, *CUT, *MARKS]))
