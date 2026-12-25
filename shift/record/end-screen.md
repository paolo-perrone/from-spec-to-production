### 1. Checker verdicts
- None (neither builder changed any file, so the checker was not run).

### 2. Changes
- `builder-1`: none (0 files, 0 lines).
- `builder-2`: none (0 files, 0 lines).

### 3. Tickets handed back
- **builder-1** ([builder-1.txt](builder-1.txt)):
  - `SPEC.md` section 2, rule 5: *"A request makes 2 model calls at most. When both fail, it returns 502."*
  - `SPEC.md` section 7, rule 7: *"The backend sets no SDK retries... so the gateway's one fallback is the only retry and a request makes at most two model calls."*
- **builder-2** ([builder-2.txt](builder-2.txt)):
  - `SPEC.md` section 4, rule 1: *"`cost_usd` adds up every model call the request started, a call whose answer was thrown away included. A call the request started and did not wait for breaks this rule: Google bills it and nothing counts it."*
  - `SPEC.md` section 1, bullet 2: *"When both models were called, a block from either one returns 400, even when the other model has answered."*

### 4. Planner's ticket (not hired)
- Reduce failed requests ending in 502 (62 of 661 requests across `gateway-logs/*.jsonl`; `SPEC.md` section 2, rule 5) — **not hired** ([planner.txt](planner.txt)).

### 5. Failures
- None (all subagents completed within their limits; no commands failed or were refused).
