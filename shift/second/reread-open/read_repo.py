"""Read the second shift's change from its plain diff, with the repo's files open to the checker. Every turn is a paid Gemini call.

    python shift/second/reread-open/build_tree.py shift/second/reread-open/tree
    python shift/second/reread-open/read_repo.py --cap 8 --project YOUR_PROJECT_ID        (--dry-run calls nothing)

The system instruction is skill.txt and the first message is the one read_again.py sends for the plain diff. The model may then call list_files,
read_file and search on tree/, for 20 turns at most, and after them it is asked for its answer. Model names, prices, the thinking level, the output
cap, the waits and the budget come from checker-test/run_reads.py. Its gemini() takes no tools and one message, so the client is made here, with the
same settings.

reads.jsonl gets one row when a read ends: "read", "failed" or "stopped". turns.jsonl gets a line before and after every call, so the money of a
read that never ended counts too: a call with no second line counts at the most it could cost. A second run makes the reads that are missing.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import sys
import threading
import time
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "checker-test"))
import run_reads as rr  # noqa: E402
from google.genai import types  # noqa: E402

READS, WORKERS, MAX_TOOL_TURNS = 10, 4, 20
MOST_CHARS, MOST_HITS, LINE_CHARS = 60_000, 100, 300      # what one tool answer may hold
PLAIN_INPUT = "128a79639ac8"                              # the input of the 19 reads, as reread/reads.jsonl records it
GUESS = {"hydrogen": 0.30, "neon": 0.70}                  # dollars a whole read may take, until finished reads say
ASK_NOW = "You have used all your tool turns. Write your answer now, in the answer format."


class Tools:
    """list_files, read_file and search, read-only, on one folder. run() gives (what the model gets, what the row keeps)."""

    def __init__(self, root):
        self.root = Path(root).resolve()

    def _path(self, path):
        p = (self.root / str(path or ".")).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError("outside the repo: give a path from the repo's root")
        return p

    def _text(self, p):
        data = p.read_bytes()
        if b"\0" in data:
            raise ValueError("not a text file")
        return data.decode("utf-8", errors="replace").splitlines()

    def list_files(self, dir="."):
        p = self._path(dir)
        if not p.is_dir():
            raise ValueError("no such folder")
        return "\n".join(x.name + ("/" if x.is_dir() else "") for x in sorted(p.iterdir())), {}

    def read_file(self, path, first_line=None, last_line=None):
        p = self._path(path)
        if not p.is_file():
            raise ValueError("no such file")
        lines = self._text(p)
        first, last = max(1, int(first_line or 1)), min(len(lines), int(last_line or len(lines)))
        if first > last:
            raise ValueError("the file has %d lines" % len(lines))
        out, size, end = [], 0, first - 1
        for n in range(first, last + 1):
            line = "%d\t%s" % (n, lines[n - 1])
            if size + len(line) > MOST_CHARS:
                out.append("(cut here: the answer is full. The file has %d lines.)" % len(lines))
                break
            out.append(line)
            size, end = size + len(line) + 1, n
        return "\n".join(out), {"file": p.relative_to(self.root).as_posix(), "shown": [first, end]}

    def search(self, text):
        if not str(text or "").strip():
            raise ValueError("give a text to search for")
        want, hits = str(text).lower(), []
        for p in sorted(x for x in self.root.rglob("*") if x.is_file()):
            try:
                lines = self._text(self._path(p.relative_to(self.root)))
            except ValueError:
                continue
            hits += ["%s:%d: %s" % (p.relative_to(self.root).as_posix(), n, l.strip()[:LINE_CHARS]) for n, l in enumerate(lines, 1) if want in l.lower()]
        more = ["(%d more)" % (len(hits) - MOST_HITS)] if len(hits) > MOST_HITS else []
        return "\n".join(hits[:MOST_HITS] + more) or "no match", {"hits": len(hits)}

    def run(self, name, args):
        try:
            if name not in ("list_files", "read_file", "search"):
                raise ValueError("no such tool")
            said, kept = getattr(self, name)(**(args or {}))
            return {"output": said}, kept
        except (ValueError, TypeError, OSError) as exc:
            why = str(exc) if isinstance(exc, ValueError) else type(exc).__name__ if isinstance(exc, OSError) else "wrong arguments"
            return {"error": why}, {"error": why}


def declarations():
    def tool(name, what, required, **params):
        return {"name": name, "description": what, "parameters": {"type": "OBJECT", "required": required, "properties": {
            k: {"type": t, "description": d} for k, (t, d) in params.items()}}}
    return [
        tool("list_files", "List the files and folders in one folder of the repo.", ["dir"], dir=("STRING", "The folder, from the repo's root. . is the root.")),
        tool("read_file", "Read a text file of the repo, with its line numbers.", ["path"], path=("STRING", "The file, from the repo's root."),
             first_line=("INTEGER", "The first line to read. Leave it out to start at line 1."), last_line=("INTEGER", "The last line to read. Leave it out to read to the end.")),
        tool("search", "Find every line of the repo's files that holds a text, upper and lower case alike.", ["text"], text=("STRING", "The text, not a pattern."))]


def config(system, last):
    """The settings of run_reads.gemini(), plus the tools. On the last turn the model may call none."""
    return types.GenerateContentConfig(
        system_instruction=system, max_output_tokens=rr.MAX_OUTPUT_TOKENS, thinking_config=types.ThinkingConfig(thinking_level=rr.THINKING),
        http_options=types.HttpOptions(timeout=rr.TIMEOUT_S * 1000), tools=[types.Tool(function_declarations=declarations())],
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="NONE" if last else "AUTO")),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))


def client_for(project):
    from google import genai
    return genai.Client(vertexai=True, project=project, location="global",
                        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))


def sha_tree(root):
    h = hashlib.sha256()
    for p in sorted(x for x in Path(root).rglob("*") if x.is_file()):
        data = p.read_bytes()
        h.update(("%s\0%d\0" % (p.relative_to(root).as_posix(), len(data))).encode() + data)
    return h.hexdigest()[:12]


def rows_of(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def money(turns):
    """The dollars of turns.jsonl. A call with no second line counts at its most."""
    cost = {}
    for t in turns:
        cost[t["call"]] = t["cost_usd"] if "cost_usd" in t else t["most"]
    return sum(cost.values())


class Stop(Exception):
    def __init__(self, why, kind="failed", halt=False):
        super().__init__(why)
        self.kind, self.halt = kind, halt


class Gate:
    """Starts a read only when the cap has room for it and for the reads in the air, so the cap cuts few reads short."""

    def __init__(self, budget, finished):
        self.budget, self.cost, self.air, self.room = budget, {m: [r["cost_usd"] for r in finished if r["model"] == m] for m in GUESS}, [], threading.Condition()

    def takes(self, m):
        return sum(self.cost[m]) / len(self.cost[m]) if self.cost[m] else GUESS[m]

    def enter(self, m):
        with self.room:
            while self.budget.spent + sum(map(self.takes, self.air)) + self.takes(m) > self.budget.cap:
                if not self.air:
                    return False
                self.room.wait()
            self.air.append(m)
            return True

    def leave(self, m, cost, whole):
        with self.room:
            self.air.remove(m)
            if whole:
                self.cost[m].append(cost)
            self.room.notify_all()


class Reader:
    def __init__(self, client, table, system, text, marks, tools, budget, folder, sleep=time.sleep):
        self.client, self.table, self.system, self.text, self.marks = client, table, system, text, marks
        self.tools, self.budget, self.folder, self.sleep = tools, budget, Path(folder), sleep
        self.lock, self.halt = threading.Lock(), threading.Event()

    def write(self, name, row):
        with self.lock, (self.folder / name).open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def turn(self, read, turn, contents, tokens, last, total):
        """One answer of the model, tried again when Google turns it away or it comes back empty. Returns its content, calls, text and end."""
        model, price_in, price_out = self.table[read["model"]]
        most = (tokens * price_in + rr.MAX_OUTPUT_TOKENS * price_out) / 1e6
        for wait in (*rr.WAITS_S, None):
            if self.halt.is_set():
                raise Stop("another read stopped the run", "stopped")
            if not self.budget.take(most):
                raise Stop("the next call could take the spend past the cap", "stopped")
            call, t0, cost, came = uuid.uuid4().hex, time.monotonic(), most, False
            self.write("turns.jsonl", {**read, **self.marks, "call": call, "turn": turn, "most": round(most, 6)})
            end = {"call": call}
            try:
                r = self.client.models.generate_content(model=model, contents=contents, config=config(self.system, last))
                came = True
                u, c = r.usage_metadata, r.candidates[0] if r.candidates else None
                used = {"input_tokens": (u.prompt_token_count or 0) + (u.tool_use_prompt_token_count or 0), "cached_tokens": u.cached_content_token_count or 0,
                        "thinking_tokens": u.thoughts_token_count or 0, "answer_tokens": u.candidates_token_count or 0}
                cost = (used["input_tokens"] * price_in + (used["thinking_tokens"] + used["answer_tokens"]) * price_out) / 1e6
                for k, v in used.items():
                    total[k] += v
                content = c.content if c else None
                parts = (content.parts if content else None) or []
                calls = [p.function_call for p in parts if p.function_call]
                text = "".join(p.text for p in parts if p.text and not p.thought)
                finish = getattr(c.finish_reason, "value", c.finish_reason) if c else None
                end.update(used, finish_reason=finish, text=text, calls=[{"tool": x.name, "args": x.args} for x in calls])
                if (calls and not last) or (text.strip() and not calls):
                    return content, calls, text, finish, r.model_version, used
                end["error"] = why = "empty answer, %s" % finish
            except Exception as exc:
                failure = rr.kind_of_failure(exc)
                if not came and failure != "timeout":      # turned away, so not billed
                    cost = 0.0
                end["error"] = why = ("%s %s" % (type(exc).__name__, getattr(exc, "code", "") or "")).strip()
                if failure == "stop":
                    self.halt.set()
                    raise Stop("%s: %s" % (why, str(exc)[:200]), "failed", True) from exc
            finally:
                self.budget.settle(most, cost)
                total["cost_usd"] += cost
                self.write("turns.jsonl", {**end, "cost_usd": round(cost, 6), "ms": round((time.monotonic() - t0) * 1000)})
            if wait is not None:
                self.sleep(wait)
        raise Stop("%s, 6 tries" % why)

    def read(self, m, n):
        """One whole read. Returns its row, which is on file by then."""
        t0, read = time.monotonic(), {"model": m, "n": n}
        total = dict.fromkeys(("input_tokens", "cached_tokens", "thinking_tokens", "answer_tokens"), 0) | {"cost_usd": 0.0}
        row = {"kind": "read", **read, **self.marks, "model_id": self.table[m][0], "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "text": "", "tool_turns": 0, "calls": []}
        contents = [types.Content(role="user", parts=[types.Part(text=self.text)])]
        tokens = (len(self.system) + len(self.text) + len(json.dumps(declarations()))) / rr.CHARS_PER_TOKEN
        try:
            for turn in range(MAX_TOOL_TURNS + 1):
                content, calls, text, finish, version, used = self.turn(read, turn, contents, tokens, turn == MAX_TOOL_TURNS, total)
                if not calls:
                    row.update(text=text, finish_reason=finish, model_version=version)
                    break
                row["tool_turns"] = turn + 1
                contents.append(content)      # as it came: its parts carry the thought signatures the API wants back
                parts = []
                for x in calls:
                    said, kept = self.tools.run(x.name, x.args)
                    row["calls"].append({"turn": turn, "tool": x.name, "args": x.args, **kept})
                    parts.append(types.Part(function_response=types.FunctionResponse(id=x.id, name=x.name, response=said)))
                if turn + 1 == MAX_TOOL_TURNS:
                    parts.append(types.Part(text=ASK_NOW))
                contents.append(types.Content(role="user", parts=parts))
                new = sum(len(json.dumps(p.function_response.response, ensure_ascii=False)) if p.function_response else len(p.text) for p in parts)
                tokens = used["input_tokens"] + used["thinking_tokens"] + used["answer_tokens"] + new / rr.CHARS_PER_TOKEN
        except Stop as stop:
            row.update(kind=stop.kind, why=str(stop))
        except Exception as exc:              # a fault of this script: the row says so, and the run stops
            self.halt.set()
            row.update(kind="failed", why="%s: %s" % (type(exc).__name__, str(exc)[:200]))
        row.update(total, cost_usd=round(total["cost_usd"], 6), ms=round((time.monotonic() - t0) * 1000))
        self.write("reads.jsonl", row)
        return row


def run(reader, todo, finished, workers=WORKERS):
    gate, why = Gate(reader.budget, finished), []

    def one(read):
        m, n = read
        if reader.halt.is_set():
            return
        if not gate.enter(m):
            why.append("%s %d not started: the cap has no room for a whole read" % read)
            return
        row = {"cost_usd": 0.0, "kind": "failed"}
        try:
            row = reader.read(m, n)
            if row["kind"] != "read":
                why.append("%s %d %s: %s" % (m, n, row["kind"], row["why"]))
        finally:
            gate.leave(m, row["cost_usd"], row["kind"] == "read")

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, todo))
    return why


def inputs(folder=HERE):
    """(skill, first message, hashes). The hashes go in every row, and a changed one refuses the run."""
    skill = (folder / "skill.txt").read_text(encoding="utf-8")
    base = REPO / "shift/second"
    text = rr.message({"ticket": "tickets/2-cheaper-change.txt", "diff": "record/change.diff"},
                      (base / "reread/SPEC-as-read.md").read_text(encoding="utf-8"), "base", base)
    rules = json.dumps([declarations(), ASK_NOW, MAX_TOOL_TURNS, MOST_CHARS, MOST_HITS, LINE_CHARS, rr.THINKING, rr.MAX_OUTPUT_TOKENS])
    return skill, text, {"skill": rr.sha(skill), "tree": sha_tree(folder / "tree"), "input": rr.sha(text), "tools": rr.sha(rules),
                         "pass_mark": rr.sha((folder / "pass-mark.txt").read_text(encoding="utf-8"))}


def estimate(skill, text, table, tool_turns, per_turn=5_000):
    """Dollars for all the reads: the 1st call is as long as the 19 reads' and each tool turn adds per_turn tokens. Thinking and answer as in the 18."""
    first, out = 18_141 + 400, {"hydrogen": 10_300, "neon": 16_500}
    return {m: READS * (sum(first + i * per_turn for i in range(tool_turns + 1)) * table[m][1] + out[m] * table[m][2]) / 1e6 for m in out}


def main(argv=None, client=None, folder=HERE, sleep=time.sleep, workers=WORKERS):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cap", type=float, required=True, help="dollars, over every turn of every read")
    p.add_argument("--project")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    folder = Path(folder)
    if not (folder / "tree").is_dir():
        print("REFUSED: make the folder the checker may open first: build_tree.py %s" % (folder / "tree"))
        return 2
    skill, text, marks = inputs(folder)
    if marks["input"] != PLAIN_INPUT:
        print("REFUSED: the first message is not the one the 19 plain reads got.")
        return 2
    rows, turns = rows_of(folder / "reads.jsonl"), rows_of(folder / "turns.jsonl")
    changed = sorted({k for r in rows + [t for t in turns if "most" in t] for k in marks if r[k] != marks[k]})
    if changed:
        print("REFUSED: changed after a read used it: " + ", ".join(changed))
        return 2
    finished = [r for r in rows if r["kind"] == "read"]
    done, table, spent = {(r["model"], r["n"]) for r in finished}, rr.models(), money(turns)
    todo = [(m, n) for n in range(1, READS + 1) for m in ("hydrogen", "neon") if (m, n) not in done]
    print("%d reads to make, %d at once; $%.2f spent, cap $%.2f\n%s" % (len(todo), workers, spent, a.cap, "  ".join("%s %s" % x for x in marks.items())))
    if a.dry_run:
        for last in (False, True):
            config(skill, last)
        print("models: " + ", ".join("%s $%g in $%g out" % x for x in table.values()) + "; thinking " + rr.THINKING)
        for n in (0, 2, 4, 8, MAX_TOOL_TURNS):
            e = estimate(skill, text, table, n)
            print("estimate at %2d tool turns a read: hydrogen $%.2f + neon $%.2f = $%.2f" % (n, e["hydrogen"], e["neon"], sum(e.values())))
        print("no call was made")
        return 0
    if not todo:
        return 0
    if client is None:
        if not a.project:
            print("REFUSED: name the project: --project YOUR_PROJECT_ID")
            return 2
        client = client_for(a.project)
    reader = Reader(client, table, skill, text, marks, Tools(folder / "tree"), rr.Budget(a.cap, spent), folder, sleep)
    why = run(reader, todo, finished, workers)
    whole = sum(r["kind"] == "read" for r in rows_of(folder / "reads.jsonl"))
    print("%d of %d reads on file; $%.2f spent in all" % (whole, 2 * READS, money(rows_of(folder / "turns.jsonl"))))
    for line in why:
        print("STOPPED: " + line)
    return 0 if whole == 2 * READS else 1


if __name__ == "__main__":
    sys.exit(main())
