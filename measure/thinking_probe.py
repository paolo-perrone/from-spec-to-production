"""The first real call: does thinking use up a 256-token answer limit?

Sends 10 short engineering questions straight to one Gemini model with medium thinking, first with a limit
of 256 tokens and no room for thinking, then with the spec's 8,192 extra tokens (SPEC.md, section 7, rule 1).
Part 4 ran it once on gemini-4-hydrogen, into results/thinking-gemini-4-hydrogen.json: with no extra room all
10 answers came back empty.

  gcloud auth application-default login
  python -m measure.thinking_probe --model gemini-4-hydrogen --project YOUR_PROJECT_ID \\
      --out results/thinking-gemini-4-hydrogen-2.json

Your own questions, one {"prompt": ...} on each line as in bench/prompts.jsonl, go in with --prompts. Read their answers
whole in --out: each row keeps its question and its answer. (Part 4's file is older and keeps only their lengths.)

Your own service's limit goes in with --max-tokens, its thinking level with --level, and the extra tokens to try with
--allowance: it asks once with none and once with that many. An empty answer means that the limit went to thinking.

It calls Gemini Enterprise Agent Platform through your sign-in, at --location (default global): 2 model calls for
each question, 20 for ours. It refuses to overwrite --out.
"""
import argparse
import datetime
import json
import os
import platform
import sys
import time
from pathlib import Path

PROMPTS = [
    "In one paragraph, explain what a p99 latency is and why it matters for an API.",
    "A Python service leaks memory slowly under load. List the first five things you would check, one line each.",
    "Write a SQL query that returns the 3 customers with the highest total order value in 2026 from tables orders(id, customer_id, total, created_at) and customers(id, name).",
    "Explain the difference between a mutex and a semaphore with one concrete example each.",
    "Our Kubernetes pod restarts every 20 minutes with exit code 137. What is the most likely cause and how do we confirm it?",
    "Summarize the CAP theorem for a new backend engineer in under 120 words.",
    "Given a sorted array rotated at an unknown pivot, describe an O(log n) search and its edge cases.",
    "Review this function and name its bug: def avg(xs): return sum(xs) / len(xs) if xs else sum(xs) / len(xs)",
    "A cache has a hit rate of 30% on one instance and 8% on Cloud Run with 4 instances. Explain why.",
    "Design the retry policy for a client calling a rate-limited API that returns 429. Be specific about backoff.",
]
ALLOWANCES = (0, 8192)


def probe(generate, max_tokens=256, level="medium", prompts=PROMPTS, allowances=ALLOWANCES):
    """One row per prompt and allowance. ``generate(prompt, max_output_tokens, level)`` returns the response."""
    rows = []
    for allowance in allowances:
        for p in prompts:
            t0 = time.time()
            try:
                r = generate(p, max_tokens + allowance, level)
                u = r.usage_metadata
                fr = str(r.candidates[0].finish_reason) if r.candidates else None
                rows.append({"allowance": allowance, "prompt": p, "finish": fr, "text_chars": len(r.text or ""), "text": r.text,
                             "thoughts": u.thoughts_token_count, "answer_tokens": u.candidates_token_count,
                             "input": u.prompt_token_count, "model_version": r.model_version,
                             "ms": round((time.time() - t0) * 1000)})
            except Exception as e:  # a failed call is a row, never a stopped probe
                rows.append({"allowance": allowance, "prompt": p,
                             "error": f"{type(e).__name__} {getattr(e, 'code', '')}",
                             "ms": round((time.time() - t0) * 1000)})
            print(json.dumps({k: v[:60] if k == "prompt" else v for k, v in rows[-1].items() if k != "text"}))
    return rows


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True, help="a current Gemini model id, e.g. gemini-4-hydrogen")
    p.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"),
                   help="your Google Cloud project (default: $GOOGLE_CLOUD_PROJECT)")
    p.add_argument("--location", default="global")
    p.add_argument("--prompts", help="a file of your own questions, one JSON object with a prompt on each line (default: our 10)")
    p.add_argument("--max-tokens", type=int, default=256, help="the limit your service sets on an answer (256)")
    p.add_argument("--level", default="medium", choices=("low", "medium", "high"), help="the thinking level (medium)")
    p.add_argument("--allowance", type=int, default=8192, help="the extra tokens for thinking to try against none (8192)")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if not a.project:
        p.error("--project is required (or set GOOGLE_CLOUD_PROJECT)")
    out = Path(a.out)
    if out.exists():
        sys.exit(f"{out} exists; measurements are never overwritten, pick a new --out")

    prompts = PROMPTS
    if a.prompts:
        from gateway.bench import _load_prompts
        try:
            prompts = _load_prompts(Path(a.prompts))
        except (OSError, ValueError) as exc:
            sys.exit(f"cannot read --prompts: {exc}")

    from google import genai
    from google.genai import types

    client = genai.Client(vertexai=True, project=a.project, location=a.location,
                          http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))

    def generate(prompt, max_output_tokens, level):
        cfg = types.GenerateContentConfig(max_output_tokens=max_output_tokens,
                                          thinking_config=types.ThinkingConfig(thinking_level=level))
        return client.models.generate_content(model=a.model, contents=prompt, config=cfg)

    rows = probe(generate, a.max_tokens, a.level, prompts, (0, a.allowance))
    log = {"time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "python": platform.python_version(), "command": "python -m measure.thinking_probe " + " ".join(argv),
           "model": a.model, "max_tokens": a.max_tokens, "thinking_level": a.level, "allowance": a.allowance,
           "route": f"Gemini Enterprise Agent Platform, location {a.location}"}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"log": log, "rows": rows}, indent=1) + "\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
