"""Is the service ready? One line of the bar per line of output, and exit code 0 only when every line is MET.

    python ready.py bar.json waits.jsonl

bar.json: {"what the person needs": [share, limit in seconds or null]}. waits.jsonl: one line per request,
{"first_s": 8.2} for an answer whose first words came after 8.2 seconds, {"first_s": null} for no answer.
A line with a limit counts the answers that came; a line with null counts every request. MET and MISSED mean chance
alone would give a count like this less than 1 time in 20. Anything else is CAN'T SAY, and can't say isn't ready.
"""
import json, sys
from math import exp, lgamma, log
def odds(ks, n, p):  # how often chance alone gives one of these counts when the true share is p
    return sum(exp(lgamma(n+1) - lgamma(k+1) - lgamma(n-k+1) + k*log(p) + (n-k)*log(1-p)) for k in ks)
bar = json.load(open(sys.argv[1]))
waits = [json.loads(line)["first_s"] for line in open(sys.argv[2]) if line.strip()]
ready = True
for need, (share, limit) in bar.items():
    seen = [w for w in waits if limit is None or w is not None]
    n, k = len(seen), sum(w is not None and (limit is None or w <= limit) for w in seen)
    met, missed = odds(range(k, n+1), n, share) < .05, odds(range(k+1), n, share) < .05
    print(f"{need}: {k} of {n}", "MET" if met else "MISSED" if missed else "CAN'T SAY")
    ready = ready and met
sys.exit(0 if ready else 1)
