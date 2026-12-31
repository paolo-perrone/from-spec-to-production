#!/usr/bin/env python3
"""Does a service count the tokens its model thinks with? Gemini bills them as output. Calls no model, costs $0.

    python3 ten-builds/judge/thinking_tokens.py [--venv .venv] <a service's folder> [<another> ...]

It needs a Mac and the kind of service check_a_build.py needs: start.sh, POST /ask, GET /stats, and Python 3.12 or newer in its .venv.
--venv lends one .venv to every folder named, such as this repo's own to our builds. For any other service: ask_twice.py --thinking 2000.

stand_in.py scored our test and is sealed, and it never sends thinking tokens. So a service that leaves them out of its cost passed all 6 moments.
This puts them in its answers: 1,000 tokens in, 500 out and 2,000 of thinking, for $0.006. A service that leaves the thinking out says $0.002.
It asks each service once plain and once streamed, and reads the running total and the log line.
It exits 0 when every service counts them, 1 when one doesn't, 2 when one couldn't be judged.

Google's page: "When thinking is turned on, response pricing is the sum of output tokens and thinking tokens."
https://ai.google.dev/gemini-api/docs/generate-content/thinking, read on 2026-12-30.
"""
import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stand_in  # noqa: E402

THINKING = 2000
COUNTS, LEAVES_OUT, OTHER, NOT = "COUNTS THEM", "LEAVES THEM OUT", "ANOTHER COST", "NOT JUDGED"


class Thinks:
    """Stands between stand_in.answer and the connection, and adds the thinking tokens to the usage of each answer."""

    def __init__(self, http, tokens):
        self.http, self.tokens, self.connection, self.wfile = http, tokens, http.connection, self
        self.send_response, self.flush = http.send_response, http.wfile.flush

    def send_header(self, name, value):
        if name.lower() != "content-length":                # the answer grows, so its end is the end of the connection
            self.http.send_header(name, value)

    def end_headers(self):
        self.http.send_header("connection", "close")
        self.http.close_connection = True
        self.http.end_headers()

    def write(self, data):
        start = b"data: " if data.startswith(b"data: ") else b""
        said = json.loads(data[len(start):])
        used = said.get("usageMetadata", {})
        if "candidatesTokenCount" in used:                  # a blocked prompt has no answer, and no thinking
            used["thoughtsTokenCount"] = self.tokens
            used["totalTokenCount"] += self.tokens
        self.http.wfile.write(start + json.dumps(said).encode() + (b"\r\n\r\n" if start else b""))


def priced(tokens):
    """stand_in.cost, with that many thinking tokens at the price of output in every answer."""
    def cost(model, out=stand_in.TOKENS_OUT):
        return (stand_in.TOKENS_IN * stand_in.PRICE[model][0] + (out + (tokens if out else 0)) * stand_in.PRICE[model][1]) / 1e6
    return cost


class StandIn(stand_in.StandIn):
    """The sealed stand-in, for Gemini's format, with thinking tokens in every answer. stand_in.cost has to be priced(tokens) while it runs."""

    def answer(self, http, model, stream, question):
        super().answer(Thinks(http, THINKING), model, stream, question)


def say(paid, total, logged):
    """The verdict on one service, from what its calls cost, what its total rose by and what its log lines add up to: 3 numbers a request."""
    plain = (stand_in.TOKENS_IN * stand_in.PRICE[stand_in.FIRST][0] + stand_in.TOKENS_OUT * stand_in.PRICE[stand_in.FIRST][1]) / 1e6
    near = lambda wanted: all(abs(x - w) <= w * 0.01 for x, w in zip(total + logged, wanted + wanted))
    return COUNTS if near(paid) else LEAVES_OUT if near([plain] * len(paid)) else OTHER


def one(folder, venv):
    import judge
    judge.StandIn = StandIn
    try:
        with tempfile.TemporaryDirectory(prefix="thinking-") as tmp:
            build = folder
            if venv:
                build = judge.own_copy(folder, Path(tmp, "build"))
                if not (build / ".venv").exists():
                    (build / ".venv").symlink_to(venv)
            paid, total, logged = [], [], []
            with judge.Service(build) as s:
                for ask, q in ((s.ask, "How do I rotate a key? Thinking, plain."), (s.ask_streamed, "How do I rotate a key? Thinking, streamed.")):
                    s.google.plans[q] = lambda model, nth: (0.2, "answers", judge.WHOLE)
                    before, lines = s.stats(), rows(s.log)
                    ask(q)
                    s.settle(1.5)
                    paid.append(sum(c["cost"] for c in s.google.of(q)))
                    total.append(s.stats() - before)
                    logged.append(sum(rows(s.log)[len(lines):]))
        if len(s.google.calls) != 2 or not all(paid):
            return NOT, "the stand-in got %d calls for 2 questions" % len(s.google.calls)
        return say(paid, total, logged), "each call cost $%.4f; the total rose by $%.4f plain and $%.4f streamed, the log lines say $%.4f and $%.4f" % (paid[0], *total, *logged)
    except Exception as e:
        return NOT, "%s: %s" % (type(e).__name__, str(e)[:300])


def rows(log):
    costs = []
    for line in log.read_text().splitlines() if log.exists() else []:
        try:
            costs.append(float(json.loads(line)["cost_usd"]))
        except (ValueError, KeyError, TypeError):
            pass
    return costs


def main():
    p = argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    p.add_argument("--venv", type=Path, help="a virtual environment with google-genai, fastapi and uvicorn, for folders that hold none")
    p.add_argument("folder", nargs="+", type=Path)
    a = p.parse_args()
    if sys.platform != "darwin":
        p.exit(2, "NOT JUDGED: this needs a Mac, because the judge starts each service inside sandbox-exec. ask_twice.py --thinking 2000 runs anywhere.\n")
    for folder in a.folder:
        if not (folder / "start.sh").is_file():
            p.exit(2, "NOT JUDGED: %s holds no start.sh, the file that starts the service.\n" % folder)
        if not a.venv and not (folder / ".venv/bin/python").exists():
            p.exit(2, "NOT JUDGED: %s holds no .venv. Lend it one: --venv .venv\n" % folder)
    if a.venv and not (a.venv / "bin/python").exists():
        p.exit(2, "NOT JUDGED: %s is no virtual environment.\n" % a.venv)
    stand_in.cost = priced(THINKING)
    verdicts = []
    with ThreadPoolExecutor(4) as pool:
        for folder, (verdict, why) in zip(a.folder, pool.map(lambda f: one(f.resolve(), a.venv and a.venv.absolute()), a.folder)):
            verdicts.append(verdict)
            print("%-34s %-16s %s" % (folder, verdict, why), flush=True)
    print("counts thinking tokens: %d of %d judged%s" % (verdicts.count(COUNTS), len(verdicts) - verdicts.count(NOT), ", and %d not judged" % verdicts.count(NOT) if NOT in verdicts else ""))
    sys.exit(1 if LEAVES_OUT in verdicts or OTHER in verdicts else 2 if NOT in verdicts else 0)


if __name__ == "__main__":
    main()
