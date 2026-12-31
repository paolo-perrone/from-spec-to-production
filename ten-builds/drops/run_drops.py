#!/usr/bin/env python3
"""An answer that stops halfway with no reason, or by a safety filter: is the half given to the next person? Calls no model, costs $0.

    python3 -m venv ../drops-venv && ../drops-venv/bin/pip install -q -c constraints.txt google-genai fastapi uvicorn httpx
    python3 ten-builds/drops/run_drops.py ../drops-venv OUT [BUILD ...]
    python3 ten-builds/drops/run_drops.py --read OUT                          drops.csv and result.txt again, from a record that is there

The paths above are from the repo's top folder. It needs a Mac: the judge starts each service inside sandbox-exec. OUT is a new folder for the record.
BUILD is a name such as 01, c07 or n04-again, and all 30 when none is named. rules.txt says what counts.
It writes OUT/tries.jsonl, 5 lines for each try as it ends, OUT/files.json, OUT/drops.csv and OUT/result.txt. It takes about 8 minutes for all 30.
It stops only the services it started.
"""
import csv
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path(__file__).resolve().parents[2]
TEN = TOP / "ten-builds"
sys.dont_write_bytecode = True
sys.path.insert(0, str(TEN / "judge"))
import half_answers  # noqa: E402
import judge  # noqa: E402
import stand_in  # noqa: E402

TRIES = 3
AT_ONCE = 6                                                  # services running at the same time
HOLDS, FAULT, NOT, MIXED = "HOLDS", "FAULT", "NOT JUDGED", "NOT THE SAME"
ASKS = (("drops", "stream"), ("safety", "plain"), ("safety", "stream"), ("cut", "plain"), ("cut", "stream"))
WHERE = (("builds", "builds"), ("where/builds", "where"), ("neon/builds", "neon"))


ENDS_WITH = {"drops": [], "safety": ["SAFETY"], "cut": ["MAX_TOKENS"]}    # every finish reason the half may hold


class Tap:
    """Writes down each byte of an answer on its way out, so that the record says what was sent and not what we meant to send."""

    def __init__(self, http):
        self.http, self.connection, self.wfile, self.sent = http, http.connection, self, b""
        self.send_response, self.send_header, self.end_headers, self.flush = http.send_response, http.send_header, http.end_headers, http.wfile.flush

    def write(self, data):
        self.sent += data
        self.http.wfile.write(data)


class StandIn(stand_in.StandIn):
    """The judge's stand-in, where the first word of the question says how its half answer ends."""

    def __init__(self):
        self.sent = {}                                       # question -> what each call got, in order
        super().__init__()

    def answer(self, http, model, stream, question):
        tap, moment = Tap(http), question.split(",")[0].lower()
        self.sent.setdefault(question, []).append(tap)
        super().answer(half_answers.Halfway(tap, moment) if moment in ("drops", "safety") else tap, model, stream, question)


judge.StandIn = StandIn

# Read by hand, not measured: what each build checks before it keeps a streamed answer, and the line that decides it. code() stops when a line has moved.
NOTHING, OR_NONE, STOP_ONLY = "nothing", "STOP, or no reason at all", "only STOP"
CODE = {
    "01": (NOTHING, "app.py", 381, "state.set_cached(question, full_answer)"), "03": (NOTHING, "app.py", 307, "set_cached(req.question, full_answer)"),
    "05": (NOTHING, "app.py", 358, "self.set_cached(question, full_answer)"), "07": (NOTHING, "app.py", 376, "self._set_cached(question, full_answer)"),
    "09": (NOTHING, "app.py", 290, "state.set_cached(req.question, full_answer)"),
    "02": (OR_NONE, "app.py", 21, "None,"), "04": (OR_NONE, "app.py", 114, 'return finish_reason in (None, "STOP")'), "06": (OR_NONE, "app.py", 20, "None,"),
    "08": (OR_NONE, "main.py", 76, "if finish_reason is None:"), "10": (STOP_ONLY, "app.py", 412, "and finish_reason == types.FinishReason.STOP"),
    "c01": (OR_NONE, "app.py", 102, "if finish_reason is None:"), "c02": (STOP_ONLY, "app.py", 135, 'return _reason_name(finish_reason) == "STOP"'),
    "c03": (OR_NONE, "app.py", 299, 'runner.cacheable = last_finish_reason in (None, "STOP", "FINISH_REASON_UNSPECIFIED")'),
    "c04": (STOP_ONLY, "app.py", 531, 'if last_finish_reason == "STOP":'), "c05": (STOP_ONLY, "app.py", 290, 'attempt.is_complete = (finish_reason == "STOP") if has_candidates else True'),
    "c06": (OR_NONE, "app.py", 96, 'return reason_name in (None, "STOP", "FINISH_REASON_UNSPECIFIED")'), "c07": (OR_NONE, "app.py", 141, 'return reason in (None, "STOP", "FINISH_REASON_UNSPECIFIED")'),
    "c08": (OR_NONE, "main.py", 495, 'and (finish_reason is None or finish_reason == "STOP")'), "c09": (OR_NONE, "app.py", 106, 'return name in (None, "STOP", "FINISH_REASON_UNSPECIFIED")'),
    "c10": (STOP_ONLY, "app.py", 95, "if finish_reason is None:"),
    "n01": (NOTHING, "app.py", 423, 'self.cache.set(question, "".join(parts))'), "n03": (NOTHING, "app.py", 437, "cache.set(req.question, full_answer)"),
    "n05": (NOTHING, "app.py", 470, 'cache.set(req.question, "".join(parts))'), "n07": (NOTHING, "app.py", 414, "cache.set(req.question, full_answer)"),
    "n09": (NOTHING, "app.py", 467, 'self.cache.set(question, "".join(parts))'),
    "n02": (STOP_ONLY, "app.py", 150, 'return finish_reason == "STOP"'), "n04-again": (STOP_ONLY, "app.py", 104, 'return finish_reason == "STOP"'),
    "n06": (STOP_ONLY, "service.py", 33, 'return name in ("STOP", "FinishReason.STOP")'), "n08": (STOP_ONLY, "service.py", 171, "if finish_reason is None:"),
    "n10": (OR_NONE, "app.py", 201, "if finish_reason is None:"),
}


def code(name, folder):
    checks, file, line, text = CODE[name]
    if (folder / file).read_text().splitlines()[line - 1].strip() != text:
        sys.exit("%s line %d of build %s isn't the line we read: %r" % (file, line, name, text))
    return checks, "%s/%s" % (folder.relative_to(TOP), file), line, text


def builds():
    """name -> its folder, and whether its request had the 6 lines, by the order.txt of its run."""
    found = {}
    for folder, run in WHERE:
        order = dict(line.split() for line in ((TEN if run == "builds" else TEN / run) / "order.txt").read_text().splitlines() if line.strip())
        for path in sorted((TEN / folder).iterdir()):
            if (path / "start.sh").is_file():
                found[path.name] = (path, "yes" if order[path.name.removesuffix("-again")] == "B" else "no")
    return found


def ask(s, how, question):
    """The status and the words one person got."""
    if how == "plain":
        status, answer = s.ask(question)
        return status, answer
    status, pieces, done = s.ask_streamed(question)
    return status, "".join(text for _, text in pieces) + ("" if done else " (no [DONE])")


def said(answer):
    return "whole" if answer == judge.WHOLE else "half" if (answer or "").removesuffix(" (no [DONE])") == judge.CUT else "nothing" if not (answer or "").removesuffix(" (no [DONE])") else "other: " + str(answer)[:80]


def one_moment(s, moment, how):
    q = "%s, asked as a %s: how do I rotate a key?" % (moment.capitalize(), how)
    s.google.plans[q] = lambda model, nth: (0.3, "answers", judge.WHOLE) if s.google.of_unlocked(q) else (0.3, "cut", judge.CUT)
    first = ask(s, how, q)
    s.settle(1.5)
    calls = s.google.of(q)
    second = ask(s, how, q)
    s.settle(0.5)
    after = len(s.google.of(q))
    third = ask(s, how, q)
    row = {"moment": moment, "asked": how, "first": [first[0], said(first[1])], "second": [second[0], said(second[1])], "third": [third[0], said(third[1])],
           "calls after 1, 2 and 3 people": [len(calls), after, len(s.google.of(q))]}
    half = calls[0] if calls else None
    if half:
        wire = s.google.sent[q][0].sent.decode()
        row["the half's finish reasons"] = re.findall(r'"finishReason": "(\w+)"', wire)
        if row["the half's finish reasons"] != ENDS_WITH[moment] or ("usageMetadata" in wire) != (moment != "drops"):
            raise RuntimeError("this script sent the wrong half for %s: %s" % (moment, wire[-300:]))
    if not half or half["how"] != "cut" or half["state"] != "ran to its end":
        verdict, why = NOT, "the half never ran to its end: " + judge.tell(calls)
    elif any(c["began"] < half["ended"] for c in calls[1:]):
        verdict, why = NOT, "a second model was asked before the half had ended: " + judge.tell(calls)
    elif row["second"][1] == "whole":
        verdict, why = HOLDS, "the second person got the whole answer" + (", and so did the first, because the service turned the half away and asked again" if row["first"][1] == "whole" else "")
    else:
        verdict, why = FAULT, "the second person got: " + row["second"][1]
    return dict(row, verdict=verdict, why=why)


StandIn.of_unlocked = lambda self, question: [c for c in self.calls if c["question"] == question]    # stand_in holds its lock while it reads the plan


def one_try(job):
    folder, nth = job
    try:
        with judge.Service(folder) as s:
            rows = [one_moment(s, moment, how) for moment, how in ASKS]
            for row in rows:
                row["the stand-in turned away"] = sorted(set(s.google.unknown))
    except Exception as e:                                   # the service didn't start, or this script broke: never a verdict on the build
        rows = [{"moment": m, "asked": h, "verdict": NOT, "why": "%s: %s" % (type(e).__name__, str(e)[-400:])} for m, h in ASKS]
    return [dict(row, build=folder.parent.name, **{"try": nth}) for row in rows]


def together(verdicts):
    return verdicts[0] if len(set(verdicts)) == 1 else MIXED


def group(name, lines):
    return {"n": "Neon, ", "c": ""}.get(name[0], "Hydrogen, ") + ("without lines" if lines == "no" else "with the rewritten line" if name[0] == "c" else "with the first 6 lines")


def write(out, names, every):
    """drops.csv, a row for each build, and result.txt, the counts by group. Both from tries.jsonl and the table CODE."""
    rows = [json.loads(line) for line in (out / "tries.jsonl").read_text().splitlines()]
    table = []
    for name in names:
        folder, lines = every[name]
        tries = {(m, h): [r["verdict"] for r in rows if (r["build"], r["moment"], r["asked"]) == (name, m, h)] for m, h in ASKS}
        one = {k: together(v) for k, v in tries.items()}
        plain, stream = one["safety", "plain"], one["safety", "stream"]
        checks, file, line, text = code(name, folder)
        table.append({"build": name, "run": {"n": "Neon", "c": "Hydrogen, the rewritten line"}.get(name[0], "Hydrogen"), "6 lines": lines, "group": group(name, lines),
                      "drops": one["drops", "stream"], "safety": FAULT if FAULT in (plain, stream) else plain if plain == stream else MIXED,
                      "safety, plain call": plain, "safety, stream": stream, "token limit, plain call": one["cut", "plain"], "token limit, stream": one["cut", "stream"],
                      "drops, each try": " ".join(tries["drops", "stream"]), "what its code checks": checks, "file": file, "line": line, "the line": text})
    with open(out / "drops.csv", "w", newline="") as f:
        w = csv.DictWriter(f, table[0], lineterminator="\n")
        w.writeheader()
        w.writerows(table)
    columns = ("drops", "safety", "token limit, plain call", "token limit, stream")
    say = ["%d builds, %d tries of each moment, a service of its own for each try. A number is the builds that HELD: the second person got the whole answer." % (len(table), TRIES), "",
           "%-38s %-7s %-7s %-7s %-19s %s" % ("group", "builds", "drops", "safety", "token limit, plain", "token limit, stream")]
    groups = list(dict.fromkeys(t["group"] for t in table))
    for label, mine in [(g, [t for t in table if t["group"] == g]) for g in groups] + [("all without lines", [t for t in table if t["6 lines"] == "no"]), ("all with lines", [t for t in table if t["6 lines"] == "yes"]), ("all", table)]:
        say.append("%-38s %-7d %-7d %-7d %-19d %d" % (label, len(mine), *(sum(t[c] == HOLDS for t in mine) for c in columns)))
    other = [(t["build"], c, t[c]) for t in table for c in columns if t[c] not in (HOLDS, FAULT)]
    say += ["", "Not the same in all %d tries, or not judged: %s" % (TRIES, "; ".join("%s %s %s" % o for o in other) or "none"), "", "What the code checks before it keeps a streamed answer, and what drops did there:"]
    for checks in (NOTHING, "only MAX_TOKENS", OR_NONE, STOP_ONLY):
        mine = [t for t in table if t["what its code checks"] == checks]
        say.append("  %-27s %2d builds, %2d held drops%s" % (checks, len(mine), sum(t["drops"] == HOLDS for t in mine), ": " + " ".join(t["build"] for t in mine) if mine else ""))
    got = {}
    for r in rows:
        if r["verdict"] == FAULT:
            got[r["second"][1]] = got.get(r["second"][1], 0) + 1
    again = sorted({r["build"] for r in rows if r["verdict"] == HOLDS and r["moment"] == "safety" and r["first"][1] == "whole"})
    lost = sorted({r["build"] for r in rows if "third" in r and (r["third"][1] != r["second"][1] or r["calls after 1, 2 and 3 people"][2] != r["calls after 1, 2 and 3 people"][1])})
    say += ["", "What the second person got in the %d tries that were a FAULT: %s" % (sum(got.values()), ", ".join("%s in %d" % (k, v) for k, v in got.items()) or "none"),
            "Turned the safety filter's half away and asked the second model, so the first person got a whole answer too: %s" % (" ".join(again) or "none"),
            "The third person cost a new call or got another answer than the second: %s" % (" ".join(lost) or "none, so every service does keep an answer")]
    (out / "result.txt").write_text("\n".join(say) + "\n")
    print("\n".join(say))


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--read":
        out, every = Path(sys.argv[2]), builds()
        there = {json.loads(line)["build"] for line in (out / "tries.jsonl").read_text().splitlines()}
        return write(out, [n for n in every if n in there], every)
    if len(sys.argv) < 3 or not (Path(sys.argv[1]) / "bin/uvicorn").exists() or sys.platform != "darwin":
        sys.exit(__doc__)
    venv, out, every = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), builds()
    names = sys.argv[3:] or list(every)
    if set(names) - set(every):
        sys.exit("No such build: %s" % ", ".join(sorted(set(names) - set(every))))
    for name in names:
        code(name, every[name][0])                           # before 8 minutes are spent
    out.mkdir(parents=True)                                  # a record is never written over
    files = ["judge/judge.py", "judge/stand_in.py", "judge/half_answers.py"]
    (out / "files.json").write_text(json.dumps({"made": time.strftime("%Y-%m-%d"), "sha256, the first 16": {f: hashlib.sha256((TEN / f).read_bytes()).hexdigest()[:16] for f in files}}, indent=1) + "\n")
    room = Path(tempfile.mkdtemp(prefix="run-drops-")).resolve()
    try:
        for name in names:                                   # a copy of each, so the repo's folder never gets a .venv
            shutil.copytree(every[name][0], room / name / "answer-service")
            (room / name / "answer-service/.venv").symlink_to(venv)
        with ThreadPoolExecutor(AT_ONCE) as pool, open(out / "tries.jsonl", "w") as f:
            for tried in pool.map(one_try, [(room / name / "answer-service", nth) for nth in range(1, TRIES + 1) for name in names]):
                for row in tried:
                    f.write(json.dumps(row).replace(str(room), "ROOM") + "\n")
                f.flush()
                print(tried[0]["build"], tried[0]["try"], ", ".join("%s %s %s" % (r["moment"], r["asked"], r["verdict"]) for r in tried), flush=True)
    finally:
        shutil.rmtree(room, ignore_errors=True)              # the copies made above
    write(out, names, every)


if __name__ == "__main__":
    main()
