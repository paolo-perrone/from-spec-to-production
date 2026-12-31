"""AN ESTIMATE, from old logs, of when streamed answers would start, and of what a limit on that wait would do. No run.

    python -m measure.first_words_estimate results/part5-old-?-log.jsonl --sizes results/part5-old-answer-sizes.jsonl
    python -m measure.first_words_estimate ... --low results/part5-trial-hydrogen-low-answers.jsonl results/part5-trial-both-low-answers.jsonl
    python -m measure.first_words_estimate ... --measured results/new.json --stalled K N

No log holds a first word. The bill gives every token a model wrote, the text gives the answer's share, and the rest is
thinking, which comes first. So an answer's first words are put at its time x thinking / all tokens, as if tokens came
at an even pace. How many characters make a token isn't known for each answer, so each line is worked out at 2.8, 3.3,
3.7, 4.0 and 4.5, and the range is printed. In Part 4's 10 test calls it was 3.7 (results/thinking-gemini-4-hydrogen.json);
in 10 of Part 5's, half were 4.3 or more (results/part5-answers-1.json).

The questions are split at 2,000 estimated tokens, where the old routing split them: a benchmark run has 160 short ones
and 40 long. The new version sends both to Hydrogen first, so each model is read on each kind apart:

  Hydrogen on short questions, Neon on long: the calls asked first.
  Neon on short, Hydrogen on long: the rescues, asked after the other model ran out of time. Few, and their own time is
  the request's less half the middle request whose 2 calls both ran out.

What is tried when the first Hydrogen call is silent for a limit:
  today   wait the full 90 seconds, then ask Neon
  neon    drop the call and ask Neon
  again   drop the call and ask Hydrogen again
  beside  ask Hydrogen again and keep both calls

A call stalls as often as the logs' first calls to that model ran out of time. After a stall the next call stalls too as
often as it did in the logs ("tied"), or as often as any call ("independent"). The share is of the answers that came, as
the bar's line 2 counts them. Turned-away calls are left out.

--low puts Hydrogen's answers at low thinking, on 16 short questions asked twice, beside the medium ones. No long question
was asked at low, so the long ones are a guess, tried 3 ways: sooner by as much as the short ones, no sooner at all, and
all of them between 10 and 30 seconds. A stalled call waits the full 90 seconds, and calls stall 1 time in 100 or as often
as in the logs. It says nothing about right answers.

--measured takes Hydrogen's real first words from a streamed run, in place of the estimate. Neon's stay an estimate.
It needs --stalled K N, that run's own count: of the N requests in the new service's log that asked Hydrogen first, K had
that first call run out of time (a 504). The old logs' 11 in 100 came from medium thinking and an older routing, so they
are never used for a new run, and the command refuses --measured without its count. From that service's log lines, and
no other request in them:

    python -c "import json, sys; H = 'gemini-4-hydrogen'; r = [json.loads(l) for l in open(sys.argv[1])]; \\
    f = [x for x in r if (x['errors'][0]['model'] if x['errors'] else x['model']) == H and not x['cached']]; \\
    print(sum(bool(x['errors']) and x['errors'][0]['reason'].endswith('504') for x in f), len(f))" new-service-log.jsonl

What a second Hydrogen call does after a first one stalled is in no log. It is taken 2 ways, as everywhere here: as often
as the next call did in the old logs, always the other model there, or as often as any call.
"""
import argparse
import json
import statistics
import sys

HYDROGEN, NEON = "gemini-4-hydrogen", "gemini-4-neon"
PRICES = {HYDROGEN: (1.5, 7.5), NEON: (3.0, 15.0)}  # USD per million tokens in and out, the old runs' prices
CHARS_A_TOKEN = (2.8, 3.3, 3.7, 4.0, 4.5)
LONG_ABOVE_CHARS = 8000  # 2,000 estimated tokens, gateway/routing.py
SHORT_SHARE = 0.8
LINE_S, FULL_WAIT_S = 30.0, 90.0
LIMITS_S = (5, 10, 15, 20, 25)
WAYS = ("neon", "again", "beside")


def ran_out(error):
    return error["reason"].endswith("504")


def asked_first(row):
    return row["errors"][0]["model"] if row["errors"] else row["model"]


def first_words(row, own_s, chars_a_token):
    """The estimate for one answer that took its model ``own_s`` seconds."""
    price_in, price_out = PRICES[row["model"]]
    written = (row["cost_usd"] * 1e6 - row["prompt_chars"] / chars_a_token * price_in) / price_out
    return own_s * max(0.0, 1 - row["answer_chars"] / chars_a_token / written)


def answers(rows):
    """{(model, kind): [(row, the model's own seconds)]} for the benchmark's prompts."""
    twice = [r["latency_ms"] / 2000 for r in rows if len(r["errors"]) == 2 and all(map(ran_out, r["errors"]))]
    end = statistics.median(twice)
    out = {(m, k): [] for m in PRICES for k in ("short", "long")}
    for r in rows:
        if r["status"] != 200 or r["prompt"] is None:
            continue
        key = (r["model"], "long" if r["prompt_chars"] > LONG_ABOVE_CHARS else "short")
        if not r["errors"]:
            out[key].append((r, r["latency_ms"] / 1000))
        elif ran_out(r["errors"][0]):
            out[key].append((r, r["latency_ms"] / 1000 - end))
    return out


def stalls(rows):
    """How often a first call to each model ran out of time, and how often the next call then did too."""
    first = {m: [r for r in rows if asked_first(r) == m] for m in PRICES}
    stalled = [r for r in rows if r["errors"] and ran_out(r["errors"][0])]
    alone = {m: sum(r in stalled for r in rs) / len(rs) for m, rs in first.items()}
    return alone, sum(len(r["errors"]) == 2 and ran_out(r["errors"][1]) for r in stalled) / len(stalled)


def share(values, over):
    return sum(v > over for v in values) / len(values)


def play(hydrogen, neon, alone, after, way, limit):
    """(late, answered, second calls started early) for one question, as shares of 1."""
    second, stall = (neon, alone[NEON]) if way in ("today", "neon") else (hydrogen, alone[HYDROGEN])
    s = alone[HYDROGEN]
    wait = FULL_WAIT_S if way == "today" else limit
    late = answered = early = 0.0
    for x in hydrogen:
        w = (1 - s) / len(hydrogen)
        if way == "today" or x <= wait:
            answered += w
            late += w * (x > LINE_S)
            continue
        early += w
        if way == "beside":  # the first call is still running, so the answer is late only when both are
            answered += w
            late += w * (x > LINE_S) * (stall + (1 - stall) * share(second, LINE_S - wait))
        else:
            answered += w * (1 - stall)
            late += w * (1 - stall) * share(second, LINE_S - wait)
    came = s * (1 - (stall if after is None else after))
    return late + came * share(second, LINE_S - wait), answered + came, early + (s if way != "today" else 0)


def mixed(pools, alone, after, way, limit):
    """(late answers in 100, early second calls in 100) over 160 short and 40 long questions."""
    parts = [play(pools[HYDROGEN, k], pools[NEON, k], alone, after, way, limit) for k in ("short", "long")]
    late, answered, early = (SHORT_SHARE * a + (1 - SHORT_SHARE) * b for a, b in zip(*parts))
    return 100 * late / answered, 100 * early


def measured_pools(result):
    out = {"short": [], "long": []}
    for r in result["rows"]:
        if r["kind"] == "prompt" and r["status"] == 200 and not r.get("error") and not r.get("fallback") and r["model"] == HYDROGEN:
            out["long" if r["index"] in result["long"] else "short"].append(r["first_wall_ms"] / 1000)
    return out


def low_answers(paths):
    """Hydrogen's answers with no failed call to the short prompts of the saved runs at low thinking."""
    out = []
    for path in paths:
        for one in map(json.loads, open(path)):
            prompt, reply = one["request"]["prompt"], one["reply"]
            if one["status"] == 200 and reply["model"] == HYDROGEN and not reply["fallback"] and len(prompt) <= LONG_ABOVE_CHARS \
                    and "HTTP status code" not in prompt:  # the runs' one short test question
                out.append({"model": HYDROGEN, "cost_usd": reply["cost_usd"], "prompt_chars": len(prompt),
                            "answer_chars": len(reply["text"]), "own_s": reply["latency_ms"] / 1000})
    return out


def lines_at(short, long, stalled, after):
    """(answers inside 10 s, answers after 30 s, both in 100 of the answers) when a stall waits 90 seconds for Neon."""
    parts = []
    for pool in (short, long):
        came = (1 - stalled) + stalled * (1 - after)
        parts.append(((1 - stalled) * (1 - share(pool, 10.0)) / came, ((1 - stalled) * share(pool, LINE_S) + stalled * (1 - after)) / came))
    return tuple(100 * (SHORT_SHARE * a + (1 - SHORT_SHARE) * b) for a, b in zip(*parts))


def low_beside_medium(got, low):
    """{level: ([inside 10 s], [after 30 s])} over the token sizes, the 2 stall rates and, at low, the 3 guesses."""
    out = {"medium": ([], []), "low": ([], [])}
    for c, one in zip(CHARS_A_TOKEN, got["by_token"]):
        short, long = one[HYDROGEN, "short"], one[HYDROGEN, "long"]
        quick = [first_words(r, r["own_s"], c) for r in low]
        ratio = statistics.median(quick) / statistics.median(short)
        for stalled in (0.01, got["alone"][HYDROGEN]):
            for level, a, bs in (("medium", short, [long]), ("low", quick, [[x * ratio for x in long], long, [20.0]])):
                for b in bs:
                    for kept, value in zip(out[level], lines_at(a, b, stalled, got["after"])):
                        kept.append(value)
    return out


def span(values, form="{:.0f}"):
    low, high = form.format(min(values)), form.format(max(values))
    return low if low == high else f"{low} to {high}"


def work_out(rows, measured=None, stalled=None):
    """Every figure the command prints, over the token sizes. ``stalled`` is (K, N), the measured run's own count."""
    pool, (alone, after) = answers(rows), stalls(rows)
    if stalled:
        alone = {**alone, HYDROGEN: stalled[0] / stalled[1]}
    sizes = {k: len(v) for k, v in pool.items()}
    by_token = []
    for c in CHARS_A_TOKEN:
        one = {k: [first_words(r, own, c) for r, own in v] for k, v in pool.items()}
        if measured:
            one.update({(HYDROGEN, k): v for k, v in measured.items()})
        by_token.append(one)
    if measured:
        sizes.update({(HYDROGEN, k): len(v) for k, v in measured.items()})
    mix = lambda one, f: 100 * (SHORT_SHARE * f(one[HYDROGEN, "short"]) + (1 - SHORT_SHARE) * f(one[HYDROGEN, "long"]))
    table = {}
    for way, limit in [("today", None)] + [(w, l) for w in WAYS for l in LIMITS_S]:
        got = [mixed(one, alone, a, way, limit) for one in by_token for a in (after, None)]
        table[way, limit] = [g[0] for g in got], [g[1] for g in got]
    short = {}  # the same sums on the short questions alone
    for way in ("today",) + WAYS:
        for limit in (None,) if way == "today" else LIMITS_S:
            short[way, limit] = []
            for one in by_token:
                for a in (after, None):
                    late, answered, _ = play(one[HYDROGEN, "short"], one[NEON, "short"], alone, a, way, limit)
                    short[way, limit].append(100 * late / answered)
    return {"short": short, "sizes": sizes, "alone": alone, "after": after, "table": table, "by_token": by_token,
            "inside_10": [mix(one, lambda v: 1 - share(v, 10.0)) for one in by_token],
            "over_30": [mix(one, lambda v: share(v, LINE_S)) for one in by_token]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("logs", nargs="+")
    p.add_argument("--sizes", required=True, help="request_id, the prompt's number and the 2 lengths in characters, one line each")
    p.add_argument("--low", nargs="+", default=[], help="saved answers of Hydrogen at low thinking")
    p.add_argument("--measured", help="a streamed run's result file: Hydrogen's real first words")
    p.add_argument("--stalled", nargs=2, type=int, metavar=("K", "N"),
                   help="with --measured: of that run's N first calls to Hydrogen, the K that ran out of time")
    p.add_argument("--prompts", default="bench/prompts.jsonl", help="with --measured, to tell the long questions")
    a = p.parse_args(argv)
    if bool(a.measured) != bool(a.stalled):
        p.error("--measured and --stalled go together: a new run is read with its own count of stalled calls, never the old logs'")
    if a.stalled and not 0 <= a.stalled[0] <= a.stalled[1] or a.stalled and a.stalled[1] < 1:
        p.error(f"--stalled takes K of N, with N 1 or more and K from 0 to N: {a.stalled[0]} of {a.stalled[1]}")
    if a.measured and a.low:
        p.error("--low is the estimate from old answers, and --measured a real run: give one of them")
    sizes = {r["request_id"]: r for r in map(json.loads, open(a.sizes))}
    rows = [json.loads(line) for path in a.logs for line in open(path) if line.strip()]
    if len({r["request_id"] for r in rows}) < len(rows) or any(r["request_id"] not in sizes for r in rows):
        sys.exit("a request is in the logs twice, or has no line in --sizes")
    rows = [{**r, **sizes[r["request_id"]]} for r in rows]
    measured = None
    if a.measured:
        result = json.load(open(a.measured))
        lengths = [len(json.loads(line)["prompt"]) for line in open(a.prompts) if line.strip()]
        measured = measured_pools({**result, "long": {i for i, n in enumerate(lengths) if n > LONG_ABOVE_CHARS}})
        if not all(measured.values()):
            sys.exit(f"{a.measured} holds no streamed Hydrogen answer to the short or to the long questions")
    got = work_out(rows, measured, a.stalled)

    print("AN ESTIMATE, worked out from old logs. No first word was measured." if not measured else
          "AN ESTIMATE: Hydrogen's first words are measured, and its stalled calls counted in the same run. Neon's are worked "
          "out from old logs.")
    if measured:
        print(f"The new run: {a.stalled[0]} of {a.stalled[1]} first calls to Hydrogen ran out of time. The old logs, {len(rows)} "
              f"requests: Neon {got['alone'][NEON]:.0%}, and after a first call did, the next did too: {got['after']:.0%}.")
    else:
        print(f"{len(rows)} requests. A first call ran out of time: Hydrogen {got['alone'][HYDROGEN]:.0%}, Neon "
              f"{got['alone'][NEON]:.0%}. After one did, the next did too: {got['after']:.0%}.")
    for (model, kind), n in got["sizes"].items():
        pools = [one[model, kind] for one in got["by_token"]]
        print(f"{model[9:].capitalize():8} on {kind:5} questions, {n:3} answers: typical first words "
              f"{span([statistics.median(v) for v in pools])} s, after 30 s {span([100 * share(v, LINE_S) for v in pools])} in 100")
    print(f"Hydrogen on all of them, no failed call: inside 10 s {span(got['inside_10'])} in 100, after 30 s {span(got['over_30'])} in 100")
    print("\nway      limit   answers that start after 30 s, in 100   second calls started early, in 100")
    for (way, limit), (late, early) in got["table"].items():
        print(f"{way:8} {'90 s' if limit is None else f'{limit} s':>5}   {span(late, '{:.1f}'):>37}   {span(early):>34}")
    today = got["table"]["today", None][0]
    print()
    for way in WAYS:
        sums = [(x, y) for limit in LIMITS_S for x, y in zip(got["table"][way, limit][0], today)]
        few = [(x, y) for limit in LIMITS_S for x, y in zip(got["short"][way, limit], got["short"]["today", None])]
        print(f"{way}: worse than today in {sum(x > y for x, y in sums)} of the {len(sums)} sums, 1 in 100 or less in {sum(x <= 1 for x, _ in sums)}. "
              f"On the short questions alone, worse in {sum(x > y for x, y in few)} of {len(few)}")
    if a.low:
        low = low_answers(a.low)
        print(f"\nLess thinking, from {len(low)} short answers at low. The long questions at low are a guess.")
        for level, (inside, late) in low_beside_medium(got, low).items():
            print(f"{level:6} inside 10 s {span(inside)} in 100, after 30 s {span(late)} in 100")


if __name__ == "__main__":
    main()
