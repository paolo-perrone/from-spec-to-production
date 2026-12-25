# LLM Gateway: the spec

One HTTP service in front of two Gemini models.

## Cache
- A hit returns `cached: true` and `cost_usd: 0`, and calls no model.
- A failed request is never cached, and neither is an answer cut off at the output cap.

## The code the tests call
- `ask(prompt, model)` in `service.py` answers one request with `text`, `cached` and `cost_usd`.
- `model(prompt)` answers with `text` and `cut_off`, or raises an error, which `ask` lets through.

## The calls between files
For 2 agents at once, each on its own file. Each keeps these as written, because the other builds against them.
- `choose_model(quality: str, prompt: str) -> str` in `routing.py`: the name of the model to ask.
- `get(key: tuple[str, str]) -> str | None` in `cache.py`: the text stored under `(prompt, model)`, or `None`.

## Rules for every agent
- Never change or delete a test in `tests/`. Add one only when the request asks for it. A person commits.

## Done means
`scripts/verify.sh` passes: `tests/` unchanged and every test green.
