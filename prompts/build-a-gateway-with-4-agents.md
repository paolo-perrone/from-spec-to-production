# Build the gateway with 4 agents

Part 4, "How to Build an LLM Gateway With Google Antigravity". The 4 requests, word for word but for the folder each opens with. We
sent the first 3 in the same second on 2026-12-07, each to its own conversation in Antigravity, each agent in its own git
worktree of the repo at `part-3`. The deploy agent started on their merged code. What each agent answered is in
[results/part4-agents.md](../results/part4-agents.md).

We read each plan before the go and corrected 2: the benchmark's prices became required inputs, and the deploy became private.

## Run it yourself

1. **Clone Part 3 alone,** outside the course repo's folder, so no agent can read the finished files from a later tag:

   Run this in the course repo's folder. Each line runs only if the one before it worked.

   ```
   course=$PWD &&
   git clone --no-tags --single-branch --branch part-3 https://github.com/paolo-perrone/from-spec-to-production ~/gateway-part-4 &&
   cd ~/gateway-part-4 && git remote remove origin && git switch -c main &&
   python3 -m venv .venv && . .venv/bin/activate &&
   python3 -m pip install -c constraints.txt -e ".[test]" &&
   git -C "$course" show origin/main:starter/scripts/merge_check.py > ../merge_check.py &&
   git -C "$course" show origin/main:starter/example/part-4-split.json > split.json &&
   git add split.json && git commit -m "Who owns what" &&
   for n in 1 2 3; do git worktree add ../gateway-part-4-w$n -b w$n; done
   ```

2. **Send the first 3 requests at once,** each in its own conversation, with its folder in the first sentence. In the app's New
   worktree mode the app makes the folder: delete that sentence, and put the branch `git worktree list` shows in `split.json`. Our own
   run did not use that mode: each agent ran in a worktree made with `git worktree add`. In the
   app you can also type `/plan` in front, in place of the paragraph that asks for a plan. To get the versions this repo is checked
   with, add `-c constraints.txt` before `-e` in each install line. Ours went without it.
3. **Read each plan.** It must name only the agent's own files. Then say go, and add 2 things our requests leave out: "Do not commit: I
   will read your work and commit it myself." And to agent 3: "Take the 4 prices as required inputs, and refuse to write a result
   without them."
4. **When an agent reports, read its work before you commit it:** `git -C ../gateway-part-4-w1 status`, then its diff. Nothing in `tests/`
   may change. Then `git -C ../gateway-part-4-w1 add -A` and `git -C ../gateway-part-4-w1 commit -m "The settings"`.
5. **Check the 3 branches, then merge them:**

   ```
   python ../merge_check.py -- .venv/bin/python -m pytest -q tests &&
   git merge --no-edit w1 && git merge --no-edit w2 && git merge --no-edit w3 &&
   scripts/verify.sh
   ```

   The merge check ends on `clean` and the commands that show each branch's tests. If it prints nothing, its file is empty: take it again
   with step 1's line. The last line is `OK: all 101 tests passed, tests/ unchanged.` Until the merge, one test of agent 2's file fails in its folder,
   because it starts the gateway and needs agent 1's settings. The merge check says so.
6. **Remove the worktrees:** `git worktree remove --force ../gateway-part-4-w1`, and the same for `w2` and `w3`. The force is for each
   folder's `.venv`.
7. **Send agent 4's request on the merged code,** in this folder, with 3 things ready. Run
   `deploy/cloud-run.sh setup your-project-id` from the course repo first: the request says the service account
   exists, and in a new project it doesn't, nor do the APIs and the build account's role. Put your project in place of ours. And add
   `MODEL_TIMEOUT_S=90` to the variables of its step 3. Our request left it out, the gateway ran on its 20-second default, and the first
   screening lost 588 of 1,222 requests. It deploys to Google Cloud, so read its plan for what it costs and who can
   reach the service. Or run [deploy/cloud-run.sh](../deploy/cloud-run.sh) from the course repo, as [docs/baseline.md](../docs/baseline.md) says.

## Agent 1, the settings

```text
The repo is the folder <path to this agent's worktree>. Build GatewayConfig.from_env in gateway/config.py as SPEC.md section 6 describes. Two other agents are working at the same time, each in its own copy of this repo: one builds gateway/gemini.py and gateway/main.py, one builds gateway/bench.py and its prompt files. Change no file except gateway/config.py. Never edit tests/.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

Build it so that scripts/verify.sh tests/test_config.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.

End with a walkthrough: each rule of section 6, the lines of code that hold it, and the test that checks it.
```

## Agent 2, the Gemini backend and the entry point

```text
The repo is the folder <path to this agent's worktree>. Build gateway/gemini.py and gateway/main.py as SPEC.md sections 7 and 8 describe. Two other agents are working at the same time, each in its own copy of this repo: one builds GatewayConfig.from_env in gateway/config.py, one builds gateway/bench.py and its prompt files. Change no file except gateway/gemini.py and gateway/main.py. Never edit tests/. No API key goes in any file: the deployed service reaches Gemini through Gemini Enterprise Agent Platform and its service account.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

Build them so that scripts/verify.sh tests/test_gemini.py prints OK. If that check can't pass without a change to a file you don't own, name the test and the file, count that test as failing until the other agents' work is merged, and go on.

End with a walkthrough: each rule of sections 7 and 8, the lines of code that hold it, and the test that checks it.
```

## Agent 3, the benchmark and its prompts

```text
The repo is the folder <path to this agent's worktree>. Build gateway/bench.py as SPEC.md section 9 describes, with its command line: python -m gateway.bench --url URL --out results/DATE.json. Two other agents are working at the same time, each in its own copy of this repo: one builds GatewayConfig.from_env in gateway/config.py, one builds gateway/gemini.py and gateway/main.py. Change no file except gateway/bench.py, bench/prompts.jsonl and evals/candidates.jsonl. Never edit tests/.

Before you change any file, write your plan as numbered steps, naming every file you will change, then stop and wait for my go.

Your copy has no .venv. After my go, make it first, exactly: python3 -m venv .venv && .venv/bin/pip install -e '.[test]'

1. Build gateway/bench.py so that scripts/verify.sh tests/test_bench.py prints OK.
2. Write bench/prompts.jsonl: 200 prompts, one {"prompt": ...} per line, no two alike, the kind of questions an engineering team sends a model. Make about 1 in 5 longer than 8,000 characters, so "auto" routes them to the smart model (SPEC.md section 2, rule 2).
3. Write evals/candidates.jsonl: 150 candidate eval cases, one {"prompt": ..., "must_contain": ...} per line, each with one short answer a correct reply must contain. Half should need several steps of reasoning, half should be plain recall. Section 5 explains how the set is screened down to 20; you do not run the screening.

End with a walkthrough: each rule of section 9, the lines of code that hold it, the test that checks it, and how the two prompt files meet steps 2 and 3.
```

Its plan read the prices from the machine that runs the benchmark, which doesn't have them. So its go was:

> One change to your plan: the benchmark runs from a laptop where the price variables are not set, and SPEC.md section 9 keeps every run with the prices it used. So take the prices the deployed gateway uses as required inputs, and refuse to write a result without them. With that change, your plan is approved: go, carry it out now.

## Agent 4, the container and the deploy, on the merged code

This is its second request, of 2026-12-09, the one the deploy followed. The plan it wrote for the first, on 2026-12-07, made the
gateway public, so this one says to keep it private.

```text
The repo is the folder <path to the merged repo>. It holds the merged work of three agents, and every test passes (scripts/verify.sh prints OK: all 101 tests passed). Deploy the gateway to Cloud Run in the Google Cloud project from-spec-to-production, region us-central1, service name llm-gateway. Change no file except Dockerfile and .dockerignore. Never edit tests/. gcloud on this machine is signed in and set to that project. Docker is not running here, so Cloud Build builds the image. gcloud does not load inside your sandbox, so run every gcloud command outside it; I will approve each one.

Before you change any file or run any gcloud command, write your plan as numbered steps with every command you will run, then stop and wait for my go.

1. Write the Dockerfile SPEC.md section 8 describes, and a .dockerignore. If they already exist, read them and keep them unless they break section 8. Check the app starts the way the container will start it: run .venv/bin/uvicorn --factory gateway.main:make_app --port 8080 with the environment variables of step 3, and check that GET /healthz returns 200.
2. The service account llm-gateway@from-spec-to-production.iam.gserviceaccount.com already exists. Give it the one role it needs to call Gemini on Gemini Enterprise Agent Platform, and no other role.
3. Deploy with gcloud run deploy --source ., with that service account, and without --allow-unauthenticated, so the service stays private. Set exactly these environment variables: FAST_MODEL=gemini-4-hydrogen, STRONG_MODEL=gemini-4-neon, FAST_PRICE_IN=1.5, FAST_PRICE_OUT=7.5, STRONG_PRICE_IN=3, STRONG_PRICE_OUT=15, GOOGLE_GENAI_USE_VERTEXAI=true, GOOGLE_CLOUD_PROJECT=from-spec-to-production, GOOGLE_CLOUD_LOCATION=global. Set no thinking variables and no minimum instances.
4. Reach the service through gcloud run services proxy llm-gateway --region=us-central1 --port=8081, send one request to POST http://localhost:8081/v1/generate with the prompt "In one sentence, what is a p99 latency?", show the response, then stop the proxy.

End with a walkthrough: the commands you ran, the service URL, and the response from step 4.
```

It planned the deploy and stopped: `gcloud` failed to load in its sandbox, so we ran the deploy from a terminal.
[deploy/cloud-run.sh](../deploy/cloud-run.sh) holds that deploy. Put your own project in place of `from-spec-to-production`.
