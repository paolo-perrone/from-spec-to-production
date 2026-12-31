"""deploy/cloud-run.sh narrow, on stand-ins for gcloud and for the service: no account is touched and no model is called.

The stand-in gcloud keeps accounts, roles and grants in a file, and the stand-in service answers by what its account holds there, with the
bodies SPEC.md gives a caller. It writes one log line per request, which names the version that answered. What Google really refuses is not known here: only the real service shows it.
"""
import json
import os
import pty
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHARED, OWN = "llm-gateway@p.iam.gserviceaccount.com", "llm-gateway-new@p.iam.gserviceaccount.com"
WIDE, NARROW = "roles/aiplatform.user", "projects/p/roles/llmGatewayModelCall"
PREDICT = "aiplatform.endpoints.predict"

GCLOUD = '''#!{python}
import json, os, re, sys, time
path = os.environ["STATE"]; s = json.load(open(path)); a = sys.argv[1:]
flags = dict(x[2:].split("=", 1) for x in a if x.startswith("--") and "=" in x)
words = [x for x in a if not x.startswith("--")]
verb = " ".join(words[:3]); name = words[3] if len(words) > 3 else None
read = "describe" in words or "get-iam-policy" in words or words[0] in ("auth", "logging")
if not read: s["log"].append(" ".join(a))
def end(code=0, out=None):
    if out is not None: print(out)
    if words[0] not in ("auth", "logging"):  # these 2 can still run beside a move of the service
        with open(path + ".new", "w") as f: json.dump(s, f)
        os.replace(path + ".new", path)
    sys.exit(code)
member = flags.get("member", "").replace("serviceAccount:", "")
if words[:2] == ["auth", "print-identity-token"]: end(0, "a-token")
if words[:2] == ["logging", "read"]:
    if s.get("log_fails"): print("no permission to read the log", file=sys.stderr); end(1)
    lines = [json.loads(x) for x in open(path + ".lines")]
    wanted = set(re.findall('request_id="([^"]+)"', words[2])); service = re.search('service_name="([^"]+)"', words[2])[1]
    end(0, json.dumps([x for x in lines if x["jsonPayload"]["request_id"] in wanted and x["due"] <= time.time()
                       and x["resource"]["labels"]["service_name"] == service]))
if verb == "run services describe":
    if name not in s["services"]: end(1)
    if flags["format"] != "json": end(0, s["url"])
    v = s["versions"]; n = len(v)
    s["looks"] = s.get("looks", 0) + 1
    time.sleep(s.get("look_takes", 0))
    pinned = s.get("pinned") or (s.get("pinned_from_look") and s["looks"] >= s["pinned_from_look"])
    end(0, json.dumps({{"metadata": {{"generation": n}}, "spec": {{"template": {{"spec": {{"serviceAccountName": v[-1]}}}}}},
        "status": {{"observedGeneration": n, "latestCreatedRevisionName": f"v{{n}}", "latestReadyRevisionName": f"v{{n}}",
                   "traffic": [{{"revisionName": "v1" if pinned else f"v{{n}}", "percent": 100}}, {{"revisionName": "v1", "tag": "old"}}]}}}}))
if verb == "run services update":
    print("a line of gcloud's own", flush=True)
    if s.get("move_takes"): time.sleep(s["move_takes"])
    s["services"][name] = flags["service-account"]; s["versions"].append(flags["service-account"]); end(s.get("update_fails", 0))
if verb == "run services delete": del s["services"][name]; end()
if verb == "iam roles describe": end(0, "True" if s["roles"][name]["deleted"] else "") if name in s["roles"] else end(1)
if verb == "iam roles undelete": s["roles"][name]["deleted"] = False; end()
if verb in ("iam roles create", "iam roles update"):
    if (name in s["roles"]) == (words[2] == "create"): end(1)
    s["roles"][name] = {{"deleted": False, "permissions": flags["permissions"].split(",")}}; end()
if verb == "iam service-accounts describe": end(0, s["accounts"][name]) if name in s["accounts"] else end(1)
if verb == "iam service-accounts create": s["accounts"][name + "@p.iam.gserviceaccount.com"] = flags["display-name"]; end()
if verb == "iam service-accounts delete": del s["accounts"][name]; end()
grant = [member, flags.get("role")]
if words[:2] == ["projects", "add-iam-policy-binding"]: s["grants"] += [] if grant in s["grants"] else [grant]; end()
if words[:2] == ["projects", "remove-iam-policy-binding"]: s["grants"].remove(grant); end()
if words[:2] == ["projects", "get-iam-policy"]:
    who = flags["filter"].split("serviceAccount:")[1]; end(0, "\\n".join(r for m, r in s["grants"] if m == who))
sys.exit("the stand-in gcloud doesn't know: " + " ".join(a))
'''


class World:
    """One made-up project: what gcloud changed in it, and a service that answers by what its account may do."""

    def __init__(self, folder):
        self.path, self.asked, self.needs, self.late = folder / "state.json", [], {}, 0
        self.answers, self.hold_s, self.old = 0, 0.0, False
        self.old_answers = set()  # which requests, counted from 1, the old version still takes although Google reports the new one at 100%
        self.lost_lines, self.line_takes = set(), 0.0
        self.lines = Path(f"{self.path}.lines")
        self.lines.write_text("")
        bin_ = folder / "bin"
        bin_.mkdir()
        (bin_ / "gcloud").write_text(GCLOUD.format(python=sys.executable))
        (bin_ / "gcloud").chmod(0o755)
        self.env = {**{k: v for k, v in os.environ.items() if k not in ("DRY_RUN", "REGION", "SERVICE")}, "PATH": f"{bin_}:{os.environ['PATH']}",
                    "STATE": str(self.path), "SERVICE": "llm-gateway-new", "TRY_AGAIN_S": "0.05", "WAIT_MIN": "0.05", "LOG_WAIT_S": "1.5",
                    "NARROW_LOG": str(folder / "way-back.log")}
        world = self

        class Service(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                world.asked.append((body["quality"], body["stream"], body["prompt"], self.headers["Authorization"]))
                n = len(world.asked)
                time.sleep(world.hold_s)
                versions = world.state["versions"]
                world.old = n in world.old_answers
                status, said = world.answer(body)
                said["request_id"] = f"r{n}"
                if n not in world.lost_lines:
                    with world.lines.open("a") as f:
                        f.write(json.dumps({"due": time.time() + world.line_takes, "jsonPayload": {"request_id": f"r{n}"}, "resource": {"labels": {
                            "service_name": "llm-gateway-new", "revision_name": "v1" if world.old else f"v{len(versions)}"}}}) + "\n")
                world.answers += status == 200
                data = json.dumps(said).encode()
                if status == 200 and body["stream"]:
                    data = b'event: delta\ndata: {"text": "Red"}\n\nevent: done\ndata: ' + data + b"\n\n"
                self.send_response(status)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.save({"url": f"http://127.0.0.1:{self.server.server_address[1]}", "services": {"llm-gateway": SHARED, "llm-gateway-new": SHARED},
                   "roles": {}, "accounts": {SHARED: "llm-gateway on Cloud Run"}, "grants": [[SHARED, WIDE]], "log": [], "versions": [SHARED]})

    def save(self, state):
        self.path.write_text(json.dumps(state))

    @property
    def state(self):
        return json.loads(self.path.read_text())

    def may(self, model, stream):
        s = self.state
        account = s["versions"][0] if s.get("pinned") or self.old else s["services"]["llm-gateway-new"]
        held = {r for m, r in s["grants"] if m == account}
        if WIDE in held:
            return True
        permissions = {p for r in held for p in s["roles"][r.split("/")[-1]]["permissions"]}
        return self.needs.get((model, stream), {PREDICT}) <= permissions

    def answer(self, body):
        """What the gateway of SPEC.md tells its caller: a refusal is hidden behind a fallback, or behind a 502."""
        if self.late > 0:
            self.late -= 1
            return 502, {"error": "upstream_unavailable", "request_id": "r"}
        first, other = ("strong", "fast") if body["quality"] == "best" else ("fast", "strong")
        for model in (first, other):
            if self.may(model, body["stream"]):
                return 200, {"model": model, "cached": False, "fallback": model != first, "request_id": "r"}
        return 502, {"error": "upstream_unavailable", "request_id": "r"}

    def run(self, cmd, **env):
        return subprocess.run(["bash", str(ROOT / "deploy" / "cloud-run.sh"), cmd, "p"], env={**self.env, **env}, capture_output=True, text=True, timeout=60)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.server.shutdown()


def start(world, moving_back_takes=0.0, output=subprocess.DEVNULL, first=(), **env):
    """narrow in a session of its own, once its first question is on its way. Returns the running script."""
    script = subprocess.Popen([*first, "bash", str(ROOT / "deploy" / "cloud-run.sh"), "narrow", "p"], env={**world.env, "WAIT_MIN": "1", **env},
                              stdin=output, stdout=output, stderr=output, start_new_session=True)
    while not world.asked:
        assert script.poll() is None
        time.sleep(0.02)
    world.save({**world.state, "move_takes": moving_back_takes})
    return script


def way_back(world):
    """The last word of the file narrow writes for when nobody sees its output."""
    return Path(world.env["NARROW_LOG"]).read_text().strip().splitlines()[-1]


def live_is_untouched(world):
    s = world.state
    return s["services"]["llm-gateway"] == SHARED and s["accounts"][SHARED] == "llm-gateway on Cloud Run" and \
        [r for m, r in s["grants"] if m == SHARED] == [WIDE] and not any(SHARED in line and "run services update llm-gateway-new" not in line for line in s["log"])


def test_the_new_service_gets_one_permission_and_the_live_one_is_untouched(world):
    said = world.run("narrow")
    assert said.returncode == 0 and "OK: llm-gateway-new runs as " + OWN in said.stdout, said.stdout + said.stderr
    s = world.state
    assert s["services"]["llm-gateway-new"] == OWN
    assert [r for m, r in s["grants"] if m == OWN] == [NARROW]
    assert s["roles"]["llmGatewayModelCall"]["permissions"] == [PREDICT]
    assert live_is_untouched(world)
    assert said.stdout.strip().splitlines()[-1].startswith("OK: ") and "v2 gave the last 4 answers" in said.stdout
    assert [a[:2] for a in world.asked] == [("fast", False), ("fast", True), ("best", False), ("best", True)] * 2
    assert {a[3] for a in world.asked} == {"Bearer a-token"} and len({a[2] for a in world.asked}) == 8


@pytest.mark.parametrize("refused", [[("strong", False), ("strong", True)], [("fast", True), ("strong", True)],
                                     [(m, s) for m in ("fast", "strong") for s in (False, True)]])
def test_a_refused_call_puts_the_service_back_on_the_shared_account(world, refused):
    world.needs = {call: {PREDICT, "aiplatform.something.else"} for call in refused}
    said = world.run("narrow")
    assert said.returncode == 1 and "NOT ENOUGH" in said.stderr and "ClientError 403" in said.stderr
    assert said.stderr.strip().splitlines()[-1].startswith("PUT BACK: llm-gateway-new") and "PUT BACK" in way_back(world)
    assert world.answers <= 4 + 3 * len(refused) <= 12 or len(refused) == 4 and world.answers == 0  # what it can cost
    assert world.state["services"]["llm-gateway-new"] == SHARED
    assert live_is_untouched(world)


def test_a_role_that_takes_time_to_work_is_waited_for_and_only_what_failed_is_asked_again(world):
    world.late = 3
    said = world.run("narrow")
    assert said.returncode == 0, said.stdout + said.stderr
    assert len(world.asked) == 11  # 4, then the 3 that came back empty, then all 4 once more


def test_a_second_run_changes_a_role_that_exists_back_to_one_permission(world):
    s = world.state
    s["roles"]["llmGatewayModelCall"] = {"deleted": True, "permissions": [PREDICT, "aiplatform.endpoints.delete"]}
    world.save(s)
    assert world.run("narrow").returncode == 0 and world.run("narrow").returncode == 0
    assert world.state["roles"]["llmGatewayModelCall"] == {"deleted": False, "permissions": [PREDICT]}


def test_it_stops_before_the_service_changes_when_the_account_is_anothers_or_holds_more(world):
    s = world.state
    s["accounts"][OWN] = "the billing team's"
    world.save(s)
    said = world.run("narrow")
    assert said.returncode == 1 and "this script didn't make it" in said.stderr
    s["accounts"][OWN], s["log"] = "only a model call, for llm-gateway-new", []
    s["grants"].append([OWN, "roles/editor"])
    world.save(s)
    said = world.run("narrow")
    assert said.returncode == 1 and "alone, and it holds" in said.stderr
    assert world.state["services"]["llm-gateway-new"] == SHARED and world.asked == []


def test_an_update_that_fails_is_put_back(world):
    s = world.state
    s["update_fails"] = 1
    world.save(s)
    said = world.run("narrow")
    assert said.returncode == 1 and "NOT PUT BACK" in said.stderr and world.asked == []  # the stand-in fails both ways, and it says so


def test_the_live_service_is_refused_and_so_is_one_that_is_not_there(world):
    for cmd in ("narrow", "widen"):
        for name in ("llm-gateway", "llm-gateway ", "llm-gateway\n", "LLM-gateway", "projects/p/locations/us-central1/services/llm-gateway", "gw"):
            assert world.run(cmd, SERVICE=name).returncode == 2, (cmd, name)
    assert world.run("narrow", SERVICE="llm-gateway-none").returncode == 1
    assert world.state["log"] == []


def test_widen_goes_back_and_undo_removes_only_what_narrow_made(world):
    assert world.run("narrow").returncode == 0
    assert world.run("widen").returncode == 0 and world.state["services"]["llm-gateway-new"] == SHARED
    assert world.run("undo").returncode == 0
    s = world.state
    assert "llm-gateway-new" not in s["services"] and OWN not in s["accounts"] and s["grants"] == [[SHARED, WIDE]]
    assert live_is_untouched(world)


def test_undo_leaves_an_account_narrow_did_not_make(world):
    s = world.state
    s["accounts"][OWN] = "the billing team's"
    world.save(s)
    assert world.run("undo").returncode == 0
    assert world.state["accounts"][OWN] == "the billing team's"


def test_the_commands_are_printed_and_none_is_run(world):
    said = world.run("narrow", DRY_RUN="1")
    assert said.returncode == 0 and "--permissions=aiplatform.endpoints.predict" in said.stdout and "roles/aiplatform.user" not in said.stdout
    assert world.state["log"] == [] and world.asked == []


def test_an_old_version_that_still_takes_the_traffic_is_no_proof(world):
    """The old version runs on the wide account and answers everything, so 4 good answers would prove nothing."""
    world.save({**world.state, "pinned": True})
    world.needs = {(m, s): {"aiplatform.something.else"} for m in ("fast", "strong") for s in (False, True)}
    said = world.run("narrow")
    assert said.returncode == 1 and "should take every request" in said.stderr and "OK:" not in said.stdout
    assert world.asked == [] and world.state["services"]["llm-gateway-new"] == SHARED


def test_traffic_that_moves_away_during_the_calls_is_seen_at_the_end(world):
    world.save({**world.state, "pinned_from_look": 2})
    said = world.run("narrow")
    assert said.returncode == 1 and "should take every request" in said.stderr and "OK:" not in said.stdout
    assert world.state["services"]["llm-gateway-new"] == SHARED


def test_a_role_that_stops_working_between_the_2_rounds_is_put_back(world):
    real, count = world.answer, []

    def fails_after_4(body):
        count.append(1)
        return real(body) if len(count) <= 4 else (502, {"error": "upstream_unavailable", "request_id": "r"})
    world.answer = fails_after_4
    said = world.run("narrow")
    assert said.returncode == 1 and world.answers == 4 and world.state["services"]["llm-gateway-new"] == SHARED
    assert len(world.asked) == 4 + 4 * 3  # the second round gets its first try and 2 more


def test_it_never_makes_more_than_12_requests_that_may_be_billed(world):
    """The worst order of answers: each call comes only on its last try, then the second round goes wrong too."""
    count = []

    def other_first(body):
        count.append(1)
        return 200, {"model": "x", "cached": False, "fallback": len(count) <= 9 or len(count) > 12, "request_id": "r"}
    world.answer = other_first
    said = world.run("narrow")
    assert said.returncode == 1 and world.answers <= 12, said.stdout


@pytest.mark.parametrize("how", [signal.SIGHUP, signal.SIGTERM, signal.SIGINT])
def test_a_closed_window_or_a_stop_puts_the_service_back_at_once(world, how):
    world.hold_s = 1.5
    script = subprocess.Popen(["bash", str(ROOT / "deploy" / "cloud-run.sh"), "narrow", "p"], env={**world.env, "WAIT_MIN": "1"}, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, start_new_session=True)
    while not world.asked:
        time.sleep(0.02)
    assert world.state["services"]["llm-gateway-new"] == OWN
    began = time.monotonic()
    script.send_signal(how)
    script.wait(timeout=30)
    took = time.monotonic() - began
    assert script.returncode == 1 and world.state["services"]["llm-gateway-new"] == SHARED
    assert took < 1.4  # it doesn't wait for the answer that is on its way
    asked = len(world.asked)
    time.sleep(3.5)
    assert len(world.asked) <= asked + 1  # and nothing goes on asking behind it
    assert live_is_untouched(world)


# The second check, 2026-12-26: 3 faults, each with the tests that fail without its fix.

ALL = [(m, s) for m in ("fast", "strong") for s in (False, True)]


@pytest.mark.parametrize("old", [set(range(1, 9)), {8}])
def test_answers_of_an_old_version_are_no_proof_even_when_google_reports_the_new_one(world, old):
    """Fault 1. Google says the newest version takes every request, and the old one, on its wide account, still gives an answer."""
    world.old_answers = old
    if len(old) == 8:
        world.needs = {call: {"aiplatform.something.else"} for call in ALL}  # one permission is not enough, and no answer shows it
    said = world.run("narrow")
    assert said.returncode == 1 and "OK:" not in said.stdout and "the log says v1 gave an answer, and it had to be v2" in said.stdout
    assert "NOT PROVEN" in said.stderr and "NOT ENOUGH" not in said.stderr  # it isn't the permission that failed
    assert len(world.asked) == 8 and world.state["services"]["llm-gateway-new"] == SHARED and live_is_untouched(world)


def test_an_old_version_that_answers_only_the_first_time_does_no_harm(world):
    world.old_answers = {1, 2, 3, 4}
    assert world.run("narrow").returncode == 0 and world.state["services"]["llm-gateway-new"] == OWN


def test_a_log_line_that_is_late_is_waited_for(world):
    world.line_takes = 0.8
    assert world.run("narrow", LOG_WAIT_S="20").returncode == 0 and world.state["services"]["llm-gateway-new"] == OWN


@pytest.mark.parametrize("log", ["a line is missing", "the log can't be read"])
def test_a_log_that_does_not_name_the_version_is_no_proof(world, log):
    if log == "a line is missing":
        world.lost_lines = {6}
    else:
        world.save({**world.state, "log_fails": True})
    said = world.run("narrow")
    assert said.returncode == 1 and "OK:" not in said.stdout and "NOT PROVEN" in said.stderr
    assert ("for 3 of the last 4" if log == "a line is missing" else "no permission to read the log") in said.stdout
    assert world.state["services"]["llm-gateway-new"] == SHARED


def test_a_version_that_comes_during_the_calls_is_not_proven_by_them(world):
    real = world.answer

    def then_a_new_one(body):
        if len(world.asked) == 8:
            world.save({**world.state, "versions": [*world.state["versions"], OWN]})  # the answer itself is still v2's
        return real(body)
    world.answer = then_a_new_one
    said = world.run("narrow")
    assert said.returncode == 1 and "v3 came during the calls" in said.stderr and world.state["services"]["llm-gateway-new"] == SHARED


def test_a_closed_terminal_puts_the_service_back(world):
    """Fault 2. The terminal is really gone: a hangup comes, and every line printed after it fails."""
    world.hold_s = 0.5
    ours, theirs = pty.openpty()
    script = start(world, output=theirs, first=[sys.executable, "-c", "import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
                                                "os.execvp(sys.argv[1], sys.argv[1:])"])
    os.close(theirs)
    os.close(ours)
    script.wait(timeout=30)
    assert world.state["services"]["llm-gateway-new"] == SHARED and " PUT BACK: " in way_back(world)
    assert live_is_untouched(world)


@pytest.mark.parametrize("then", ["nothing", "a stop", "a refused role"])
def test_an_output_nobody_reads_puts_the_service_back(world, then):
    world.hold_s = 0.5
    if then == "a refused role":
        world.needs = {call: {"aiplatform.something.else"} for call in ALL}
    ours, theirs = os.pipe()
    script = start(world, output=theirs, WAIT_MIN="0.05")
    os.close(theirs)
    os.close(ours)
    if then == "a stop":
        script.send_signal(signal.SIGTERM)
    script.wait(timeout=30)
    assert script.returncode == 1 and world.state["services"]["llm-gateway-new"] == SHARED and " PUT BACK: " in way_back(world)


def test_an_ok_that_nobody_can_read_is_put_back(world):
    """The output dies after the last line of the questions, so the first line that fails is the OK itself."""
    ours, theirs = os.pipe()
    world.hold_s = 0.3
    script = start(world, output=theirs)
    os.close(theirs)
    world.save({**world.state, "look_takes": 1.0})  # the look at the traffic that comes between the 2
    said = b""
    while b"all 4 came twice" not in said:
        got = os.read(ours, 4096)
        assert got, said
        said += got
    os.close(ours)
    script.wait(timeout=30)
    assert script.returncode == 1 and world.state["services"]["llm-gateway-new"] == SHARED and " PUT BACK: " in way_back(world)


def test_killed_in_the_way_back_its_last_word_is_not_that_all_is_well(world, tmp_path):
    with (tmp_path / "out").open("w+") as out:
        world.hold_s = 5
        script = start(world, moving_back_takes=3, output=out)
        script.send_signal(signal.SIGTERM)
        time.sleep(1)
        os.killpg(script.pid, signal.SIGKILL)
        script.wait()
        assert world.state["services"]["llm-gateway-new"] == OWN  # it isn't back
        for said in ((tmp_path / "out").read_text(), Path(world.env["NARROW_LOG"]).read_text()):
            assert "Not done yet" in said and "PUT BACK" not in said and "back to the shared account" not in said


def test_after_a_stop_no_question_is_asked_while_the_service_moves(world):
    world.hold_s = 0.2
    script = start(world, moving_back_takes=3)
    asked = len(world.asked)
    script.send_signal(signal.SIGTERM)
    script.wait(timeout=30)
    assert len(world.asked) <= asked + 1  # the one that was on its way
    assert world.state["services"]["llm-gateway-new"] == SHARED and " PUT BACK: " in way_back(world)


def test_a_way_back_that_cannot_be_written_down_stops_it_before_the_service_changes(world):
    said = world.run("narrow", NARROW_LOG="/nowhere/way-back.log")
    assert said.returncode == 1 and "is unchanged" in said.stderr and world.asked == []
    assert not any("run services update" in line for line in world.state["log"])


def test_a_second_start_counts_from_0_again_and_each_start_says_so(world):
    """Fault 3. 2 planned starts can bill 24 requests, so the plan has to hold the most of both."""
    world.answer = lambda body: (200, {"model": "x", "cached": False, "fallback": len(world.asked) % 12 not in (4, 8, 10, 11), "request_id": "r"})
    for start_ in (1, 2):
        before = world.answers
        said = world.run("narrow")
        assert said.returncode == 1 and 0 < world.answers - before <= 12
        assert "this start makes 12 requests that may be billed at most; a second start counts from 0 again" in said.stdout
    assert world.answers > 12  # over what one start may bill
