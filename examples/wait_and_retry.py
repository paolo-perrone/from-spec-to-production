"""Wait and try again when a model says it is busy (a 429), with a wait that doubles. Copy this file into your own service.

    python3 examples/wait_and_retry.py        a call that is busy twice, then answers; no model is called

Part 4's issue advises this. The course's gateway does less: after 2 refusals it waits 2 seconds, once (SPEC.md, section 2, rule 5). The
waits are 1, 2 and 4 seconds, each made up to half longer at random, so clients turned away together don't all come back
together. Around a Gemini call:

    from google.genai import errors
    answer = wait_and_retry(lambda: client.models.generate_content(model=..., contents=...),
                            busy=lambda exc: isinstance(exc, errors.APIError) and exc.code == 429)

Count the waits in your deadline: 3 of them add 7 to 10.5 seconds to the slowest answers. Retry a 429 only. A call that ran
out of time may have been working, and asking again may pay for it twice. We have not run this against Gemini.
"""
import random
import time


def wait_and_retry(call, busy, tries=4, first_wait_s=1.0, sleep=time.sleep, more=random.random):
    """call()'s answer. When it raises and busy(exc) is true, wait and ask again, up to `tries` calls in all."""
    for n in range(tries):
        try:
            return call()
        except Exception as exc:
            if not busy(exc) or n == tries - 1:
                raise
        sleep(first_wait_s * 2 ** n * (1 + more() / 2))


if __name__ == "__main__":
    replies = iter([ConnectionError("429"), ConnectionError("429"), "the answer"])

    def call():
        reply = next(replies)
        if isinstance(reply, Exception):
            print("busy: 429")
            raise reply
        return reply

    def sleep(seconds):
        print(f"waiting {seconds:.1f} s")
        time.sleep(seconds)

    print(wait_and_retry(call, busy=lambda exc: "429" in str(exc), sleep=sleep))
