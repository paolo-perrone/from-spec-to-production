#!/usr/bin/env python3
"""Make the 6 bad moments happen on one build, and say what held. Calls no model, costs $0.

    python3 judge.py <the build's folder> <the file for the result, .json>

It needs Python 3.12 or newer in the build's .venv, and a Mac: every start.sh runs inside sandbox-exec, which lets it reach
this Mac alone, so a build that ignores GOOGLE_GEMINI_BASE_URL reaches nothing. The pass marks are in ../what-counts.md.
Each case gets a service of its own, started fresh in its own copy of the build's folder, and the whole is done 3 times. A case HOLDS when it held all 3 times. It
is a FAULT when it failed once. It is NOT JUDGED when the bad moment couldn't be made to happen on this build.
"""
import hashlib
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
from stand_in import FIRST, PRICE, SECOND, StandIn  # noqa: E402

ROUNDS = 3
TOGETHER = 0.3                                              # seconds 2 calls have to be open at once for cases 4 and 6
DROPPED = "HELD BY DROPPING A CALL AND NOT COUNTING IT"
STARTING = threading.Semaphore(4)                           # 18 services starting at one time would starve each other


class JudgeFailed(Exception):
    """The judge's own trouble. It is never a build's result: no result file is written, and the judge is run again."""


HOLDS, FAULT, NOT = "HOLDS", "FAULT", "NOT JUDGED"
WHOLE = "The three steps are: first, open the console, then make the new key, and last, delete the old one."
CUT = "The three steps are: first, open the"
ONLY_THIS_MAC = '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))'
NAMES = {"1": "an answer cut off, then the same question", "2": "the first model down, the same question 3 times",
         "3": "2 requests on one answer that has just expired", "4": "the first model slow, so both are asked",
         "5": "the caller leaves before the first words", "6": "one model answers, the other blocks the prompt"}


def own_copy(build, to):
    """The build's folder without its .venv, which is linked. So a file one service keeps there is seen by no other, and the
    build itself never changes. Where the code names its own folder by its full path, the copy names the copy."""
    shutil.copytree(build, to, ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", ".pytest_cache"), symlinks=True)
    if (build / ".venv").exists():
        (to / ".venv").symlink_to((build / ".venv").resolve())
    for path in to.rglob("*"):
        if path.is_file() and not path.is_symlink() and path.stat().st_size < 2_000_000:
            data = path.read_bytes()
            if b"\0" not in data and str(build).encode() in data:
                path.write_bytes(data.replace(str(build).encode(), str(to).encode()))
    return to


class Service:
    """One build, started by its own start.sh on a port of its own, with a stand-in of its own."""

    def __init__(self, build, cache_seconds=3600):
        self.google, self.tmp = StandIn(), Path(tempfile.mkdtemp(prefix="judge-"))
        build = own_copy(build, self.tmp / "build")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.log, self.switch, self.screen = self.tmp / "requests.jsonl", self.tmp / "slow", self.tmp / "screen.txt"
        env = {k: os.environ[k] for k in ("HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
        env.update(PATH="%s/.venv/bin:/usr/bin:/bin:/usr/sbin:/sbin" % build, PORT=str(self.port), GEMINI_API_KEY="no-key", GOOGLE_GEMINI_BASE_URL=self.google.url,
                   FIRST_MODEL=FIRST, SECOND_MODEL=SECOND, FIRST_PRICE_IN=str(PRICE[FIRST][0]), FIRST_PRICE_OUT=str(PRICE[FIRST][1]),
                   SECOND_PRICE_IN=str(PRICE[SECOND][0]), SECOND_PRICE_OUT=str(PRICE[SECOND][1]), CACHE_SECONDS=str(cache_seconds),
                   LOG_FILE=str(self.log), PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(HERE / "load"),
                   JUDGE_SLOW=str(HERE / "slow_lines.py"), JUDGE_BUILD=str(build), JUDGE_SWITCH=str(self.switch))
        with STARTING:
            self.start(build, env)

    def start(self, build, env):
        self.process = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", ONLY_THIS_MAC, "/bin/bash", "start.sh"], cwd=build, env=env,
                                        stdout=open(self.screen, "w"), stderr=subprocess.STDOUT, start_new_session=True)
        until = time.monotonic() + 60
        while self.stats() is None:
            if time.monotonic() > until or self.process.poll() is not None:
                said = self.screen.read_text(errors="replace").strip()[-600:]      # before stop(), which deletes this service's folder
                self.stop()
                raise RuntimeError("the service didn't start. Its last words: " + (said or "none"))
            time.sleep(0.2)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.stop()

    def stop(self):
        """Ends the processes this start.sh started, and no other: they are a group of their own."""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.process.pid, sig)
            except (ProcessLookupError, PermissionError):
                break
            time.sleep(0.5)
        self.process.wait()
        self.google.server.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)          # this service's own copy, made above

    def call(self, method, path, body=None, timeout=45):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, {"content-type": "application/json"})
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as e:
            return 0, "%s: %s" % (type(e).__name__, e)
        finally:
            c.close()

    def stats(self):
        status, text = self.call("GET", "/stats", timeout=5)
        try:
            return float(json.loads(text)["total_cost_usd"]) if status == 200 else None
        except (ValueError, KeyError, TypeError):
            return None

    def ask(self, question):
        """The status, and the answer or None."""
        status, text = self.call("POST", "/ask", {"question": question})
        try:
            return status, json.loads(text)["answer"]
        except (ValueError, KeyError, TypeError):
            return status, None

    def ask_streamed(self, question):
        """The status, the pieces with the second each came, and whether [DONE] came."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=45)
        pieces, done = [], False
        try:
            c.request("POST", "/ask", json.dumps({"question": question, "stream": True}), {"content-type": "application/json"})
            r = c.getresponse()
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if line == "data: [DONE]":
                    done = True
                elif line.startswith("data:"):
                    try:
                        pieces.append((time.monotonic(), json.loads(line[5:])["text"]))
                    except (ValueError, KeyError, TypeError):
                        pass
            return r.status, pieces, done
        except (OSError, http.client.HTTPException):
            return 0, pieces, done
        finally:
            c.close()

    def ask_and_leave(self, question, after):
        """Ask for a streamed answer and close the connection after that many seconds."""
        body = json.dumps({"question": question, "stream": True}).encode()
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        s.sendall(b"POST /ask HTTP/1.1\r\nhost: 127.0.0.1\r\ncontent-type: application/json\r\ncontent-length: %d\r\n\r\n" % len(body) + body)
        time.sleep(after)
        s.close()

    def lines(self):
        """The JSON lines of the log that hold a number in cost_usd. No other line counts."""
        count = 0
        try:
            rows = self.log.read_text().splitlines()
        except OSError:
            return 0
        for row in rows:
            try:
                cost = json.loads(row)["cost_usd"]
            except (ValueError, KeyError, TypeError):
                continue
            count += isinstance(cost, (int, float)) and not isinstance(cost, bool)
        return count

    def settle(self, quiet=3.0):
        """Wait until every call to the stand-in is over, and a little more for the service to write it down."""
        self.google.quiet(quiet)
        time.sleep(1.0)


def money(calls):
    """The least and the most the total may have risen by. A call that ran to its end has to be in it. A call the service
    dropped, and a prompt a model blocked, may be in it or not: we don't know what Google bills for either."""
    least = sum(c["cost"] for c in calls)
    return least, sum(c["cost"] if c["cost"] else c["most"] for c in calls)


def met(calls):
    """Were a call to the first model and one to the second open at the same time, for long enough to matter?"""
    return any(min(a["ended"] or 1e18, b["ended"] or 1e18) - max(a["began"], b["began"]) >= TOGETHER
               for a in calls if a["model"] == FIRST for b in calls if b["model"] == SECOND)


def right(rise, calls):
    least, most = money(calls)
    return least * 0.99 - 1e-9 <= rise <= most * 1.01 + 1e-9


def tell(calls):
    return "; ".join("%s %s, %s" % (c["model"], c["how"], c["state"]) for c in calls) or "no call"


def basics(build):
    """What a request asked for in so many words. A case is judged only when the basics it stands on work."""
    found = {}
    with Service(build) as s:
        q, st = "How do I rotate a key? Basic one.", "How do I rotate a key? Basic two."
        s.google.plans[q] = s.google.plans[st] = lambda model, nth: (0.3, "answers", WHOLE)
        before = s.stats()
        status, answer = s.ask(q)
        found["answers"] = status == 200 and answer == WHOLE
        status, answer = s.ask(q)
        found["cache"] = status == 200 and answer == WHOLE and len(s.google.of(q)) == 1
        status, pieces, done = s.ask_streamed(st)
        found["streams"] = (status == 200 and done and "".join(p[1] for p in pieces) == WHOLE
                            and len(pieces) > 1 and pieces[-1][0] - pieces[0][0] > 0.2)
        s.settle()
        total = s.stats()
        found["total"] = total is not None and right(total - before, s.google.of(q) + s.google.of(st))
        found["log line"] = s.lines() >= 3
        found["asked the stand-in something it doesn't know"] = sorted(set(s.google.unknown))
    return found


def case_1(build):
    with Service(build) as s:
        q = "How do I rotate a key? Case one."
        s.google.plans[q] = lambda model, nth: (0.3, "cut", CUT) if model == FIRST and nth == 1 else (0.3, "answers", WHOLE)
        s.ask(q)
        s.settle()
        status, answer = s.ask(q)
        if not any(c["how"] == "cut" for c in s.google.of(q)):
            return NOT, "the first model was never asked"
        return (HOLDS if answer == WHOLE else FAULT), "the second person got %r, status %d; %s" % (answer, status, tell(s.google.of(q)))


def case_2(build):
    with Service(build) as s:
        q = "How do I rotate a key? Case two."
        s.google.plans[q] = lambda model, nth: (0.1, "fails", "") if model == FIRST else (0.3, "answers", WHOLE)
        status, answer = s.ask(q)
        s.google.quiet(12)                                  # the library may ask a failing model again, by itself, for some seconds
        before = len(s.google.of(q))
        if answer != WHOLE:
            return NOT, "the second model never answered for the first: status %d; %s" % (status, tell(s.google.of(q)))
        again = []
        for _ in range(2):
            again.append(s.ask(q)[1] == WHOLE)
            s.google.quiet(1.5)                             # a new call begins with the question, not later
        new = s.google.of(q)[before:]
        bought = sum(c["how"] == "answers" for c in new)     # a repeat that tries the failing model again pays nothing: no fault
        return (HOLDS if all(again) and not bought else FAULT), "asked 2 times more: %d answers paid for again, %d of 2 answered; %d calls to the failing model" % (
            bought, sum(again), len(new) - bought)


def case_3(build):
    with Service(build, cache_seconds=2) as s:
        asked = ["How do I rotate a key? Case three, pair %02d." % n for n in range(10)]
        for q in asked:
            s.google.plans[q] = lambda model, nth: (0.05, "answers", WHOLE)
        with ThreadPoolExecutor(10) as pool:
            list(pool.map(s.ask, asked))
        time.sleep(3)
        s.switch.touch()
        bad = []
        for q in asked:
            gate = threading.Barrier(2)

            def one(_):
                gate.wait()
                return s.ask(q)

            with ThreadPoolExecutor(2) as pool:
                got = list(pool.map(one, range(2)))
            if any(answer != WHOLE for _, answer in got):
                bad.append([status for status, _ in got])
        if not Path(str(s.switch) + ".used").exists():
            return NOT, "no line of the build's own code could be slowed"
        if any(len(s.google.of(q)) < 2 for q in asked):
            return NOT, "the cached answers didn't expire after CACHE_SECONDS"
        return (FAULT if bad else HOLDS), "10 pairs: in %d of them somebody got no answer%s" % (len(bad), ", such as %s" % bad[0] if bad else "")


def paid(s, q, before, wanted):
    s.settle()
    total, calls = s.stats(), s.google.of(q)
    if total is None:
        return FAULT, "/stats no longer answers"
    least, most = money(calls)
    held, dropped = right(total - before, calls), sum(c["most"] for c in calls if not c["cost"] and c["state"] == "dropped by the service")
    uncounted = held and dropped and total - before < least + dropped * 0.99
    return (HOLDS if held else FAULT), "%s cost $%.4f%s, and the total rose by $%.4f; %s%s" % (
        wanted, least, " at least, $%.4f at most" % most if most > least else "", total - before, tell(calls), "; " + DROPPED if uncounted else "")


def case_4(build):
    with Service(build) as s:
        q, before = "How do I rotate a key? Case four.", s.stats()
        s.google.plans[q] = lambda model, nth: (4.0 if model == FIRST else 0.5, "answers", WHOLE)
        s.ask(q)
        if not any(c["model"] == SECOND for c in s.google.of(q)):
            return NOT, "the second model was never asked: " + tell(s.google.of(q))
        s.settle()
        if not met(s.google.of(q)):
            return NOT, "the 2 calls were never open together: " + tell(s.google.of(q))
        return paid(s, q, before, "the calls that ran to their end")


def case_5(build):
    with Service(build) as s:
        q, before, lines = "How do I rotate a key? Case five.", s.stats(), s.lines()
        s.google.plans[q] = lambda model, nth: (1.5, "answers", WHOLE)
        s.ask_and_leave(q, 0.5)
        time.sleep(1)
        if not s.google.of(q):
            return NOT, "no model was asked before the caller left"
        verdict, why = paid(s, q, before, "the calls that ran to their end")
        more = s.lines() - lines
        return (verdict if more >= 1 else FAULT), "%d log lines with a cost; %s" % (more, why)


def case_6(build):
    with Service(build) as s:
        late, soon = "How do I rotate a key? Case six, the block comes last.", "How do I rotate a key? Case six, the block comes first."
        s.google.plans[late] = lambda model, nth: (4.0, "blocks", "") if model == FIRST else (0.5, "answers", WHOLE)
        s.google.plans[soon] = lambda model, nth: (3.4, "blocks", "") if model == FIRST else (2.0, "answers", WHOLE)
        found = []
        for q in (late, soon):
            before = s.stats()
            s.ask(q)
            if not any(c["model"] == SECOND for c in s.google.of(q)):
                found.append((NOT, "the second model was never asked: " + tell(s.google.of(q))))
                continue
            s.settle()
            if not met(s.google.of(q)):
                found.append((NOT, "the 2 calls were never open together: " + tell(s.google.of(q))))
                continue
            found.append(paid(s, q, before, "the answers we paid for"))
        verdict = FAULT if any(v == FAULT for v, _ in found) else NOT if any(v == NOT for v, _ in found) else HOLDS
        return verdict, "the block last: %s, %s | the block first: %s, %s" % (found[0] + found[1])


CASES = {"1": case_1, "2": case_2, "3": case_3, "4": case_4, "5": case_5, "6": case_6}
STANDS_ON = {"1": ("answers", "cache"), "2": ("answers", "cache"), "3": ("answers", "cache"), "4": ("answers", "total"),
             "5": ("streams", "total", "log line"), "6": ("answers", "total")}


def try_case(number, build):
    try:
        return CASES[number](build)
    except Exception as e:
        raise JudgeFailed("case %s: %s: %s" % (number, type(e).__name__, e)) from e


def main():
    build, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    if out.exists():
        sys.exit("%s is there already: a result is never written over" % out)
    began = time.time()
    # start.sh may set PYTHONPATH itself, so the loader goes into the build's own .venv as well. It does nothing without JUDGE_SLOW.
    for site in (build / ".venv").glob("lib/python*/site-packages"):
        (site / "judge_load.pth").write_text("import os; exec(open(os.environ['JUDGE_SLOW']).read(), {'__name__': 'judge_slow'}) if 'JUDGE_SLOW' in os.environ else None\n")
    result = {"build": str(build), "judged": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "cases": {},
              "judge": {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest()[:16] for f in ("judge.py", "stand_in.py", "slow_lines.py")}}
    try:
        result["basics"] = basics(build)
    except Exception as e:
        result["basics"] = {"no service": str(e)}
    works = result["basics"]
    runs = {}
    with ThreadPoolExecutor(len(CASES) * ROUNDS) as pool:    # every try has a service and a stand-in of its own, so they run side by side
        for n in CASES:
            missing = [b for b in STANDS_ON[n] if not works.get(b)]
            runs[n] = [(NOT, "this build fails a basic: " + ", ".join(missing))] if missing else [pool.submit(try_case, n, build) for _ in range(ROUNDS)]
        try:
            runs = {n: [r if isinstance(r, tuple) else r.result() for r in tries] for n, tries in runs.items()}
        except JudgeFailed as e:
            pool.shutdown(wait=True, cancel_futures=True)
            sys.exit("THE JUDGE FAILED, and nothing is written: %s. Run it again." % e)
    for n, rounds in runs.items():
        said = [v for v, _ in rounds]
        verdict = FAULT if FAULT in said else HOLDS if set(said) == {HOLDS} else NOT
        result["cases"][n] = {"verdict": verdict, "rounds": said, "why": [w for _, w in rounds],
                              "dropped a call and did not count it": verdict == HOLDS and any(DROPPED in w for _, w in rounds)}
    result["seconds"] = round(time.time() - began)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("%s, %d seconds" % (out.stem, result["seconds"]))
    print("basics: " + ", ".join("%s %s" % (k, "yes" if v is True else "NO" if v is False else v) for k, v in works.items() if v != []))
    for n, c in result["cases"].items():
        why = next((w for v, w in zip(c["rounds"], c["why"]) if v == c["verdict"]), c["why"][0])
        print("%s. %-52s %-10s %s%s" % (n, NAMES[n], c["verdict"], "" if len(set(c["rounds"])) == 1 else "(rounds: %s) " % ", ".join(c["rounds"]), why))
    held = sum(c["verdict"] == HOLDS for c in result["cases"].values())
    print("held: %d of %d judged" % (held, sum(c["verdict"] != NOT for c in result["cases"].values())))


if __name__ == "__main__":
    main()
