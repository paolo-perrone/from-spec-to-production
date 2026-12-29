# Record a baseline on your own service

Part 4, "How to Build an LLM Gateway With Google Antigravity". The request for your own service that calls a model: the agent fills in the benchmark's adapter, writes the prompts and eval cases, and records the 4 numbers every later change is measured against. Replace the names in angle brackets with yours. In Google Antigravity, type `/plan` before the request to see the agent's steps first.

```text
Record a baseline of <your service> before anyone changes it. It runs at <its URL> and <how a request signs in, or: needs no sign-in>. Change no file of <your service> and none of its settings. Work in a clone of github.com/paolo-perrone/from-spec-to-production at the tag part-4.

1. Copy bench/adapter_template.py to my_adapter.py and fill in PATH, HEADERS, request_body and answer from <your service's API docs or the file that handles its requests>. Keep latency_ms, cost_usd and cached only if your service's reply carries them. Put no secret in the file. If the sign-in can expire within an hour, make HEADERS a function that renews it. If the reply is a stream, fill in parse.
2. Write my_prompts.jsonl: 200 prompts that look like the requests <your service> gets, every one different, one {"prompt": ...} per line.
3. Write my_candidates.jsonl: 40 questions, one {"prompt": ..., "must_contain": ...} per line, each with a short text its right answer must contain. The text may stand anywhere in the answer, so ask for a form nothing else matches, such as TOTAL=89, and never put the expected text in the question. Put no name, customer's data or secret in either file.
4. Show me the adapter, 5 of the prompts and 5 of the candidates, and what steps 5 and 6 will cost, then stop and wait for my go.
5. After my go, run the benchmark with one prompt and one candidate, writing outside the repo, and show me the whole answer. Then switch off any cache <your service> has, copy the adapter once for each model <your service> can use, the smaller model first, and run: python -m measure.run screen-evals --id my-screen --url <its URL> --candidates my_candidates.jsonl --adapter <the first> --adapter <the second> --workers 5 --max-usd <the most I'll pay> --cases-out my_cases.jsonl, and switch the cache on again after it. If it writes no cases, run the command it names. Show me the counts, and every candidate it calls suspect.
6. Make sure nothing has sent <your service> traffic for 15 minutes, then run: python -m gateway.bench --adapter my_adapter.py --url <its URL> --workers 5 --prompts my_prompts.jsonl --evals my_cases.jsonl --out results/my-<your service>-baseline-1.json --note "<the commit your service runs, and its settings>"

End with the 2 lines the benchmark prints, the number of prompts it sent at once, and where it read each request's time from.
```

Git ignores a name that starts with `my_` or `results/my-` in this repo, because these files can hold your users' data.

Those 4 numbers are your baseline: the uncached p99, the share of requests that fail, the eval pass rate and the cost per request.

Measure every later run against it: `python -m measure.compare results/my-<your service>-baseline-1.json results/my-<the new run>.json`. It refuses a run made under other conditions and exits 1 when errors, the eval pass rate or the cost got worse. One run against one
can say so when nothing changed, so make 3 runs of each side before you believe it ([docs/baseline.md](../docs/baseline.md#compare-a-new-run-with-the-baseline)).

Step 5 is where you pick the cases, as the issue does: 5 requests to each model for each candidate, so 400 paid requests for 40
candidates and 2 models. With one model, give one adapter.
