"""Make the field test's reads, by script, in the order pass-marks.txt fixes. Every read is a paid Gemini call.

    gcloud auth application-default login
    python field-test/run_reads.py --stage trial   --cap 1.60 --project YOUR_PROJECT_ID
    python field-test/run_reads.py --stage trial-2 --cap 1.20 --project YOUR_PROJECT_ID
    python field-test/run_reads.py --stage plain   --cap 4.65 --project YOUR_PROJECT_ID
    python field-test/run_reads.py --stage marked  --cap 4.65 --project YOUR_PROJECT_ID
    (--dry-run prints what a stage would read, and calls nothing)

Each read sends one model one way of asking and one file of log lines, and nothing else: no system
instruction, no spec, no key. Every answer goes to reads/reads.jsonl the moment it lands, with its
tokens and its cost, so a stopped run goes on where it stopped and no read is paid for twice.

The trial comes first: 4 reads, 1 plain and 1 marked on each model, on trial/log.jsonl, a file made with another
seed. Its answers go to reads/trial.jsonl, are in no count, and have a cap of their own. They show how many
tokens a read takes and which form the answers come in, so the grader and the pass marks can still change
before any read of the real file.

The second trial tests the prompt the first one changed: the marked way once on each model, on
trial/log-2.jsonl, which adds 2 invented lines. Its answers go to reads/trial-2.jsonl and are in no count.
The prompt may change once more after it, and the 2 reads are then made again under a cap of their own. A
third prompt is refused: that goes to a person. The pass takes a reading of every row, which an agent of ours did: the reader writes it as one
line of second-trial-verdict.txt, with the hash this script prints for the prompt and its file, and commits it.

--cap is dollars over the whole of reads.jsonl, every stage together. Before each call the script
sets aside the most the call can cost, and it starts none that could take the total past the cap.
A call that timed out counts at that most, because Google may bill it.

An answer that did not end on STOP, cut off or empty, is a failed read and stops the stage at once: it is
never graded and never asked again by itself.

What it refuses: a prompt, a file of lines, a key, a grader or pass marks that aren't committed, or that
changed after a read of the real file used them; any read of the real file before both trials are whole, the
second on the prompt as it is now; any read of the real file before a committed line says a reader passed the
second trial on that prompt; the marked reads before the plain ones are whole.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade_reads as g  # noqa: E402

STAGES = ("plain", "marked")
TRIAL_WAYS = ("plain", "marked")
MARKS = ("key.jsonl", "grade_reads.py", "pass-marks.txt")   # what a grade rests on
PROMPT = {"plain": "prompt-plain.txt", "marked": "prompt-marked.txt"}
TRIAL_LINES = {"trial": "trial/log.jsonl", "trial-2": "trial/log-2.jsonl"}
LINES = {"plain": "for-the-agent/log.jsonl", "marked": "for-the-agent/log.jsonl"}
VERDICT = "second-trial-verdict.txt"
MAX_OUTPUT_TOKENS = 48_000   # thinking and answer together; the trial's longest answer took 29,824
THINKING = "medium"          # the level the gateway's own calls run on
TIMEOUT_S = 600
WAITS_S = (5, 15, 45, 90, 180)   # between the tries of one read that Google turned away
CHARS_PER_TOKEN = 2          # the trial read 2.16 characters a token; lower, so the money set aside is never too little


def models(env=os.environ):
    """The 2 models and prices of deploy/cloud-run.sh: (model id, dollars per million input tokens, and output tokens)."""
    return {"hydrogen": (env.get("FAST_MODEL", "gemini-4-hydrogen"), float(env.get("FAST_PRICE_IN", 1.5)), float(env.get("FAST_PRICE_OUT", 7.5))),
            "neon": (env.get("STRONG_MODEL", "gemini-4-neon"), float(env.get("STRONG_PRICE_IN", 3)), float(env.get("STRONG_PRICE_OUT", 15)))}


class Refused(Exception):
    pass


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def message(way, base=HERE, trial=None):
    """What one read sends: the way of asking, then the file of lines."""
    lines = base / TRIAL_LINES.get(trial, LINES[way])
    return "%s\n\n%s" % ((base / PROMPT[way]).read_text(encoding="utf-8").strip("\n"), lines.read_text(encoding="utf-8"))


def marks(base=HERE):
    """One hash of the key, the grader and the pass marks."""
    return sha("".join((HERE if name.endswith(".py") else base).joinpath(name).read_text(encoding="utf-8") for name in MARKS))


def second_trial_wanted(rows, base=HERE):
    """The second trial's reads still owed on the marked prompt as it is now, or Refused at a third prompt."""
    now = sha(message("marked", base, "trial-2"))
    made = {(r["model"], r["input"]) for r in rows if r["kind"] == "read"}
    owed = [(m, "marked", 0) for m in g.MODELS if (m, now) not in made]
    if owed and len({i for _, i in made} - {now}) >= 2:
        raise Refused("the prompt already changed once after the second trial. A second miss goes to a person.")
    return owed


def passed(base=HERE):
    """True when the last line of the verdict file on this prompt and this trial file says PASS and is filled in:
    `<hash> PASS, read by <who> on <year-month-day>: <what they saw>`, with a name, a date and at least 5 words, and
    none of the blanks left. main() refuses the file while it isn't committed."""
    now, path = sha(message("marked", base, "trial-2")), base / VERDICT
    said = [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.split()[:1] == [now]] if path.exists() else []
    line = re.fullmatch(now + r" PASS, read by (\w[^<>:]*) on (\d{4}-\d\d-\d\d): ([^<>]+)", said[-1]) if said else None
    return bool(line) and len(re.findall(r"\w+", line.group(3))) >= 5


def trial_wanted(rows):
    made = {(r["model"], r["way"]) for r in rows if r["kind"] == "read"}
    return [(m, way, 0) for way in TRIAL_WAYS for m in g.MODELS if (m, way) not in made]


def wanted(stage, rows, base=HERE):
    """The reads the stage still owes, as (model, way, n), or Refused."""
    made = {(r["model"], r["way"], r["n"]) for r in rows if r["kind"] == "read"}
    for earlier in STAGES[:STAGES.index(stage)]:
        if any((m, earlier, n) not in made for m in g.MODELS for n in range(g.READS)):
            raise Refused("the %s reads come before the %s ones, and they are not whole." % (earlier, stage))
    return [(m, stage, n) for n in range(g.READS) for m in g.MODELS if (m, stage, n) not in made]


class Budget:
    """Money spent and money set aside for the calls in the air. take() waits for room, and is False when none will come."""

    def __init__(self, cap, spent):
        self.cap, self.spent, self.held, self.room = cap, spent, 0.0, threading.Condition()

    def take(self, most):
        with self.room:
            while self.spent + self.held + most > self.cap:
                if not self.held:
                    return False
                self.room.wait()
            self.held += most
            return True

    def settle(self, most, cost):
        with self.room:
            self.held = max(0.0, self.held - most)
            self.spent += cost
            self.room.notify_all()


def gemini(project, location="global"):
    """call(model id, message), the way gateway/gemini.py calls Gemini: no SDK retries."""
    from google import genai
    from google.genai import types
    client = genai.Client(vertexai=True, project=project, location=location,
                          http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))

    def call(model, text):
        r = client.models.generate_content(model=model, contents=text, config=types.GenerateContentConfig(
            max_output_tokens=MAX_OUTPUT_TOKENS, thinking_config=types.ThinkingConfig(thinking_level=THINKING),
            http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000)))
        u = r.usage_metadata
        finish = r.candidates[0].finish_reason if r.candidates else None
        return {"text": r.text or "", "finish_reason": getattr(finish, "value", finish), "model_version": r.model_version,
                "input_tokens": u.prompt_token_count or 0, "thinking_tokens": u.thoughts_token_count or 0,
                "answer_tokens": u.candidates_token_count or 0}
    return call


def kind_of_failure(exc):
    """"timeout" (Google may bill it), "busy" (try again) or "stop" (a sign-in, a wrong name: every read would fail)."""
    code, name = getattr(exc, "code", None), type(exc).__name__.lower()
    if code in (499, 504) or "timeout" in name:
        return "timeout"
    if code in (408, 429, 500, 502, 503) or "connect" in name or "protocol" in name:
        return "busy"
    return "stop"


def run(reads, call, table, out, budget, workers=6, sleep=time.sleep, commit=None, base=HERE, trial=None):
    """Make the reads. Returns how many were made, and why it stopped if it did. Rows are written as they land."""
    lock, halt, made, why = threading.Lock(), threading.Event(), [], []

    def write(row):
        with lock, open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def one(read):
        m, way, n = read
        model, price_in, price_out = table[m]
        text = message(way, base, trial)
        most = len(text) / CHARS_PER_TOKEN * price_in / 1e6 + MAX_OUTPUT_TOKENS * price_out / 1e6
        row = {"model": m, "way": way, "n": n, "input": sha(text), "marks": marks(base), "model_id": model, "commit": commit}
        for wait in (*WAITS_S, None):
            if halt.is_set():
                return
            if not budget.take(most):
                why.append("the next call could take the spend past the cap of $%.2f" % budget.cap)
                halt.set()
                return
            t0, cost = time.time(), most    # what the call counts at until its answer says otherwise
            try:
                row["time"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
                answer = call(model, text)
                cost = (answer["input_tokens"] * price_in + (answer["thinking_tokens"] + answer["answer_tokens"]) * price_out) / 1e6
                whole = answer["text"].strip() and str(answer["finish_reason"]).upper().endswith("STOP")
                write({"kind": "read" if whole else "failed", **row, **answer, "cost_usd": round(cost, 6), "ms": round((time.time() - t0) * 1000),
                       **({} if whole else {"error": "the answer did not end on STOP: %s" % (answer["finish_reason"] if answer["text"].strip() else "empty")})})
                if whole:
                    made.append(read)
                else:                   # cut off or empty: asking again at full price would likely cut it again
                    why.append("an answer of %s did not end on STOP (%s): raise MAX_OUTPUT_TOKENS or shorten the answer, by hand" % (m, answer["finish_reason"]))
                    halt.set()
                return
            except Exception as exc:
                failure = kind_of_failure(exc)
                cost = most if failure == "timeout" else 0.0
                write({"kind": "failed", **row, "error": ("%s %s" % (type(exc).__name__, getattr(exc, "code", "") or "")).strip(), "cost_usd": round(cost, 6)})
                if failure == "stop":
                    why.append("%s: %s" % (type(exc).__name__, str(exc)[:200]))
                    halt.set()
                    return
            finally:
                budget.settle(most, cost)
            if wait is not None:
                sleep(wait)

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        for done in concurrent.futures.as_completed([pool.submit(one, r) for r in reads]):
            done.result()
    return len(made), sorted(set(why))


def uncommitted():
    return subprocess.run(["git", "-C", str(HERE.parent), "status", "--porcelain", "--", "field-test", ":!field-test/reads"],
                          capture_output=True, text=True, check=True).stdout.strip()


def main(argv=None, call=None, clean=uncommitted, sleep=time.sleep, base=HERE):
    p = argparse.ArgumentParser(description="Make the field test's reads, in the order pass-marks.txt fixes.")
    p.add_argument("--stage", required=True, choices=("trial", "trial-2") + STAGES)
    p.add_argument("--cap", required=True, type=float, help="dollars: over a trial's own reads for a trial, over every read of the real file together otherwise")
    p.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--reads", default=str(base / "reads"), help="the folder the answers go to")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    trial = a.stage if a.stage in TRIAL_LINES else None
    out = Path(a.reads) / ((trial or "reads") + ".jsonl")
    rows, table = g.load_rows(out), models()
    try:
        dirty = clean()
        if dirty and not a.dry_run:
            raise Refused("commit these first, so the record shows they came before the reads:\n" + dirty)
        if trial == "trial-2":
            reads = second_trial_wanted(rows, base)
            rows = [r for r in rows if r["input"] == sha(message("marked", base, trial))]     # an earlier prompt's reads had their own cap
        elif trial:
            reads = trial_wanted(rows)
        else:
            if trial_wanted(g.load_rows(Path(a.reads) / "trial.jsonl")):
                raise Refused("the trial comes before any read of the real file, and it is not whole: --stage trial.")
            if second_trial_wanted(g.load_rows(Path(a.reads) / "trial-2.jsonl"), base):
                raise Refused("the second trial comes before any read of the real file, and it is not whole on this prompt: --stage trial-2.")
            if not passed(base):
                raise Refused("no filled-in line of %s says a reader passed the second trial on this prompt. The reader writes and commits:\n"
                              "%s PASS, read by <who> on <year-month-day>: <what they saw, 5 words or more>" % (VERDICT, sha(message("marked", base, "trial-2"))))
            for r in rows:
                if r["kind"] == "read" and r["input"] != sha(message(r["way"], base)):
                    raise Refused("the way of asking or the file of lines changed after a %s read used it." % r["way"])
                if r["kind"] == "read" and r.get("marks") != marks(base):
                    raise Refused("the key, the grader or the pass marks changed after a %s read was made." % r["way"])
            reads = wanted(a.stage, rows, base)
    except Refused as no:
        print("REFUSED: %s" % no)
        return 2
    spent = sum(r["cost_usd"] for r in rows)
    print("%s: %d reads to make; $%.2f spent so far, cap $%.2f" % (a.stage, len(reads), spent, a.cap))
    if a.dry_run or not reads:
        return 0
    if call is None:
        if not a.project:
            print("REFUSED: name the project: --project YOUR_PROJECT_ID")
            return 2
        call = gemini(a.project)
    out.parent.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "-C", str(HERE.parent), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    budget = Budget(a.cap, spent)
    made, why = run(reads, call, table, out, budget, a.workers, sleep, commit, base, trial)
    print("%d of %d reads made; $%.2f spent in all" % (made, len(reads), budget.spent))
    for line in why:
        print("STOPPED: %s" % line)
    if made < len(reads):
        print("Run the same command again to make the reads that are missing." if not any("STOP" in x for x in why) else "Nothing is asked again until that is changed by hand.")
        return 1
    rows = g.load_rows(out)
    if trial:
        if trial == "trial-2":
            rows = [r for r in rows if r["input"] == sha(message("marked", base, trial))]
        rows = [r for r in rows if r["kind"] == "read"]
        key = g.load_key(base / "trial" / "key.jsonl")
        for r in rows:
            if r["kind"] == "read":
                print("%s, asked %s: ended on %s; %d tokens in, %d thinking, %d answer; $%.4f" % (
                    r["model"], r["way"], r["finish_reason"], r["input_tokens"], r["thinking_tokens"], r["answer_tokens"], r["cost_usd"]))
        print(g.show(g.grade(rows, key), key, ways=("marked",) if trial == "trial-2" else g.WAYS, reads=1))
        if trial == "trial-2":
            print(g.show_invented(rows, g.load_invented(base / "trial" / "key-2.jsonl")))
            print("The second trial is in no count. Read every row by hand, then write the verdict as one line of %s and commit it:\n"
                  "%s PASS or FAIL, read by <who> on <year-month-day>: <what they saw, 5 words or more>" % (VERDICT, sha(message("marked", base, trial))))
            return 0
        print("The trial is in no count. Read 10 rows of each answer by hand beside these grades before any read of the real file.")
        return 0
    key = g.load_key(base / "key.jsonl")
    print(g.show(g.grade(rows, key), key))
    print("A fresh reader reads by hand every row of count 1 and every row that holds a reason, before a number of either is printed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
