"""How often the rule that keeps a change (measure.run accept) is right, on made-up runs. No model is called.

    python -m measure.rule_odds

It plays 3 runs a side many times and gives them to the rule itself. Each made-up run takes one of the 3 error rates, eval pass
rates, costs and p99s that 3 real runs of the same code gave in Part 5 (results/part5-old-1.json to 3, on main), and then
draws its 200 requests and 20 eval cases. It asks 2 questions: how often is a change that halves the p99 and touches nothing else
kept, and how often is a change that does nothing kept. 3 runs say little about how far apart runs can be, so read the odds as
rough ones.
"""
import argparse
import random

from measure.run import accept_rule

RUNS = [  # error rate, eval pass rate, cost per request, p99 in ms
    (0.025, 0.85, 0.0291, 138840), (0.155, 1.00, 0.0354, 139806), (0.075, 0.85, 0.0282, 158075)]


def one_run(rng, speed):
    errors, evals, cost, p99 = (rng.choice(RUNS)[n] for n in range(4))
    return {"error_rate": sum(rng.random() < errors for _ in range(200)) / 200,
            "eval_pass_rate": sum(rng.random() < evals for _ in range(20)) / 20, "cost_usd_per_request": cost,
            "p99_ms_uncached": p99 * speed * rng.uniform(0.95, 1.05), "typical_words": 528, "with_code": 0.39}


def odds(speed, side=3, tries=20000, seed=1):
    """(share kept, {guard: share of tries it failed}) for a change that multiplies the p99 by ``speed`` and nothing else."""
    rng = random.Random(seed)
    results = [accept_rule([one_run(rng, 1) for _ in range(side)], [one_run(rng, speed) for _ in range(side)]) for _ in range(tries)]
    failed = {k: sum(r[k] is False for r in results) / tries for k in results[0] if k.endswith("_guard_held")}
    return sum(r["kept"] for r in results) / tries, failed


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    kept, failed = odds(0.5)
    print(f"a change that halves the p99 and touches nothing else, 3 runs a side: kept {kept:.0%} of the time")
    print(f"  the errors guard fails it {failed['error_guard_held']:.0%} of the time, the eval guard {failed['eval_guard_held']:.0%}, "
          f"the cost guard {failed['cost_guard_held']:.0%}")
    print(f"a change that does nothing: kept {odds(1.0)[0]:.1%} of the time")


if __name__ == "__main__":
    main()
