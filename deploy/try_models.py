"""Ask a private gateway on Cloud Run for one short answer from each model, whole and streamed, and say whether all 4 came.

    python3 deploy/try_models.py https://llm-gateway-new-....run.app 12 PROJECT llm-gateway-new llm-gateway-new-00002-abc

It tries again for up to 12 minutes what doesn't come. The last word is the version of the service that has to give the answers.

deploy/cloud-run.sh narrow runs it after it gives a service the narrow role. The 4 calls prove that the role is enough: a call
Google refuses fails inside the gateway, and the other model may answer in its place, so an answer that needed a fallback counts as
refused. Google says a role takes about 2 minutes to work and sometimes over 7, so what doesn't come is asked again every 30 seconds.
Refusals are free. From the first answer of any model the role works, and answers cost money: then what is left gets 3 more tries. When
all 4 came, all 4 are asked again, 3 tries each at most, because an old version of the service may have answered in the first seconds after
a move. An old version can answer the second time too, on the account it had, so the service's log has the last word: the line of each of the
last 4 answers names the version that gave it. A line that isn't there after 3 minutes counts as no proof.

The most it can spend in one start: 12 requests that may be billed, each one that brought an answer or took over 10 seconds. Then it stops, and
says so. A second start counts from 0 again. Reading the log asks no model.
Exit code 0 when all 4 came twice and the version named gave the last 4, 1 when one didn't come, 3 when all came and the log doesn't show who
gave them. It stops by itself when the command that started it is gone. It needs gcloud, signed in, and curl.
"""
import json
import os
import re
import subprocess
import sys
import time

WAIT_S = float(os.environ.get("TRY_AGAIN_S", "30"))
MOST_BILLED = 12      # requests that may be billed, over the whole run
MORE_TRIES = 3        # for what is left, once a model has answered
QUICK_S = 10.0        # a refusal comes back in a moment; a slower failure may have reached a model
AGAIN_MIN = 3.0       # for the second time all 4 are asked
LOG_S = float(os.environ.get("LOG_WAIT_S", "180"))  # for the log lines of the last 4 answers
CALLS = [(quality, stream) for quality in ("fast", "best") for stream in (False, True)]


class Stop(Exception):
    """No more requests: the reason."""


class NoProof(Stop):
    """All 4 came, and the log doesn't show that the version under test gave them."""


def outcome(text, stream):
    """The last thing the gateway said, as a dict: a whole answer's body, or a stream's last event with its name."""
    if not stream:
        return json.loads(text)
    name, last = None, {}
    for line in text.splitlines():
        if line.startswith("event: "):
            name = line[len("event: "):]
        elif line.startswith("data: "):
            last = {"event": name, **json.loads(line[len("data: "):])}
    return last or json.loads(text)  # no event: a plain 400, 422 or 502


def ask(url, quality, stream):
    """(what came instead, or None when the model asked for answered by itself; whether a model answered at all; the request's id)"""
    token = subprocess.run(["gcloud", "auth", "print-identity-token"], capture_output=True, text=True)
    if token.returncode:
        return "gcloud gave no identity token: sign in with gcloud auth login", False, None
    question = f"Name one color. This is try {time.time():.3f}."  # a new question each time, so no answer comes from the cache
    body = json.dumps({"prompt": question, "quality": quality, "max_tokens": 64, "stream": stream})
    # The token goes in on stdin, so it shows in no list of running programs.
    r = subprocess.run(["curl", "-sS", "--config", "-", "-m", "200", "-w", "\n%{http_code}", "-H", "content-type: application/json",
                        "-d", body, url.rstrip("/") + "/v1/generate"],
                       input=f'header = "Authorization: Bearer {token.stdout.strip()}"\n', capture_output=True, text=True)
    if r.returncode:
        return f"no reply: {r.stderr.strip()[:200]}", False, None
    text, _, status = r.stdout.rpartition("\n")
    try:
        said = outcome(text, stream)
    except ValueError:
        return f"status {status}, and no answer of the gateway's", status == "200", None
    if status != "200" or said.get("error"):
        return f"status {status}, {said.get('error')}", status == "200", None
    if said.get("fallback"):
        return f"{said.get('model')} answered in its place", True, None
    known = re.fullmatch(r"[A-Za-z0-9._-]{1,64}", str(said.get("request_id")))  # it goes into the question to the log
    if said.get("cached") or (stream and said.get("event") != "done") or not known:
        return "an answer that proves nothing: " + json.dumps(said)[:200], True, None
    return None, True, said["request_id"]


def who_answered(project, service, ids):
    """{request id: the version that answered it}, for the ids the service's log holds by now."""
    asked = " OR ".join(f'jsonPayload.request_id="{i}"' for i in ids)
    r = subprocess.run(["gcloud", "logging", "read", f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service}" '
                        f"AND ({asked})", f"--project={project}", "--freshness=1h", "--format=json"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise ValueError(r.stderr.strip()[-200:])
    return {line["jsonPayload"]["request_id"]: line["resource"]["labels"]["revision_name"] for line in json.loads(r.stdout)}


class Tries:
    def __init__(self, url):
        self.url, self.billed, self.parent = url, 0, os.getppid()
        self.ids = {}  # the id of the last good answer to each of the 4

    def go_on(self):
        if os.getppid() != self.parent:
            raise Stop("the command that started this is gone")

    def one(self, quality, stream, until):
        self.go_on()
        if self.billed >= MOST_BILLED:
            raise Stop(f"{self.billed} requests that may be billed, the most this makes")
        if time.monotonic() > until:
            raise Stop("the time is over")
        began = time.monotonic()
        wrong, answered, request_id = ask(self.url, quality, stream)
        if not wrong:
            self.ids[quality, stream] = request_id
        self.billed += answered or time.monotonic() - began > QUICK_S
        print(f"{time.strftime('%H:%M:%S')} {quality}, {'streamed' if stream else 'whole'}: {wrong or 'it answered'}", flush=True)
        return wrong, answered

    def all_4(self, minutes, works):
        """True when each of the 4 came. ``works``: a model has answered already, so the tries are counted."""
        until, left, more = time.monotonic() + minutes * 60, CALLS, MORE_TRIES
        while True:
            still, counted = [], works
            for quality, stream in left:
                wrong, answered = self.one(quality, stream, until)
                works = works or answered
                if wrong:
                    still.append((quality, stream))
            if not still:
                return True
            left = still
            if counted:
                more -= 1
            if works and more <= 0:
                raise Stop(f"a model answers, and {len(left)} of the 4 never came in {MORE_TRIES} more tries")
            if time.monotonic() + WAIT_S > until:
                raise Stop(f"{len(left)} of the 4 never came")
            time.sleep(WAIT_S)

    def came_from(self, project, service, version):
        """Return when the log says that ``version`` gave the last answer to each of the 4. Lines take a moment to arrive."""
        until, ids = time.monotonic() + LOG_S, list(self.ids.values())
        while True:
            self.go_on()
            why = ""
            try:
                gave = who_answered(project, service, ids)
            except (ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
                gave, why = {}, f" ({type(e).__name__}: {e})"
            others = sorted({v for v in gave.values() if v != version})
            if others:
                raise NoProof(f"the log says {', '.join(others)} gave an answer, and it had to be {version}")
            if set(gave) == set(ids):
                return
            if time.monotonic() > until:
                raise NoProof(f"the log names the version for {len(gave)} of the last {len(ids)} answers{why}")
            time.sleep(min(WAIT_S, 10))


def main(argv):
    if len(argv) != 5:
        sys.exit("usage: python3 deploy/try_models.py URL MINUTES PROJECT SERVICE VERSION")
    tries = Tries(argv[0])
    try:
        print(f"this start makes {MOST_BILLED} requests that may be billed at most; a second start counts from 0 again", flush=True)
        tries.all_4(float(argv[1]), works=False)
        print("all 4 came; once more", flush=True)
        tries.all_4(AGAIN_MIN, works=True)
        tries.came_from(*argv[2:])
    except Stop as why:
        print(f"stopped: {why}. Requests that may be billed: {tries.billed}")
        return 3 if isinstance(why, NoProof) else 1
    print(f"all 4 came twice, the last 4 from {argv[4]}: each model answered by itself, whole and streamed. "
          f"Requests that may be billed: {tries.billed}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
