The planner's ticket, Gemini Hydrogen (Medium), Antigravity, 2026-12-25T15:24:19Z, word for word; its links to our Mac are cut to the file's path in the repo.

**Job:** The failed requests (`502` responses)

1. **Spec line:** [SPEC.md](SPEC.md#L58-L62), Section 2 (`Routing`), rule 5:
   > "5. When the chosen model fails, the gateway retries once on the other model and sets `fallback: true`. It may also start the other model's call before the chosen one fails, after a wait the code derives from `model_timeout_s`, and return whichever answers first; `fallback` is `true` whenever the answer returned is the other model's. A request makes 2 model calls at most. When both fail, it returns 502."

2. **What users lose:** Users receive no answer on 62 of 661 logged requests (12 of 220 in [run-1.jsonl](gateway-logs/run-1.jsonl), 32 of 221 in [run-2.jsonl](gateway-logs/run-2.jsonl), and 18 of 220 in [run-3.jsonl](gateway-logs/run-3.jsonl)), found by filtering for `"status": 502` (or `"severity": "ERROR"`).

3. **Done command:** `scripts/verify.sh` and `python -m measure.compare BASELINE NEW` (comparing a `scripts/measure.sh` / `python -m gateway.bench` run against the baseline `error_rate`). Because `scripts/verify.sh` runs offline against a fake backend, no offline command the repo ships can by itself verify that live `502` responses drop; a live benchmark run (`scripts/measure.sh` or `python -m gateway.bench`) plus a new test in `tests/` (added by a person, per Section 11, rule 1) would be needed to lock the fix into `scripts/verify.sh`.
