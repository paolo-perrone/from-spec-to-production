The planner's ticket, Gemini Neon (High), Antigravity, 2026-12-25T15:26:12Z, word for word; its links to our Mac are cut to the file's path in the repo.

**Ticket: Failed requests ending in 502**

1. **Spec line:** [SPEC.md](SPEC.md#L56-L59), Section 2 (`Routing`), rule 5:
   > "When the chosen model fails, the gateway retries once on the other model and sets `fallback: true`. It may also start the other model's call before the chosen one fails, after a wait the code derives from `model_timeout_s`, and return whichever answers first; `fallback` is `true` whenever the answer returned is the other model's. A request makes 2 model calls at most. When both fail, it returns 502."

2. **What users lose:**
   Users get no answer on 62 of 661 requests across [run-1.jsonl](gateway-logs/run-1.jsonl) (12 of 220 lines), [run-2.jsonl](gateway-logs/run-2.jsonl) (32 of 221 lines), and [run-3.jsonl](gateway-logs/run-3.jsonl) (18 of 220 lines), found by filtering for `"status": 502` (same lines as `"severity": "ERROR"`), where `errors` records `ServerError 504` on both calls in 33 lines, `ClientError 429` on both calls in 15 lines, and a `ServerError 504` with a `ClientError 429` in 14 lines.

3. **Done command:**
   No command the repo ships can say this job is done because [verify.sh](scripts/verify.sh) runs offline against a fake backend, [run.py](measure/run.py) (`accept`) and [decide.py](scripts/decide.py) gate on `p99` while checking only that `error_rate` does not rise, and [compare.py](measure/compare.py) compares single runs with no repo-defined `--max-errors` limit; a person would have to decide the target 502 rate and add a multi-run error-rate check in `measure/` (judging benchmark runs in `results/`), or, if the intended failure-handling contract changes, update [SPEC.md](SPEC.md) and add a corresponding test in `tests/`.
