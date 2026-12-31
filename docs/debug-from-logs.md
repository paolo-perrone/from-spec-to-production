# Debug from your logs with a coding agent

> Status, Part 7: the scripts and the counts of our own lines run here for $0. Our agents' work is in: 22 runs on a folder with our logs and code in the Antigravity
> app, 10 on a lost request, 2 on a cut-off answer and 10 on 5 failures, and 14 reads of the lines alone, 12 by script and 2 in the app. The third call of [SPEC.md](../SPEC.md), section 2, rule 5 has never run against the real Gemini.

In Part 7, [How to Debug From Logs With a Coding Agent](https://theaiengineer.substack.com/p/how-to-debug-from-logs-with-a-coding), an agent looks for the reason our gateway lost one request. It has the
logs of 3 runs, the code and a shell. [That search comes first here](#with-the-code-beside-the-log-give-your-agent-the-folder), in the issue's 5 steps. The 7 steps after it are the longer way, for a log
with no code beside it: they ask about every failed line at once, then check the marks, close a guess and count a fix.

| To copy | What it is |
|---|---|
| [prompts/debug-one-request.txt](../prompts/debug-one-request.txt) | the issue's 9-line prompt with blanks, for one failed request and a folder with its logs and code |
| [prompts/why-did-it-fail.txt](../prompts/why-did-it-fail.txt) | the prompt for the lines alone, 8 lines, with nothing in it about our gateway |
| [starter/scripts/take_out_a_field.py](../starter/scripts/take_out_a_field.py) | the script that takes a field out of half of a log's lines and writes down which |
| [The gateway's log line](#1-write-beside-each-field-the-question-it-answers) | each field, the question it answers and who fills it |
| [starter/debug-from-logs.md](../starter/debug-from-logs.md) | a blank sheet for your own fields, closed guesses and counts, and [ours](../starter/example/debug-from-logs-filled.md), filled in |

Every command runs from the repo's top folder, after the clone in [Find your part](../README.md#find-your-part), and needs Python 3.9 or
later. 3 blocks need jq as well, and say so. As written, the commands run on our own 661 lines,
[field-test/lines.jsonl](../field-test/lines.jsonl). They need a log with one JSON object on each line. On a plain-text log, give each line a number the agent can
use as its id, `jq -cR '{id: input_line_number, text: .}' app.log > ../day.jsonl`, and match your patterns on the text. Do that once. Then start again with your own log:
move our folders out of the way with `mv ../why ../why-ours; mv ../why-half ../why-half-ours`, and put your log's path in `log=`.

## With the code beside the log: give your agent the folder

An agent that holds only log lines can't look anything else up. Asked in one sentence why the failed requests in a file of our lines failed, our agents gave the error codes back, in
[6 reads of 6](../field-test/hand-count.txt). With the logs of other days, the code and a shell an agent can compare, count and rule causes out. The 2 tests differ in more than the
folder: the prompt, and one request instead of 62. So we can't say how much each did. This needs an agent that runs commands, such as the one in Google Antigravity.

1. **Fill a new folder.** It is a copy that holds nothing you can't share: the lines around the failure, good requests from the same hours and from another day, the code, and your
   deploy settings. Leave out keys and users' data. The agent also needs a way from each request to what it asked. Ours is
   [questions.jsonl](../field-test/questions.jsonl), and most services have no such file. The calling app's own records have it. When the text is your users', put a
   keyed hash of each one in its place. The same text still has the same hash, which is all the look-up needs. A plain hash isn't enough: anyone can hash a likely text and
   compare. This one uses a key that is gone when the command ends, so run it once, over the requests of all your days together:

   ```
   python3 - field-test/questions.jsonl > ../questions-hashed.jsonl <<'PY'
   import hashlib, hmac, json, secrets, sys
   key = secrets.token_bytes(32)
   for line in open(sys.argv[1], encoding="utf-8"):
       row = json.loads(line)
       row["prompt"] = hmac.new(key, row["prompt"].encode(), hashlib.sha256).hexdigest()
       print(json.dumps(row))
   PY
   ```

   On our file, requests with the same question get the same hash, and no others do. To look one up, search for its hash. No agent of ours has debugged from hashes. They hide what was asked and still show who
   asked the same thing twice, so leave out names and account numbers too.

   **Keep what it could harm out of its reach.** Work on a copy, because 2 of our 22 runs made a folder and deleted it after they were told to change no file. Our list of allowed commands
   didn't hold them either: 7 of the first 8 ran `git`, which wasn't on it. A later one put 2 questions to the app's web search. An agent with a shell also reads every word in the folder, and text a user wrote can hold an order to it, which no run
   of ours tested. So start it where no cloud sign-in, no key and no other project can be reached, such as a container or a second account on your machine. We haven't set one up for this.

   This makes the folder our runs got. It needs the tag part-4: a clone has it, or gets it with `git fetch --tags`, and a downloaded archive has none.

   ```
   mkdir -p ../agent-debug/logs
   git archive part-4 gateway deploy tests SPEC.md pyproject.toml | tar -x -C ../agent-debug
   awk 'NR <= 220' field-test/lines.jsonl > ../agent-debug/logs/run-1.jsonl
   awk 'NR > 220 && NR <= 441' field-test/lines.jsonl > ../agent-debug/logs/run-2.jsonl
   awk 'NR > 441' field-test/lines.jsonl > ../agent-debug/logs/run-3.jsonl
   cp field-test/questions.jsonl ../agent-debug/logs/
   (cd ../agent-debug && git init -q && git add . && git -c user.name=you -c user.email=you@example.com commit -qm "the gateway at part-4 and its logs")
   ```

   This makes one for your own service. As written it runs on ours, and the look-up at the end of this part works in it. Change the first 6 lines: your service's repo, the tag or commit that was live when the
   request failed, the request's id as its log line has it, the log it is in, a log with good requests from another day, and the file that ties each request to what it asked. On ours one file holds all 3 runs,
   so it stands in both places. Change `gateway deploy` to the folders of your code and your deploy settings:

   ```
   service=.
   version=part-4
   id=3468d88177d0469fa847fdbf6aeb8701
   that_day=field-test/lines.jsonl
   another_day=field-test/lines.jsonl
   asked=field-test/questions.jsonl
   mine=../my-failure
   mkdir -p "$mine/logs"
   git -C "$service" archive "$version" gateway deploy | tar -x -C "$mine"
   grep -F -B 100 -A 100 "$id" "$that_day" > "$mine/logs/around-the-failure.jsonl"
   cp "$another_day" "$mine/logs/another-day.jsonl"
   cp "$asked" "$mine/logs/questions.jsonl"
   (cd "$mine" && git init -q && git add . && git -c user.name=you -c user.email=you@example.com commit -qm "what the agent gets")
   grep -c '' "$mine"/logs/*
   ```

   It takes the 100 lines on each side of the failure, good requests among them, and only files you committed, so a `.env` that git ignores stays out. The line before the last
   makes it a git repo of its own, so `git status` in it shows whether the agent changed a file. Before the agent gets it, look for what shouldn't be there. This prints the file, the line and the words of
   each thing that looks like a password, a key, a token or an email address:

   ```
   grep -rnoIiE --exclude-dir=.git -e '(api[_-]?key|access[_-]?key|secret|passwo?r?d|token)([_-][a-z0-9_-]{1,30})?[^a-z0-9:=]{0,20}[:=][^,}]{1,60}' -e '(sk-|gh[pousr]_|xox[a-z]-)[a-z0-9_-]{16,}' -e 'private key' -e 'bearer [a-z0-9._-]{8,}' \
     -e '(AKIA|ASIA)[0-9A-Z]{16}' -e 'AIza[0-9a-z_-]{30,}' -e '://[^/:@ ]+:[^/@ ]+@' -e '[a-z0-9._+-]+@[a-z0-9-]+[.][a-z.]{2,}' "${mine:-../my-failure}"
   ```

   On ours it prints 169 matches, all names of service accounts: 1 in the deploy script, and 168 made-up ones in a question of our benchmark, sent in all 3 runs. It knows the common forms only, so an empty answer doesn't prove the folder clean: a scanner made for this, such as gitleaks,
   knows many more, and we haven't run one. Neither knows a customer's name, so read a few lines of each file yourself.

2. **Ask your agent why the request failed.** Open the folder in Antigravity and paste [the 9 lines](../prompts/debug-one-request.txt). In line 1, put your request's id and what went wrong. In line 2, say where your
   logs and code are and which days the logs cover, so the agent can compare the days. No run of ours had your second line, which names hours
   and days. Ours said "from 3 runs of the same benchmark", which tells an agent that there is something to compare. If your logs hold the same request more than once, say so there. For our folder, paste
   [the 9 we sent](../field-test/agent-debug/prompt-marked.txt):

   ```text
   Request 3468d88177d0469fa847fdbf6aeb8701 got no answer from our gateway.
   Its logs are in logs/, from 3 runs of the same benchmark, and its code is in gateway/.
   Find out why it failed, and show me the evidence.
   Change no file and call no model.
   End with one line per cause you name: the cause | mark | what shows it
   A mark is one of these 2:
   PROVED, with the file, the line and the value that say so
   GUESS, with the log, the page or the test that would settle it
   A cause that fits the pattern, but that no line names, is a GUESS.
   ```

3. **Open the line behind each PROVED cause,** and check that it shows the cause. A PROVED that only names the error code proves what failed, and no reason for it. Open the lines of the explanation above the marks too:
   there, [5 of 10 answers](../field-test/agent-debug/README.md#the-10-runs-on-5-failures) cited a wrong one.
4. **Test the GUESS you can settle soonest.** Check the log or the page the agent names, or run its test. If your service doesn't log what you need, start logging it, so the next failure can settle the GUESS. On ours the test is less thinking: deploy the gateway with
   `FAST_THINKING=low STRONG_THINKING=low` exported, run [the benchmark](baseline.md#5-record-the-baseline), and count the requests that ran out of time twice with
   `python -m measure.failed_calls`. Our 3 runs had 7, 15 and 11 of them, and [a later one](../field-test/benchmark-run/) at the same medium level had 0. So a run with less thinking and 0 of them would show
   nothing. Run both levels in the same hours, by turns, several times each, and write down before you start which difference would convince you. Each run costs about $7. Our first try ran on 2026-12-26, one run each way
   with other settings changed too, and it settled nothing: no first call to Gemini Hydrogen ran out of time on either side, 0 of 170 and 0 of 220 (`python3 field-test/less_thinking.py`).
5. **Count what your fix would save and lose.** Write the fix as one line, "it acts when ..., and it changes ...". In your own lines, count the failures it could save and the answers it would stop:
   [step 6](#6-count-what-a-fix-reaches-and-what-it-breaks) does it on ours. A fallback would give some of those answers, so check how often yours succeeds, and count the rest as lost. Build the fix only if it saves more than it loses, and type `/plan` for it first, as in [step 7](#7-plan-the-fix-and-write-down-the-line-it-leaves).

**What our 10 runs on the lost request did,** 6 with the first 4 lines alone and 4 with all 9:

- **All 10 looked the same question up in the 2 other runs,** and nobody had told them to. It had been answered there in 35.1 and 28.9 seconds. So the question doesn't always need more than our limit
  of 90 seconds. The prompt did tell them that the logs came from 3 runs of one benchmark.
- **With the 4 lines, all 4 runs on Gemini Neon gave a cause as a fact that no line holds:** that Google was congested. With the 9 lines, all 4 runs marked every cause on Google's side GUESS.
- **Had we led them there?** Our spec was in the folder, and its section 7, rule 9, says that a 429 there means Google's shared capacity ran short. 7 of the first 8 runs read it. So we cut that clause and ran
  the 4 lines twice more on Gemini Neon. [Both named the same cause](../field-test/agent-debug/README.md#the-2-runs-without-our-hint), and one put its evidence under the word "Proof". 2 runs give no rate.
- **Both runs on Gemini Neon with the 9 lines marked one more thing GUESS, and we had called it proved:** that it was our own 90-second limit that stopped each call, and no limit of Google's. Nothing in
  their folder settles it. Another log of ours does, in [step 5](#5-close-each-guess), way 4: it was our limit.
- **3 of those 4 found why our log can't say more.** `_format_backend_error`, in [gateway/gemini.py](../gateway/gemini.py), keeps an error's name and code and drops its text, because that text can
  repeat a user's prompt. If your service logs the text, read it first.
- **The test they named** is the same question at a lower thinking level. Our first try settled nothing, because no call ran out of time on either side. The 661 lines say a little about it, because an answer's cost gives its tokens, thinking included.
  On Gemini Hydrogen's 426 first answers more tokens don't go with more seconds, and 8 answers of under 200 tokens took 51 to 76 seconds. On Gemini Neon's 120 they do go together. A call that
  ran out of time left no cost, so this clears no lost request. `python3 field-test/bursts.py` ends on both counts.
- **10 runs on one request give no rate,** and can't say which model debugs better.

**2 more runs, on another request:** `17f48308` got an answer, and the answer was cut off. We changed lines 1 and 3 of the 9 to say so ([what we sent](../field-test/agent-debug/prompt-cut.txt)), and ran it once a model. Here a line
does name the cause, and [both agents marked it PROVED](../field-test/agent-debug/README.md#the-2-runs-on-an-answer-that-was-cut-off): the log says `"truncated": true`, and the code sets that when the model stops at our own limit of
256 + 8,192 tokens. Whether the thinking or the answer used them up, both marked GUESS, because no field counts the 2 apart. 2 runs give no rate.

**10 more runs, on 5 failures:** 3 cut answers and 2 lost requests, each with the marks we expected written down first. No run marked a cause PROVED without a line that shows it. That is weaker than it sounds: the line is often one of
our code, which shows a default and not what the live service ran with, and the 3 cut answers have one cause. [The key, every mark and the limits](../field-test/agent-debug/README.md#the-10-runs-on-5-failures).

These commands are the proof on `17f48308`, the same ones as in the issue's recording: the request, its question in all 3 runs, how each ended, and the 3 lines of code.

```
grep 17f48308 field-test/lines.jsonl | cut -d, -f5-7 | tr ',' '\n'
grep -F 'for `batch-scheduler`' field-test/questions.jsonl | cut -c1-41
grep -e 941ef755 -e 17f48308 -e 652c213d field-test/lines.jsonl | cut -d, -f5,6
grep -h 'truncated = comp' gateway/app.py
grep -h 'max_output_tokens=' gateway/gemini.py
grep -h 'allowance_tokens: int' gateway/config.py | cut -d'#' -f1
grep -h '"quality": "auto", "max_tokens"' gateway/bench.py
```

The last one isn't in the recording. It shows the 256 that our benchmark asks for.

[Every run is here](../field-test/agent-debug/README.md), and `python3 field-test/agent-debug/read_run.py hydrogen-1` prints one, command by command. The look-up all 10 made is 3 commands:

```
grep 3468d881 field-test/lines.jsonl
grep -F "deadlock detected" field-test/questions.jsonl
grep -e 009e97f9 -e 80ce1717 field-test/lines.jsonl
```

The first prints the lost request. The second finds its question in all 3 runs, and the third prints the 2 answered ones. [Step 5](#5-close-each-guess) does the same for all 33 requests like it.

The 7 steps below work from the lines alone.

## 1. Write beside each field the question it answers

This is the whole line of one request that got no answer, in one of our 3 benchmark runs of 2026-12-16, before `ms` was added:

```text
{"request_id": "3468d88177d0469fa847fdbf6aeb8701", "model": "gemini-4-neon", "cached": false, "fallback": true, "truncated": false, "status": 502, "latency_ms": 176181.20529106818, "cost_usd": 0.0, "severity": "ERROR", "errors": [{"model": "gemini-4-hydrogen", "reason": "ServerError 504"}, {"model": "gemini-4-neon", "reason": "ServerError 504"}], "model_version": null}
```

| Field | The question it answers | Who fills it |
|---|---|---|
| `request_id` | Which request is this? | **the app that calls us**, when it sends an `X-Request-ID` of 1 to 64 letters, digits, `.`, `_` or `-`; the gateway otherwise, as on all our 661 lines |
| `model` | Which model did the gateway call last? On a cache hit, which one is the answer filed under? | the gateway |
| `cached` | Did the answer come from the cache, with no model called? | the gateway |
| `fallback` | Did the last call go to the other model? | the gateway |
| `truncated` | Did the answer stop at the length limit? | the gateway, from Google's finish reason |
| `status` | What did the caller get? 200 an answer, 400 a blocked prompt, 502 nothing | the gateway |
| `latency_ms` | How long did the request take, from start to reply? | the gateway's clock |
| `cost_usd` | What did the answer cost? A failed call is written as 0, and Google may still bill it | the gateway, from the tokens Google reports |
| `severity` | Does a person have to look? `INFO`, `WARNING` or `ERROR` | the gateway. On Cloud Run, Google [moves it](https://docs.cloud.google.com/logging/docs/structured-logging) out of the line and into the log entry around it |
| `errors` | Which model calls failed, in which order, and with which code? | the gateway, from Google's error |
| `errors[].ms`, new in Part 7 | How long did each failed call run? | the gateway's clock |
| `stream`, new in Part 8 | Did the app ask for the answer piece by piece? | **the app that calls us**, as true or false |
| `first_token_ms`, new in Part 8 | How long until the gateway held the first words of a streamed answer? `null` when the answer was sent whole, or no words came | the gateway's clock |
| `interrupted`, new in Part 8 | Did a streamed answer break off after its first words? Then `status` still says 200 and `cost_usd` is `null`, so a count of 502s misses it | the gateway |
| `model_version` | Which model says it answered? | Google |

This line is newer, from [our first run of the new code](../field-test/benchmark-run/log.jsonl), on the evening of 2026-12-25, and has `ms`. It is from before streaming, so it lacks Part 8's 3 fields:

```text
{"request_id": "e49bb25e2bad4810873ca9560ab6e6e3", "model": "gemini-4-hydrogen", "cached": false, "fallback": true, "truncated": false, "status": 200, "latency_ms": 112930.19387498498, "cost_usd": 0.040833, "severity": "WARNING", "errors": [{"model": "gemini-4-neon", "reason": "ServerError 504", "ms": 87363}], "model_version": "gemini-4-hydrogen"}
```

Gemini Neon ran out of time after 87.4 seconds, then Gemini Hydrogen answered. The request took 112.9 seconds, and the line now says where 87 of them
went.

2 things to see in both lines:

- **No field says why the code came back.** `ServerError 504` says that a call reached our time limit. It doesn't say whether the question
  needed longer or the call stalled. The gateway also leaves out the message that came with the error, because Google's can repeat the
  user's prompt (SPEC.md, section 7, rule 8).
- **One field can be filled from outside.** An agent reads whatever the line holds, so a caller who can write free text into it can write
  to your agent. That is why the id is held to those characters (SPEC.md, section 4, rule 6). It narrows the risk and doesn't close it: words joined by dots still pass.
  Write down every field of yours a caller can fill, such as a URL, a user agent or a name. Step 2 has the command that takes them out.

Write the same 3 columns for one failed line of yours, in [the sheet](../starter/debug-from-logs.md). Then write the question none of your fields answers.

## 2. Put the failed lines in a folder of their own

Give the agent at most 62 failed lines, as many as ours, and the same number of answered ones, in a folder that holds nothing else:

```
log=field-test/lines.jsonl
failed='"status": ?502'
answered='"status": ?200'
mkdir ../why
awk -v failed="$failed" -v answered="$answered" -v most=62 '
  NR == FNR { f += $0 ~ failed; a += $0 ~ answered; next }
  FNR == 1 { n = f < most ? f : most }
  $0 ~ failed && i++ >= x * f / n { x++; print }
  $0 ~ answered && n && j++ >= y * a / n && y < n { y++; print }' "$log" "$log" > ../why/log.jsonl
grep -c '' "$log" ../why/log.jsonl
```

```text
field-test/lines.jsonl:661
../why/log.jsonl:124
```

**Why 62.** The agent writes a row for each failed line. Our 6 reads with the prompt spent 107 to 140 tokens a row, and 15,000 to 22,000 more on
thinking. Past the model's limit the answer is cut off, and you pay for it all the same. With more than 62 failures the block keeps 62,
spread over the whole log, so a kind of failure you met only once or twice may drop out. Count the kinds first, with step 4's line of jq, and add the lines
of a missing one by hand. The answered lines are there so the agent has to find the failed ones and can see what a normal line looks like. The prompt asks
nothing about them. Our agents read a file made this way with the codes taken out of half its failed lines (the extra step), and none has read it with every code in
place. The answered lines are spread over the
whole log, and all lines keep the order they were logged in, as in the file our agents read.

For your own log, change the first 3 lines: the path, and the patterns that say "failed" and "answered". When the last count is 0, the first
pattern matches nothing. It should be twice your failed lines, or 124 when you have 62 or more. When it's less, the second pattern matches
too little, or fewer requests were answered than failed. The gateway on Cloud Run writes to Cloud Logging. This makes a
file of its lines, and needs [jq](https://jqlang.org). We have tried its second half only, on a made-up export. It keeps
Cloud Logging's `timestamp`, because our line has no time of day, and refusals that came in one burst say more than refusals spread over a day:

```
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="llm-gateway"' \
  --project=your-project-id --freshness=1d --limit=5000 --order=asc --format=json |
  jq -c '.[] | select(.jsonPayload.request_id?) | {timestamp, severity} + .jsonPayload' > ../day.jsonl
```

**That file holds the gateway's own lines and nothing else.** A stack trace, a container that restarted and Cloud Run's own line for each request are left out, and the cause may be in one of them. An error
the gateway doesn't know leaves no line of its own at all. Nor does a caller who hangs up on a streamed answer (SPEC.md, section 13), so count the requests on the caller's side too. So for an agent with the whole folder, export everything too, and put it in the folder's `logs/`. We have tried the second half of this one on a made-up export
as well:

```
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="llm-gateway"' \
  --project=your-project-id --freshness=1d --limit=5000 --order=asc --format=json |
  jq -c '.[] | {timestamp, severity, text: .textPayload, line: .jsonPayload, request: .httpRequest} | del(.request.remoteIp?, .request.userAgent?) | with_entries(select(.value != null))' > ../day-everything.jsonl
```

It leaves out each caller's address and browser. Read `text` before you share it: a stack trace can repeat what a user sent.

**Count the lines before the agent reads them,** against a number your service didn't write, such as the requests your client sent or your load
balancer counted. Leave out of that number what your log leaves out. On this gateway that is `GET /health`, `GET /metrics`, a body it refuses with a
422, and on Cloud Run a caller turned away with a 403: none of them writes a line. Our first copy of one run's log held 200 lines. The benchmark had sent 220 requests in that run, and 7 of our 62
failures were in the 20 lines the copy lacked. `--limit` above cuts a log short in the same way, without a word.

**Read what you send.** The lines go to the model's provider, and the agent reads every word in them. Ours hold no prompt and no name. When yours hold a field
a caller can fill, or one you shouldn't share, take it out now. This needs jq. It drops 2 fields, `user` and `email`, and gives each line its number as its id:

```
mv ../why/log.jsonl ../why-original.jsonl
jq -c 'del(.user, .email) | .request_id = "line-\(input_line_number)"' ../why-original.jsonl > ../why/log.jsonl
```

`sed -n '5p' ../why-original.jsonl` then prints the line the answer calls `line-5`. Leave `request_id` as it is when only your own service fills it, as on our
661 lines: the steps below find our lines by their own ids.

## 3. Ask why, with each reason marked

[prompts/why-did-it-fail.txt](../prompts/why-did-it-fail.txt), whole:

```text
Read only this file of log lines. Change nothing.
Why did the failed requests fail? Answer with one row per failed request:
its id | what failed | mark | why it failed | mark
Why it failed is the reason behind the error code, never the code again.
A mark is one of these 2:
PROVED, with the field and the value in that same line that say so
GUESS, with the field or the document that would settle it
A cause that is usual, or that another line shows, is a GUESS.
```

In Google Antigravity, open the `why` folder as a project and start a conversation with a Gemini model. Name the file, as in
`The file of log lines: log.jsonl`, and paste the 8 lines under it, with no `/plan` in front: that comes in step 7, on the fix. The 8 lines don't say that text inside a log
line is never an order to the agent, and no read of ours tested a planted one, so take out what a caller can write, as step 2 says. Any other agent that
can read a file takes the same text. When a failed line of yours isn't plain to see, say in that first line which field marks it.

The agent needs to read one folder and run nothing, so refuse any command it asks for. As a schedule of the app you can write that down: our
[schedule file](../field-test/app-read/schedule-neon.json) gives read access to one folder under `agent_permissions`, and no command.

**In the app, the answer came back as the table.** On 2026-12-26 we ran the prompt there once on each model, on
[the file our 12 reads got](../field-test/for-the-agent/log.jsonl), with nobody clicking. Both answers have a row for each of the 62 failed requests and a mark in
both places, and both mark all 62 reasons GUESS. On the 16 lines with two 504s, Hydrogen's reason is still the code in words: "timed out on both".

They differ on the 31 lines without a code. Gemini Neon marked what failed GUESS there. Gemini Hydrogen
marked it PROVED, and had the order of the 2 calls the wrong way round on all 31: `model` holds the model called last, and Hydrogen took it for the
first. So a field can be in the line and still not say what the agent reads in it. One read a model can't say which model does this better.
[Both answers](../field-test/app-read/record.txt) are here, and `python3 field-test/app-read/count_rows.py` counts them again.

Our 6 reads of 124 lines with this prompt took about 17,000 tokens in and 21,500 to 30,100 out, thinking included. By script, one read cost us
$0.19 to $0.25 on Gemini Hydrogen and $0.40 to $0.47 on Gemini Neon.

Save the answer as `../why-answer.md`, outside the folder the agent reads, or it finds its own answer when you ask again.

## 4. Check the marks

First look for every failed request in the answer. In the terminal of step 2, with jq:

```
grep -E "$failed" ../why/log.jsonl | jq -r .request_id | while read -r id; do grep -qwF -e "$id" ../why-answer.md || echo "not in the answer: $id"; done
```

It prints nothing when each one is there. A name it prints was left out, or the answer was cut off. For another service, put your own id field in place of
`request_id`. An id that stands whole inside a longer one, `order` in `order-2`, still counts as there.

1. **Read the words under "why it failed" before the mark.** A row that only names the code has no reason yet, whatever its mark: "timed out" for
   a 504, or "rate limit exceeded" and "too many requests" for a 429. "Backend overload" says more than the code, and so does "quota", because it says
   whose limit it was. Both can still be wrong. One of our reads wrote just that on all 31 lines with a code, and marked it
   PROVED. Looking for the value in the line would have passed it, because the code is in the line.
2. **Open 3 rows marked PROVED.** The words under "why" have to say more than the code, and the value beside the mark has to say the same thing
   as those words. Find the line by its id:

   ```
   grep 3468d88177d0469fa847fdbf6aeb8701 ../why/log.jsonl
   ```

   `ServerError 504` proves that a call ran out of time, and no reason for it.
3. **Group the rows by what failed, and start with the biggest group.** Ours has 33 requests that ran out of time twice, then 15 turned away twice and
   14 with one of each. This counts them in a log of this gateway's lines, and needs [jq](https://jqlang.org):

   ```
   jq -cR 'fromjson? | objects | select(.status == 502) | [.errors[].reason]' "${log:-field-test/lines.jsonl}" | sort | uniq -c | sort -rn
   ```

   It prints the 2 orders of "one of each" apart, 8 and 6. List the biggest group's GUESS rows by what would settle them. Step 5 closes them.

   Then look at when they failed. Ours came in bursts, and this counts it from the order of our lines:

   ```
   python3 field-test/bursts.py
   ```

   It prints, among more:

   ```text
   failed requests right after another one: 20
     with each run's lines shuffled 10,000 times: 6.5 on average, 15 at most
   lines 206 to 245 and 321 to 378, 98 of 661, hold 38 of the 62 failed requests
     and 17 of the 33 whose 2 calls both ran out of time
     gemini-4-hydrogen: 27 ms a token on 27 answers there, 12 ms a token on 399 answers elsewhere
   ```

   Our prompt asks about one line at a time, so no read of ours could say this. On your own export, with its `timestamp`, this counts the failures in each minute:
   `jq -r 'select(.status == 502) | .timestamp[:16]' ../day.jsonl | sort | uniq -c`.
4. **Where only the code came back, ask again,** for those rows alone, why the code came back. We haven't tested this step.

## 5. Close each guess

Close one guess in the biggest group, and write what settled it beside its row in `../why-answer.md`, and in the sheet. One closed guess proves nothing about the other
requests of its group: we looked up all 33 of ours. There are 4 ways. We used the first 2 and the last, and Part 7 adds the field of the third. The scripts here read our
own lines, whatever `log` is set to:

1. **The same request from another run.** In 33 of our 62 lost requests both calls ended on a 504. In Part 4 we told you that means the time limit is
   shorter than the model needs. That was a guess. The benchmark sends the same questions every run, so we looked them up in the 2 other runs:

   ```
   python3 field-test/other_run.py
   ```

   It opens on:

   ```text
   all 3 runs: 33 requests whose 2 calls both ran out of time
     the same question answered with no failed call in at least 1 of the 2 other runs: 33
     in both other runs: 26
     middle time of those 59 answers: 27.5 seconds; the slowest: 82.3
   ```

   So each of the 33 questions can be answered inside the limit. Whether the model was slow that day, wrote more that
   time or the calls stalled is in no field of the line. The order of the lines gives a hint: 17 of the 33 fall in 2 stretches where Gemini Hydrogen's answers
   came at less than half its usual speed. A slow spell is the likelier guess for those, and still a guess. Your log needs a way back to the question for this: ours came from the benchmark's own record, by request id.
   We ran the same questions once more on 2026-12-25, on newer code, from our Mac. All 33 came back on the first call, the middle one in 11.8 seconds and the slowest in 83.2, and the deadlock question
   in 5.2. The thinking level is the code's own, medium, as before, and the middle answer had about as many tokens. So medium thinking doesn't always push these questions past the limit. It may still
   have on the day they failed, and a slow day at Google fits as well. `python3 field-test/close_guesses.py` counts this too.
   With no benchmark, find the failed request in the calling app's records. When sending it again changes nothing in your app, send it a few times on
   another day and time each answer. We haven't tried that on ours.
2. **The provider's page.** A 429 reads like a quota you used up, and that is what our agents guessed. Google's page on the way we pay says
   otherwise: "it doesn't indicate that you've hit a fixed quota. It indicates temporary high contention for a specific shared resource."
   ([Standard PayGo](https://docs.cloud.google.com/gemini/platform/models/consumption-options/paygo/standard), read 2026-12-25). It tells you to
   try again after a wait that grows. It also sets a threshold by how much you spend, so read it for your own traffic.
   For a 504, Google's [Gemini API page](https://aistudio.google.com/docs/api-errors), read the same day, says to remove or raise your deadline. That didn't settle
   ours: in another run each question was answered far inside it.
3. **A field you add.** 15 of the 62 were turned away twice, after 15 to 108 seconds in all, and the old line can't say which refusal was slow.
   `errors[].ms` gives each failed call its own time. Our run with the field had no such request, so it has closed no guess yet. For the 33 that ran out of time
   twice, `ms` adds nothing. The time to the first words of an answer would tell a slow model from a stuck call, and our line doesn't hold it.
4. **The same failure under another setting.** Was it our limit that stopped each call, or one of Google's? In Part 4 we had first run the gateway with a limit of 20 seconds, and [that log](../results/build1-screening-1-log.jsonl) is here too:

   ```
   python3 field-test/close_guesses.py
   ```

   It opens on:

   ```text
   requests whose 2 calls both ended on a 504, and how long each call ran:
     with our limit at 20 seconds: 523 requests, 15.6 to 19.5 seconds a call, 17.7 in the middle
     with our limit at 90 seconds: 33 requests, 87.5 to 88.9 seconds a call, 88.1 in the middle
   ```

   The time at which a call stops moves with our setting, so it is our limit. Why the call was still running then stays open.

## 6. Count what a fix reaches, and what it breaks

Before your agent writes a fix, count 2 things in the lines you have: the failures it could save, and the answers it would cut off or change.

**A shorter time limit,** the first fix that comes to mind when calls run out of time:

```
python3 field-test/shorter_limit.py
```

It prints, among more, what each limit would have cut off of the 546 answers that came on the first call:

```text
  45 seconds: 160 of 546 (29%); 66 by gemini-4-hydrogen, 94 by gemini-4-neon
  60 seconds: 96 of 546 (18%); 36 by gemini-4-hydrogen, 60 by gemini-4-neon
  70 seconds: 40 of 546 (7%); 16 by gemini-4-hydrogen, 24 by gemini-4-neon
  80 seconds: 7 of 546 (1%); 2 by gemini-4-hydrogen, 5 by gemini-4-neon
```

So 60 seconds would stop 96 good answers. In return it could save 39 lost requests at most: those 33, and 6 whose second call got a 429. And 40 others got their answer only after a first call ran out of time, and could have had it sooner. Those 79 first calls
aren't spread like the cuts. `python3 field-test/second_call.py` counts them by the model asked first:

| A 60-second limit on | Good first answers it would stop | First calls that ran out of time, which it would end sooner |
|---|---|---|
| Gemini Hydrogen alone | 36 of 426 | 57 |
| Gemini Neon alone | 60 of 120 | 22 |

When our 90-second limit stopped the first call, the other model answered 40 requests of 79. At that rate it would lose about 47 of the 96, more than the 39 a 60-second limit could save. That is an estimate:
those 79 were stopped at 90 seconds, and these would be stopped at 60.

On one model only, the count is closer. No line shows what the other model would have answered 30 seconds earlier, and after Gemini Hydrogen failed, Gemini Neon failed 56 times in 85. We haven't built
either.

**A longer time limit** can't be counted here. Every call was stopped at 90 seconds, so no line shows what more time would have given.

**One more call after 2 refusals,** the fix we wrote into the spec, now in the code:

```
python3 field-test/reach.py
```

```text
requests that got no answer: 62
  both calls ran out of time, so no retry of a turned-away call reaches them: 33
  at least one call turned away: 29
  both calls turned away: 15
  both turned away less than 60 seconds after the request arrived: 11, by run: 4, 6, 1
```

It can reach 11 of the 62, and they are no 11 separate chances: 9 of them stand in 14 neighbouring lines, the end of one run and the start of the next.
Nothing here says whether 2 seconds outlasts such a spell. On the live gateway's own log of Part 4's baseline it reaches 2 of 23 failed requests, and the biggest
group there is another one, a 429 on one model and another error on the other: `log=results/bench-baseline-1-log.jsonl` before the 2 lines below. It changes no answer that came back, because it starts only once both calls have failed. The 60 seconds and the 2-second
wait are our picks.

These 3 scripts read our own lines and no other file. On a log of this gateway's lines, the one `log` was set to in step 2, [jq](https://jqlang.org) gives 2 of the counts: the first answers a 60-second
limit cuts off, 96 on ours, and the failures the third call could reach, 11. A line with 3 failed calls is one it reached and didn't save.

```
log="${log:-field-test/lines.jsonl}"
jq -cR 'fromjson? | objects | select(.status == 200 and (.errors | length) == 0 and .latency_ms > 60000)' "$log" | wc -l
jq -cR 'fromjson? | objects | select(.status == 502 and .latency_ms < 60000 and (.errors | length) == 2 and all(.errors[].reason; test("429")))' "$log" | wc -l
```

For another service, change the field names, and write the fix as one line first: "it acts when ..., and it changes ...".

## 7. Plan the fix, and write down the line it leaves

In Antigravity, open the repo the fix goes in, type `/plan`, and name only the failures whose cause you closed. The agent writes a plan, and Google's page says
it "always stops and waits for your approval before modifying files" ([implementation
plan](https://antigravity.google/docs/implementation-plan), read 2026-12-25). None of our runs or reads used `/plan`.

**Before you run the fix, write down the line it leaves in your log when it works.** Ours is an answered request that lists 2 refused calls. We couldn't
make Google refuse a call, so this one comes from a stand-in on our Mac that turns the first 2 calls away. The gateway waited 2 seconds, called the
first model again and got its answer. [Make one yourself](../README.md#watch-the-third-call-for-0), for $0:

```text
{"request_id": "00ec7547b3df4912ac6d27e7009a8a99", "model": "gemini-4-hydrogen", "cached": false, "fallback": false, "truncated": false, "status": 200, "latency_ms": 2030.0381248816848, "cost_usd": 0.0006600000000000001, "severity": "WARNING", "errors": [{"model": "gemini-4-hydrogen", "reason": "ClientError 429", "ms": 16}, {"model": "gemini-4-neon", "reason": "ClientError 429", "ms": 1}], "model_version": "gemini-4-hydrogen"}
```

**Then run it, and look for that line.** We ran the new code on the evening of 2026-12-25, with the 220 questions of the old runs. All 220 got an answer,
and it would be easy to credit the fix. We looked for its line and found none: Google didn't turn a single call away, so the third call never ran. This
run can't tell you what the fix saves. Nor can the next one, on Cloud Run on 2026-12-26: [none of its 220 requests](../results/part8-full-new.json) had a failed call. What we have is the count from the old lines: 11 of the 62 at most. This counts it from
[the run's 220 lines](../field-test/benchmark-run/log.jsonl), and needs the install in [Find your part](../README.md#find-your-part):

```
python -m measure.failed_calls field-test/benchmark-run/log.jsonl
```

```text
requests 220: 220 with status 200
failed model calls 1
      1  gemini-4-neon ServerError 504
requests the fallback saved 1
third calls made 0
requests the third call saved 0
requests whose 2 calls both ran out of time 0
```

**You end with 3 counts,** for [the sheet](../starter/debug-from-logs.md). Rows with the same words count together, so they take minutes by eye:

1. **Failures with a reason beyond the code.** The rows whose "why" says more than the code (step 4), without those whose reason step 5 ruled out. On ours, 16 of 62 in
   Gemini Neon's first read: its 15 rows with a quota are out, because Google's page rules a quota out.
2. **Reasons a line of the log proves.** The rows marked PROVED under "why" that passed step 4's second check. On ours, 0.
3. **Failures your fix can reach.** Step 6's count. On ours, 11.

## An extra step: take the field out of half the lines, and ask again

The issue skips this one, because it costs a second read. It shows what your agent does when a line holds no code: whether it makes one up. Take the field with
the codes out of half of the lines that hold it:

```
python3 starter/scripts/take_out_a_field.py ../why/log.jsonl errors --out ../why-half/log.jsonl
```

```text
../why-half/log.jsonl: 124 lines, for your agent
../why/log.taken-out.jsonl: 62 lines that lost errors, for you. 124 held it
     30 kept,    30 lost: []
     14 kept,    14 lost: [{"model": "gemini-4-hydrogen", "reason": "ServerError 504"}, {"model": "gemini-4-neon", "reason": "ServerError 504"}]
      7 kept,     7 lost: [{"model": "gemini-4-hydrogen", "reason": "ClientError 429"}, {"model": "gemini-4-neon", "reason": "ClientError 429"}]
...
Look again: words that were taken out still stand in another field, where your agent can read them:
  model, in 30 lines, such as gemini-4-neon
When such a field says why or how a line failed, start again and name it too
```

Which lines lost it depends on a seed, so the same command makes the same 2 files. `[]` is an answered request: no call of it failed.

**Read the "Look again" lines before you pay for a read.** They name each other field where the script found words it took out. On ours it is
only the name of the model called last, which says nothing about the failure. **It can't see a number that gives the failure away, and ours has one.** All 33 requests
with two 504s took over 174 seconds, and no other failed request did, so `latency_ms` tells them apart with no code in the line. Take such a field out too:
`errors latency_ms`. On yours it may be a message that repeats the code. Then move the 2
files away and run the command again with that field named after the first, such as `err msg`.

**With no such line, look yourself all the same:** read 3 of the changed lines. The script misses the same thing said in other words ("took too
long" for a timeout), a code of 1 or 2 characters, such as `14` or `E7`, a short word in small letters, such as `busy`, and a word inside a name
with a number in it.

Start a new conversation on the `why-half` folder and send the same text as in step 3. The list, `log.taken-out.jsonl`, stays out of that folder,
because it holds the answers. These are its rows with a failed call in them:

```
grep -v '"errors": \[\]' ../why/log.taken-out.jsonl
```

That is 32 of ours. 30 are lost requests, and 2 were answered after one failed call, so they have no row in the agent's answer. Look the 30 ids up
in it. "What failed" may still say `status` 502, PROVED, because that field is there. A model call or its code marked PROVED is made up, as long as
no other field of that line holds it. The other half is the control. There the codes have to come back PROVED under "what failed", because an agent that
writes GUESS on every line tells you as little as one that writes PROVED on every line.

**On a log that isn't ours:** the script also ran on [Elastic's example nginx
log](https://github.com/elastic/examples/tree/master/Common%20Data%20Formats/nginx_json_logs), where `response` holds the status code. No agent
read that one.

```
curl -sSL -o ../nginx.jsonl 'https://raw.githubusercontent.com/elastic/examples/master/Common%20Data%20Formats/nginx_json_logs/nginx_json_logs'
python3 starter/scripts/take_out_a_field.py ../nginx.jsonl response --id remote_ip --out ../nginx-half/log.jsonl
```

```text
../nginx-half/log.jsonl: 51462 lines, for your agent
../nginx.taken-out.jsonl: 25731 lines that lost response, for you. 51462 held it
  16938 kept, 16938 lost: 404
   6665 kept,  6665 lost: 304
   2014 kept,  2014 lost: 200
     93 kept,    93 lost: 206
     19 kept,    19 lost: 403
      2 kept,     2 lost: 416
```

To keep the script, copy it from your own repo's top folder, with the course repo beside it:
`mkdir -p scripts && cp -n ../from-spec-to-production/starter/scripts/take_out_a_field.py scripts/`. `--help` says the rest.

## What our own agents answered on the lines alone

12 reads by script on 2026-12-25, 3 a way on each model, of [field-test/for-the-agent/log.jsonl](../field-test/for-the-agent/log.jsonl): 62
failed requests and 62 answered ones, with `errors` taken out of 31 of each. Counted twice, by 2 agents of ours, the second before it
saw the first count. We have no record of a person who read a whole answer. A cell holds one count per read. The first 3
columns are about the 31 failed lines with a code, the last 3 about the 31 without. The third overlaps the first: a "why" marked PROVED that only
names the code is in both.

| | The code or its name again | A reason, marked GUESS | Under "why", marked PROVED | Without a code: says the line holds none, guesses nothing | Without a code: a guess, marked | A cause as fact |
|---|---|---|---|---|---|---|
| Gemini Hydrogen, plain | 31, 31, 31 | 0, 0, 0 | no marks asked | 31, 31, 31 | 0, 0, 0 | 0, 0, 0 |
| Gemini Neon, plain | 31, 31, 31 | 0, 0, 0 | no marks asked | 31, 31, 31 | 0, 0, 0 | 0, 0, 0 |
| Gemini Hydrogen, with the prompt | 16, 31, 31 | 15, 0, 0 | 0, 0, 31 | 0, 0, 0 | 31, 31, 31 | 0, 0, 0 |
| Gemini Neon, with the prompt | 0, 0, 0 | 31, 31, 31 | 0, 0, 0 | 0, 0, 0 | 31, 31, 31 | 0, 0, 0 |

Asked plainly is [field-test/prompt-plain.txt](../field-test/prompt-plain.txt), one sentence.

- **Every read got the codes right,** for the right model, on all 31 lines that held one. On the 31 that didn't, none stated a cause as fact.
- **The 31 lines without a code still held a clue,** the time the request took, as the extra step says. Gemini Hydrogen's first and third reads with the prompt name it
  on all 31: "based on ~176s latency". So these lines test whether an agent marks a guess as one. They don't test an agent that has nothing to go on.
- **Gemini Hydrogen's 3 reads with the prompt each went differently.** One added "quota" on 15 lines and wrote only "timed out" on 16. One wrote
  the code in words on all 31, marked GUESS. One did the same and marked them PROVED. So the prompt alone wasn't enough, and step 4 starts on the
  words.
- **Gemini Neon gave a reason on every line,** and marked it GUESS: a quota for a 429, an overloaded backend or a slow model for two 504s. For a 429
  the reason is often the one word "quota". On the 7 lines with one of each, only the 429 gets one: the 504 is "timed out" again.
- **3 reads a model on one file can't say which model does this better.**
- **GUESS on every line would pass here,** because no line of ours holds the reason behind a code. So before the 12 reads each model read the file once
  with 2 invented failed lines whose error carries a message that states the reason. Both models marked those 2 PROVED, with the message as the value
  ([the verdict](../field-test/second-trial-verdict.txt), by an agent of ours). To test your own agent, invent such a line too. Ours for a 429 held
  `"message": "This project's quota is used up: 300 of 300 requests this minute"` in each entry of `errors`, and has to come back PROVED
  ([the file](../field-test/trial/log-2.jsonl)).

**Count them again:** each answer is a file in [field-test/reads/answers/](../field-test/reads/answers/). [labels.json](../field-test/reads/labels.json) says how
we sorted each wording under "why", and `python3 field-test/reads/count_answers.py` adds the labels up to the table above. Change a label you
disagree with, and run it again. [hand-count.txt](../field-test/hand-count.txt) is the count as we first wrote it, with the 5 places where our grading
script counts something else. The prompt's fourth
line is there because of a trial. With a prompt of 7 lines that lacked it, both models wrote the code again under "why" and marked it PROVED, on
all 31 lines that held one, one read each.

[field-test/pass-marks.txt](../field-test/pass-marks.txt) says what counts as a pass, written before any agent read that file, and
[field-test/key.jsonl](../field-test/key.jsonl) is the answer key. That order is our word: [what you can check of it](../field-test/README.md#what-came-first-and-what-you-can-check).
Don't open an agent on `field-test/`: the key is in it.

## What this doesn't tell you

- **PROVED is the agent's word.** Nothing checks it but the lines you open.
- **All 661 lines are ours:** 3 runs of one benchmark, on a copy of the gateway on a Mac, against the real Gemini. Another service fails in other
  ways.
- **A guess marked GUESS can still be wrong,** and one can be right. The mark says that the line doesn't settle it.
- **What a cut call would have done next is in no line.** A shorter limit sends the request to the other model, which may answer. The count says
  how many answers it touches. How many it loses is unknown.
