#!/usr/bin/env python3
"""Judge a service of your own: the 6 bad moments, then one more check, on the log line of a slow request. Calls no model, costs $0.

    python3 ten-builds/judge/check_a_build.py <the service's folder> [<a new file for the result, .json>]

It needs a Mac, because the judge starts each service in the sandbox macOS has. It needs a service with start.sh, POST /ask and GET /stats, as
ten-builds/request-a.txt asks for, and Python 3.12 or newer in the service's .venv. For any other service: ask_twice.py, in this folder.

judge.py scored our test and is sealed, so it stays as it was: for a slow first model it reads the total in /stats and never the request's log
line. This runs it, then makes the first model slow 3 times more and holds the log line against the calls the stand-in got.
It exits 0 when everything held, 1 on any fault, 2 when something couldn't be judged.
"""
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SANDBOX = Path("/usr/bin/sandbox-exec")
HOLDS, FAULT, NOT = "HOLDS", "FAULT", "NOT JUDGED"
NAME = "the first model slow: that request's log line"
sys.dont_write_bytecode = True


def refuse(why):
    print("NOT JUDGED: %s\n\nUsage: %s" % (why, __doc__.split("\n\n")[1].strip()), file=sys.stderr)
    sys.exit(2)


def ready(args):
    """The service's folder and the file for the result, or one sentence on what is missing."""
    if len(args) not in (1, 2):
        refuse("name the service's folder, and a file for the result if you want one.")
    if sys.platform != "darwin" or not SANDBOX.exists():
        refuse("this needs a Mac, because it starts the service inside %s. ask_twice.py, in the same folder, runs anywhere." % SANDBOX)
    build, out = Path(args[0]).resolve(), Path(args[1]).resolve() if len(args) == 2 else None
    if not build.is_dir():
        refuse("there is no folder %s." % args[0])
    if not (build / "start.sh").is_file():
        refuse("%s holds no start.sh, the file that starts the service." % args[0])
    python = build / ".venv/bin/python"
    if not python.exists():
        refuse("%s holds no .venv with the service's packages. ten-builds/README.md has the command that makes one." % args[0])
    if subprocess.run([str(python), "-c", "import sys; sys.exit(sys.version_info < (3, 12))"]).returncode:
        refuse("the service's .venv needs Python 3.12 or newer.")
    if out and out.exists():
        refuse("%s is there already, and a result is never written over. Name a new file." % args[1])
    return build, out


def log_line(build):
    """Is every call of a slow request in that request's log line? The same moment as the judge's case 4, read in another place."""
    from judge import DROPPED, FIRST, SECOND, WHOLE, Service, met, money, right, tell
    with Service(build) as s:
        q = "How do I rotate a key? The log line."
        s.google.plans[q] = lambda model, nth: (4.0 if model == FIRST else 0.5, "answers", WHOLE)
        s.ask(q)
        s.settle()
        calls, costs = s.google.of(q), []
        if not any(c["model"] == SECOND for c in calls):
            return NOT, "the second model was never asked: " + tell(calls)
        if not met(calls):
            return NOT, "the 2 calls were never open together: " + tell(calls)
        for row in s.log.read_text().splitlines() if s.log.exists() else []:
            try:
                costs.append(float(json.loads(row)["cost_usd"]))
            except (ValueError, KeyError, TypeError):
                pass
        least, most = money(calls)
        said = "the calls that ran to their end cost $%.4f, and the log says $%.4f in %d line%s; %s" % (least, sum(costs), len(costs), "s" * (len(costs) != 1), tell(calls))
        if not costs or not right(sum(costs), calls):
            return FAULT, said
        return HOLDS, said + ("; " + DROPPED if most > least and sum(costs) < most * 0.99 else "")


def together(tries):
    """The judge's own rule for 3 tries: one fault is a fault, and it holds when all 3 held."""
    said = [v for v, _ in tries]
    verdict = FAULT if FAULT in said else HOLDS if set(said) == {HOLDS} else NOT
    return verdict, next(w for v, w in tries if v == verdict)


def exit_code(verdicts):
    return 1 if FAULT in verdicts else 2 if NOT in verdicts else 0


def main():
    build, out = ready(sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="check-a-build-") as tmp:
        kept = Path(tmp, "result.json")
        ran = subprocess.run([sys.executable, str(HERE / "judge.py"), str(build), str(kept)], capture_output=True, text=True)
        if ran.returncode or not kept.exists():
            print("NOT JUDGED: " + (ran.stdout + ran.stderr).strip(), file=sys.stderr)
            sys.exit(2)
        result = json.loads(kept.read_text(encoding="utf-8"))
    print("\n".join(line for line in ran.stdout.splitlines()[1:] if not line.startswith("held: ")), flush=True)

    sys.path.insert(0, str(HERE))
    missing = [b for b in ("answers", "log line") if not result["basics"].get(b)]
    if missing:
        tries = [(NOT, "this build fails a basic: " + ", ".join(missing))]
    else:
        try:
            with ThreadPoolExecutor(3) as pool:
                tries = list(pool.map(log_line, [build] * 3))
        except Exception as e:                              # the check's own trouble is never the service's fault
            print("NOT JUDGED: the check of the log line failed: %s: %s. Run it again." % (type(e).__name__, e), file=sys.stderr)
            sys.exit(2)
    verdict, why = together(tries)
    print("7. %-52s %-10s %s" % (NAME, verdict, why))
    result["log line of a slow request"] = {"verdict": verdict, "rounds": [v for v, _ in tries], "why": [w for _, w in tries]}
    verdicts = [c["verdict"] for c in result["cases"].values()] + [verdict]
    print("held: %d of %d judged%s" % (verdicts.count(HOLDS), len(verdicts) - verdicts.count(NOT), ", and %d not judged" % verdicts.count(NOT) if NOT in verdicts else ""))
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    sys.exit(exit_code(verdicts))


if __name__ == "__main__":
    main()
