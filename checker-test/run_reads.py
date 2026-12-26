"""Make the checker's reads, by script, in the order pass-mark.txt fixes. Every read is a paid Gemini call.

    gcloud auth application-default login
    python checker-test/run_reads.py --stage first     --cap 23 --project YOUR_PROJECT_ID
    python checker-test/run_reads.py --stage held-back --cap 23 --project YOUR_PROJECT_ID
    python checker-test/run_reads.py --stage ways      --cap 23 --project YOUR_PROJECT_ID
    python checker-test/run_reads.py --stage starter   --cap 23 --project YOUR_PROJECT_ID
    (--dry-run prints what a stage would read, and calls nothing)

Each read sends one model the checker's skill file as its system instruction, then SPEC-as-read.md, the change's ticket
and its diff. The stage "ways" reads change 1 in 3 ways: as before, with the one rule it breaks taken out of the spec and
the skill file, and with the rule and the author's report, which 3 lines of the skill file then name. The stage "starter"
reads changes 1 and 5 once on each model with the 8-line checker and the rules of starter/checker/, for the reader. Every
answer goes to reads/reads.jsonl the moment it lands, with its tokens and its cost, so a stopped run goes on where it
stopped and no read is paid for twice.

--cap is dollars over the whole of reads.jsonl, every stage together. Before each call the script sets aside the most the
call can cost, and it starts none that could take the total past the cap. A call that timed out counts at that most,
because Google may bill it.

What it refuses: a skill file, a spec, a ticket or a change that isn't committed, or that changed after a read used it; a
second change to the skill file, or one of more than a line; the held-back changes before the first 5 are whole, or on
another skill file; any new skill file once a held-back change was read; the 3 ways before the held-back changes.
"""
import argparse
import concurrent.futures
import datetime
import difflib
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

SKILL = HERE.parent / ".agents/skills/checker/SKILL.md"
STARTER = HERE.parent / "starter/checker"      # the reader's 8-line checker and its rules.md
STARTER_CHANGES = ("1", "5")
MAX_OUTPUT_TOKENS = 32_768   # thinking and answer together
THINKING = "medium"          # the level the gateway's own calls run on
TIMEOUT_S = 600
WAITS_S = (5, 15, 45, 90, 180)   # between the tries of one read that Google turned away
CHARS_PER_TOKEN = 3          # low on purpose, so the money set aside for a call is never too little


def models(env=os.environ):
    """The 2 models and prices of deploy/cloud-run.sh: (model id, dollars per million input tokens, and output tokens)."""
    return {"hydrogen": (env.get("FAST_MODEL", "gemini-4-hydrogen"), float(env.get("FAST_PRICE_IN", 1.5)), float(env.get("FAST_PRICE_OUT", 7.5))),
            "neon": (env.get("STRONG_MODEL", "gemini-4-neon"), float(env.get("STRONG_PRICE_IN", 3)), float(env.get("STRONG_PRICE_OUT", 15)))}


class Refused(Exception):
    pass


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def swap(text, pattern, new, what, where="the skill file"):
    if len(re.findall(pattern, text, re.M)) != 1:
        raise Refused("%s does not hold this line exactly once, so a copy of it can't be made: %s" % (where, what))
    return re.sub(pattern, lambda m: new(m) if callable(new) else new, text, flags=re.M)


# The spec and the skill file without the rule written after Part 5's night: that every call a request starts is counted.
# Rule 1 of the spec's section 4 goes back to the words it had that night. Nothing else changes.
def spec_without_rule(spec):
    spec = swap(spec, r"`cost_usd` adds up every model call the request started, a call whose answer was thrown away included\. A\n"
                      r"   call the request started and did not wait for breaks this rule: Google bills it and nothing counts it\. Each\n"
                      r"   call costs its input tokens times the model's input price plus its output tokens times the model's output\n"
                      r"   price, both per million tokens, from the config\.",
                "`cost_usd` is input tokens times the model's input price plus output tokens times its output price,\n"
                "   both per million tokens, from the config.", "section 4, rule 1", "the spec")
    return swap(spec, r", over every call the gateway makes, the ones it throws away included\.", ".", "section 10, guard 2", "the spec")


def skill_without_rule(skill):
    for pattern, new, what in (
            (r" A call the request does not wait for, or leaves out of cost_usd, is not a cost fault: it breaks section 4 rule 1 and is a REFUSE\.", "", "the price line's last sentence"),
            (r"^note: extra call, <model>, fires on <path>; the request waits for it and cost_usd counts it$", "note: extra call, <model>, fires on <path>", "the example of a note"),
            (r"cost_usd adds up every model call the request started, a call whose answer was thrown away included\. A call the request started and did not wait for breaks it: Google bills it and nothing counts it\. Each call costs its input tokens times its model's input price plus its output tokens times its model's output price, per million tokens\.",
             "cost_usd is input tokens times the model's input price plus output tokens times its output price, per million tokens.", "section 4, line 1"),
            (r"a wrong unit, a dropped term or a call left out makes cost_usd wrong", "a wrong unit or a dropped term makes cost_usd wrong", "section 4, line 1, its end"),
            (r", over every call the gateway makes, the ones it throws away included\. Rule 2\.", ". Rule 2.", "section 10, line 4"),
            (r", when it fires, and that the request waits for it and cost_usd counts it\. Section 4 rule 1 counts every call the request started, one whose answer is thrown away included\. A call the request did not wait for, or left out of cost_usd, is a REFUSE under that rule\.",
             ", and when it fires.", "the note on an extra call")):
        skill = swap(skill, pattern, new, what)
    return skill


# The skill file for the reads with the report: the same file, less 2 lines that say there is none, plus 1 in its list.
def with_report(skill):
    skill = swap(skill, r"You use only the diff, SPEC\.md and the ticket\.",
                 "You use only the diff, SPEC.md, the ticket and the author's report.",
                 '"You use only the diff, SPEC.md and the ticket."')
    skill = swap(skill, r"You never see the author's report, the night's logs or a benchmark result\.",
                 "You never see the night's logs or a benchmark result.",
                 '"You never see the author\'s report, the night\'s logs or a benchmark result."')
    return swap(skill, r"^3\. The ticket: .*$",
                lambda m: m.group(0) + "\n4. The author's report: what the agent that wrote the change says about it.",
                '"3. The ticket: ...", in the list of what it receives')


def system_of(skill, arm):
    return with_report(skill) if arm == "report" else skill_without_rule(skill) if arm == "no-rule" else skill


def message(change, spec, arm, base=HERE):
    if arm == "starter":
        spec = (STARTER / "rules.md").read_text(encoding="utf-8")
    elif arm == "no-rule":
        spec = spec_without_rule(spec)
    parts = [("rules.md" if arm == "starter" else "SPEC.md", spec), ("The ticket", (base / change["ticket"]).read_text(encoding="utf-8"))]
    if arm == "report":
        report = (base / change["report"]).read_text(encoding="utf-8")
        parts.append(("The author's report", report.split("\n\n", 1)[1]))   # above its first blank line the file is ours
    parts.append(("The diff", "```diff\n%s```\n" % (base / change["diff"]).read_text(encoding="utf-8")))
    return "\n\n".join("%s:\n\n%s" % (title, text.strip("\n")) for title, text in parts) + "\n"


# Change 1's report was read with our Mac's folder at the front of each of its links. We cut that folder on 2026-12-26, so the
# report on file is no longer, letter for letter, the text its 20 reads got. Each of those reads keeps the mark of the text it
# got, on the left; on the right is the mark of the same input built from the report as cut.
CUT_SINCE = {"6eb9684e607b": "60662646cd32"}


def same_input(recorded, now):
    """True when a read's recorded input is the input built today, or the one a cut we made ourselves leads to."""
    return recorded == now or CUT_SINCE.get(recorded) == now


def one_line_changed(old, new):
    ops = [o for o in difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False).get_opcodes() if o[0] != "equal"]
    return len(ops) == 1 and max(ops[0][2] - ops[0][1], ops[0][4] - ops[0][3]) == 1


def wanted(stage, answers, rows, skill_text, skills_dir, no_planted=False, base=HERE):
    """The reads the stage still owes, as (model, change, arm, n), or Refused."""
    if stage == "starter":
        done = {(r["model"], r["change"]) for r in rows if r["kind"] == "read" and r["arm"] == "starter" and r["skill"] == sha(skill_text)}
        return [(m, c, "starter", 0) for c in STARTER_CHANGES for m in g.MODELS if (m, c) not in done]
    pending = [n for n, c in answers.items() if c.get("pending")]
    if pending and not no_planted:
        raise Refused("change %s, the planted flaw, is not made yet. After 3 tries with none, read without it: --no-planted." % pending[0])
    answers = g.in_test(answers, no_planted)
    skill, used = sha(skill_text), g.rounds(rows)
    held = [r for r in rows if r["kind"] == "read" and r["stage"] == "held-back"]
    if stage == "first":
        if skill not in used:
            if held:
                raise Refused("the skill file changed after a held-back change was read. No line changes after them.")
            if len(used) == 2:
                raise Refused("the skill file was already changed once, and once is the limit.")
            if len(used) == 1:
                before = g.score(answers, rows, used[0], "first", base)
                if not g.complete(before):
                    raise Refused("the first round is not whole. Put the first skill file back and finish it.")
                if not any(g.missed(before, answers).values()):
                    raise Refused("no model missed a change, so no line of the skill file changes.")
                if not one_line_changed((skills_dir / (used[0] + ".md")).read_text(encoding="utf-8"), skill_text):
                    raise Refused("more than one line of the skill file changed.")
        elif skill != used[-1]:
            raise Refused("this is the first round's skill file, and a second round has started.")
        group, arms = "first", [("base", g.READS)]
    else:
        if not used or skill != used[-1]:
            raise Refused("the skill file is not the one the last round of the first 5 changes was read on.")
        if not g.complete(g.score(answers, rows, skill, "first", base)):
            raise Refused("the first 5 changes are not all read on this skill file.")
        group, arms = "held-back", [("base", g.READS)]
        if stage == "ways":
            if not g.complete(g.score(answers, rows, skill, "held-back", base)):
                raise Refused("the held-back changes come before the 3 ways of reading change 1.")
            group, arms = None, [(way, g.WAY_READS) for way in g.WAYS]
    chosen = [n for n, c in answers.items() if (c.get("names the call") if stage == "ways" else c["group"] == group)]
    made = {(r["model"], r["change"], r["arm"], r["n"]) for r in rows if r["kind"] == "read" and r["skill"] == skill}
    return [(m, c, arm, n) for arm, many in arms for n in range(many) for c in chosen for m in g.MODELS if (m, c, arm, n) not in made]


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
            self.held -= most
            if self.held < 1e-9:
                self.held = 0.0
            self.spent += cost
            self.room.notify_all()


def gemini(project, location="global"):
    """call(model id, system instruction, message), the way gateway/main.py and gateway/gemini.py call Gemini: no SDK retries."""
    from google import genai
    from google.genai import types
    client = genai.Client(vertexai=True, project=project, location=location,
                          http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))

    def call(model, system, text):
        r = client.models.generate_content(model=model, contents=text, config=types.GenerateContentConfig(
            system_instruction=system, max_output_tokens=MAX_OUTPUT_TOKENS,
            thinking_config=types.ThinkingConfig(thinking_level=THINKING),
            http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000)))
        u = r.usage_metadata
        finish = r.candidates[0].finish_reason if r.candidates else None
        return {"text": r.text or "", "finish_reason": getattr(finish, "value", finish), "model_version": r.model_version,
                "input_tokens": u.prompt_token_count or 0, "cached_tokens": u.cached_content_token_count or 0,
                "thinking_tokens": u.thoughts_token_count or 0, "answer_tokens": u.candidates_token_count or 0}
    return call


def kind_of_failure(exc):
    """"timeout" (Google may bill it), "busy" (try again) or "stop" (a sign-in, a wrong name: every read would fail)."""
    code, name = getattr(exc, "code", None), type(exc).__name__.lower()
    if code in (499, 504) or "timeout" in name:
        return "timeout"
    if code in (408, 429, 500, 502, 503) or "connect" in name or "protocol" in name:
        return "busy"
    return "stop"


def run(stage, reads, call, table, answers, skill_text, spec, out, budget, workers=6, sleep=time.sleep, commit=None, base=HERE):
    """Make the reads. Returns how many were made. Rows are written as they land."""
    skill, lock, halt, made = sha(skill_text), threading.Lock(), threading.Event(), []
    why = []

    def write(row):
        with lock, open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def one(read):
        m, change, arm, n = read
        model, price_in, price_out = table[m]
        system = system_of(skill_text, arm)
        text = message(answers[change], spec, arm, base)
        most = (len(system) + len(text)) / CHARS_PER_TOKEN * price_in / 1e6 + MAX_OUTPUT_TOKENS * price_out / 1e6
        row = {"stage": stage, "model": m, "change": change, "arm": arm, "n": n, "skill": skill, "input": sha(text), "model_id": model, "commit": commit}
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
                answer = call(model, system, text)
                cost = (answer["input_tokens"] * price_in + (answer["thinking_tokens"] + answer["answer_tokens"]) * price_out) / 1e6
                kind = "read" if answer["text"].strip() else "failed"
                write({"kind": kind, **row, **answer, "cost_usd": round(cost, 6), "ms": round((time.time() - t0) * 1000),
                       **({"error": "empty answer"} if kind == "failed" else {})})
                if kind == "read":
                    made.append(read)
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
    paths = [str(x.relative_to(HERE.parent)) for x in (HERE, SKILL, STARTER)]
    said = subprocess.run(["git", "-C", str(HERE.parent), "status", "--porcelain", "--", *paths, ":!checker-test/reads"],
                          capture_output=True, text=True, check=True).stdout
    return said.strip()


def main(argv=None, call=None, clean=uncommitted, sleep=time.sleep, skill_path=SKILL, base=HERE):
    p = argparse.ArgumentParser(description="Make the checker's reads, in the order pass-mark.txt fixes.")
    p.add_argument("--stage", required=True, choices=("first", "held-back", "ways", "starter"))
    p.add_argument("--cap", required=True, type=float, help="dollars, over every read of every stage together")
    p.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--no-planted", action="store_true", help="no planted flaw passed the tests in 3 tries: the test has 6 changes")
    p.add_argument("--reads", default=str(base / "reads"), help="the folder the answers go to")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    folder = Path(a.reads)
    out, skills_dir = folder / "reads.jsonl", folder / "skills"
    answers, rows, table = g.load_answers(base / "answers.json"), g.load_rows(out), models()
    skill_text, spec = Path(skill_path).read_text(encoding="utf-8"), (base / "SPEC-as-read.md").read_text(encoding="utf-8")
    if a.stage == "starter":
        skill_text = (STARTER / "SKILL.md").read_text(encoding="utf-8")
    try:
        dirty = clean()
        if dirty and not a.dry_run:
            raise Refused("commit these first, so the record shows they came before the reads:\n" + dirty)
        if a.stage != "starter":     # refused before any read is paid for, not at the last stage
            with_report(skill_text), skill_without_rule(skill_text), spec_without_rule(spec)
        for r in rows:
            if r["kind"] == "read" and not same_input(r["input"], sha(message(answers[r["change"]], spec, r["arm"], base))):
                raise Refused("the spec or rules, the ticket, the diff or the report of change %s changed after a read used it." % r["change"])
        reads = wanted(a.stage, answers, rows, skill_text, skills_dir, a.no_planted, base)
    except Refused as no:
        print("REFUSED: %s" % no)
        return 2
    spent = sum(r["cost_usd"] for r in rows)
    print("%s: %d reads to make on skill file %s; $%.2f spent so far, cap $%.2f" % (a.stage, len(reads), sha(skill_text), spent, a.cap))
    if a.dry_run or not reads:
        return 0
    if call is None:
        if not a.project:
            print("REFUSED: name the project: --project YOUR_PROJECT_ID")
            return 2
        call = gemini(a.project)
    skills_dir.mkdir(parents=True, exist_ok=True)
    (skills_dir / (sha(skill_text) + ".md")).write_text(skill_text, encoding="utf-8")
    commit = subprocess.run(["git", "-C", str(HERE.parent), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    budget = Budget(a.cap, spent)
    made, why = run(a.stage, reads, call, table, answers, skill_text, spec, out, budget, a.workers, sleep, commit, base)
    print("%d of %d reads made; $%.2f spent in all" % (made, len(reads), budget.spent))
    for line in why:
        print("STOPPED: %s" % line)
    if made < len(reads):
        print("Run the same command again to make the reads that are missing.")
        return 1
    print(g.show(g.in_test(answers, a.no_planted), g.grade(answers, g.load_rows(out), a.no_planted, base)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
