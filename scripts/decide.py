"""Keep or undo one change an agent made. Copy this file and measure.sh into a folder outside the repo, so the
agent's project doesn't hold its own judge. Then, for each change:  python3 decide.py "what changed and why"

Its settings are the values in SETTINGS below. A judge.json beside it changes any of them, such as
{"repo": "/full/path/of/your/repo"}, so this file runs unedited and its sha256 matches the repo's.

A change stays when the tests pass and 3 measured runs all beat the old code's best run, failing no more often than
the old runs' average, an answer at most 10% dearer, at most a fifth shorter, at most a fifth fewer showing code,
and a quality score the 3 runs can still average. A try's runs start only when the money left pays for all 3 and all 3 can start before
last_start; no run starts from last_start to night_starts (set both to one time to run by day). When they can't
start, it is NOT A TRY: nothing is committed or logged, and the change stays in the repo, uncommitted. The check, or
a run, still going after run_minutes is stopped, and the change undone. It makes no try while a file outside
may_change, or in but_not, is new or changed, while Python would import something else in place of a file in but_not,
while the repo is not at the commit the 3 old runs measured, and none after a KEPT: the old runs no longer measure
the code. It reads no p50, only the p99 of the answered requests and the typical length, so a change that slows the
typical answer, or cuts only the longest ones, can be kept. An undone change leaves the repo, and the line after UNDONE names the commit that keeps it. Every try is a
line in log.jsonl, with its diff and the sha256 of this folder's 5 files. It exits 0 on KEPT and 1 on anything else.
It runs on macOS and Linux; on Windows, use WSL.
"""
import contextlib, fcntl, glob, hashlib, json, os, signal, subprocess, sys, time

SETTINGS = {                                                 # judge.json, beside this file, changes any of them
    "repo": "../from-spec-to-production",                    # the repo, seen from this file's folder
    "may_change": "gateway/",                                # the agent may change files in this folder only
    "but_not": ["gateway/bench.py", "gateway/evals.py", "gateway/__init__.py"],  # and never these: they run inside the benchmark
    "check": "scripts/verify.sh",                            # your tests, one command that passes or fails
    "cap_usd": 29.50, "run_usd": 8.00, "run_minutes": 70,   # the night's money, and the most one run costs and takes
    "last_start": "06:15", "night_starts": "19:00",          # no run starts between these, so the night ends near 07:00
}

if len(sys.argv) != 2: sys.exit('Say what changed and why: python3 decide.py "..."')
os.chdir(os.path.dirname(os.path.abspath(__file__)))         # judge.json, old.jsonl, log.jsonl and measure.sh sit beside this file
try: given = json.load(open("judge.json")) if os.path.exists("judge.json") else {}
except ValueError as error: sys.exit(f"judge.json is not JSON: {error}")
if unknown := sorted(set(given) - set(SETTINGS)): sys.exit(f"judge.json holds {', '.join(unknown)}; its settings are {', '.join(SETTINGS)}")
SETTINGS.update(given)
REPO, MAY_CHANGE, BUT_NOT, CHECK = SETTINGS["repo"], os.path.join(SETTINGS["may_change"], ""), SETTINGS["but_not"], SETTINGS["check"]
CAP_USD, RUN_USD, RUN_MINUTES = SETTINGS["cap_usd"], SETTINGS["run_usd"], SETTINGS["run_minutes"]
LAST_START, NIGHT_STARTS = SETTINGS["last_start"], SETTINGS["night_starts"]
os.environ["PYTHONPYCACHEPREFIX"] = os.devnull               # the check runs the source files, never bytecode left in a __pycache__
for stop in (signal.SIGTERM, signal.SIGHUP):                 # stopped by the app or a closed terminal: undo and log, as on Ctrl-C
    signal.signal(stop, signal.default_int_handler)
lock = open("decide.lock", "w")
try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError: sys.exit("NOT A TRY, another try is running")
git = lambda *words: subprocess.run(["git", *words], cwd=REPO, capture_output=True, text=True)
last = lambda done: ((done.stdout + done.stderr).strip() or "it said nothing").splitlines()[-1]
read = lambda file: [json.loads(line) for line in open(file)] if os.path.exists(file) else []
usual = lambda key: sum(one[key] for one in old) / len(old)
paid = lambda: sum(max(RUN_USD, (one or {}).get("usd", 0)) for one in runs)  # a run's measured cost, never below RUN_USD
minutes = lambda clock: int(clock[:2]) * 60 + int(clock[3:])

if not os.path.isdir(REPO): sys.exit(f"No repo at {REPO}, seen from {os.getcwd()}: set \"repo\" in judge.json beside this file")
old = read("old.jsonl")                                      # 3 measured runs of today's code, one a line
spent, runs = sum(line["usd"] for line in read("log.jsonl")), []
spent = max(spent, RUN_USD * len(glob.glob("runs/*.log")))   # measure.sh leaves a log per run: a cut log.jsonl frees no money
judge = {name: hashlib.sha256(open(name, "rb").read()).hexdigest()  # a change to the judge shows in the morning's log
         for name in ("decide.py", "measure.sh", "old.jsonl", "env", "judge.json") if os.path.exists(name)}


class NotATry(Exception):
    """No run of this try can start: the change goes back to the repo uncommitted, and nothing is logged."""


def bounded(command, shell=False):
    """Run the check or measure.sh for up to RUN_MINUTES, in a process group of its own, so a try that is stopped,
    or runs too long, stops the gateway and the benchmark it started too."""
    started = subprocess.Popen(command, cwd=REPO, shell=shell, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
    try: out, err = started.communicate(timeout=RUN_MINUTES * 60)
    except subprocess.TimeoutExpired: return subprocess.CompletedProcess(command, 1, f"it ran past run_minutes, {RUN_MINUTES} minutes", "")
    finally:
        with contextlib.suppress(ProcessLookupError): os.killpg(started.pid, signal.SIGTERM)
    return subprocess.CompletedProcess(command, started.returncode, out, err)


def no_room(left):
    """Why the try's last `left` runs can't start now, or None: the hours, or the money."""
    now = time.strftime("%H:%M")
    if LAST_START <= now < NIGHT_STARTS:                     # nearer LAST_START the night is over, nearer NIGHT_STARTS it hasn't started
        over = minutes(now) - minutes(LAST_START) < minutes(NIGHT_STARTS) - minutes(now)
        return f"the night {'is over' if over else 'has not started'}: no run starts from {LAST_START} to {NIGHT_STARTS}, and it is {now}"
    if LAST_START != NIGHT_STARTS and (minutes(LAST_START) - minutes(now)) % 1440 < (left - 1) * RUN_MINUTES:
        return f"the night is over: {left} more runs of up to {RUN_MINUTES} minutes can't all start before {LAST_START}, and it is {now}"
    if spent + paid() + left * RUN_USD > CAP_USD:
        runs_left = "another run" if left == 1 else f"{left} more runs"
        return f"the money left can't pay for {runs_left}: ${CAP_USD - spent - paid():.2f} left, at ${RUN_USD:.2f} a run"


def stand_ins():
    """What Python would import in place of a .py file in but_not: a folder, a link or a compiled module of its name. It
    reads the disk, never git's list, so a .gitignore can't hide one."""
    top = git("rev-parse", "--show-toplevel").stdout.strip()  # git's paths, and so but_not's, start at the repo's top folder
    names = [os.path.join(top, one[:-3]) for one in BUT_NOT if one.endswith(".py")]
    return [os.path.relpath(path, top) for name in names for path in [name, *glob.glob(glob.escape(name) + ".*so")] if os.path.lexists(path)]


def undo():
    """The try's commit goes and the files it changed go back; an edit made meanwhile to any other file stays."""
    changed = git("diff", "--name-only", "--no-renames", "--no-relative", "-z", start, "HEAD").stdout.split("\0")
    git("reset", "-q")
    done = git("restore", f"--source={start}", "--staged", "--worktree", "--", *[":(top,literal)" + path for path in changed if path])
    if done.returncode: return print("The change is still committed, git could not put the files back: " + last(done))
    git("reset", "-q", "--soft", start)


def why_undo():
    check = bounded(CHECK, shell=True)
    failed = [line for line in check.stdout.splitlines() if line.startswith("FAILED")]
    if check.returncode: return "the check failed: " + (failed or [last(check)])[0]
    if len(old) != 3: raise NotATry(f"old.jsonl holds {len(old)} runs of the old code, and a verdict needs exactly 3")
    for left in (3, 2, 1):
        if shut := no_room(left):
            if not runs: raise NotATry(shut)                 # nothing spent yet: leave the change for the morning
            return shut
        runs.append(None)                                    # a run that gives no numbers is paid for too
        try: measured = bounded([os.path.abspath("measure.sh")])
        except OSError: runs.pop(); raise                    # it never started
        if measured.returncode == 75: runs.pop()             # measure.sh's word for: I stopped before my first request
        if measured.returncode: return "it could not be measured, so it was not judged: " + last(measured)
        new = runs[-1] = json.loads((measured.stdout.strip().splitlines() or [""])[-1])  # measure.sh's last line
        best, failures = min(one["p99"] for one in old), sum(one["failures"] for one in runs)
        if new["p99"] >= best: return f"p99 {new['p99']} s does not beat the old code's best, {best} s"
        if failures > 3 * usual("failures"):                 # its 3 runs can no longer average as few as the old ones
            return f"more requests fail: {failures} in {len(runs)} of its runs, against {usual('failures'):.1f} a run before"
        if new["cost"] > 1.1 * usual("cost"):
            return f"an answer costs over 10% more: ${new['cost']:.4f} against ${usual('cost'):.4f}"
        if new["words"] < 0.8 * usual("words"):
            return f"the typical answer is over a fifth shorter: {new['words']} words against {usual('words'):.0f}"
        if new["code"] < 0.8 * usual("code"):
            return f"over a fifth fewer answers show code: {new['code']:.0%} against {usual('code'):.0%}"
        scores = [one["quality"] for one in runs]             # the share of the quality questions each run passed
        if round(sum(scores) + 3 - len(runs), 6) < round(3 * usual("quality"), 6):  # 3 runs can't average the old score
            return f"fewer quality questions pass: {sum(scores) / len(runs):.0%} a run, against {usual('quality'):.0%} before"


if any(line["undone"] is None for line in read("log.jsonl")):  # old.jsonl measured the code before the kept change
    sys.exit("NOT A TRY, a change was kept, so the night is over: judge the next change in a new folder, against 3 runs of the kept code")
start = git("rev-parse", "HEAD").stdout.strip()
base = sorted({one.get("commit", "no commit")[:12] for one in old})
if old and base != [start[:12]]:
    sys.exit(f"NOT A TRY, the repo is at commit {start[:12]}, and the runs in old.jsonl name {', '.join(base)}: nothing judged the commits between "
             f"them. git reset --soft {base[0]} undoes those commits and keeps their changes in the repo, uncommitted, for a try")
if not os.access("measure.sh", os.X_OK): sys.exit("NOT A TRY, measure.sh is not beside decide.py, or can't run: chmod +x measure.sh")
if found := stand_ins(): sys.exit("NOT A TRY, remove these first, Python would run them in place of a file in but_not: " + ", ".join(found))
unseen = [line[2:] for line in git("ls-files", "-v", "-z", ":/").stdout.split("\0") if line[:1] not in ("", "H")]
unseen = [path for path in unseen if os.path.lexists(os.path.join(REPO, path))]  # one a sparse checkout left out isn't on the disk
if unseen: sys.exit("NOT A TRY, git was told not to look at these (git update-index), so a change to them doesn't show: " + ", ".join(unseen))
listed = git("status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").stdout.split("\0")
theirs = lambda path: path.startswith(MAY_CHANGE) and not any((path + "/").startswith(os.path.join(one, "")) for one in BUT_NOT)
loose = [entry[3:] for entry in listed if entry and not theirs(entry[3:])]
if loose: sys.exit("NOT A TRY, move, commit or ignore these first: " + ", ".join(loose))  # an undo would delete them
git("add", "-A")
commit = git("-c", "commit.gpgsign=false", "commit", "--no-verify", "-m", sys.argv[1])  # CHECK is the gate, not a hook
if commit.returncode: sys.exit("NOT A TRY, git made no commit: " + last(commit))
tried = git("rev-parse", "HEAD").stdout.strip()
try: why = why_undo()
except NotATry as refused:
    git("reset", "-q", start)                                # the commit goes, the change stays on disk
    sys.exit(f"NOT A TRY, {refused}. The change is back in the repo, uncommitted.")
except KeyboardInterrupt: why = "it was stopped before its verdict"
except Exception as error: why = f"it could not be judged: {error!r}"
if why: undo()
with open("log.jsonl", "a") as log:
    log.write(json.dumps({"change": sys.argv[1], "at": time.strftime("%Y-%m-%dT%H:%M%z"), "commit": tried, "undone": why,
                          "runs": runs, "usd": paid(), "sha256": judge, "diff": git("diff", start, tried).stdout[:20000]}) + "\n")
if why: print(f"UNDONE: {why}\nThe change is saved in commit {tried[:12]}; git cherry-pick --no-commit {tried[:12]} puts it back.")
else:
    print("KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held")
    if blind := [key for key in ("cost", "words", "code", "quality") if not any(one[key] for one in old + runs)]:
        print(f"Not measured, 0 in every run, so these guards checked nothing: {', '.join(blind)}")
    print("The old runs were made earlier: before you merge, measure the old code once more, at this hour")
sys.exit(1 if why else 0)
