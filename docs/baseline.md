# Deploy the gateway and record its baseline

The manual for Part 4, [How to Build an LLM Gateway With Google Antigravity](https://theaiengineer.substack.com/p/building-an-llm-gateway-with-google),
in the order you do it. The deploy and the baseline need a Google Cloud project with a billing account, and a full baseline costs
about $7. For the same commands on a stand-in for Gemini, with no account and for $0, start with
[examples/rehearse-baseline.sh](../README.md#rehearse-the-baseline-for-0). For a service of your own, go to
[the last section](#record-the-same-baseline-on-your-own-service).

Our baseline, of 2026-12-10, is in [results/bench-baseline-1.json](../results/bench-baseline-1.json):

```text
requests 200   errors 23   p50 28.6 s   p99 172.0 s   uncached p99 172.0 s
cost per request $0.0300   eval pass rate 0.95 (19 of 20)
```

What these numbers leave out:

- **It is one run.** Its p99 is the second slowest of 177 answers, and a second run of the same code can differ a lot
  ([Compare](#compare-a-new-run-with-the-baseline)).
- **The cost can run low.** The gateway records $0 for a call that failed or timed out, and Google may still bill it. This run
  had 44 of those. Check `cost_usd` against your bill.
- **An agent wrote the 200 prompts.** The 40 long ones come from a few templates filled with made-up code and logs: 10 open with
  "Analyze the following production incident log" and 10 with "Review this draft Architecture RFC". Your own traffic will give
  another p99.
- **The missing eval case is no wrong answer.** Both its calls got a 429, so it came back with nothing.
- **The 20 eval cases are easy.** 10 ask for the number of an HTTP status code. The other 10 come from 5 puzzle templates, and for
  3 of them an answer that only repeats the question passes. They catch a change that breaks answers on both models. They say nothing
  about the quality of a long answer, and half of ours to the 200 prompts ran past 520 words.

## 1. Pick the version, and sign in

**To compare your run with ours, deploy `build-1`, and measure from `main`.** The baseline ran on the code at `build-1`; `main` has 2
thread-safety fixes, a new health path, Part 7's third call and Part 8's streaming since. Give the deploy a clone of its own, and run its 2 deploy commands of step 2 there:

```
git clone --branch build-1 https://github.com/paolo-perrone/from-spec-to-production ../gateway-build-1
```

Run everything else on this page here, on `main`: the proxy, the benchmark, the comparison. The 2 versions' results don't mix, because
`build-1`'s benchmark records less than `main`'s `accept` needs.

Install Google Cloud's command-line tool, [gcloud](https://cloud.google.com/sdk/docs/install), then:

```
gcloud auth login
export PROJECT=your-project-id REGION=us-central1
export FAST_PRICE_IN=1.5 FAST_PRICE_OUT=7.5 STRONG_PRICE_IN=3 STRONG_PRICE_OUT=15
```

The 4 prices are US dollars per million tokens, from Google's price list on 2026-12-10. Read the list on the day you deploy. The
deploy script and the benchmark both read these variables, so you type each price once.

**Set a budget alert before you deploy.** The service can grow to 20 instances of paid model calls. In the Google Cloud console,
[Billing, Budgets & alerts](https://console.cloud.google.com/billing/budgets) sends you an email when the project passes an amount
you choose. It doesn't stop the spending.

## 2. Deploy it

The first command is for a new project, once: it turns on the APIs and makes the service account with its 2 roles.

```
deploy/cloud-run.sh setup "$PROJECT"
deploy/cloud-run.sh deploy "$PROJECT"
```

`DRY_RUN=1` in front of either prints the commands and runs none. [The script](../deploy/cloud-run.sh) holds every setting our
baseline ran on, read from the live service. To change the region, a model, a price, the deadline, a thinking level or any other
setting, export its variable first; the script's first lines name them. It labels the service with the commit of your folder.

- **The deadline is 90 seconds.** The code's default is 20, and at 20 our first eval screening lost 588 of 1,222 requests.
- **The health path is `GET /health` on `main`, and `GET /healthz` at `build-1`.** On Cloud Run `/healthz` gets a 404: Google's front
  end answers it before the request reaches the gateway, so an uptime check on that path reports a healthy gateway as down. Part 6
  moved the path, and `/health` answers 200 on our live service. A service deployed from `build-1` has no health path that works there.
  Cloud Run's own startup check opens the port and calls neither ([SPEC.md](../SPEC.md), section 8).
- **`GET /metrics` reads one instance.** It answers with the numbers of whichever instance takes the call.
- **An instance takes 80 requests at once and works on 40.** The other 40 wait, and the gateway's own clock doesn't count that wait. A
  health check, `/metrics` and an answer from the cache wait in the same line, so a busy instance can look like one that is down.
  Before you send it that much traffic, `export CONCURRENCY=40`, and Cloud Run starts another instance instead.
- **`max_tokens` does not cap the bill.** A request for 256 tokens can be billed for up to 8,448 output tokens, because the model
  gets 8,192 more to think with.
- **2 different models, always.** With the same model in both places the gateway prices every answer at the `STRONG_` prices, and its
  fallback asks the model that just failed. The script refuses that.
- **The service's account can do more than call a model.** Its role, `roles/aiplatform.user`, is wider than that. For a second service the
  script has 2 more commands: `SERVICE=llm-gateway-new deploy/cloud-run.sh narrow "$PROJECT"` gives it an account of its own with 1 permission, to
  call a model, and `widen` in its place goes back. **We have run both on stand-ins only, never on Google Cloud,** so we don't know whether that permission is
  enough. Both refuse `llm-gateway`, and our own services run on the wider role.

**Do you need the bigger model at all?** With `auto`, our routing sent 71 of 135 questions to the model that costs twice as much per
token, and those answers were no better. If [your own screening](part-4-guesses.md#check-your-own) says the same, run
`export AUTO_STRONG_ABOVE_TOKENS=8000` before the deploy: that is the longest prompt the gateway takes, so every `auto` request goes to
the fast model. A request that asks for `best` still gets the bigger one, and so does the second try after a failure.

To see the container start before Google builds it, with Docker on your machine, no Google account and a key that is not real:

```
docker build -t llm-gateway-check .
docker run -d --rm --name llm-gateway-check -p 127.0.0.1:8088:8080 -e GEMINI_API_KEY=fake \
  -e FAST_MODEL=gemini-4-hydrogen -e STRONG_MODEL=gemini-4-neon \
  -e FAST_PRICE_IN=1.5 -e FAST_PRICE_OUT=7.5 -e STRONG_PRICE_IN=3 -e STRONG_PRICE_OUT=15 llm-gateway-check
sleep 5; curl http://127.0.0.1:8088/health
docker stop llm-gateway-check
```

The build takes a minute or 2, and the `curl` prints `{"status":"ok"}`. CI does the same at every change. In your clone of `build-1`,
end the `curl` on `/healthz`.

## 3. Say who may call it

The service is private: Cloud Run answers a 403 to a request with no Google sign-in. To let an app in, give the account it runs as
the Cloud Run Invoker role:

```
gcloud run services add-iam-policy-binding llm-gateway --project="$PROJECT" --region="$REGION" \
  --member=serviceAccount:YOUR_APP@YOUR_PROJECT.iam.gserviceaccount.com --role=roles/run.invoker
```

The app then sends a Google identity token made for the service's URL with each request
([Google's guide](https://cloud.google.com/run/docs/authenticating/service-to-service)). We have not run this step.

## 4. Reach it from your machine, and send one request

[scripts/auth_proxy.py](../scripts/auth_proxy.py) adds your sign-in to every request and renews it every 30 minutes. Use it
in place of `gcloud run services proxy`, which stopped answering about an hour into our first run: that run lost 139 of its 200
prompts.

```
URL=$(gcloud run services describe llm-gateway --project="$PROJECT" --region="$REGION" --format='value(status.url)')
python scripts/auth_proxy.py 8090 "$URL" & proxy=$!
for _ in $(seq 30); do curl -s -o /dev/null http://localhost:8090/health && break; sleep 1; done
curl -s http://localhost:8090/v1/generate -H 'content-type: application/json' \
  -d '{"prompt": "In one sentence, what is a p99 latency?", "quality": "fast"}'
```

The last command makes one paid call, and prints nothing until the answer is whole. Half of our benchmark's answers took over 28
seconds, a one-sentence question once took 93, and the longest wait is 3 minutes: 90 seconds on each model. Then one JSON object
comes back, with `text`, `model`, `cached`, `fallback`, `truncated`, `latency_ms`, `cost_usd` and `request_id`. Read the whole `text`
before you pay for 220 more. Then call every path your spec names, for $0:

```
python -m measure.call_paths http://localhost:8090 /health /metrics
```

On a service deployed from `main`, both come back as a 200. On one deployed from `build-1`, `/health` comes back as a 404, because that code
doesn't have it, and `/metrics` as a 200. When the sign-in is missing or the URL is empty, the proxy stops at once and says so.

## 5. Record the baseline

**This run costs about $7 and takes about 45 minutes.** Leave the service with no traffic for 15 minutes first. After a quiet
spell Cloud Run shuts the last instance down, and the next request waits for a new one, as your users' would. Keep the laptop on
power and awake for the whole hour, because the proxy runs on it. On a Mac, the first line does that; on Linux, write
`systemd-inhibit --what=idle:sleep sleep 7200 &`.

**Never run it twice on the same instance within an hour.** The gateway keeps each answer for an hour, so the second run would get the
first one's answers, in 0 seconds and for $0. Deploy again, which starts a new instance, or wait the hour. The benchmark warns
when an answer came from the cache, and the comparison refuses such a run.

```
caffeinate -ims -t 7200 &
LIVE=$(gcloud run services describe llm-gateway --project="$PROJECT" --region="$REGION" --format='value(metadata.labels.commit)')
python -m gateway.bench --url http://localhost:8090 --out results/bench-baseline-2.json --workers 5 --max-usd 10 \
  --answers results/bench-baseline-2.answers.jsonl \
  --note "gateway at commit $LIVE, 90-second deadline, medium thinking"
```

It sends the 200 prompts in [bench/prompts.jsonl](../bench/prompts.jsonl), then the 20 cases in
[evals/cases.jsonl](../evals/cases.jsonl), and ends on the 2 lines above. While it runs:

- It says how far it is every 20 requests, and writes each reply to `results/bench-baseline-2.json.partial.jsonl`, so a run you stop
  keeps the answers you paid for.
- It stops when 10 requests in a row never reach the service or are turned away with a 401, 403 or 404, when 10 in a row get no answer from its model, and when the answers cost
  `--max-usd`. When no prompt gets an answer, it writes no baseline.
- It stops when the cost of the first 5 answers can't come from the prices you gave. That catches prices that are all far off, such as
  $100 for $1.50. It can't catch one that is off by half, because the gateway reports no token counts.

Before those 2 lines it prints what they leave out:

- **What failed, by status.** A request that never reached the service (a lost connection, or the proxy's 599) is counted as lost on
  the way, and not as an error of the service.
- **The p90, and how many answers the p99 rests on.** On 177 answers a p99 is the 2nd slowest one, so 1 slow call moves it. The p90
  rests on 18.
- **The p99 of the time this machine waited,** failed requests included. The 2 lines use the gateway's own clock, which starts late. To
  put every number on this machine's clock, add `--client-clock`; a run made with it compares only with another one.
- **The fallbacks:** the answers the second model gave after the first one failed.

`--answers` keeps every question with its answer, so you can read what you paid for and compare it later with
`python -m measure.side_by_side`. The result keeps the time, the prices, a hash of the prompt and eval files, and one row per request. Its `commit` is the folder the
benchmark ran from, marked when files in it had changed. What the service runs is in the note: `LIVE` is the commit the deploy
script labelled it with. To keep every setting of the service beside it:

```
gcloud run services describe llm-gateway --project="$PROJECT" --region="$REGION" --format=export > ../llm-gateway-service.yaml
```

That file names your project and lists the settings. Keep it out of a public repo.

## 6. Read the wait for a new instance

The gateway's clock, `latency_ms`, starts once a request reaches the code. Each row's `wall_ms` is the time your machine waited, so
the first row shows what the quiet spell cost:

```
python -c "import json; r = json.load(open('results/bench-baseline-2.json'))['rows'][0]; print(r['wall_ms'], r['latency_ms'])"
```

Our baseline started on an instance that was already up, so we measured the wait on its own: about 5 seconds.
`python -m measure.real_traffic` does that, with at least 31 paid calls to short questions:

```
python -m measure.real_traffic --url http://localhost:8090 --out results/real-traffic-2.json --quiet-before "15 minutes with no traffic"
```

The benchmark sends a new prompt only when one of its 5 workers has its answer. So when the gateway slows down, the prompts
arrive more slowly too, and a queue that would build under traffic that keeps arriving stays out of its numbers. The gateway's own
clock misses a queue as well: an instance takes up to 80 requests at once and works on 40, and the others wait before their clock
starts.

## 7. Read the failed calls

Each line of the gateway's log lists the model calls that failed, with the reason. Count them:

```
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="llm-gateway"' \
  --project="$PROJECT" --freshness=3h --limit=5000 --format=json > ../log.json
python -m measure.failed_calls ../log.json --result results/bench-baseline-2.json
```

The log also holds your test request and step 6's. With `--result` it counts only the requests of that benchmark, by their ids.

It ends on the number of requests whose 2 calls both ran out of time, which no fallback saves. Ask how long that
kind of question usually takes, because the fixes are opposite. When that kind of question usually takes about as long as your deadline, the deadline is too short: raise it. When it
usually takes far less, those calls ran slow or stalled, and a longer deadline may only make the wait longer. No field of the log says which. We met both. At 20 seconds, most
failed calls had hit the deadline, and one question that got through at 90 took 21.5 and 33.7. At 90, we sent 31 one-sentence questions, and 28 took 3 to 44 seconds; one took 84, one lost its
first call at 90 seconds, and one lost both and failed after 178 ([results/real-traffic-1.json](../results/real-traffic-1.json)).
A 429 means Google's shared capacity ran short. The gateway answers it with the other model. Since Part 7, when both calls are turned away
within 60 seconds of the request, it waits 2 seconds and asks the first model once more; the code at `build-1` never does. To deploy without that third
call, `export RETRY_WITHIN_S=0` first. No run of ours has judged it: that takes runs with 0 and with 60 by turns, at the same hours, until both have met refusals. For your own
service, [examples/wait_and_retry.py](../examples/wait_and_retry.py) is 10 lines to copy, with a wait that grows.

The count tells the 2 apart: `requests the fallback saved` are answers after 1 failed call, and `requests the third call saved` after 2.

## Compare a new run with the baseline

```
python -m measure.compare results/bench-baseline-1.json results/bench-baseline-2.json
```

It prints the 2 runs side by side, and ends with one of 4 exit codes:

- **0, held.** Nothing got worse.
- **1, worse.** More requests failed or fewer eval cases passed than chance explains, or the cost per request rose more than 10%, or
  users got a fifth less: shorter answers, or fewer with code.
- **3, not clear.** The errors or the eval pass rate got worse by no more than 3 runs of the same code moved: 13 points and 0.15.
- **2, refused.** The 2 runs don't compare: a different number of prompts at once, different prices, a different prompt or eval file, each
  request's time read in a different place, or answers from the cache.

A CI step fails on any code but 0. To let a "not clear" pass, end its command with `|| [ $? -eq 3 ]`. On the p99 it prints both
values and no verdict.

- **An eval case with no answer counts as failed,** as the issue counts it. When such cases explain the whole fall, it says so: read
  the errors first.
- **"Held" means no worse than the baseline,** and ours lost 23 of 200 requests. Give your own limits, in percent and seconds, and a
  run over one fails: `--max-errors 2 --max-p99 60`.

**One run against one settles little.** 3 runs of one version of this gateway lost 5, 31 and 15 of 200 requests, and their costs were 26%
apart. Of the 6 ways to pair them, 3 come out "not clear", and 2 come out "worse" on the cost alone. To decide, make 3 runs of each
side, old and new in turn. **At our prices that is about $42 and 4 and a half hours.** We have not run all of it. On 2026-12-26
we had 2 services side by side on Cloud Run and made 1 run of each, both at the same time. The loop and the last command ran on a stand-in.

In a clone of the old code:

```
SERVICE=llm-gateway-old deploy/cloud-run.sh deploy "$PROJECT"
```

In a clone of the new code:

```
SERVICE=llm-gateway-new deploy/cloud-run.sh deploy "$PROJECT"
```

Then stay in one clone, of `main`, whatever the 2 services run. Start a proxy for each as in step 4, the old service on port 8090 and the
new one on 8091, and run:

```
live() { gcloud run services describe $1 --project="$PROJECT" --region="$REGION" --format='value(metadata.labels.commit)'; }
OLD=$(live llm-gateway-old); NEW=$(live llm-gateway-new)
for n in 1 2 3; do
  python -m gateway.bench --url http://localhost:8090 --out results/old-$n.json --workers 5 --max-usd 10 --note "old: $OLD"
  python -m gateway.bench --url http://localhost:8091 --out results/new-$n.json --workers 5 --max-usd 10 --note "new: $NEW"
done
python -m measure.run accept --id my-change --old results/old-*.json --new results/new-*.json
```

A round of 2 runs takes about 90 minutes, longer than the cache keeps an answer, so each round meets an empty one. If yours takes less
than an hour, add a `sleep` to the loop: `accept` refuses a run with cached answers.

`accept` keeps the change only when its slowest run beats the old code's fastest, and errors, answers, cost and what users get held.
A service that reports no cost is judged on the rest. [docs/overnight.md](overnight.md) has a script that makes the runs and applies
the rule by itself, on a gateway on your own machine.

**This rule is strict, so it loses most real wins.** `python -m measure.rule_odds` plays it on made-up runs that vary as our 3 did. A
change that halves the p99 and touches nothing else is kept 25% of the time. A change that does nothing is kept 1.3%. The 2
averages it compares move on their own, so equal code fails the errors guard 49% of the time and the eval guard 46%.

So when `accept` says the p99 won and a guard failed, read its line on all the runs together before you drop the change. When the 2
error rates are a few points apart, and the eval rates a case or 2, chance explains it: make 3 more runs of each side and read all of them
together. When they are far apart, the change broke something. Never run again only until it passes.

## Undo the deploy

```
kill $proxy
deploy/cloud-run.sh undo "$PROJECT"
```

It deletes the service, its service account and that account's role, and `gcloud` asks before each delete. A second service goes
first, with its name: `SERVICE=llm-gateway-new deploy/cloud-run.sh undo "$PROJECT"`. It leaves the container
images in Artifact Registry, under `cloud-run-source-deploy`, and the uploaded code in Cloud Storage, because other services of your
project may use the same places. We have checked the commands it prints and never run them.

## Record the same baseline on your own service

The benchmark runs on any service of yours that calls a model, through one file that says how a prompt becomes your service's
request and where the answer sits in its reply. The template speaks to a made-up service, so try it as it is first. No model is
called:

```
python3 examples/ask_service.py 8400 & ask=$!
sleep 1
python -m gateway.bench --adapter bench/adapter_template.py --url http://localhost:8400 --workers 5 \
  --prompts bench/trial-prompts.jsonl --evals examples/ask-cases.jsonl --out ../ask-1.json
kill $ask
```

```text
20 of 23 requests
wrote ../ask-1.json
failed: 1 with status 503
p90 0.2 s   19 answers behind the p99, which is the slowest of them
waited here, failures included, p99 0.2 s   fallbacks 0
requests 20   errors 1   p50 0.1 s   p99 0.2 s   uncached p99 0.2 s
cost per request $0.0001   eval pass rate 0.67 (2 of 3)
```

Then copy the template, fill in your own service, and try it on one prompt and one eval case before the 220:

```
cp bench/adapter_template.py my_adapter.py
head -1 my_prompts.jsonl > ../one-prompt.jsonl; head -1 my_cases.jsonl > ../one-case.jsonl
python -m gateway.bench --adapter my_adapter.py --url https://your-service --out ../my-trial.json \
  --prompts ../one-prompt.jsonl --evals ../one-case.jsonl
```

When it can't read an answer it says why and writes no result. Else read the row it wrote: the eval's `text` holds the whole answer.
Then the baseline:

```
python -m gateway.bench --adapter my_adapter.py --url https://your-service --workers 5 \
  --prompts my_prompts.jsonl --evals my_cases.jsonl --out results/my-baseline-1.json --answers results/my-answers-1.jsonl
```

- **Your prompts.** 200 of them, every one different, in the shape of ours: one JSON object on each line. Take real requests when you
  can, because the p99 is only as real as they are. **Take names, customers' data and secrets out first.** The `.partial.jsonl` file
  holds every prompt and every reply. Git ignores files named `my_...` and `results/my-...` here, so keep those names.
- **Your eval cases.** 20 questions, each with a short text its right answer must contain. The text may stand anywhere in the answer,
  inside a longer word or number too: a case that expects `89` passes on `189`. So have the question ask for a form nothing else
  matches, such as `TOTAL=89`, and keep the expected text out of the question, or an answer that repeats it passes. The benchmark names
  the cases that break the second rule.
- **Pick the 20 by asking both models.** Copy the adapter once for each model your service can use, and screen your candidates. It makes
  5 requests to each model for each one, so 40 candidates are 400 paid requests:

  ```
  python -m measure.run screen-evals --id my-screen --url https://your-service --candidates my_candidates.jsonl \
    --adapter my_small_adapter.py --adapter my_big_adapter.py --workers 5 --cases-out my_cases.jsonl
  ```

  Add `--max-usd 10` to stop it at a cost. A screening that stopped leaves its finished candidates in `results/my-screen.rows.jsonl`, and
  `python -m measure.screen_report` reads that file too. It also prints each model's slowest answer, the first number to know before
  you set a deadline. Switch your service's cache off for this: the 5 runs differ only in `max_tokens`, so a cache can give 1 answer 5
  times. It warns when your adapter's `cached` says so.

  With one model, give one adapter, and it keeps 20 cases that model passes every time. When your service picks the model itself, a
  third adapter shows where it sends each question; the template says what that needs. When it finds too few of a kind, it names the
  command that picks 20 from the record.
- **The time.** When your service reports none, the benchmark times each request on your machine and says so in the result
  (`latency_from`). That time includes the network and any wait for a new instance.
- **The first word.** For a service that streams, the time is the last piece's. The time to the first word, which a chat user waits for, is
  not measured here.
- **The cost.** When your service reports none, the cost per request is left empty. The 4 price variables of step 1 are the
  gateway's, and the benchmark ignores them here. To record your own prices, give all 4 as flags, such as `--fast-price-in 0.5`.
- **Errors.** Any 2xx status is an answer, and a missing or empty one counts as an error. A service that streams its answer needs the
  template's `parse` function, and a sign-in that expires during the run needs `HEADERS` as a function. The template shows both.

To keep the benchmark, copy it into your own repo: 3 files and 1 package, in
[starter/README.md](../starter/README.md#record-a-baseline-of-your-own-service). The screening above runs from a clone of this repo.
[prompts/record-a-baseline-on-your-own-service.md](../prompts/record-a-baseline-on-your-own-service.md) is this section as a request
for a coding agent.
