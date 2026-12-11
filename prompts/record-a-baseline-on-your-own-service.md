# Record a baseline on your own service

Part 4, "Building an LLM Gateway With Google Antigravity". The request for your own service that calls a model: the agent fills in the benchmark's adapter, writes the prompts and eval cases, and records the 4 numbers every later change is measured against. Replace the names in angle brackets with yours. In Google Antigravity, type `/plan` before the request to see the agent's steps first.

```text
Record a baseline of <your service> before anyone changes it. It runs at <its URL> and <how a request signs in, or: needs no sign-in>. Change no file of <your service> and none of its settings. Work in a clone of github.com/paolo-perrone/from-spec-to-production at the tag part-4.

1. Copy bench/adapter_template.py to my_adapter.py and fill in PATH, HEADERS, request_body and answer from <your service's API docs or the file that handles its requests>. Keep latency_ms, cost_usd and cached only if your service's reply carries them. Put no secret in the file.
2. Write my_prompts.jsonl: 200 prompts that look like the requests <your service> gets, every one different, one {"prompt": ...} per line.
3. Write my_cases.jsonl: 20 eval cases, one {"prompt": ..., "must_contain": ...} per line, each with a short text its right answer must contain.
4. Show me the adapter, 5 of the prompts and 5 of the cases, then stop and wait for my go.
5. After my go, send one prompt through the adapter's request and show me the whole answer.
6. Make sure nothing has sent <your service> traffic for 15 minutes, then run: python -m gateway.bench --adapter my_adapter.py --url <its URL> --workers 5 --prompts my_prompts.jsonl --evals my_cases.jsonl --out results/<your service>-baseline-1.json

End with the 2 lines the benchmark prints, the number of prompts it sent at once, and where it read each request's time from.
```

Those 4 numbers are your baseline: the uncached p99, the share of requests that fail, the eval pass rate and the cost per request.

Measure every later run against it: `python -m measure.compare results/<your service>-baseline-1.json results/<the new run>.json`. It refuses a run made under other conditions and exits 1 when errors, the eval pass rate or the cost got worse.
