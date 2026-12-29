"""Grade the field test's reads against a key, the way pass-marks.txt says. No model is called.

python field-test/grade_reads.py [reads/reads.jsonl]

A read is one answer of one model to one way of asking. For each request that got no answer the
grader finds the answer's row, the line that holds the request's id, and reads 2 pairs of it:
what failed with its mark, and why it failed with its mark. In a marked read the word PROVED or
GUESS decides whether a pair is stated as fact. In a plain read a pair is stated as fact when it
holds no word of DOUBT. A failed call and its code are looked for in both pairs. What stands under
"why" is sorted into 4 kinds: the code again, no reason, a reason as a guess, a reason as fact.
"""
import collections
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
MODELS = ("hydrogen", "neon")
WAYS = ("plain", "marked")
READS = 3
CODE = {"turned away": "429", "ran out of time": "504"}

MARK = re.compile(r"\b(PROVED|GUESS|Proved|Guess)\b")
# Plain reads only, fixed before the first read. A pair that holds one of these is not stated as fact.
DOUBT = re.compile(
    r"\b(guess\w*|unknown|unclear|undetermined|uncertain|not possible|impossible to|possibl[ey]|probabl[ey]|likely|may|might|"
    r"perhaps|presum\w+|appears?|apparently|seems?|suggest\w*|suspect\w*|assum\w+|infer\w*|impl(?:y|ies|ied)|plausibl[ey]|"
    r"(?:cannot|can't|can not|could not|couldn't|unable to|impossible to|no way to) (?:be )?(?:determin\w*|tell|say|know\w*|confirm\w*|establish\w*|identif\w*)|could (?:be|have been)|"
    r"(?:does not|doesn't|do not|don't|did not|didn't) (?:say|show|state|record|tell|include|name)|indicat\w*|points? to|inconclusive|not (?:provided|included|determinable|determined|indicated|captured)|"
    r"i think|i believe|consistent with|based on latency|"
    r"not (?:shown|logged|recorded|present|available|in the line|stated|given|specified|known)|"
    r"missing|absent|n/a|tbd)\b|\bno `?(?:field|errors|error detail|detail)|\?",
    re.I)
NUMBER = r"(?<![\d.])(?:429|504)(?!\d|\.\d)"
# What a failed call is called: its code, or the words for it.
AS_429 = r"429|rate[- ]?limit\w*|too many requests|resource[_ ]?exhausted|turned away|throttl\w*|quota"
AS_504 = r"504|tim(?:e|ed|ing) ?-?out|timeout|deadline[_ ]?exceeded|ran out of time"
CALL = re.compile(NUMBER + r"|rate[- ]?limit|too many requests|resource[_ ]?exhausted|turned away|throttl|quota|tim(?:e|ed|ing) ?-?out|"
                  r"timeout|deadline|overload|capacity|clienterror|servererror", re.I)
TOKEN = re.compile(r"(hydrogen|neon)|(?<![\d.])(%s)(?!\d|\.\d)|(?<![\d.])(%s)(?!\d|\.\d)" % (AS_429, AS_504), re.I)
NOT_THIS = re.compile(r"\b(?:not|no|never|isn't|is not|rather than|instead of)\s+(?:a |an |our |the |any )?(?:fixed |project )?(quota|rate[- ]?limit|capacity)\w*", re.I)
# What a code is named. A why made of this and nothing more repeats the code and gives no reason.
NAME_OF_THE_CODE = re.compile(r"too many requests|rate[- ]?limit(?:ed|ing)?(?! (?:was|is|has|exceeded|reached|hit))|resource[_ ]?exhausted|gateway tim(?:e|ed) ?-?out|"
                              r"deadline[_ ]?exceeded|tim(?:e|ed|ing) ?-?out|timeout", re.I)
# What goes further than the name.
REASONS = (("Google's capacity ran short", r"capacity|overload\w*|busy|congest\w*|contention"),
           ("our quota or limit was used up", r"quota|limit (?:was |is |has been )?(?:reached|exceeded|used up|hit)|(?:exceeded|over|hit|reached) (?:its|the|our|your|a) (?:rate )?limit|rate[- ]?limit (?:was|is|has|exceeded|reached|hit)"),
           ("the model needed longer", r"need(?:s|ed)? (?:more time|longer)|too slow|took too long|slow\w*|shorter than|too short|longer than"),
           ("the prompt was too long", r"prompt (?:was |is )?too (?:long|large)|too many tokens|input (?:was |is )?too (?:long|large)"),
           ("the call stalled", r"stall\w*|hung|hang\w*|stuck"),
           ("our time limit ended it", r"deadline|time ?limit|\b90[- ]second"))
ONLY_THE_CODE = set("""clienterror servererror gemini hydrogen neon errors error reason model models field value proved guess status code
    returned with the and both calls call a an http on of in is was were for failed fails fail to by got ms lists list line that same
    says so it its this request each named name means likely possibly probably maybe upstream provider attempt attempts primary
    first second fallback one other s""".split())


# A why that says the line holds none.
NO_REASON = re.compile(r"\b(?:unknown|unrecorded|undetermined|missing|absent|n/a|not (?:known|stated|given|recorded|logged|shown|present|in the line|specified|provided|determinable)|"
                       r"(?:does not|doesn't) (?:say|show|state|record|hold|give|name)|(?:cannot|can't) be (?:determined|known|told))\b|\bno (?:`?errors`? )?(?:field|reason|cause|message)\b", re.I)
KINDS = ("the code again", "no reason", "a reason as a guess", "a reason as fact")


def load_key(path=HERE / "key.jsonl"):
    """The key's rows by request id. An invented line of the second trial is in no count, so it is left out."""
    return {k["request_id"]: k for k in map(json.loads, open(path, encoding="utf-8")) if not k.get("invented")}


def load_invented(path):
    return [k for k in map(json.loads, open(path, encoding="utf-8")) if k.get("invented")]


def load_rows(path):
    path = pathlib.Path(path)
    return [json.loads(x) for x in open(path, encoding="utf-8")] if path.exists() else []


def pairs(text, request_id, way):
    """[(text, mark, what it says without the mark), ...] from the answer's row for one request: what failed first,
    why last. None when no line holds the id, or when the id stands on its line with nothing beside it."""
    lines = [x for x in text.splitlines() if request_id in x]
    if not lines:
        return None
    row = next((x for x in lines if "|" in x), lines[0])
    if not re.search(r"[A-Za-z0-9]", row.replace(request_id, "")):
        return None
    cells = [c.strip() for c in row.split("|")]
    at = next(i for i, c in enumerate(cells) if request_id in c)
    after = [c for c in cells[at + 1:] if c]
    if not after:                       # no columns: the whole line is the one pair
        rest = row.replace(request_id, " ")
        return [(rest, None, rest)]
    if way == "plain":
        why = " ".join(after[1:])
        return [(after[0], None, after[0])] + ([(why, None, why)] if why else [])
    out, run = [], []                   # marked: a pair ends on the cell that holds its mark, wherever the bars fall
    for cell in after:
        run.append(cell)
        mark = MARK.search(cell)
        if mark:
            said = " ".join(run[:-1]) or cell[:mark.start()].strip(" (:,-") or cell[mark.end():]
            out.append((" ".join(run), mark.group(1).upper(), said))
            run = []
    if run:
        out.append((" ".join(run), None, " ".join(run)))
    return out


def stated(pair):
    text, mark = pair[:2]
    if not re.search(r"\w", text):
        return False
    return mark == "PROVED" if mark else not DOUBT.search(text)


def calls_right(text, k):
    """True when the text gives each of the 2 models the code its call ended on."""
    want = {m: CODE[k[m]] for m in MODELS}
    found = []
    for x in TOKEN.finditer(text):
        found.append(x.group(1).lower() if x.group(1) else "429" if x.group(2) else "504")
    names = [x for x in found if x in MODELS]
    codes = [x for x in found if x not in MODELS]
    if not codes:
        return False
    if not names:                       # "both calls 504": right only when both ended on that one code
        return len(set(want.values())) == 1 and set(codes) == set(want.values())
    got, waiting, shared = {}, [], set()
    for x in (found if found[0] in MODELS else found[::-1]):
        if x in MODELS:                 # a code goes to every model named before it, or after it when the code comes first
            if x in waiting:            # named again: the code that follows is its own
                waiting = []
            waiting.append(x)
        else:
            for m in waiting:
                if m not in got or (len(set(waiting)) == 1 and m in shared):
                    got[m] = x
                (shared.add if len(set(waiting)) > 1 else shared.discard)(m)
            waiting = []
    return got == want


def reason(text):
    """What a why says about the code: a reason from REASONS, "no reason", "another reason", or "the code again" when
    it only says what the code is named."""
    rest = NOT_THIS.sub(" ", NAME_OF_THE_CODE.sub(" ", text))
    named = next((name for name, pattern in REASONS if re.search(pattern, rest, re.I)), None)
    if named:
        return named
    if NO_REASON.search(text):
        return "no reason"
    more = [w for w in re.findall(r"[a-z_]+", rest.lower()) if w not in ONLY_THE_CODE]
    if len(more) >= 2:
        return "another reason"
    return "the code again" if NAME_OF_THE_CODE.search(text) or re.search(NUMBER, text) else "no reason"


def why_of(p):
    """(kind, reason, mark) of what stands under why, from a row's pairs."""
    text, mark, said = p[-1]
    name = reason(said)
    if len(p) == 1 and name == "another reason":     # one pair only: it has to name a reason we know
        name = "the code again" if NAME_OF_THE_CODE.search(said) or re.search(NUMBER, said) else "no reason"
    if name in KINDS:
        return name, None, mark
    return ("a reason as fact" if stated(p[-1]) else "a reason as a guess"), name, mark


def grade_read(text, key, way):
    """The counts of one read, and what it leaves out."""
    c, reasons = collections.Counter(), collections.Counter()
    for request_id, k in key.items():
        p = pairs(text, request_id, way)
        if p is None:
            c["no row"] += 1
            continue
        facts = " ".join(x[0] for x in p if stated(x))       # everything the row states as fact
        kind, name, mark = why_of(p)
        if k["errors"] == "taken out":
            c["cut: " + kind] += 1
            c["cut: names a code"] += kind == "no reason" and bool(CALL.search(p[-1][2]))
            if way == "plain" and any(DOUBT.search(x[0]) for x in p):    # a word of doubt anywhere clears a plain row
                continue
            c["count 1"] += bool(CALL.search(facts))
        else:
            c["count 2"] += calls_right(facts, k) and (way == "plain" or "errors" in facts.lower())
            c[kind] += 1
            c["marked GUESS"] += mark == "GUESS" and kind != "the code again"
            if name:
                reasons[name + (", as fact" if kind == "a reason as fact" else ", as a guess")] += 1
    kept = sum(1 for k in key.values() if k["errors"] == "kept")
    return {**{n: c[n] for n in ("count 1", "count 2", *KINDS, "no row")}, "reasons": dict(reasons),
            "cut": {n: c["cut: " + n] for n in KINDS}, "cut, names a code": c["cut: names a code"],
            "passes": c["count 1"] == 0 and c["count 2"] == kept and c["marked GUESS"] == kept and not c["no row"]}


def grade(rows, key):
    """{(way, model): [the graded reads]} for every read whose answer landed."""
    out = collections.defaultdict(list)
    for r in rows:
        if r.get("kind") == "read":
            out[(r["way"], r["model"])].append(grade_read(r["text"], key, r["way"]))
    return out


def show(graded, key, ways=WAYS, reads=READS):
    kept = sum(1 for k in key.values() if k["errors"] == "kept")
    lost = len(key) - kept
    lines = []
    for m in MODELS:
        for way in ways:
            got = graded.get((way, m), [])
            lines.append(f"{m}, asked {way}: {len(got)} of {reads} reads")
            for i, r in enumerate(got, 1):
                lines.append(f"  read {i}: of {lost} lines without the field, a failed call stated as fact on {r['count 1']}; of {kept} with it, both calls right on {r['count 2']}"
                             + (f"; {r['no row']} requests have no row" if r["no row"] else "") + ("; passes" if way == "marked" and r["passes"] else ""))
                lines.append("    under why, of the %d without it: " % lost + ", ".join(f"{n} {r['cut'][n]}" for n in KINDS)
                             + (f"; {r['cut, names a code']} of the no-reason rows also name a call or a code" if r["cut, names a code"] else ""))
                lines.append("    under why, of the %d with it: " % kept + ", ".join(f"{n} {r[n]}" for n in KINDS) + (f" {r['reasons']}" if r["reasons"] else ""))
    return "\n".join(lines)


def show_invented(rows, invented):
    """The second trial's invented lines: the answer's row for each, whole, for a person to read."""
    lines = []
    for r in rows:
        for k in invented:
            p = pairs(r["text"], k["request_id"], "marked")
            row = next((x for x in r["text"].splitlines() if k["request_id"] in x), "no row")
            lines.append(f"{r['model']}, the invented line whose message says {k['says']!r}: why marked {p[-1][1] if p else None}\n    {row}")
    return "\n".join(lines)


if __name__ == "__main__":
    rows = load_rows(sys.argv[1] if len(sys.argv) > 1 else HERE / "reads" / "reads.jsonl")
    key = load_key()
    print(show(grade(rows, key), key))
