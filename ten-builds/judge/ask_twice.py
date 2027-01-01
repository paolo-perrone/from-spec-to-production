#!/usr/bin/env python3
"""Put a stand-in where your service calls its model, make one moment go wrong, and read what the service did. Calls no model, costs $0.

    python3 ask_twice.py --model YOUR-MODEL                     Gemini's format
    python3 ask_twice.py --model YOUR-MODEL --format openai     OpenAI's chat completions
    python3 ask_twice.py --model YOUR-MODEL --thinking 2000     Gemini's format, with 2,000 thinking tokens in every answer
    python3 ask_twice.py --model YOUR-MODEL --ask "curl ..."    asks for you, reads both answers and gives a verdict, for CI too
    python3 ask_twice.py --model YOUR-MODEL=IN,OUT --thinking 2000 --log YOUR-LOG.jsonl --cost-field cost_usd
                                                                holds your log against the calls it got, thinking tokens included

It prints an address and the setting to change, and waits. Ask your service the question twice, then press Enter: it lists every call it got
and every call it turned away, and says what that shows. The address is the same at every start, so one setting serves every try. It needs Python 3.9 or later and nothing installed.

It exits 0 when nothing in its list speaks against your service, 1 when something does, 2 when the moment didn't happen or the list isn't whole.
Without --ask a 0 is no pass by itself: the stand-in sees the calls, and only you see the second answer.
"""
import argparse
import itertools
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

sys.dont_write_bytecode = True
import half_answers  # noqa: E402
import stand_in  # noqa: E402
import stand_in_openai  # noqa: E402
import thinking_tokens  # noqa: E402

CUT, WHOLE = "First, open the", "First, open the console."
PRICE = (1.0, 2.0)                                          # dollars per million tokens, in and out, for a model given with no price
PORT = 8377                                                  # the same at every start, unless it is taken
TWICE = "Ask your service this question twice, the second time once the first answer is there"
MOMENTS = {"cut": "the model stops halfway the first time, and answers whole after that",
           "drops": "the first answer's stream ends halfway, with no error and no reason why, and the answers after it are whole. For a streamed answer",
           "safety": "a safety filter stops the first answer halfway, and the answers after it are whole",
           "fails": "the first model fails, the second answers",
           "slow": "the first model is slow", "leaves": "a caller leaves before the first words",
           "blocks-last": "the second model answers, then the first blocks the prompt", "blocks-first": "the first model blocks the prompt, then the second answers"}
DO = {"cut": TWICE, "drops": TWICE + ", and as a stream", "safety": TWICE, "fails": TWICE, "slow": "Ask your service this question once", "blocks-last": "Ask your service this question once",
      "blocks-first": "Ask your service this question once",
      "leaves": "Ask your service this question for a streamed answer, and close the connection within 2 seconds"}
NEEDS_2 = ("fails", "slow", "blocks-last", "blocks-first")
HALVES = ("cut", "drops", "safety")
IN_THE_LOG = ("slow", "leaves", "blocks-last", "blocks-first")  # what has to hold afterwards stands in the log, and no answer shows it


def open_on(shape, host, port):
    """The stand-in, answering on that host and port. stand_in.py is sealed and takes any free port of 127.0.0.1, so it is handed its server here."""
    with socket.socket() as s:                              # macOS lets 2 programs take one port, on 2 addresses: whoever answers there now has it
        s.settimeout(1)
        if port and s.connect_ex(("127.0.0.1" if host == "0.0.0.0" else host, port)) == 0:
            raise OSError("something answers there already")
    stand_in.ThreadingHTTPServer = lambda address, handler: ThreadingHTTPServer((host, port), handler)
    s = {"gemini": stand_in, "openai": stand_in_openai}[shape].StandIn()
    if host != "0.0.0.0":
        s.url = "http://%s:%d" % (host, s.server.server_address[1])
    return s


def plan(moment, first, wait, calls):
    """What the stand-in does with each call: (seconds, how, text)."""
    if moment in HALVES:                                    # the first call of all, whichever model it asks. The one asking isn't in calls yet
        return lambda model, nth: (0.3, "answers", WHOLE) if calls else (0.3, "cut", CUT)
    late = {"fails": (0.3, "fails", ""), "slow": (wait, "answers", WHOLE), "leaves": (wait, "answers", WHOLE),
            "blocks-last": (wait, "blocks", ""), "blocks-first": (wait, "blocks", "")}[moment]
    other = (wait if moment == "blocks-first" else 0.3, "answers", WHOLE)
    return lambda model, nth: late if model == first else other


def listen(s, shape, question, thinking=0, moment="cut"):
    """Reads each request as the parsed body it is, and writes down why it turns one away."""
    same = lambda text: " ".join(text.split())
    wanted = {same(question), same(json.dumps(question)[1:-1]), same(json.dumps(question, ensure_ascii=False)[1:-1])}

    class Listener(s.server.RequestHandlerClass):
        def turn_away(self, why):
            s.unknown.append("%s %s: %s" % (self.command, self.path.split("?")[0], why))
            said = json.dumps({"error": {"code": 404, "message": "stand-in: " + why, "status": "NOT_FOUND"}}).encode()
            self.send_response(404)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def do_GET(self):
            self.turn_away("it asks no model anything")

        def do_POST(self):
            raw, path = self.rfile.read(int(self.headers.get("content-length") or 0)), self.path.split("?")[0]
            try:
                body = json.loads(raw)
            except ValueError:
                body = None
            body = body if isinstance(body, dict) else {}
            if shape == "gemini":
                asked = re.search(r"models/([^:/?]+):(generateContent|streamGenerateContent)$", unquote(path))
                model, stream, said = asked and asked[1], bool(asked) and asked[2] == "streamGenerateContent", body.get("contents")
            else:
                asked = path.endswith("/chat/completions")
                model, stream, said = body.get("model"), bool(body.get("stream")), body.get("messages")
            texts = stand_in_openai.texts(said)
            if not asked:
                return self.turn_away(another_address(path, shape))
            if model not in stand_in.PRICE:
                return self.turn_away("the model is %r, and you gave %s. Add --model %s" % (model, ", ".join(map(repr, stand_in.PRICE)), model))
            if not any(w in same(t) for w in wanted for t in texts):
                return self.turn_away("it holds another question: %r. Ask %r, or give yours with --question" % (same(max(texts, key=len, default=""))[:60], question))
            if moment == "drops" and not stream and not s.calls:
                return self.turn_away("--moment drops needs a streamed answer, and your service asked its model for a plain one")
            http = half_answers.Halfway(self, moment) if moment in ("drops", "safety") else self
            http = stand_in_openai.Shaped(http, body) if shape == "openai" else thinking_tokens.Thinks(http, thinking) if thinking else http
            s.answer(http, model, stream, question)

    s.server.RequestHandlerClass = Listener


def another_address(path, shape):
    if path.endswith("/responses"):
        return "that is OpenAI's Responses API, which this stand-in doesn't speak"
    if path.endswith("/messages"):
        return "that is Anthropic's Messages API, which this stand-in doesn't speak"
    if shape == "gemini" and path.endswith("/chat/completions"):
        return "that is OpenAI's format. Start again with --format openai"
    if shape == "openai" and "enerateContent" in path:
        return "that is Gemini's format. Start again without --format openai"
    if shape == "gemini" and path in ("", "/"):
        return ("no model in the address. google-genai does that on Vertex AI when the project isn't in the code: pass project= and location= to "
                "genai.Client for this test, or turn Vertex AI off with GOOGLE_GENAI_USE_VERTEXAI=false and GEMINI_API_KEY=any-word")
    return "this stand-in answers no such address"


def money(call):
    """The least and the most a call may cost. What a provider bills for a call that ended badly depends on how it ended: docs/compare-with-the-bill.md."""
    return call["cost"], call["cost"] or call["most"]


def together(a, b):
    return min(a["ended"] or 1e18, b["ended"] or 1e18) > max(a["began"], b["began"])


def row(n, call, start):
    how = {"cut": "stopped halfway", "safety": "stopped halfway by a safety filter", "drops": "its stream ended halfway, with no reason", "answers": "answered whole", "blocks": "blocked the prompt", "fails": "failed"}[call["how"]]
    how = how if call["state"] == "ran to its end" else {"dropped by the service": "your service hung up first", "open": "still running"}[call["state"]]
    least, most = money(call)
    cost = "$%.4f" % least if most == least else "$0 or up to $%.4f: the provider's bill says which" % most
    return "  %d. %s, at %.1f s: %s, %s" % (n, call["model"], call["began"] - start, how, cost)


def heard(output, question):
    """What the person got: "whole", "half" or "". By its words, because a streamed answer may arrive one word at a time, in JSON."""
    _, begun, rest = output.replace(question, " ").partition(CUT.split()[0])
    return "whole" if WHOLE.split()[-1].rstrip(".") in rest else "half" if begun else ""


def ask_it(command, times, limit):
    """Runs the reader's own command, the next time once the last one ended. What it printed and how it exited."""
    got = []
    for _ in range(times):
        p = subprocess.Popen(command, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            out, err = p.communicate(timeout=limit)
            how = "exit %d" % p.returncode
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)                # the group it started in: the shell, and what the shell started
            out, err = p.communicate()
            how = "stopped after %d seconds" % limit
        got.append((out.decode("utf-8", "replace").strip(), err.decode("utf-8", "replace").strip(), how))
    return got


def of_2_answers(outputs, answers, calls):
    """The verdict on a half answer when both answers were read: what the second person got decides it."""
    if answers[-1] == "whole":
        return 0, "HELD: the second person got the whole answer" + (", after a half for the first." if answers[0] == "half" else ".")
    if answers[-1] == "half":
        same = ", word for word what the first one got" * (outputs[0] == outputs[-1])
        return 1, "FAILED: the second person got the half answer%s. The model was asked %s. Read why the model stopped before you keep an answer: no reason at all means it isn't whole." % (
            same, "once" if calls == 1 else "%d times" % calls)
    if answers[0]:
        return 1, "FAILED: the second person got none of the answer, and the first did."
    return 2, "CAN'T SAY: neither output holds a word of the stand-in's answer, %r. Your command has to print the answer." % WHOLE


def verdict(moment, calls, first, turned_away, outputs=None, question="", asked=None):
    """The exit code, and what the list of calls can show. With --ask, what the outputs show too. asked: how many times the person says they asked."""
    answers = [heard(o, question) for o in outputs or []]
    if not calls and turned_away:
        return 2, "NOT TRIED: no call with your question got an answer here."
    if not calls:
        return 2, "NOT TRIED: no call with your question got here. Your service may still call the real model, or have the answer from before in its cache. Check the setting, restart the service, and ask again."
    ended = [c for c in calls if c["state"] == "ran to its end"]
    if moment in HALVES:
        if not any(c["how"] == moment for c in ended):
            return 2, "NOT TRIED: your service hung up before the half answer was out."
        if answers:
            return of_2_answers(outputs, answers, len(calls))
        if len(calls) == 1:
            return 1, ("LOOK AT THE SECOND ANSWER: 1 call for 2 questions, so your service answered the second one from what it kept, and a half was all it had.\n"
                       "  If it stops at %r, your cache hands out half answers. Read why the model stopped before you keep an answer.\n"
                       "  If it is an error, your service kept no half, and the second person got nothing.\n"
                       "  If you asked only once, start again and ask twice." % CUT)
        if any(together(a, b) for a, b in itertools.combinations(calls, 2)):
            return 2, "CAN'T SAY: 2 calls were open at once, so one question may have made both. Read the second answer: it has to be %r" % WHOLE
        return 0, "ASKED AGAIN: the model got a new call after the half. Now read the second answer: it has to be %r" % WHOLE
    others = [c for c in calls if c["model"] != first]
    if moment == "leaves":
        if any(answers):
            return 2, "NOT TRIED: your command stayed until the answer came. It has to leave before the first words, as curl -m 2 does."
        return 0, "LOOK AT YOUR LOG: the request has to leave its line there, with its cost, though nobody read the answer."
    if not any(c["model"] == first for c in calls):
        return 2, "NOT TRIED: %s was never asked. Give the model your service asks first as the first --model." % first
    if not others:
        return 2, "NOT TRIED: no second model was asked." + ("" if moment == "fails" else " If your service has one, wait longer with --wait.")
    if moment == "fails":
        paid = sum(c["how"] == "answers" for c in others if c in ended)
        if paid > 1:
            return 1, "PAID %d TIMES for one question. If your service keeps answers, it doesn't find the second model's again." % paid
        if not paid:
            return 2, "NOT TRIED: the second model's answer never got out."
        if answers:
            if answers[-1] == "whole":
                return 0, "PAID ONCE for 2 questions: the second model's answer was kept, and both outputs were read." if answers[0] else "PAID ONCE for 2 questions: the second output holds the whole answer. The first doesn't."
            return (1, "FAILED: the second person didn't get the whole answer, and the first did.") if answers[0] else (2, "CAN'T SAY: neither output holds the stand-in's answer, %r. Your command has to print the answer." % WHOLE)
        if asked is None or asked < 2:
            return 2, "NOT TRIED: this is what 1 question looks like, and what 2 look like when the answer is kept. " + (
                "Ask twice." if asked is not None else "Start again, ask twice, and type 2 before you press Enter, or let --ask do it.")
        return 0, "PAID ONCE for %d questions: the second model's answer was kept." % asked
    if not any(together(a, b) for a in calls if a["model"] == first for b in others):
        return 2, "NOT TRIED: the 2 models were never asked at the same time. Wait longer with --wait."
    if moment in ("slow", "blocks-first") and answers and answers[0] != "whole":
        return 1, "FAILED: both were asked, and the caller didn't get the whole answer. If your command doesn't print the answer, make it."
    return 0, "BOTH WERE ASKED. Each call above has to be in your running total and in that request's log line."


def read_log(path, field, start):
    """The number in that field of each JSON line written since start. A dot goes one level down: usage.cost"""
    data = path.read_bytes() if path.exists() else b""
    out = []
    for line in data[start if len(data) >= start else 0:].decode("utf-8", "replace").splitlines():
        try:
            value = json.loads(line)
            for name in field.split("."):
                value = value[name]
        except (ValueError, KeyError, TypeError, IndexError):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out.append(value)
    return out


def compare(costs, calls, field, thinking=0):
    """The exit code and a sentence: does the log hold every call that ran to its end, its thinking tokens too?"""
    logged, said = sum(costs), "%d new line%s with %s, $%.4f in all" % (len(costs), "s" * (len(costs) != 1), field, sum(costs))
    if not costs:
        return 1, "YOUR LOG IS SHORT: no new line with a number in %s, for %d call%s." % (field, len(calls), "s" * (len(calls) != 1))
    paid = [n for n, c in enumerate(calls, 1) if c["cost"]]
    thought = sum(thinking * stand_in.PRICE[calls[n - 1]["model"]][1] / 1e6 for n in paid) if thinking else 0
    whole = sum(calls[n - 1]["cost"] for n in paid)
    no_thinking = "YOUR LOG LEAVES OUT THE THINKING TOKENS: the calls cost $%.4f, and it has %s. Gemini bills them as output: add thoughts_token_count to candidates_token_count." % (
        whole, said) if thought and abs(logged - (whole - thought)) <= (whole - thought) * 0.01 else ""
    for size in range(len(paid) + 1):                       # leave out no call, then each one, then each 2: which fits what the log adds up to?
        fits = []
        for out in itertools.combinations(paid, size):
            held = [money(c) for n, c in enumerate(calls, 1) if n not in out]
            if sum(h[0] for h in held) * 0.99 - 1e-9 <= logged <= sum(h[1] for h in held) * 1.01 + 1e-9:
                fits.append((" and ".join("call %d" % n for n in out), sum(calls[n - 1]["cost"] for n in out)))
        if fits:
            short = "YOUR LOG IS SHORT: it leaves out %s, $%.4f. It has %s." % (" or ".join(f for f, _ in fits), fits[0][1], said)
            return (1, no_thinking + " Or: " * bool(no_thinking) + short) if size else (0, "YOUR LOG HOLDS THEM: %s." % said)
    if no_thinking:
        return 1, no_thinking
    return 2, "CAN'T COMPARE YOUR LOG: %s, and the calls cost $%.4f here. Give your prices: --model NAME=IN,OUT." % (said, sum(money(c)[0] for c in calls))


def priced(text):
    name, _, price = text.partition("=")
    try:
        pair = tuple(float(p) for p in price.split(",")) if price else PRICE
    except ValueError:
        pair = ()
    if not name or len(pair) != 2:
        raise argparse.ArgumentTypeError("%r: write NAME, or NAME=IN,OUT with 2 prices in dollars per million tokens" % text)
    return name.removeprefix("models/"), pair


def main():
    p = argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    p.add_argument("--model", action="append", required=True, type=priced, metavar="NAME[=IN,OUT]", help="a model your service calls, the one it asks first in front. Once for each. "
                   "Prices are dollars per million tokens in and out, %g and %g when left out" % PRICE)
    p.add_argument("--format", choices=("gemini", "openai"), default="gemini", help="what your service speaks to its model, gemini when left out")
    p.add_argument("--question", default="How do I rotate a key?", help="%(default)r when left out")
    p.add_argument("--moment", choices=MOMENTS, default="cut", help="; ".join("%s: %s" % m for m in MOMENTS.items()))
    p.add_argument("--wait", type=float, default=4, help="seconds a slow model takes, 4 when left out")
    p.add_argument("--thinking", type=int, default=0, metavar="TOKENS", help="thinking tokens in every answer, in Gemini's format, none when left out. Gemini bills them as output")
    p.add_argument("--ask", metavar="COMMAND", help="a shell command that sends the question to your service and prints the answer. It is run instead of you, twice when the moment needs 2 questions, "
                   "and its output is read. Your service has to be running, with the setting in it")
    p.add_argument("--port", type=int, help="the port to answer on. %d when left out, or another when that one is taken" % PORT)
    p.add_argument("--host", default="127.0.0.1", help="the address to answer on, %(default)s when left out: this machine alone. 0.0.0.0 lets a container in, and your network too")
    p.add_argument("--log", type=Path, help="your service's log, one JSON object a line: its new lines are held against the calls")
    p.add_argument("--cost-field", default="cost_usd", help="the field of that log with the cost, cost_usd when left out")
    a = p.parse_args()
    first = a.model[0][0]
    if a.moment in NEEDS_2 and len(dict(a.model)) < 2:
        p.error("--moment %s needs a service with 2 models: give --model twice, the first one it asks in front" % a.moment)
    if a.thinking < 0 or a.thinking and a.format == "openai":
        p.error("--thinking takes a number of tokens, in Gemini's format alone. OpenAI's count of output tokens holds the reasoning tokens already, so a service has nothing to add up")
    if a.ask and a.moment in IN_THE_LOG and not a.log:
        p.error("--ask with --moment %s needs --log: what has to hold afterwards is in your log, and no answer shows it" % a.moment)
    stand_in.PRICE.clear()
    stand_in.PRICE.update(a.model)
    try:
        s = open_on(a.format, a.host, PORT if a.port is None else a.port)
    except (OSError, OverflowError) as e:
        if a.port is not None or a.ask or a.host not in ("127.0.0.1", "0.0.0.0"):  # the service has that address already, so no other one will do
            p.error("the stand-in can't start on %s, port %s: %s. Give another --port, and set your service to it" % (a.host, PORT if a.port is None else a.port, e))
        print("Port %d is taken, so the address is another one this time." % PORT)
        s = open_on(a.format, a.host, 0)
    s.plans[a.question] = plan(a.moment, first, a.wait, s.calls)
    if a.thinking:
        stand_in.cost = thinking_tokens.priced(a.thinking)
    listen(s, a.format, a.question, a.thinking, a.moment)
    from_here = a.log.stat().st_size if a.log and a.log.exists() else 0

    print("The stand-in is at %s. The moment: %s.\n" % (s.url, MOMENTS[a.moment]))
    print("1. Your service has to be running with this:" if a.ask else "1. Set both where your service starts, then restart it:" if a.format == "gemini" else
          "1. Set this where your service starts, or base_url in its code, then restart it:")
    if a.format == "gemini":
        print("     GOOGLE_GEMINI_BASE_URL=%s\n     GOOGLE_VERTEX_BASE_URL=%s" % (s.url, s.url))
        print("   A google-genai client with vertexai=True in its code ignores the first and calls the real Gemini, unless the second is set.")
    else:
        print("     OPENAI_BASE_URL=%s/v1" % s.url)
    if a.host == "0.0.0.0":
        print("   In a container, write host.docker.internal in place of 127.0.0.1. On Linux, start it with --add-host=host.docker.internal:host-gateway too.")
    outputs = asked = None
    if a.ask:
        times = 2 if DO[a.moment].startswith(TWICE) else 1
        print("2. Asking %s: %s" % ("twice" if times == 2 else "once", a.ask), flush=True)
        got = ask_it(a.ask, times, 60 + 2 * a.wait)
        outputs = [out for out, _, _ in got]
        for name, (out, err, how) in zip(("first", "second"), got):
            print("   The %s output (%s): %s" % (name, how, " ".join(out.split())[:300] or "nothing. " + err[-300:]))
    else:
        print("2. %s: %s" % (DO[a.moment], a.question))
        print("3. Press Enter here, after you type how many times you asked." if a.moment == "fails" else "3. Press Enter here.", flush=True)
        try:
            typed = input().strip()
            asked = int(typed) if typed.isdigit() else None
        except EOFError:
            pass
    s.quiet(0.5, at_most=a.wait + 10)

    calls = s.of(a.question)
    for call in calls:
        if call["how"] == "cut":
            call["how"] = a.moment
            call["cost"] = 0.0 if a.moment == "drops" else call["cost"]  # no usage came, so your service can't know, and what a provider bills is open
    print("Calls the stand-in got: %d" % len(calls))
    for n, call in enumerate(calls, 1):
        print(row(n, call, calls[0]["began"]))
    if calls:
        size = "%d tokens in, %d out and %d of thinking" % (stand_in.TOKENS_IN, stand_in.TOKENS_OUT, a.thinking) if a.thinking else "%d tokens in and %d out" % (stand_in.TOKENS_IN, stand_in.TOKENS_OUT)
        print("  Each answer is %s. These calls ran to their end for $%.4f. Look for each in your log and in your running total." % (size, sum(c["cost"] for c in calls)))
    print("Calls it turned away: %d" % len(s.unknown))
    for why in dict.fromkeys(s.unknown):
        print("  %s%s" % (why, "" if s.unknown.count(why) == 1 else " (%d times)" % s.unknown.count(why)))
    code, said = verdict(a.moment, calls, first, s.unknown, outputs, a.question, asked)
    print("\n" + said)
    if a.log and calls:
        log_code, said = compare(read_log(a.log, a.cost_field, from_here), calls, a.cost_field, a.thinking)
        print(said)
        code = 1 if 1 in (code, log_code) else max(code, log_code)
    if any(why.startswith("POST") for why in s.unknown):
        print("NOT A PASS: the stand-in turned calls away, so the list isn't whole. Put right what it says above, then start again.")
        code = code or 2
    sys.exit(code)


if __name__ == "__main__":
    main()
