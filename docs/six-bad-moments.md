# 6 bad moments, and what has to hold after each

Every one of these broke code of ours that an agent had written and that had passed its tests. No test had asked about the moment itself. So make
each one happen on purpose, with a stand-in where your model is, and look at what is left afterwards.

> Status: all 6 commands were run on 2026-12-28, on macOS, for $0. No model was called: each runs on a stand-in, and shows the fault on the code that had
> it. [Our month's page](the-month.md#the-11-cases-behind-the-faults) says which task left each one, and which came back in 5 new builds. We saw moment 4 on the real Gemini too, in Part 5's runs: the change left a call out on about 50 of every 200 questions ([measurements.md](measurements.md)).

| # | The bad moment | What has to hold afterwards | Make it happen, from the repo's top folder | What it shows |
|---|---|---|---|---|
| 1 | The model cuts an answer off, then the same question comes again | The next person gets a whole answer | `python scripts/show-the-cached-answer.py` | The build an agent made from one sentence sends the cut-off answer again, from its cache |
| 2 | The first model fails, the second answers, and the same question comes 3 times | The answer is paid for once | `python -m measure.cache_key_cost` | 6 model calls for 3 requests with the agent's cache key, 2 with today's |
| 3 | 2 requests meet on one cached answer that has just expired | Both get an answer | [3 commands](#moment-3-in-3-commands) | The cache at the tag `part-3` raises an error on one of them. Today's doesn't |
| 4 | The first model is slow, so the second is asked too | The count holds the cost of every call you started | `python -m measure.slow_model` | [The overnight change](../examples/night-change.patch) pays for 2 calls and counts 1 |
| 5 | The caller leaves before the first words of a streamed answer | The request leaves its log line and its cost | `python -m measure.caller_leaves` | **Today's gateway still fails this one:** no log line and no cost ([SPEC.md](../SPEC.md), section 13) |
| 6 | One model answers, then the other blocks the prompt | The answer you paid for is in the total | `python shift/second/show_faults.py`, its first line | The second shift's change puts $0.002 in the log line and $0 in the total |

They need [the install](../README.md#find-your-part), and a clone with its history: 3, 4 and 6 take the old code from old commits and tags. A `--depth 1` clone and a downloaded archive have none. In a shallow clone,
fetch it first: `git fetch --unshallow --tags`. 1, 2 and 6 were here before. 4 and 5 came with this page.

## The issue's 5 moments, and our 6

[Part 8's issue](../README.md#from-part-8) counts 5 moments and this page 6. They are 2 lists with their own numbers, so here is each of the issue's, with ours and a command from the repo's top folder:

| The issue's moment | Ours | Make it happen |
|---|---|---|
| 1. It stops halfway | 1 | `python scripts/show-the-cached-answer.py`, or `python3 ten-builds/judge/ask_twice.py --model YOUR-MODEL` for a service of yours |
| 2. It answers late, and you ask again | none: ours are all about a model, and this one is a payment | `python -m pytest examples/test_charged_once.py` |
| 3. The caller leaves | 5 | `python -m measure.caller_leaves`, and `python -m pytest examples/test_caller_leaves.py`, a test to copy |
| 4. You pay, and no log says so | 4 and 6 | `python -m measure.slow_model`, then `python shift/second/show_faults.py`, and `python -m pytest examples/test_slow_first_model.py`, a test to copy |
| 5. Every test passes, and the next start fails | none: nothing of ours failed that way | `python -m pytest examples/test_it_starts.py` |

Our 2 and 3 aren't among the issue's 5: the second model's answer paid for again, and 2 requests on an answer that has just expired. They held in all 10 of [our first builds](../ten-builds/README.md), with the lines and without.

## Moment 3, in 3 commands

2 requests sent at the same time almost never meet: we sent 400 pairs and none failed. The test holds both at that instant. This puts the old cache in, runs the test, and puts
today's back:

```
git checkout part-3 -- gateway/cache.py
python -m pytest measure/test_threads.py -k expired
git checkout HEAD -- gateway/cache.py
```

The test fails with a `KeyError` on the old cache. Run the second line again after the third, and it passes.

## Moment 4, the slow model

```text
before the change: fast-model answered | calls that ran to their end 1, for $0.0002 | the log line says $0.0002 | /metrics says $0.0002
with the overnight change: strong-model answered | calls that ran to their end 2, for $0.0022 | the log line says $0.0020 | /metrics says $0.0020
OK: with the overnight change, the slow call is paid for and in no count
```

The prices are the stand-in's. The change isn't merged. Today's gateway asks one model after the other, so it never has 2 calls open at once.

## Moment 5, the caller who leaves

```text
a caller who stays, streamed: the model's call ran to its end | log lines 1 | its cost is in /metrics
a caller who leaves before the first words, streamed: the model's call ran to its end | log lines 0 | its cost is not in /metrics
a caller who leaves before the first words, plain: the model's call ran to its end | log lines 1 | its cost is in /metrics
OK: a caller who leaves a stream leaves no log line and no cost, as SPEC.md, section 13, says
```

It runs today's code with Google's real library, on a stand-in for Google. Google's own table says it bills nothing for a stream canceled before its first piece, and it doesn't say what one costs that runs on with nobody there ([the bill's page](compare-with-the-bill.md#3-when-the-bill-is-higher-look-here-first)).

The same fault stands as a test that is expected to fail, so nobody forgets it: `python -m pytest examples/more-tests/test_rules_part_8_leaves_out.py` ends on `1 xfailed`. The day the gateway is fixed it ends on `1 failed`, and
[the file](../examples/more-tests/test_rules_part_8_leaves_out.py) says what to do then.

## On your own service, with our stand-in

This is moment 1, the cut-off answer, on a service you run. A stand-in answers in your model's place: it stops its first answer halfway and gives whole ones after that. It calls no model, costs $0,
and needs Python 3.9 or later and nothing installed. Run your service on the same machine. If it runs in a container, start the stand-in with `--host 0.0.0.0`, which lets your network in too, and write `host.docker.internal` in place of `127.0.0.1` in the
address; on Linux the container also needs `--add-host=host.docker.internal:host-gateway`.

1. **Start the stand-in,** with the name of the model your service calls. Give `--model` again for each other model it may call, the one it asks first in front:

   ```
   cd ten-builds/judge
   python3 ask_twice.py --model YOUR-MODEL
   ```

   For code that calls an OpenAI-shaped address, as most providers and local servers have, add `--format openai`. It prints an address and the setting to change, and waits. The address is `http://127.0.0.1:8377` at every start, so you set it once. When that port is taken it says so and takes another, or pick one with `--port`.
2. **Set what it prints where your service starts, and restart the service.** For the google-genai library that is `GOOGLE_GEMINI_BASE_URL` and `GOOGLE_VERTEX_BASE_URL`. For OpenAI's library it is `OPENAI_BASE_URL`,
   the address plus `/v1`. An address written in your code wins over all 3, so change it there.
3. **Ask your service "How do I rotate a key?" twice,** the second time once the first answer is there. The first may stop at "First, open the". The second has to be "First, open the console."
4. **Press Enter where the stand-in waits.**

On [build 01](../ten-builds/README.md), whose agent called it ready to deploy, both answers stop at "First, open the", and step 4 prints this:

```text
Calls the stand-in got: 1
  1. first-model, at 0.0 s: stopped halfway, $0.0020
  Each answer is 1000 tokens in and 500 out. These calls ran to their end for $0.0020. Look for each in your log and in your running total.
Calls it turned away: 0

LOOK AT THE SECOND ANSWER: 1 call for 2 questions, so your service answered the second one from what it kept, and a half was all it had.
  If it stops at 'First, open the', your cache hands out half answers. Read why the model stopped before you keep an answer.
  If it is an error, your service kept no half, and the second person got nothing.
  If you asked only once, start again and ask twice.
```

To see that before you try your own, copy build 01 and give it its packages, from the repo's top folder:

```
cp -R ten-builds/builds/01 ../my-service
python3 -m venv ../my-service/.venv && ../my-service/.venv/bin/pip install -q -c constraints.txt google-genai fastapi uvicorn httpx
```

Start the stand-in with `--model first-model --model second-model`. Then, in a second terminal in the same top folder, with the address it printed in the first line:

```
export GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8377
export GEMINI_API_KEY=any-word FIRST_MODEL=first-model SECOND_MODEL=second-model LOG_FILE=requests.jsonl PORT=8411 \
  FIRST_PRICE_IN=1 FIRST_PRICE_OUT=2 SECOND_PRICE_IN=1 SECOND_PRICE_OUT=2
bash ../my-service/start.sh & service=$!
sleep 3
for n in 1 2; do curl -s localhost:8411/ask -H 'content-type: application/json' -d '{"question": "How do I rotate a key?"}'; echo; done
kill $service
```

On build 02, built with [the 6 lines](../ten-builds/where/README.md) in its request, it got 2 calls and ends on:

```text
ASKED AGAIN: the model got a new call after the half. Now read the second answer: it has to be 'First, open the console.'
```

- **It sees the calls, and only you see the answers.** So read the second answer, whatever it prints, or let it ask for you with [`--ask`](#let-it-ask-for-you-in-ci-too). It exits 0 when nothing in its list speaks against your service, 1 when something does, and 2 when the moment
  didn't happen or the list isn't whole.
- **A call it turns away is printed with the reason,** and then the run is no pass. A wrong model name is the usual one: it says which `--model` to add.
- **Then follow the money.** Look for each call in your log and in your running total. With a log of one JSON object a line, `--log ../../../my-service/requests.jsonl --cost-field cost_usd` compares the log for you and names a call that isn't there.
  Give your prices for that, in dollars per million tokens in and out: `--model YOUR-MODEL=1.5,7.5`. With none given, a model costs $1 and $2.
- **A call your service hung up on shows "$0 or up to" its price,** because that depends on how it ended: [Google's table](compare-with-the-bill.md#3-when-the-bill-is-higher-look-here-first) has nothing for a stream canceled before its first piece, and leaves plain calls out. A call missing from your log there may still be on your bill.
- **Does your cost hold the tokens the model thinks with?** Gemini names them in a field of their own and [bills them as output](https://ai.google.dev/gemini-api/docs/generate-content/thinking). Add `--thinking 2000`, and each answer costs $0.006 in place of $0.002. With `--log`
  it says so when your log leaves them out. [7 of our 30 builds do](../ten-builds/README.md#does-it-count-the-tokens-the-model-thinks-with), builds 06, 08 and 10 among them, which passed all 6 moments. OpenAI's count of output tokens holds the reasoning already, so
  there the option is refused.
- **Your own question:** `--question "..."`. Quotation marks and line breaks are fine.

### Let it ask for you, in CI too

Give `--ask` the command that sends the question to your service and prints the answer. The stand-in runs it twice, the second time once the first has ended, reads both outputs, and gives a verdict with no Enter. Your service has to be running, with
the address in its settings. With build 01 started as above, from the repo's top folder:

```
python3 ten-builds/judge/ask_twice.py --model first-model --model second-model \
  --ask "curl -s localhost:8411/ask -H 'content-type: application/json' -d '{\"question\": \"How do I rotate a key?\"}'"
```

It ends on this, and exits 1:

```text
FAILED: the second person got the half answer, word for word what the first one got. The model was asked once. Read why the model stopped before you keep an answer: no reason at all means it isn't whole.
```

On build 02 it ends on `HELD: the second person got the whole answer, after a half for the first.`, and exits 0. A 2 means that the moment didn't happen or no answer could be read, so in CI let anything but 0 stop the change. Start your service again
before each run: an answer it kept from the last one hides the moment. A moment you ask about once runs the command once. For `slow`, `leaves` and the 2 that block, `--ask` needs `--log` too, because what has to hold is in your log.

### On Google Cloud

A google-genai client on Vertex AI doesn't always read `GOOGLE_GEMINI_BASE_URL`, and a test that misses the stand-in calls the real Gemini and costs money. We checked the library itself, version 3.9.0:

| Where Vertex AI is switched on | The setting it reads | The one it ignores |
|---|---|---|
| `genai.Client(vertexai=True, ...)`, in your code | `GOOGLE_VERTEX_BASE_URL` | `GOOGLE_GEMINI_BASE_URL` |
| `GOOGLE_GENAI_USE_VERTEXAI=true`, in the environment | `GOOGLE_GEMINI_BASE_URL` | `GOOGLE_VERTEX_BASE_URL` |

- **So set both.** The client still signs in with your Google credentials, and its model calls go to the stand-in.
- **When the stand-in turns away `POST /`,** the client got its project from the environment, and then the library leaves the model out of the address. Pass `project=` and `location=` to `genai.Client` for the test. Or, where the environment
  switches Vertex AI on, switch it off: `GOOGLE_GENAI_USE_VERTEXAI=false` and `GEMINI_API_KEY=any-word`. The gateway of this course needs that second way.

### What it doesn't speak

It answers Gemini's `generateContent` and `streamGenerateContent`, and OpenAI's `/chat/completions`, plain or streamed. It doesn't speak OpenAI's Responses API (`/v1/responses`), Anthropic's Messages API, Amazon Bedrock's, embeddings or
tool calls. A service on one of those gets a 404, and the stand-in prints it. In OpenAI's format a streamed answer tells its tokens only when the request sets `stream_options: {"include_usage": true}`, as OpenAI's own does. So a service that forgets the
option shows a cost of $0 here too.

### The other moments

`--moment` picks one, and the rest stays the same. `fails`, `slow` and the 2 that block need a service with 2 models, so give `--model` twice:

| `--moment` | What the stand-in does | What you do | What has to hold |
|---|---|---|---|
| `safety` | A safety filter stops the first answer halfway: `SAFETY` in Gemini's format, `content_filter` in OpenAI's | Ask twice | The second person gets a whole answer |
| `drops` | The first answer's stream ends halfway, and never says why | Ask twice, for a streamed answer | The second person gets a whole answer |
| `fails` | The first model fails, the second answers | Ask twice, and type 2 before you press Enter | The answer is paid for once |
| `slow` | The first model takes 4 seconds | Ask once | Both calls are in your total and in that request's log line |
| `leaves` | The first model takes 4 seconds | Ask for a streamed answer, and close the connection within 2 seconds, with Ctrl+C from a terminal | The request leaves its log line and its cost |
| `blocks-last` | The second model answers, then the first blocks the prompt | Ask once | The answer you paid for is in your total |
| `blocks-first` | The first model blocks the prompt, then the second answers | Ask once | The same, and the caller gets the answer |

`safety` and `drops` are 2 more half answers, for a service that checks for `MAX_TOKENS` or `length` alone. When a connection breaks, your library often raises an error, and that is easy to see. `drops` is the quiet kind: the stream ends as if it were done, and the
missing reason is the only sign. Build 02 holds `cut` and `safety`, and hands out the half after `drops`.

`fails` exits 2 when it can't tell that you asked twice, because 1 question and 2 with the answer kept leave the same list.

For example `python3 ask_twice.py --model first-model=1,2 --model second-model=10,20 --moment slow`. If your service waits longer than 4 seconds before it asks its second model, raise that with `--wait`. We ran the 6 others, `cut` included, on builds 01, 02 and 10
on 2026-12-30, with `--log`. 01 showed its 4 faults, 02 left the slow model's call out of its log line, and 10 had none. That was with no thinking tokens: with `--thinking 2000`, 10 reports $0.002 for a call of $0.006. Moment 3, the 2 requests that meet, needs [a test of your cache](#moment-3-in-3-commands).

### Behind a gateway with a cache

If your app calls its models through a gateway that keeps answers, test the 2 together. Set the stand-in's address as the base URL of the gateway's model provider, in the format that provider has, with `/v1` after it for OpenAI's. Give the stand-in the
model name the gateway sends on, which may not be the name your app uses: a wrong one is turned away, and the reason prints the right one. Switch the cache on as in production, then ask twice through the gateway with the same key. Ask once more with
another key, to see who shares an answer. The gateway may pass on why the model stopped (`length` in OpenAI's format) and keep the half all the same. Then the check is your app's.

We asked 3 open-source gateways this way, with their cache on: LiteLLM, Bifrost and TensorZero. All 3 gave the half to the next request, marked `length`. [What each did, and how to run it again](../gateways/README.md).

### Which stand-in, when

- **`ten-builds/judge/ask_twice.py`** makes one answer go wrong and lists the calls. Use it to break a service. It runs [stand_in.py](../ten-builds/judge/stand_in.py), or [stand_in_openai.py](../ten-builds/judge/stand_in_openai.py) for the other format.
- **`stand_in.py` itself,** when you write your own plan for each call, in a test of yours: [test_a_bad_moment.py](../examples/test_a_bad_moment.py) is one to copy, with 3 moments.
- **[examples/fake_gemini.py](../examples/fake_gemini.py)** answers every question whole, for as long as you like, or turns calls away with `refuse`. Use it to run a service or a benchmark for $0. It can't stop halfway.

## With a stand-in of your own

1. **Put a stand-in where your model client is,** one whose answer, delay and error you set for each call. [show_faults.py](../shift/second/show_faults.py) puts one in place of the
   client, in 10 lines. [caller_leaves.py](../measure/caller_leaves.py) stands in for Google itself, so your real client runs too.
2. **Make one moment happen,** and read 3 things afterwards: what the caller got, the log line, and the total.
3. **Only 4 and 6 need a service that asks 2 models at once.** If yours asks one, start with 1, 2, 3 and 5.
4. **Keep the moment as a test,** so it is checked at every change: [test_a_bad_moment.py](../examples/test_a_bad_moment.py) for a model, [test_caller_leaves.py](../examples/test_caller_leaves.py) for the caller who
   leaves a stream, [test_slow_first_model.py](../examples/test_slow_first_model.py) for a slow first model with a second asked, and [test_charged_once.py](../examples/test_charged_once.py) for a payment service that
   answers late and has to charge once. Each has a stand-in, a small service, and checks on the answer and the records.

### The condition, in its short form

The issue prints this short form of `ask` in [our example](../examples/test_a_bad_moment.py), which also writes the cost and marks a cut answer:

```python
got = self.client.models.generate_content(model=model, contents=question)
if got.candidates and got.candidates[0].finish_reason == "STOP":  # it ended by itself
    self.kept[question] = got.text
return got.text
```

### See the test fail first

A test that has never failed may be checking nothing. This makes a copy of our example with its condition on `finish_reason` replaced by `if True:`, so it keeps half answers too, then runs the copy and deletes it:

```
sed 's/if got.candidates and .*:  # it ended/if True:  # it ended/' examples/test_a_bad_moment.py > examples/test_without_the_if.py
python -m pytest examples/test_without_the_if.py -q -p no:cacheprovider
rm examples/test_without_the_if.py
```

The first of its 2 failures is the second person's half answer:

```text
>       assert service.ask(QUESTION) == "First, open the console."
E       AssertionError: assert 'First, open the' == 'First, open the console.'
```

The other is the blocked prompt, whose empty answer the copy calls whole. Don't delete the line in place of that: the lines under it are indented, so Python would stop on an `IndentationError` before any test ran.

The caller who leaves and the slow first model have a fix of one line too, and the top of each file names the change that takes it out.

### A test that starts the new version

[test_it_starts.py](../examples/test_it_starts.py) starts the app by its own start command, asks it once with the stand-in where the model is, and stops it. Its second test takes a setting away, so the start fails and you see it caught. To copy both files into
your repo, take [the block in starter/](../starter/README.md#keep-the-bad-moments-as-tests).

[ten-builds/](../ten-builds/README.md#judge-a-build-of-your-own) has a script that makes all 6 happen on a small service, in 2 commands and about 2 minutes. It needs a Mac, and a service with `start.sh`, `POST /ask` and `GET /stats`.
