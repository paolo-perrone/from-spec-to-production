"""A small service that passes the starter's 3 tests, so you can try the scripts before you have code of your own."""
answers = {}


def ask(prompt, model):
    if prompt in answers:
        return {"text": answers[prompt], "cached": True, "cost_usd": 0}
    reply = model(prompt)
    if not reply["cut_off"]:
        answers[prompt] = reply["text"]
    return {"text": reply["text"], "cached": False, "cost_usd": 0.01}
