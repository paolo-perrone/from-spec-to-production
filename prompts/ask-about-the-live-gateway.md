# Ask about the live gateway

Part 4, "How to Build an LLM Gateway With Google Antigravity". 3 requests on the deployed gateway, each a new conversation in
Antigravity, word for word but for the folder each names and one model's nickname. What each agent answered is in
[results/part4-agents.md](../results/part4-agents.md).

## Record the baseline

Sent on 2026-12-10, word for word. What to change before you paste it is under the request.

```text
The repo is the folder <path to the merged repo>. The gateway is live on Cloud Run as the private service llm-gateway (project from-spec-to-production, region us-central1), with FAST_MODEL=gemini-4-hydrogen, STRONG_MODEL=gemini-4-neon and prices FAST_PRICE_IN=1.5, FAST_PRICE_OUT=7.5, STRONG_PRICE_IN=3, STRONG_PRICE_OUT=15. Record its first benchmark baseline, as SPEC.md sections 9 and 10 describe. Change no file in the repo; write only the result file. gcloud does not load inside your sandbox, so run gcloud outside it.

Before you run anything, write your plan as numbered steps with every command you will run, then stop and wait for my go.

1. Wait until evals/cases.jsonl exists: a screening run is still choosing the 20 eval cases.
2. Reach the service through gcloud run services proxy llm-gateway --region=us-central1 --port=8082.
3. Run python -m gateway.bench against http://localhost:8082 with bench/prompts.jsonl and evals/cases.jsonl and the prices above, writing results/bench-baseline-1.json.
4. Stop the proxy.

End with a walkthrough: the command you ran and the result's requests, errors, error_rate, p50_ms, p99_ms, p99_ms_uncached, cache_hit_rate, cost_usd_per_request and eval_pass_rate.
```

We quoted step 3 of its plan in the reply box and wrote, in the comment under it:

> Before you run the benchmark, leave the service with no traffic for 15 minutes, so the baseline's first request starts a new instance the way real traffic does after a quiet spell. Otherwise the plan is right.

That run lost 139 of the 200 prompts, because `gcloud run services proxy` stopped answering partway. So change 6 things first:

1. **The project:** yours, in place of `from-spec-to-production`.
2. **Step 1:** leave it out. In a clone of this repo `evals/cases.jsonl` is there. In a folder your own agents built it isn't, so copy
   ours into it.
3. **Step 2:** `python scripts/auth_proxy.py 8082 <the service's URL>`, in place of the `gcloud` proxy.
4. **Step 3, the file:** `results/bench-baseline-2.json`. Ours has the first name, and the benchmark never writes over a result.
5. **Step 3, the flags:** add `--workers 5 --max-usd 10`. Without the first it sends 1 prompt at a time, takes close to 2 hours, and can't be
   compared with ours.
6. **The 15 quiet minutes,** from our comment.

[docs/baseline.md](../docs/baseline.md) has the same steps with the reasons, to run without an agent.

## Count what the screening found

Sent on 2026-12-10, on the record in [results/build1-eval-screen-4.json](../results/build1-eval-screen-4.json). It needs no Google
account: `python -m measure.screen_report results/build1-eval-screen-4.json` gives the same counts.

```text
The repo is the folder <path to the merged repo>. Read results/build1-eval-screen-4.json, the result of screening 150 candidate eval cases on the live gateway: each case was sent 5 times to the fast model (gemini-4-hydrogen), 5 times to gemini-4-neon and once with quality auto. Change no file and run nothing except reading that file, with one short Python command if you need it.

Answer with one table of counts, one row each: candidates screened; candidates where every request came back clean; of those, how many the fast model passed on all 5 runs; how many the smart model passed on all 5 runs; how many the fast model failed on every run while the smart model passed every run; how many auto sent to the smart model. Then one sentence: what those counts say about sending these questions to the smart model.
```

## Plan the health check's new path

Sent on 2026-12-11 to Gemini 4 Neon. The agent planned `GET /health`. Part 6's builder made that change, from
[a ticket of its own](../builder-test/ticket.txt), so today's code answers on `/health`.

```text
/plan The repo is the folder <path to the merged repo>. Open the architecture sketch docs/images/gateway.png and read it, then read SPEC.md sections 1 and 8. The gateway is live on Cloud Run, and GET /healthz gets a 404 from Google's front end before it reaches our code, because Cloud Run reserves some paths that end in z. Plan the change that gives the health check a path Cloud Run passes through. In your plan, name each box and label of the sketch the change touches, every file and test it changes, and how you'll check the new path on the live service. Change no file and run no command: write the plan, then stop and wait for my go.
```
