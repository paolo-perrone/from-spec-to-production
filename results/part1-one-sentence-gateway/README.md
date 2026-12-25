> **An experiment's record, not a gateway to use.** An agent wrote all of this from one sentence, for Part 1 of the course, and
> nobody has reviewed or fixed it. It caches cut-off answers, among other faults:
> [the picks](../part1-one-sentence-run.json). The rest of this page is the agent's own, and its commands need the agent's
> folder. From the course repo, with its install, `python3 scripts/show-the-cached-answer.py` shows the first pick, and
> `cd results/part1-one-sentence-gateway && python3 -m pytest -q` runs its 19 tests.

# Gemini LLM Gateway

An LLM gateway built in Python (FastAPI + `google-genai` + SQLite) that:

1. **Routes requests** automatically between a fast Gemini model (`gemini-3.8-flash` by default) and a strong reasoning Gemini model (`gemini-3.1-pro-preview` by default), with configurable strategies (`heuristic`, `length`, `fast_only`, `strong_only`, `llm_hybrid`) and explicit overrides (`model="fast"`, `model="strong"`, or any Gemini model ID).
2. **Caches repeated requests** in SQLite using canonical SHA-256 request keys with configurable TTL expiration, LRU eviction, and `Cache-Control: no-cache` / `use_cache=false` bypasses.
3. **Logs token usage and USD cost** per request to both SQLite (`request_logs`) and an optional JSONL file (`cost_log.jsonl`), tracking prompt, cached input, output, and thinking tokens alongside cache savings and routing savings.

## Setup

```bash
cd gemini-gateway
source .venv/bin/activate
export GEMINI_API_KEY="your-api-key"
```

Or copy `.env.example` and configure environment variables such as `GATEWAY_FAST_MODEL`, `GATEWAY_STRONG_MODEL`, `GATEWAY_ROUTING_STRATEGY`, `GATEWAY_CACHE_TTL_SECONDS`, and `GATEWAY_DB_PATH`.

## Running the Gateway

### HTTP Server

Live mode (uses `GEMINI_API_KEY`):

```bash
.venv/bin/python -m gemini_gateway serve --host 127.0.0.1 --port 8000
```

Offline mock mode (no API key required):

```bash
.venv/bin/python -m gemini_gateway serve --mock --port 8000
```

### Example API Calls

Native endpoint (`POST /v1/generate`):

```bash
curl -s -X POST http://127.0.0.1:8000/v1/generate \
  -H "Content-Type: application/json" \
  -d '{"prompt": "What is the capital of France?", "model": "auto"}'
```

Chat-completions endpoint (`POST /v1/chat/completions`):

```bash
curl -s -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "auto",
    "messages": [
      {"role": "user", "content": "Analyze the trade-offs and deadlock risks of distributed two-phase commit."}
    ]
  }'
```

Inspect stats, logs, and cache:

```bash
curl -s http://127.0.0.1:8000/v1/stats
curl -s "http://127.0.0.1:8000/v1/logs?limit=20"
curl -s -X DELETE http://127.0.0.1:8000/v1/cache
```

### CLI Commands

```bash
.venv/bin/python -m gemini_gateway ask "Summarize HTTP 429 retry best practices." --mock
.venv/bin/python -m gemini_gateway stats
.venv/bin/python -m gemini_gateway logs --limit 10
.venv/bin/python -m gemini_gateway cache-clear
```

## Default Pricing Table (USD per 1M tokens)

| Model | Input | Cached Input | Output (incl. thinking) |
| --- | ---: | ---: | ---: |
| `gemini-3.8-flash` (introductory rate through Dec 31, 2026) | $0.75 | $0.075 | $3.75 |
| `gemini-3.5-flash-lite` | $0.30 | $0.030 | $2.50 |
| `gemini-3.1-pro-preview` (<=200k input) | $2.00 | $0.200 | $12.00 |
| `gemini-3.1-pro-preview` (>200k input) | $4.00 | $0.200 | $18.00 |

Override rates anytime via `GATEWAY_PRICING_JSON` or `GatewayConfig.custom_pricing`.

## Running Tests

```bash
.venv/bin/pytest
```
