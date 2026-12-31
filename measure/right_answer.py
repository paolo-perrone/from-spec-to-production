"""Is an answer to a test question right?

A long test question ends with the line it wants, such as "end with `FINAL_BALANCE: <integer>`". Its answer is right when
the last such line holds exactly the known value. Looking for the value anywhere is not enough: 3 of the 10 long questions
hold their own answer among other values, so a wrong answer can name it on the way. A question that asks for no such line
is right when the known value is in the answer, as the benchmark counts it (gateway/evals.py).

The same line written another way is still the line, so these are read as `FINAL_BALANCE: 252` is:
- the label: FINAL\\_BALANCE or \\text{FINAL_BALANCE} as in LaTeX, FINAL BALANCE, or small letters when it opens its line
- the sign after it: = in place of the colon
- the value: bold, in italics, in code marks, in $, in \\boxed{}, in quotes, in square or angle brackets, on the next line,
  with a thousands comma, a final dot, .0 or a unit after it
A line that offers a second value beside the known one, such as "252 or 253" or "252, 253", picks neither, so it is wrong.
"""
import re

_ASKED = re.compile(r"end with `([A-Z_]+): (<[^>]+>)`")
_OPEN = r"""(?:[`*_$\s"'“”‘’\[<]|\\boxed\s*\{)*"""  # what may stand before a value
_CLOSE = r"""[`*_$ \t"'“”‘’\]>}]*"""  # and after a label or a value, on the same line
_SAID = re.compile(_OPEN + r"([\w,.-]+)")
_JOINED = r"(?:[/|,;–—-]|to\b|and\b|[.,;?]?\s*(?:[^\W\d]+\s+)?\(?or\b(?:\s+[^\W\d]+)?)"  # "or", "units or", "or maybe"
_SECOND = re.compile(_CLOSE + _JOINED + _OPEN + r"((?:[A-Z]+-)?\d[\d,.]*)", re.I)


def _plain(value):
    """11,649. and 11649.0 are 11649."""
    return re.sub(r"^(-?\d+)\.0+$", r"\1", value.rstrip(".,_").replace(",", "").lower())


def right(case, text):
    text, known = text or "", case["must_contain"].lower()
    asked = _ASKED.findall(case["prompt"])
    if not asked:
        return known in text.lower()
    label, blank = asked[-1]
    name = label.replace("_", r"(?:\\?_| )")
    # in capitals anywhere, in small letters only where a line opens; the question's own <integer>, repeated, is no answer
    lines = list(re.finditer(rf"(?:{name}|(?im:^[^\w\n]*{name})){_CLOSE}[:=](?!{_OPEN}{re.escape(blank[1:])})", text))
    said = lines and _SAID.match(text, lines[-1].end())
    if not said or _plain(said[1]) != known:
        return False
    second = _SECOND.match(text, said.start(1) + len(said[1].rstrip(".,_")))
    return second is None or _plain(second[1]) == known
