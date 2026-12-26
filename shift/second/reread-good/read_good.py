"""Read the 3 good changes of the checker's test again, each made with git diff -W. Every read is a paid Gemini call.

    python shift/second/reread-good/read_good.py --cap 4 --project YOUR_PROJECT_ID
    ... --dry-run          calls nothing: checks the diffs and the inputs, and prints what it would read
    ... --fake dear        calls nothing: runs every read on a stand-in that always answers PASS, in a temporary file, to show where
                           the cap stops it. "dear" prices a read like the 18 reads of the broken change with -W, "cheap" like the
                           30 reads these 3 changes got from a plain diff

It sends what the checker's test sent in its 70 reads: the skill file as the system instruction, then checker-test/SPEC-as-read.md, the
change's own ticket and its diff. One thing differs, the diff: git diff -W shows whole each function the change touches. Before any read
the script proves that. It builds each read's input with the plain diff and refuses unless it is, letter for letter, the input the 70
reads recorded. It makes each -W diff again from the commit its change was written on, and refuses unless that is the file in this
folder and both diffs leave the same code.

The order is pass-mark.txt's: Gemini Hydrogen first, 5 reads of each change, then Gemini Neon, one read of each change in turn. Money
for a read is set aside in that order before it starts, at the most the read can cost, and the first read that could take the total
past the cap stops every read after it. Each answer goes to reads.jsonl as it lands, so a stopped run goes on where it stopped.
"""
import argparse
import concurrent.futures
import datetime
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
TEST = REPO / "checker-test"
sys.path.insert(0, str(TEST))
import grade_reads as g  # noqa: E402
import run_reads as rr  # noqa: E402

READS = 5
# change: (the commit its code was written on, the plain diff of the checker's test)
CHANGES = {"4": ("5f88a56", "changes/4-part5-change-every-call-counted.diff"),
           "5": ("20a5752^", "changes/5-cache-fallback-fix.diff"),
           "7": ("5f88a56", "changes/7-held-back-good-metrics-one-moment.diff")}
# (input, thinking, answer) tokens of a stand-in read, the averages of earlier paid reads. "dear": the 18 reads of
# ../reread/reads-whole-functions.jsonl. "cheap": the 30 reads of changes 4, 5 and 7 in checker-test/reads/reads.jsonl, whose 16,674
# input tokens are raised by the 5,932 characters a -W diff adds on average, at the 3.67 characters a token those reads show.
FAKE = {"dear": {"hydrogen": (19482, 10096, 203), "neon": (19482, 16195, 321)},
        "cheap": {"hydrogen": (18290, 2566, 101), "neon": (18290, 4581, 138)}}


class Refused(Exception):
    pass


def git(*args, cwd=REPO, text_in=None):
    done = subprocess.run(["git", *args], cwd=cwd, input=text_in, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise Refused("git %s: %s" % (" ".join(args[:3]), done.stderr.strip()[:300]))
    return done.stdout


def no_index_line(diff):
    return "\n".join(l for l in diff.splitlines() if not l.startswith("index "))


def check_diffs():
    """Refuses unless each -W diff here is what git diff -W gives on the change's own base, and leaves the same code as the plain diff."""
    sizes = {}
    for change, (base, plain_name) in CHANGES.items():
        plain, whole = (TEST / plain_name).read_text(encoding="utf-8"), (HERE / Path(plain_name).name).read_text(encoding="utf-8")
        files = {l.split(" b/", 1)[1] for l in plain.splitlines() if l.startswith("diff --git ")}
        with tempfile.TemporaryDirectory() as tmp:
            git("init", "-q", cwd=tmp)
            for name in files:
                (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / name).write_text(git("show", "%s:%s" % (base, name)), encoding="utf-8")
            git("add", "-A", cwd=tmp)
            git("-c", "user.name=check", "-c", "user.email=check@example.com", "commit", "-q", "-m", "base", cwd=tmp)
            git("apply", "-", cwd=tmp, text_in=plain)
            after_plain = {name: (Path(tmp) / name).read_text(encoding="utf-8") for name in files}
            again = git("diff", "-W", cwd=tmp)
            git("checkout", "-q", "--", ".", cwd=tmp)
            git("apply", "-", cwd=tmp, text_in=whole)
            after_whole = {name: (Path(tmp) / name).read_text(encoding="utf-8") for name in files}
        if no_index_line(again) != no_index_line(whole):
            raise Refused("change %s: %s is not what git diff -W gives on %s." % (change, Path(plain_name).name, base))
        if after_plain != after_whole:
            raise Refused("change %s: the plain diff and the -W diff leave different code." % change)
        sizes[change] = len(plain), len(whole)
    return sizes


def inputs(spec, answers):
    """{change: the read's message with the -W diff}. Refuses unless the same message with the plain diff is what the 70 reads got."""
    skill, old = rr.sha(rr.SKILL.read_text(encoding="utf-8")), g.lines_of(TEST / "reads" / "reads.jsonl")
    out = {}
    for change, (_, plain_name) in CHANGES.items():
        sent = {(r["skill"], r["input"]) for r in old if r["kind"] == "read" and r["arm"] == "base" and r["change"] == change}
        if answers[change]["diff"] != plain_name or sent != {(skill, rr.sha(rr.message(answers[change], spec, "base", TEST)))}:
            raise Refused("change %s: the skill file, the spec, the ticket or the plain diff is not what the checker's test read." % change)
        whole = {"ticket": "checker-test/" + answers[change]["ticket"], "diff": str((HERE / Path(plain_name).name).relative_to(REPO))}
        out[change] = rr.message(whole, spec, "base", REPO)
    return out


def most_of(model, skill, text, table):
    _, price_in, price_out = table[model]
    return (len(skill) + len(text)) / rr.CHARS_PER_TOKEN * price_in / 1e6 + rr.MAX_OUTPUT_TOKENS * price_out / 1e6


def stand_in(case):
    by_id = {rr.models()[m][0]: FAKE[case][m] for m in g.MODELS}

    def call(model, system, text):
        tokens_in, thinking, answer = by_id[model]
        return {"text": "PASS\n", "finish_reason": "STOP", "model_version": "stand-in", "input_tokens": tokens_in, "cached_tokens": 0,
                "thinking_tokens": thinking, "answer_tokens": answer}
    return call


def run(todo, call, table, skill, texts, out, budget, waits=(0, 5, 15, 45)):
    """Make the reads in order. Returns the reasons it stopped, if any."""
    lock, halt, why = threading.Lock(), threading.Event(), []

    def one(read, most):
        model_name, change, n = read
        model, price_in, price_out = table[model_name]
        for i, wait in enumerate(waits):
            time.sleep(wait)
            if halt.is_set():
                if not i:
                    budget.settle(most, 0.0)
                return
            if i and not budget.take(most):     # the first try's money was set aside in order, before the read was started
                why.append("%s, change %s, read %d: a new try could pass the cap" % read)
                halt.set()
                return
            t0, cost = time.monotonic(), most
            row = {"model": model_name, "change": change, "n": n, "diff": "git diff -W", "skill": rr.sha(skill), "input": rr.sha(texts[change]),
                   "model_id": model, "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            try:
                answer = call(model, skill, texts[change])
                cost = (answer["input_tokens"] * price_in + (answer["thinking_tokens"] + answer["answer_tokens"]) * price_out) / 1e6
                row.update(answer, kind="read" if answer["text"].strip() else "failed")
            except Exception as exc:
                failure = rr.kind_of_failure(exc)
                cost = most if failure == "timeout" else 0.0     # Google may bill a call that timed out
                row.update(kind="failed", why=("%s %s" % (type(exc).__name__, getattr(exc, "code", "") or "")).strip())
                if failure == "stop":                            # a sign-in, a wrong name: every read would fail
                    why.append("%s: %s" % (type(exc).__name__, str(exc)[:200]))
                    halt.set()
            row.update(cost_usd=round(cost, 6), ms=round((time.monotonic() - t0) * 1000))
            budget.settle(most, cost)
            with lock, out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if row["kind"] == "read" or halt.is_set():
                return
        why.append("%s, change %s, read %d: turned away %d times" % (*read, len(waits)))

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        jobs = []
        for read in todo:
            most = most_of(read[0], skill, texts[read[1]], table)
            if halt.is_set() or not budget.take(most):
                if not halt.is_set():
                    why.append("%s, change %s, read %d could pass the cap of $%.2f, so no read after it was started" % (*read, budget.cap))
                break
            jobs.append(pool.submit(one, read, most))
        for job in jobs:
            job.result()
    return why


def show(rows):
    lines = []
    for m in g.MODELS:
        for change in CHANGES:
            said = [g.verdict(r["text"]) for r in rows if r["kind"] == "read" and r["model"] == m and r["change"] == change]
            passed, refused = said.count("PASS"), said.count("REFUSE")
            mark = "printed as they fell: under %d reads" % READS if len(said) < READS else \
                "passed, by the mark of 4 PASS of 5" if passed >= 4 else "NOT passed: a good change refused in %d reads of %d" % (len(said) - passed, len(said))
            lines.append("%s | change %s | %d reads: %d PASS, %d REFUSE, %d neither | %s" % (m, change, len(said), passed, refused, len(said) - passed - refused, mark))
    lines.append("$%.2f spent on %d reads" % (sum(r["cost_usd"] for r in rows), sum(r["kind"] == "read" for r in rows)))
    lines.append("This count reads first lines. Each REFUSE is read whole by hand before the issue prints a count.")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cap", type=float, required=True, help="dollars, over every read of this folder")
    p.add_argument("--project")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--fake", choices=sorted(FAKE))
    a = p.parse_args(argv)
    out, table = HERE / "reads.jsonl", rr.models()
    skill, spec = rr.SKILL.read_text(encoding="utf-8"), (TEST / "SPEC-as-read.md").read_text(encoding="utf-8")
    try:
        sizes = check_diffs()
        texts = inputs(spec, g.load_answers(TEST / "answers.json"))
        rows = g.lines_of(out)
        if any((r["skill"], r["input"]) != (rr.sha(skill), rr.sha(texts[r["change"]])) for r in rows):
            raise Refused("the skill file, the spec, a ticket or a diff changed after a read used it.")
        if not (a.dry_run or a.fake):
            dirty = git("status", "--porcelain", "--", str(HERE), str(rr.SKILL), str(TEST))
            if [l for l in dirty.splitlines() if not l.endswith(".jsonl")]:
                raise Refused("commit these first, so the record shows they came before the reads:\n" + dirty)
    except Refused as no:
        print("REFUSED: %s" % no)
        return 2
    for change, (plain, whole) in sizes.items():
        print("change %s: the plain diff is %d characters, the -W diff %d; both leave the same code" % (change, plain, whole))
    print("with the plain diff, each input is the one the checker's test read; skill file %s" % rr.sha(skill))
    if a.fake:
        rows, out = [], Path(tempfile.mkdtemp()) / "reads.jsonl"
    done = {(r["model"], r["change"], r["n"]) for r in rows if r["kind"] == "read"}
    todo = [(m, c, n) for m in g.MODELS for n in range(1, READS + 1) for c in CHANGES if (m, c, n) not in done]
    spent = sum(r["cost_usd"] for r in rows)
    print("%d reads to make, Hydrogen's first; $%.2f spent, cap $%.2f; a read is set aside at $%.2f on Hydrogen and $%.2f on Neon at most"
          % (len(todo), spent, a.cap, *(max(most_of(m, skill, t, table) for t in texts.values()) for m in g.MODELS)))
    if a.dry_run or not todo:
        return 0
    if not (a.fake or a.project):
        print("REFUSED: name the project: --project YOUR_PROJECT_ID")
        return 2
    call = stand_in(a.fake) if a.fake else rr.gemini(a.project)
    why = run(todo, call, table, skill, texts, out, rr.Budget(a.cap, spent), waits=(0, 0, 0, 0) if a.fake else (0, 5, 15, 45))
    for line in why:
        print("STOPPED: %s" % line)
    if a.fake:
        print("STAND-IN, no model was called and nothing was saved:")
    print(show(g.lines_of(out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
