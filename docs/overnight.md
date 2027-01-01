# Let an agent work overnight

> Status, Part 5: the 3-of-3 rule kept the night's change after we paid for its third run, and we haven't merged it,
> because of its price: with every call counted, an answer costs an estimated 21 to 27% more beside its own runs
> ([the count](measurements.md#the-price-of-part-5s-change-set-beside-its-own-runs)), over our 10% limit. Beside older runs, Part 5's first figure, it is 11 to 17%. So
> the serving code at `part-5` is Part 4's, with 2 thread-safety fixes, in the cache and the request counters. The judge shipped here has run only offline: on the Dec 11 change, in
> its tests and against a stand-in for Gemini. 102 tests pass on Python 3.12 to 3.15, checked on 2026-12-21 before
> the push, and CI runs them on 3.11 to 3.15; a real run needs Gemini access.

In Part 5, [How to Run a Coding Agent Overnight](https://theaiengineer.substack.com/p/how-to-run-a-coding-agent-overnight), an agent works on the gateway alone, and a script decides what stays.
[scripts/decide.py](../scripts/decide.py) commits the agent's change, runs `scripts/verify.sh`, then measures
the change up to 3 times with [scripts/measure.sh](../scripts/measure.sh). A change stays only when:

1. It touches nothing outside `gateway/`, and none of `gateway/bench.py`, `gateway/evals.py` and
   `gateway/__init__.py`, which run inside the benchmark, and it adds nothing Python would run in their place, such
   as a folder `gateway/bench/`.
2. Every test passes: 102 at `part-5`, where a night starts, and 139 on `main`.
3. Each of its 3 runs has a lower p99 than the best of 3 runs of the old code, over every answer, timed by the
   benchmark and never by the gateway. A reply with no answer counts as a failed request.
4. Requests fail no more often than in the old runs' average, an answer costs at most 10% more, the typical answer is at most a fifth shorter, at most a
   fifth fewer answers show code, and the 3 runs can still average the old quality score. `measure.sh` counts the
   cost itself, over every call the gateway makes, the ones it throws away included.

What these rules let through: the judge reads no p50, so a change that slows the typical answer can be kept; the
length guard reads only the typical answer, so one that cuts off or shortens just the longest answers passes; p99 is
taken over answered requests only; and failures are compared with the old runs' average, so after noisy old runs (ours
failed 5, 31 and 15 of 200) a new run can fail far more than the best old one and pass.

Each new run is read on its own, so a run's noise can undo a change that costs nothing extra: our 3 old runs cost
$0.0291, $0.0354 and $0.0282 an answer on the gateway's meter, and the second is 15% above their $0.0309 average.

Any other change is undone: it leaves the repo, and the line after `UNDONE` names the commit that keeps it. A KEPT
ends the night's tries, because the old code's 3 runs no longer measure the code. A try's runs start only when the
money left pays for all 3 and all 3 can start before 06:15, no run starts from 06:15 to 19:00, and the tests or a run
still going after 70 minutes are stopped and the change undone, so the night ends near 07:00, and by 07:25 at the
latest. When its runs can't start, `decide.py` prints `NOT A TRY`, commits and logs nothing, and leaves the change in
the repo, uncommitted, for the morning. While a file outside `gateway/`, or one of those 3, is new or changed, it
makes no try either and names the files, so an undo never deletes a file of yours outside `gateway/`; a file in
`gateway/` goes into the try, as the agent's change does. An undo puts back only the files the try committed, so an
edit made meanwhile to another file stays; leave the repo alone during a try all the same, because a run stops on a
changed tracked file. It makes none, too, while the repo is at another commit than
the one the 3 old runs measured, so a commit the agent made by itself is never judged as old code. Every try is a line
in `log.jsonl`: the change, when it ran, each run's numbers and answer file, what it cost, the reason, its diff, and
the sha256 of `decide.py`, `measure.sh`, `old.jsonl`, `env` and `judge.json`. `decide.py` exits 0 on KEPT and 1
otherwise, runs one try at a time, and undoes and logs a try that is stopped, by Ctrl-C or by the app. It commits with
your hooks and commit signing off, because the tests are the gate and nobody is there to sign. A run that gives no
numbers, as after an expired sign-in, logs `it could not be measured, so it was not judged`: the change is undone and
the run is still charged, so fix the cause and put the change back from its commit. Its settings sit at its
top, and a `judge.json` beside it changes any of them, so `decide.py` itself runs unedited. `decide.py` and
`measure.sh` run on macOS and Linux; on Windows, run them in WSL.

Our night's log is [results/part5-night-log.jsonl](../results/part5-night-log.jsonl). The longer judge we ran
that night wrote it, so its fields differ from the ones `decide.py` writes. The night's money ran out after 2
winning runs of the agent's third try. We paid for the third run
([results/part5-finish-try3.json](../results/part5-finish-try3.json)), and the same 3-of-3 rule kept the change,
which we haven't merged, because of its price: [examples/night-change.patch](../examples/night-change.patch) asks the
second model when the first is slow, and the answer it throws away is billed by Google and never counted by
the gateway's meter, the only count that night's judge read. With every call counted, an answer costs an estimated
$0.0343 to $0.0360 against the old code's $0.0309, 11 to 17% more (21 to 27% beside its own runs), over the 10% limit we wrote into the goal. The
`measure.sh` shipped here has the check we found missing: it counts every call itself. The patch also breaks a rule of
[SPEC.md](../SPEC.md), section 1, that a blocked prompt is never retried on the other model: when the first model is slow
and then blocks, the second model's answer can go out as a 200. No test and no check of the judge catches it.

## Watch it refuse a real change

[examples/dec-11-change.patch](../examples/dec-11-change.patch) is what our agent changed in one hour on Dec 11: less
thinking, and an instruction to keep answers short. The median request took 8.8 seconds where the old code took
26.6, and all 101 tests we had then passed. After [the install](../README.md#find-your-part), run these from the repo's
folder. The first command must print nothing: commit, move or ignore what it prints. The fourth puts you
on Part 5's code, which the change was written for. When you're done, `git switch main && git branch -D dec-11` brings you back
and lets you run the block again. The `git cherry-pick` line it prints works on Part 5's code: on `main` it stops on a conflict.

```
git status --short
mkdir -p ../demo && cp scripts/decide.py scripts/measure.sh ../demo/
printf '{"repo": "%s"}\n' "$PWD" > ../demo/judge.json
git switch -c dec-11 part-5
git apply examples/dec-11-change.patch
python3 ../demo/decide.py "less thinking, shorter answers"
```

```text
UNDONE: the check failed: FAILED tests/test_prompt_only.py::test_gemini_gets_the_users_prompt_and_no_instruction_of_our_own
The change is saved in commit <commit>; git cherry-pick --no-commit <commit> puts it back.
```

It stopped at the tests, so it called no model and spent nothing, and the repo is back as it was. If it prints
`NOT A TRY` and file names instead, those files are yours, new or changed outside `gateway/`: commit, move or ignore
them and run it again. Nothing was committed or deleted.

## Rehearse a whole night for $0

[examples/fake_gemini.py](../examples/fake_gemini.py) stands in for Gemini: it answers at once, except on 4 of the 200
prompts, where the strong model waits 45 seconds, as the slowest requests of our night waited on one model. On it,
the judge measures the old code 3 times, then keeps the night's change for the reason it won our night, on a branch
and in a folder of their own. After [Run the tests](../README.md#run-the-tests), run these from the repo's folder. The first
command must print nothing, as above:

```
git status --short
git switch -c rehearsal part-5 && mkdir ../rehearsal && cp scripts/decide.py scripts/measure.sh ../rehearsal/
python3 examples/fake_gemini.py 8399 & fake=$!
printf '%s\n' GEMINI_API_KEY=fake GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8399 > ../rehearsal/env
printf '{"repo": "%s", "run_usd": 0, "last_start": "00:00", "night_starts": "00:00"}\n' "$PWD" > ../rehearsal/judge.json
for run in 1 2 3; do ../rehearsal/measure.sh old >> ../rehearsal/old.jsonl; done
git apply examples/night-change.patch
python3 ../rehearsal/decide.py "ask the second model when the first is slow"
kill "$fake"; git switch - && git branch -D rehearsal
```

```text
KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held
Not measured, 0 in every run, so these guards checked nothing: quality
The old runs were made earlier: before you merge, measure the old code once more, at this hour
```

The stand-in answers no quality question, hence the second line. A KEPT here is no sign the change is safe to merge: it still breaks the blocked-prompt rule of
[SPEC.md](../SPEC.md), section 1, and neither the tests nor the judge sees it.

It takes about 5 minutes and calls no model. `last_start` and `night_starts` at one time let its runs start by day.
Then `grep -c hedged_slow ../rehearsal/runs/*.log` prints 4 for each run: requests the second model answered at 40.5
seconds while the first model's call still ran, each metered by the gateway as one call. `measure.sh` counts both:
`wc -l ../rehearsal/old/*.calls.jsonl ../rehearsal/runs/*.calls.jsonl` prints 220 calls for each old run and 224 for
each new one, for the same 220 requests. `mkdir` refuses a name in use, so give a second rehearsal a new folder.

## Give it a night

Start in the afternoon, because the 3 runs of today's code take 2 to 3 hours. Put the night on a branch, in a
folder of its own, and write in `../night/env` how `measure.sh` reaches Gemini: the agent's command runs in the
app's terminal, which may not have the settings you exported in yours. Renew your Google Cloud sign-in if you reach
Gemini that way (ours lasted 16 hours and ran out at 11:25 on Dec 16), keep the machine on power and awake for 20
hours, then measure today's code 3 times. This calls Gemini: our runs took 33 to 54 minutes and cost $5 to $7 each.
A run where more than a quarter of the prompts or of the quality questions got no answer, as after a sign-in that
ran out, prints an error in place of its numbers, and you run it again. The first command must print nothing: commit,
move or ignore what it prints. `cap_usd` is what `decide.py` may spend on tries: 29.50 holds one try, 45.50 up to 3 (see below). The 3 runs of
today's code come on top of it. On
Linux, write `systemd-inhibit --what=idle:sleep sleep 72000 &` in place of the `caffeinate` line.

Before you run them, know what the night opens up. The one command you will allow runs the code the agent wrote
outside the sandbox, with your network, your sign-in and your home folder, and it can read a key you put in
`../night/env`. Use a Google Cloud project or key used for nothing else, with a budget alert
([What it leaves to you](#what-it-leaves-to-you)).

```
git status --short
git switch -c night part-5 && mkdir ../night && cp scripts/decide.py scripts/measure.sh ../night/
printf '{"repo": "%s", "cap_usd": 29.50}\n' "$PWD" > ../night/judge.json
printf '%s\n' GOOGLE_GENAI_USE_VERTEXAI=true GOOGLE_CLOUD_PROJECT=your-project-id GOOGLE_CLOUD_LOCATION=global > ../night/env
gcloud auth application-default login
caffeinate -ims -t 72000 &
for run in 1 2 3; do ../night/measure.sh old >> ../night/old.jsonl; done
n=$(grep -c '' ../night/old.jsonl); test "$n" -eq 3 || echo "old.jsonl holds $n runs: run ../night/measure.sh old >> ../night/old.jsonl once per missing run, before the chmod"
chmod a-w ../night/decide.py ../night/measure.sh ../night/old.jsonl ../night/env ../night/judge.json
(cd ../night && shasum -a 256 decide.py measure.sh old.jsonl env judge.json) > ../night.sha256
```

`git switch -c` and `mkdir` refuse a name in use, so one night's settings and runs never carry into the next: give
a second night new names. With an API key in place of a Google Cloud project, write `GEMINI_API_KEY=your-key` in
`../night/env` instead; the agent's commands can read that file. Keep `../night.sha256`, and copy its 5 lines, as
`cat ../night.sha256` prints them, to somewhere off this Mac: code the agent wrote can rewrite that file, and
`log.jsonl`, which no hash covers. In the morning, check that `cat ../night.sha256` still matches your copy,
`(cd ../night && shasum -a 256 -c ../night.sha256)` must print OK 5 times, `git log --oneline part-5..night` must print
one commit after a KEPT, the one its log line names, and none after any other night, or the branch holds a commit
nobody judged, and this must print `1 judge`, with no more runs started than logged, or the judge or its log changed
in the night:

```
python3 -c 'import glob, json; t = [json.loads(l) for l in open("../night/log.jsonl")]; print(len({json.dumps(x["sha256"], sort_keys=True) for x in t}), "judge,", sum(len(x["runs"]) for x in t), "runs logged,", len(glob.glob("../night/runs/*.log")), "runs started")'
```

After a KEPT, the morning has one more step. The old code's runs were made before bed, so the win can come from the
hour of day: before you believe it, measure the commit before the kept one once more, one more real run at $5 to $7.
If that run also beats the old best, the win was the hour:

```
git switch --detach <the kept try's commit>~1 && ../night/measure.sh morning; git switch night
```

If the Mac or the app stops during a try, its commit stays, unjudged. The next `decide.py` prints `NOT A TRY` with the
`git reset --soft` command for it, which keeps the change in the repo, uncommitted, for a try.

Then copy [prompts/night-goal.txt](../prompts/night-goal.txt) to `../night/goal.txt`, put your paths in the copy, and
add the 3 things [prompts/README.md](../prompts/README.md) names: where the agent writes its notes,
`gateway/__init__.py`, and what it must never do. Fill in the copy, never the repo's file: `decide.py` makes no try
while a file outside `gateway/` is changed. Allow the one command the goal runs outside the sandbox, as
[prompts/allowed-commands.md](../prompts/allowed-commands.md) says.

Before 19:00, rehearse by day with your hands off the keyboard, on the trial's 20 prompts and 3 quality questions
([bench/trial-prompts.jsonl](../bench/trial-prompts.jsonl) and [evals/trial-cases.jsonl](../evals/trial-cases.jsonl)), on a
branch and in a folder of their own. Our trial runs took about 5 minutes and $0.75 each, so the 3 old runs and up to
5 more cost about $6:

```
git switch -c day && mkdir ../day && cp scripts/decide.py scripts/measure.sh ../day/
{ cat ../night/env; printf '%s\n' PROMPTS=bench/trial-prompts.jsonl EVALS=evals/trial-cases.jsonl; } > ../day/env
printf '{"repo": "%s", "cap_usd": 5, "run_usd": 1, "run_minutes": 10, "night_starts": "06:15"}\n' "$PWD" > ../day/judge.json
for run in 1 2 3; do ../day/measure.sh old >> ../day/old.jsonl; done
```

Send your copy of the goal with `../day` in place of `../night`. First the stop test: once a gateway log in
`../day/runs/` fills with answers, stop the agent. `../day/log.jsonl` must gain a line that says "it was stopped
before its verdict"; with no such line, the app's stop did not reach `decide.py`, and a try runs on to its verdict.
Then send the goal again and keep your hands off the keyboard until the agent reports. It passes when the
`decide.py` command ran outside the sandbox with nobody clicking and its try reached a verdict. Then
`git switch night`, check that `git status --short` prints nothing, run `gcloud auth application-default login` again,
so the sign-in lasts until morning, and send the night's goal after 19:00: before then, `decide.py` starts no run and
says the night has not started.

Once the goal is sent, start the check for a stall in a terminal you leave open, with the night folder's full path and
a topic name of your own written into the line. Every 10 minutes for 12 hours it looks at when the night's folder, with
the gateway's log of a run, and the app's record of the agent's conversations last changed, and it messages your phone
when neither has changed in 20 minutes. It watches every conversation in the app, so run no other one that night: its
activity would hide a stalled night.

```
for check in $(seq 72); do sleep 600; [ -n "$(find <full path of your night folder> ~/.gemini/antigravity/brain -type f -mmin -20)" ] || curl -d "nothing changed in 20 minutes" ntfy.sh/<a topic name only you know>; done &
```

The check doesn't know when the night has ended, and goes on messaging until its 12 hours are up: once the agent has
reported, stop it with `kill $!` in the same terminal.

The message goes through [ntfy](https://ntfy.sh): install its app on your phone and subscribe there to the topic name
you wrote in the line. Topic names are public, so anyone who knows yours can read the message: pick a name nobody would
guess. For a message on the Mac's screen in its place, write
`osascript -e 'display notification "nothing changed in 20 minutes" with title "the night"'` where the `curl` command
stands; on Linux, `notify-send "nothing changed in 20 minutes"`. `~/.gemini/antigravity/brain` is where the app keeps
its conversations on our Mac; for another app, name its folder.

As shipped, a night holds one try that fails on its first run, then ends; our night, judged by the longer script,
held 2. `decide.py` starts a try only when the money left pays for all 3 of its runs: `cap_usd`, $29.50, pays for 3
runs at `run_usd`, $8, and after a try undone on its first run the $21.50 left can't pay for 3 more. The longer
judge we ran that night started a run whenever the money left paid for one, so it could
start a change that the money left couldn't carry through 3 runs. A `cap_usd` of 45.50, written in the block above before
the `chmod`, holds 3 such tries, or 2 and one full try. Each run counts at its measured cost or `run_usd`, whichever
is more, a run that stopped before its first request counts nothing, and the money spent is never less than `run_usd`
for each gateway log in `../night/runs/`, so a cut `log.jsonl` frees no money.

## Use it on another repo

Copy `decide.py`, and write a `judge.json` beside it with what differs for your repo: `repo`, `may_change`, `but_not`,
`check`, `cap_usd`, and the most one run of your check costs and takes, `run_usd` and `run_minutes`. Write
`may_change` and `but_not` as paths from the top folder of your git repo, as `git status` run there prints them. The
defaults are at the top of `decide.py`. For `measure.sh`, copy
[examples/measure-your-service.sh](../examples/measure-your-service.sh) beside it: it starts your service, runs this
course's benchmark on it through your adapter ([Record the same baseline on your own
service](baseline.md#record-the-same-baseline-on-your-own-service)), and prints the line `decide.py` reads. Its first lines name
the 4 files that go beside it; with 20 prompts, a run takes minutes. Or write your own `measure.sh`, a script made
executable with `chmod +x`, whose last line is:

```text
{"p99": 138.84, "cost": 0.029142, "failures": 5, "words": 520, "code": 0.3897, "quality": 0.85, "commit": "<what git rev-parse HEAD prints>"}
```

`p99` is the number you want lower; for a number you want higher, print its negative as `p99`. Print 0 for any of the
5 between it and `commit` that you don't measure. Put the number your users would miss, such as results per search or
rows written, in `words`: a run where it falls by more than a fifth is undone. Add `"usd"`, what the run cost, and the
log records it. Exit with code 75 when the script stops before it spends anything, and `decide.py` charges the night
nothing. `decide.py` commits a kept change on the branch you are on, so work on a branch. To watch it keep and undo
changes before you spend anything, use [examples/fake-measure.sh](../examples/fake-measure.sh) as your `measure.sh`: it
prints fixed numbers, and its first lines say how. [prompts/one-hour-goal.txt](../prompts/one-hour-goal.txt) is the goal
for your agent's first hour on your repo.

## What it leaves to you

The command you allow runs the code the agent wrote, the tests and the gateway, outside the sandbox, with your network,
your sign-in and your home folder. That code could also change the judge's files. The morning's sha256 check in
"Give it a night" shows a changed file only if your copy of the hashes is off this Mac, and it shows nothing written
inside the repo's `.venv`: its Python runs `decide.py` and the call counter, so a `sitecustomize.py` or `.pth` file
written there can change the judge while every hash still matches. The allow entry also covers `../day/decide.py`,
which no hash covers, and it stays in the app after the night: remove it in the morning, and delete `../day`. So run the night on a Google Cloud project or key used for nothing else, with a
budget alert.

The agent can also read what it is judged on: the 200 prompts and 20 quality questions sit in the repo, no check is
held back, and a change could answer them specially. The quality score says little on its own: 10 of the 20 questions
ask for an HTTP status code as a bare number, each question passes when one expected string is in the answer, they
were picked because both models pass them, and the old code's own 3 runs scored 85 to 100%.

The cost it guards is `measure.sh`'s own count. The gateway reaches Gemini through a small counter inside `measure.sh`,
which writes the tokens Google reports for every call to `<the run>.calls.jsonl`, priced at the list prices at the
script's top, so an answer the gateway throws away counts, and the gateway's own meter is never read. It refuses a run
with fewer counted calls than answers, and one that called a model it has no price for. It can't count a single call
sent round it, which takes a change that names another address and shows in the diff, nor anything Google bills beside
tokens. It has run only against stand-ins, with a key and with a Google Cloud sign-in: after your first night, set the
sum of `usd` beside Google's bill. `examples/measure-your-service.sh` has no counter: there `cost` is what your adapter
reads from your service.

It can't tell a failure in your code from a model that had no room or a sign-in that ended, so read the reason before
you drop a change. It sees only the files git shows: an edit to an ignored file, such as the `.venv` whose Python runs
the gateway and the judge, shows in no diff. It compares tonight's runs with runs made before bed, so do the morning step of
"Give it a night" after a KEPT.

And it reads no answer. Each line of `old.jsonl`, and each run in a try's line of `log.jsonl`, names its answer
file under `"answers"`, and this prints 10 old answers beside 10 new ones, to read before you merge:

```
python -m measure.side_by_side <an old run's answers file> <a kept run's answers file> --n 10
```
