# Build the gateway with 4 agents

Part 4, "Building an LLM Gateway With Google Antigravity". The 4 requests as the plan for Part 4 wrote them before the build. Each conversation started in Antigravity with `/plan` in front of its request, in its own worktree of the repo at `part-3`. The 3 build agents ran at once; the deploy agent started on their merged code. We read each plan before the go and corrected 2: the benchmark's prices became required inputs, and the deploy agent's plan, which made the gateway public, became a private deploy with `--no-allow-unauthenticated`.

The deploy agent wrote the Dockerfile and planned the deploy, then stopped: `gcloud` failed to load in its sandbox, so we ran the deploy from a terminal. [deploy/cloud-run.sh](../deploy/cloud-run.sh) holds that deploy. Agent 4's request below still holds the plan's angle brackets in place of the model ids and prices; the values the deploy ran with are in that file.

## Agent 1, the settings

```text
Build GatewayConfig.from_env in gateway/config.py as SPEC.md section 6 describes. Two other agents are working at the same time, each in its own copy of this repo: one builds gateway/gemini.py and gateway/main.py, one builds gateway/bench.py and its prompt files. Change no file except gateway/config.py. Never edit tests/.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

Build it so that scripts/verify.sh tests/test_config.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.

End with a walkthrough: each rule of section 6, the lines of code that hold it, and the test that checks it.
```

## Agent 2, the Gemini backend and the entry point

```text
Build gateway/gemini.py and gateway/main.py as SPEC.md sections 7 and 8 describe. Two other agents are working at the same time, each in its own copy of this repo: one builds GatewayConfig.from_env in gateway/config.py, one builds gateway/bench.py and its prompt files. Change no file except gateway/gemini.py and gateway/main.py. Never edit tests/. No API key goes in any file: the deployed service reaches Gemini through Gemini Enterprise Agent Platform and its service account.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

Build them so that scripts/verify.sh tests/test_gemini.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.

End with a walkthrough: each rule of sections 7 and 8, the lines of code that hold it, and the test that checks it.
```

## Agent 3, the benchmark and its prompts

```text
Build gateway/bench.py as SPEC.md section 9 describes, with its command line: python -m gateway.bench --url URL --out results/DATE.json. Two other agents are working at the same time, each in its own copy of this repo: one builds GatewayConfig.from_env in gateway/config.py, one builds gateway/gemini.py and gateway/main.py. Change no file except gateway/bench.py, bench/prompts.jsonl and evals/candidates.jsonl. Never edit tests/.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

1. Build gateway/bench.py so that scripts/verify.sh tests/test_bench.py prints OK.
2. Write bench/prompts.jsonl: 200 prompts, one {"prompt": ...} per line, no two alike, the kind of questions an engineering team sends a model. Make about 1 in 5 longer than 8,000 characters, so "auto" routes them to the smart model (SPEC.md section 2, rule 2).
3. Write evals/candidates.jsonl: 150 candidate eval cases, one {"prompt": ..., "must_contain": ...} per line, each with one short answer a correct reply must contain. Half should need several steps of reasoning, half should be plain recall. Section 5 explains how the set is screened down to 20; you do not run the screening.

End with a walkthrough: each rule of section 9, the lines of code that hold it, the test that checks it, and how the two prompt files meet steps 2 and 3.
```

## Agent 4, the container and the deploy, on the merged code, in the main folder

```text
Write the Dockerfile SPEC.md section 8 describes and deploy the gateway to Cloud Run in the Google Cloud project from-spec-to-production, region us-central1, service name llm-gateway. Change no file except Dockerfile and .dockerignore.

1. Write the Dockerfile and .dockerignore, then build and run the container locally and check that GET /healthz returns 200.
2. Give the service its own service account with the role it needs to call Gemini on Gemini Enterprise Agent Platform, and no other role.
3. Deploy with gcloud run deploy --source ., setting exactly these environment variables: <the model ids and prices, read from Google's model versions and pricing pages on the day of the run>, GOOGLE_GENAI_USE_VERTEXAI=true, GOOGLE_CLOUD_PROJECT=from-spec-to-production, GOOGLE_CLOUD_LOCATION=global. Set no thinking variables.
4. Send one request to /v1/generate on the live URL and show the response.

Before step 2, write your plan as numbered steps with every command you will run, then stop and wait for my go. End with a walkthrough: the commands you ran, the live URL, and the response from step 4.
```
