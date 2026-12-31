# Is your service ready?

This page is the repo's own. It was built beside Part 8, [How to Catch What Your Coding Agent's Tests Miss](https://theaiengineer.substack.com/p/how-to-catch-what-your-coding-agents), and the issue doesn't teach it. Here "ready" is a command. It reads a bar you
wrote and the waits of real requests, and it exits 0 only when every line of the bar is met. This page puts it on a service of yours.

> Status: on 2026-12-25 we ran every command of steps 1 to 5 from this page in an empty folder, on macOS, except the Cloud Run ones.
> Step 1 ran on another team's public log, step 5 on a made-up service, and no model was called. The nginx form read lines a real
> nginx wrote, and step 3's other forms read lines we made up. Of the Cloud Run commands, only the one
> for the course's gateway in step 5 has run, on 2026-12-26. Step 3's, and step 5's for a service of yours, never have.

1. [Run it on another team's log](#1-run-it-on-another-teams-log), 2 minutes
2. [Write your bar](#2-write-your-bar-each-line-with-its-source), before you look at your numbers
3. [Turn your log into one wait per line](#3-turn-your-log-into-one-wait-per-line)
4. [Read the verdict](#4-read-the-verdict)
5. [Run a second copy beside the live one](#5-run-a-second-copy-beside-the-live-one)
6. [Close the line you missed](#6-close-the-line-you-missed)

Steps 1 to 4 need Python 3 and nothing else. Step 5 uses the course's benchmark, so it needs [the course's install](../README.md#find-your-part).

## 1. Run it on another team's log

From the top folder of your repo, copy the script and our bar. `course` is where you cloned the course repo:

```
course=../from-spec-to-production
git -C $course switch main
cp -n $course/ready.py $course/bar.json .
```

`bar.json` holds 3 lines, which README calls targets. Each one is a share and a limit in seconds, and `null` means the line only asks for an answer:

```json
{"starts in 10 s": [0.50, 10], "starts in 30 s": [0.99, 30], "answered": [0.99, null]}
```

The log is [BurstGPT](https://github.com/HPMLL/BurstGPT) (CC BY 4.0): real requests to GPT-3.5 and GPT-4, from
[a provider with over 3,000 users](https://arxiv.org/abs/2401.17644). It has a chat and an API, and we read the first day of the chat.
Save this as `to_waits.py`. For most logs, its `wait` is the only part that changes:

```python
import json, sys

def wait(line):
    asked_at, _, seconds, _, _, tokens, _, kind = line.strip().split(",")
    if kind != "Conversation log" or float(asked_at) >= 226 * 86400:
        return "skip"  # the API's requests, and the days after the first
    return None if tokens == "0" else float(seconds)  # an answer of 0 tokens is a failure in this log

for line in sys.stdin:
    seconds = wait(line)
    if seconds != "skip":
        print(json.dumps({"first_s": seconds}))
```

Then fetch the first 700 KB of the log, make the waits, and ask. `sed` drops the last line, which the download cuts in half:

```
curl -sL -r 0-699999 https://github.com/HPMLL/BurstGPT/releases/download/v2.0/BurstGPT_3.csv | sed '$d' > their-log.csv
python3 to_waits.py < their-log.csv > their-waits.jsonl
python3 ready.py bar.json their-waits.jsonl; echo "exit $?"
```

```text
starts in 10 s: 1188 of 1615 MET
starts in 30 s: 1336 of 1615 MISSED
answered: 1615 of 1635 CAN'T SAY
exit 1
```

By our bar, that chat wasn't ready on that day:

- **MET.** 74 in 100 answers came within 10 seconds, and the line asks for half.
- **MISSED.** 83 in 100 came within 30 seconds, and the line asks for 99.
- **CAN'T SAY.** 20 of 1,635 requests got no answer. That is over 1 in 100, by so little that chance could explain it. Can't say is a no.

One caution. This log times the whole answer, and we don't know whether the chat showed its words as they came. If it did, people
started reading sooner, so MET holds and MISSED may not. Step 3 has the rule for your own log.

## 2. Write your bar, each line with its source

Do this before you count anything. Once you know your numbers, you'll write a bar they pass.

1. **Name one person who waits on your service,** and what they do while they wait. "Users" is nobody.
2. **Write what that person needs as a count:** how many in 100 answers, within how many seconds. Use `null` when only getting an answer
   matters. Three lines are enough.
3. **Give each figure a source you didn't produce.** Take the first of these you can get: a figure from whoever owns the app, a study of
   people who wait, the limit of a platform your service runs behind, or a target another team published.
4. **Say which figures are borrowed.** A borrowed figure still beats none, because it was written by someone who hasn't seen your numbers.

The name in `bar.json` is free text, and it's what the script prints. The file has no room for a source, so put that in a `bar.md` beside
it. Ours, as a form to fill in:

```markdown
The person: someone in one of 5 internal apps who asks a question and waits for the answer.

| The line | Its source | Borrowed? |
|---|---|---|
| starts in 10 s: half the answers | Nielsen Norman Group: "10 seconds is about the limit for keeping the user's attention focused on the dialogue" https://www.nngroup.com/articles/response-times-3-important-limits/ | No, it's about people who wait |
| starts in 30 s: 99 in 100 | Heroku cuts off an app that has sent nothing: "an initial 30 second window to respond with a single byte" https://devcenter.heroku.com/articles/request-timeout | Yes, a platform's limit |
| answered: 99 in 100 | Google's reliability workbook, the target of its example web server. It adds that nobody has checked such figures against what users feel https://sre.google/workbook/slo-document/ | Yes, another team's target |

We had seen our own numbers when we wrote this: yes.
```

**Check that you have enough requests for the line you wrote.** This is the fewest that can print MET:

| Your line | None outside it | 1 outside it | 2 outside it |
|---|---|---|---|
| 50 in 100 | 5 | 8 | 11 |
| 90 in 100 | 29 | 46 | 61 |
| 95 in 100 | 59 | 93 | 124 |
| 99 in 100 | 299 | 473 | 628 |
| 999 in 1,000 | 2,995 | 4,742 | 6,294 |

A share of 1, every request, can't be shown by any count. The script stops on it with `ValueError`. Write 0.99 or 0.999.

Then commit both files, so the date shows that the bar came first:

```
git add bar.json bar.md && git commit -m "The bar, before the count"
```

## 3. Turn your log into one wait per line

`ready.py` reads one line per request: `{"first_s": 8.2}`, or `{"first_s": null}` when the person got no answer. Decide each request by
these rules:

| What happened | What to write |
|---|---|
| The person got the answer | The seconds they waited for its first words |
| An error, a timeout, an empty answer, an answer cut off halfway, or the person left | `null`. Never 0, and never left out |
| Not a person's question: a health check, another path, a bot | Nothing. Return `"skip"` |

**Which seconds?** Your own code knows when it sent the first words, so log that. When your log has only the time of the whole answer, use
it: nobody starts reading later than that. If your service sends its answer whole, both verdicts hold. If it streams, MET holds and
MISSED may not.

**Never use the time of the first byte.** A server that streams can send its headers at once and its words later. We built a small
one whose first words come after 2 seconds. nginx wrote 0.003 seconds for its headers, and `curl` 0.02 for the first byte.

Now change `wait` in `to_waits.py`. Pick the form nearest to your log.

**A log with one JSON object per line.** Put your own path, method and field names in. Lines that are no question are skipped: a startup
banner, another path, and the OPTIONS request a browser sends before the real one. If you
get no lines at all, your log names the path or the method differently. A `KeyError` names any other field to rename:

```python
def wait(line):
    try:
        r = json.loads(line)
    except ValueError:
        return "skip"
    if not isinstance(r, dict) or r.get("path") != "/api/ask" or r.get("method") != "POST":
        return "skip"
    return r["ms"] / 1000 if r["status"] == 200 else None
```

If your service streams, a person who leaves halfway can still be logged as a 200. Log whether each answer ended whole, and return `None`
for one that didn't.

**nginx in front of your service.** Its usual log holds no time, so add this line inside `http { }`, and name `waits` as the format of your
`access_log`:

```
log_format waits escape=json '{"path":"$uri","method":"$request_method","status":$status,"seconds":$request_time,"done":"$request_completion"}';
```

```python
def wait(line):
    try:
        r = json.loads(line)
    except ValueError:
        return "skip"  # lines from before you changed the format
    if r["path"] != "/api/ask" or r["method"] != "POST":
        return "skip"
    return r["seconds"] if r["status"] == 200 and r["done"] == "OK" else None
```

`done` matters. When we left a streamed answer after 1 second, nginx still wrote status 200 and 1.002 seconds. Without `done`, a person
who got half an answer counts as a quick success.

**Cloud Run.** Its request log holds the status and the time of the whole answer. We haven't run this line, and we don't know what it
logs for an answer the person left halfway:

```
gcloud logging read 'logName:"run.googleapis.com%2Frequests" AND resource.labels.service_name="my-service" AND httpRequest.requestMethod="POST" AND httpRequest.requestUrl:"/api/ask"' \
  --project=your-project-id --freshness=1d --limit=5000 --format='value(httpRequest.status,httpRequest.latency)' > my.log
```

```python
def wait(line):
    status, seconds = line.split()  # 200  8.213s
    return float(seconds.rstrip("s")) if status == "200" else None
```

**The question on one line and the answer on another.** Join them by the request's id. This form expects the path on the question's line and
the status on the answer's. Put it in place of `wait`, with your own names, and take out the method if your log holds none:

```python
import re
from datetime import datetime
asked = {}

def wait(line):
    try:
        r = json.loads(line)
        at = r["time"].replace("Z", "+00:00")
        at = re.sub(r"[.,](\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), at)  # this line and the next: Python before 3.11
        at = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", at)
        at = datetime.fromisoformat(at).timestamp()
    except (ValueError, KeyError, TypeError):
        return "skip"
    if r.get("event") == "asked" and r.get("path") == "/api/ask" and r.get("method") == "POST":
        asked[r["id"]] = at
    elif r.get("event") == "answered" and r["id"] in asked:
        seconds = at - asked.pop(r["id"])
        return seconds if r["status"] == 200 else None
    return "skip"
```

No lines at all means that a name, the path or the way your log writes the time is another one.

And add this as the last lines of the file, because a question with no answer is a lost one. A question asked just before the log ends
counts as lost too, so end the log at a quiet minute:

```python
for _ in asked:
    print(json.dumps({"first_s": None}))
```

**A log with no time in it.** No script can find it afterwards. Add it today: note the clock when a question arrives, and when its answer ends,
log the seconds until the first words left and whether it ended whole. Come back here after a day of traffic. Step 5 needs no log, so
you can do that one first.

**The course's gateway.** It has its own command, run from the course's folder: `python -m measure.waits GATEWAY.log > waits.jsonl`. It breaks 2 of the
rules above. A caller who hangs up on a streamed answer leaves no line in our log, so they are left out and not `null`: count the requests on the caller's
side too. And an answer cut off at the length limit, `"truncated": true`, counts as answered.

Then make the file, and check it before you believe it. The first number must be the requests you expect, and the second the ones that
failed. Find 1 failed request and 1 slow one in the log by hand, and see that each became the right line:

```
python3 to_waits.py < my.log > waits.jsonl
grep -c '' waits.jsonl; grep -c null waits.jsonl
```

`waits.jsonl` holds no question and no answer, so commit it with `ready.py` and `to_waits.py`. The log itself may hold both: keep it out of
the repo.

## 4. Read the verdict

Keep the output with its date. It's the "before" of whatever you build next:

```
mkdir -p scores; score=scores/$(date +%F-%H%M)-before.txt
python3 ready.py bar.json waits.jsonl > $score; echo "exit $?"; cat $score
```

| It says | What it means | What to do |
|---|---|---|
| `MET` | If the true share only just reached your line, chance would give a count this good less than 1 time in 20 | Leave it alone. More work here moves nothing the person feels |
| `MISSED` | The same, the other way | This line picks your next job: [step 6](#6-close-the-line-you-missed) |
| `CAN'T SAY` | Too few requests, or too close to the line | Count more days. Until then it's a no |

It exits 0 only when every line is MET, so a job that runs each morning on yesterday's log can fail on it.

What it can't tell you:

- **Whether the answers are right.** A quick wrong answer counts as MET.
- **How bad a bad hour is.** The verdicts treat each request on its own, and failures come in bunches. Count several days before you trust a
  MET, and name the days beside it.
- **Who gave up before asking.** They aren't in the log.

## 5. Run a second copy beside the live one

You can't judge a new version on yesterday's log, because it wasn't there. So run it beside the live one and send both the same questions,
in the same hours. The live service keeps its address and its traffic, and nobody's requests go to the copy.

**First, what the 2 share.** Give the copy its own:

- **Database, or one it can only read.** Else each test question is written among your users' data.
- **Queue, schedule and outgoing mail,** or switch them off in the copy. Else it takes jobs from the live one, or writes to your users.
- **Cache, empty.** An answer the live one stored comes back at once and makes the copy look fast.

They still share your model provider's limit and your bill. Every question is paid for twice, and if the test uses up the limit, your
live users are turned away. Send 2 at a time (`workers=2` in the script below), at a quiet hour.

**Start the copy on today's code.** The 2 are then equal, and whatever differs between them is chance. That is how far apart 2 runs land
before you have changed anything.

**One script does the rest.** It asks both the same questions, then reads your bar on each, then says whether the new one replaces the
old. Save it as `beside.sh`, beside `ready.py` and your `bar.json`:

```bash
# bash beside.sh NAME LIVE_URL COPY_URL
set -eu
course=../from-spec-to-production
adapter=$course/bench/adapter_template.py  # how to speak to the service
prompts=$course/bench/prompts.jsonl        # what to ask it
cases=$course/examples/ask-cases.jsonl     # test questions with a known answer
workers=5                                  # questions sent at once to each side

if [ $# != 3 ]; then echo "STOPPED: give a name, the live address and the copy's address." >&2; exit 2; fi
name=$1; python=$course/.venv/bin/python; export PYTHONPATH=$course
mkdir -p runs
# Everything that can be checked for nothing is checked before the first question.
if [ -e "runs/$name-live.txt" ]; then echo "STOPPED: runs/ already holds a $name. Give this run a new name." >&2; exit 2; fi
trouble=$(echo '{"first_s": 1}' | "$python" ready.py bar.json /dev/stdin 2>&1 > /dev/null) || true
if [ -n "$trouble" ]; then echo "$trouble" >&2; echo "STOPPED: ready.py can't read bar.json. Both belong in this folder." >&2; exit 2; fi
for url in "$2" "$3"; do
  case $url in http://* | https://*) ;; *) echo "STOPPED: $url needs http:// or https:// in front." >&2; exit 2 ;; esac
  curl -s -o /dev/null --max-time 60 "$url" || { echo "STOPPED: nothing answers at $url." >&2; exit 2; }
done

ask() {
  exec "$python" -m gateway.bench --adapter "$adapter" --prompts "$prompts" --evals "$cases" --workers "$workers" \
    --no-cached --url "$1" --out "runs/$name-$2.json" > "runs/$name-$2.txt"
}
# However this script ends, Ctrl-C included, it stops the runs it started that are still going, and no other program.
trap 'mine=$(jobs -rp); [ -z "$mine" ] || kill $mine 2> /dev/null || true' EXIT
trap 'echo "STOPPED: no verdict." >&2; exit 130' INT TERM HUP
ask "$2" live & live=$!
ask "$3" copy & copy=$!
going="live copy"
while [ -n "$going" ]; do
  sleep 1
  running=" $(echo $(jobs -rp)) "
  for side in $going; do
    case $running in *" ${!side} "*) continue ;; esac
    if ! wait "${!side}"; then
      echo "STOPPED: no verdict, because the run on the $side side didn't finish. The other side is asked nothing more." >&2; exit 2
    fi
    going=$(echo ${going/$side/})
  done
done
for side in live copy; do
  "$python" -m measure.waits "runs/$name-$side.json" > "runs/$name-$side-waits.jsonl"
  echo "$side"; "$python" ready.py bar.json "runs/$name-$side-waits.jsonl" || true
done
"$python" -m measure.replace "runs/$name-live.json" "runs/$name-copy.json" --evals "$cases"
```

**Try it on the made-up service,** twice on your machine, with no model called:

```
python3 $course/examples/ask_service.py 8400 & live=$!
python3 $course/examples/ask_service.py 8401 & copy=$!
sleep 1
bash beside.sh same-code http://localhost:8400 http://localhost:8401
kill $copy
```

It counts its requests while it runs, then prints this, with our `bar.json`:

```text
live
starts in 10 s: 189 of 189 MET
starts in 30 s: 189 of 189 CAN'T SAY
answered: 189 of 200 MISSED
copy
starts in 10 s: 189 of 189 MET
starts in 30 s: 189 of 189 CAN'T SAY
answered: 189 of 200 MISSED
old: http://localhost:8400
new: http://localhost:8401
HOLDS   whole answers: the new side was slower on 90 of the 184 prompts both answered
HOLDS   right answers: 0 of the 2 the old side got right turned wrong
HOLDS   lost answers: 11 of 203 before, 11 of 203 now
old: typical answer 5 words, with code 0%
new: typical answer 5 words, with code 0%
REPLACE
```

Read the 2 decisions apart:

- **Replace the old one?** `measure.replace` says REPLACE when the new one is no worse. Here the 2 are the same code, so it's right to. The
  count of slower answers changes on each run, and chance alone can make it say KEEP THE OLD ONE for equal code. It did in 1 of our 62 runs.
- **Open it to people?** `ready.py` says no for both. The service loses 11 of 200 requests, and a copy that loses as many is no worse and
  still not ready.

**Now break the copy, and see it refused.** This one is half a second slower on each question, and gets the capital of France wrong:

```
sed -e 's/Paris\./Rome./' -e 's/sleep(0\.02/sleep(0.52/' $course/examples/ask_service.py > broken_service.py
python3 broken_service.py 8402 & copy=$!
sleep 1
bash beside.sh broken http://localhost:8400 http://localhost:8402
kill $live $copy
```

It ends on:

```text
FAILS   whole answers: the new side was slower on 189 of the 189 prompts both answered
FAILS   right answers: 1 of the 2 the old side got right turned wrong (test questions 0, counted from 0)
HOLDS   lost answers: 11 of 203 before, 11 of 203 now
old: typical answer 5 words, with code 0%
new: typical answer 5 words, with code 0%
KEEP THE OLD ONE
```

By our bar, all 3 lines read the same for the broken copy as for the live one. Half a second is nothing to a line of 10 seconds, and
`ready.py` reads no answer. That's why you need both.

189 answers inside 30 seconds and none outside still can't show 99 in 100: that takes 299. So send 300 questions or more.

**Then on your own service:**

1. Start the copy.
   - **On a machine of yours:** the command that starts the live one, on another port, with the copy's own settings.
   - **On Cloud Run:** a revision that gets no traffic and has an address of its own, `https://new---my-service-....run.app`
     ([Google's guide](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)). It keeps the live service's settings,
     its database among them, so change those in the same command. We haven't run it:

     ```
     gcloud run deploy my-service --source . --no-traffic --tag new --update-env-vars DATABASE_URL=the-copys-own
     ```

     From then on, a normal deploy gets no traffic either. When you're done with the copy, these 2 lines remove its address and send
     everyone to the newest version, so run the second only when that is the one you want live:

     ```
     gcloud run services update-traffic my-service --remove-tags new
     gcloud run services update-traffic my-service --to-latest
     ```
   - **The course's gateway:** a second service, `SERVICE=llm-gateway-new deploy/cloud-run.sh deploy "$PROJECT"`. Put `DRY_RUN=1` in front to
     read the command first. We ran it on 2026-12-26, with `AUTO_STRONG_ABOVE_TOKENS=8000 FAST_THINKING=low` in front. [docs/baseline.md](baseline.md#compare-a-new-run-with-the-baseline) has the proxy for each side.
2. Send 1 question to the copy and read the whole answer.
3. Write your adapter and your questions ([docs/baseline.md](baseline.md#record-the-same-baseline-on-your-own-service)), and name them in the 4
   settings at the top of `beside.sh`. The benchmark times the whole answer, so for a service that streams, step 3's rule applies: MET
   holds, and MISSED may not.
4. Run it with the copy on today's code: `bash beside.sh same-code <live address> <copy address>`.
5. Deploy the new version to the copy and run it again under a new name: `bash beside.sh new-version <live address> <copy address>`. If your
   service keeps answers in a cache, wait until they expire. The script stops at the first answer from a cache when your adapter reports
   them. When it doesn't, they count as fast ones.

You pay for each question sent, so when one side fails, or you press Ctrl-C, the script stops the other within about a second. Only the
questions already on their way are still answered. It gives no verdict then: fix the cause and run it under a new name.

**Watch the count while it runs.** Each side prints its own, so each line comes twice. If the second one doesn't come, that side has gone
silent, and the script can't tell it from a slow one: the benchmark waits 4 minutes for each answer. Press Ctrl-C.

**A finished run is read again for nothing.** If `ready.py` ended on an error, or you mended a slip in `bar.json`, don't ask the questions a
second time. This reads the waits you have, for the live side and then the copy:

```
python3 ready.py bar.json runs/new-version-live-waits.jsonl
python3 ready.py bar.json runs/new-version-copy-waits.jsonl
```

`runs/` holds your service's address and its answers to the test questions. Read it before you commit it.

## 6. Close the line you missed

1. **Take one MISSED line,** and list the jobs that could move it. Postpone every job that moves no line.
2. **Count what the job can reach, before anyone builds it.** Go through the `null`s, or the slow requests, and count the ones this job
   would have saved. If the line is still missed with all of them saved, pick another job.
3. **Write its failing test, and commit it yourself.** [starter/README.md](../starter/README.md) has the files.
4. **Hand it to an agent.** In [Google Antigravity](https://antigravity.google/), type `/plan` and give it the failing test and the line of
   the bar. Read the plan, comment on what you'd change, then tell it to go.
5. **Run the new version as the copy,** as in step 5, and take the 2 decisions, replace and open, apart.
6. **When it's live, count a real day again,** and save it as `scores/<the date>-after.txt`.

You're done when `scores/` holds 2 dated outputs, and the line you worked on went from MISSED to MET. If it didn't, the output says by how
much, and that's your next job.

## What our own gateway got

The version our agents built by Part 4, on the 661 requests of its 3 runs of 2026-12-16. Run it from the course's folder:

```
python3 ready.py bar.json results/part8-old-waits.jsonl
```

```text
starts in 10 s: 41 of 599 MISSED
starts in 30 s: 302 of 599 MISSED
answered: 599 of 661 MISSED
```

That version sends its answer whole, so its first words are its last, and MISSED holds. 6 of the 599 answers were cut off at the length limit. Counted as `null`, by
step 3's rule, they leave all 3 lines MISSED.

The version with streaming ran beside the old one on the afternoon of 2026-12-26, on the same 200 questions. Both sides started at 3:12 p.m. in
Mexico City. The new one was done at 3:29 and the old one at 3:55, so the old one answered its last 111 questions alone. The results are
[part8-full-old.json](../results/part8-full-old.json) and [part8-full-new.json](../results/part8-full-new.json). The old side:

```
python3 ready.py bar.json results/part8-full-old-waits.jsonl
```

```text
starts in 10 s: 57 of 200 MISSED
starts in 30 s: 158 of 200 MISSED
answered: 200 of 200 CAN'T SAY
```

2 of these 200 answers were cut off at the length limit. Counted as `null`, by step 3's rule, they make it 57 of 198, 158 of 198 and 198 of 200, with the
same 3 verdicts. The new side had none.

The new side:

```
python3 ready.py bar.json results/part8-full-new-waits.jsonl
```

```text
starts in 10 s: 188 of 200 MET
starts in 30 s: 200 of 200 CAN'T SAY
answered: 200 of 200 CAN'T SAY
```

So the new version isn't shown ready. It meets 1 line, and 200 questions can't settle the other 2: that takes 299 with none late or lost.

**Did it replace the old one?** This reads the 2 results, in the install's environment, and prints 2 lines that name the sides, then these:

```
python -m measure.replace results/part8-full-old.json results/part8-full-new.json --evals evals/cases.jsonl
```

```text
HOLDS   whole answers: the new side was slower on 9 of the 200 prompts both answered
HOLDS   right answers: 0 of the 20 the old side got right turned wrong
HOLDS   lost answers: 0 of 220 before, 0 of 220 now
old: typical answer 513 words, with code 38%
new: typical answer 354 words, with code 32%
REPLACE
```

REPLACE says that it was no worse on one quiet afternoon. Read it with these limits:

- **No call failed in the run, on either side.** So the new version's third call, its second model on a stream and an answer that breaks halfway have
  never run live. Our tests alone hold them.
- **Nobody marked the 200 answers.** The 20 right ones are test questions, and the benchmark didn't keep the other answers' text.
- **More than streaming changed.** The new version also thinks less and sends every automatic question to Gemini Hydrogen, where the old one sent the 40 long
  ones to Gemini Neon. The run can't say which of the 3 did what.

**Do the words arrive one by one through Cloud Run?** Yes. On 194 of the 200 answers the first words came at least half a second before the last ones. They came after 4.2 seconds in the middle
and 14.5 at most, and the whole answer after 7.8 in the middle. Before the run we timed each piece of 3 other streamed questions: they came in 12, 9 and 9
pieces, over 0.6 to 1.2 seconds. The record of those 3 isn't in this repo.

**The first line was met without streaming's help too.** 143 of the 200 answers were whole within 10 seconds, against 57 on the old side, and 143 of 200 is a MET as well. Streaming shows most on the 40 long
questions: 31 began within 10 seconds, and 1 was whole by then.
