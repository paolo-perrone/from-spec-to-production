# 3 gateways with an answer cache, and an answer cut off at its limit

A gateway sits between your service and its models. Some keep answers, so that the same question isn't paid for twice. We asked: when the model stops an answer at its token limit, does the gateway keep the half and give it to the next request? We put 3 open-source gateways in front of a stand-in model. No real model was called.

**All 3 kept the half answer and gave it to the next request, 48 times of 48. All 3 also marked it: `finish_reason` says "length".** So a service that reads that field can tell. The person who reads the answer can't.

The issue calls keeping the half a bug, whatever the reason: the next person asks a whole question and gets half an answer, and nobody tells them. What speaks for keeping it: the half is what the model said, it was paid for, and it carries its mark. In October 2026 LiteLLM closed as completed [a report](https://github.com/BerriAI/litellm/issues/47014) that a kept stream had lost the mark, which asks for the mark to stay with the half, not for the half to go.

| | LiteLLM 1.115.1 | Bifrost 2.10.0 | TensorZero 2026.6.0 |
|---|---|---|---|
| **The model cuts the answer off, the same question comes again** | gives the half, 24 of 24 | gives the half, 12 of 12 | gives the half, 12 of 12 |
| How the half is marked | `finish_reason: "length"` | `finish_reason: "length"` | `finish_reason: "length"` |
| Same steps, whole answer (control) | whole, from the cache, 24 of 24 | whole, from the cache, 12 of 12 | whole, from the cache, 12 of 12 |
| **The first model is down, the second answers, the same question comes twice more** | answered, paid once, 6 of 6 | answered, paid once, 6 of 6 | answered, paid once, 6 of 6 |
| **A cached answer expires under 2 callers** | 60 of 60 requests answered | 60 of 60 requests answered | 60 of 60 requests answered |

Half of the cut-off tries were streams and half were not. LiteLLM has 24 because we ran it in 4 starts, 3 with Redis and 1 with its cache in memory. The others had 2 starts. When 2 callers met on an expired answer, each gateway asked the model once for each caller. We wrote that down and don't call it a fault.

**TensorZero is archived.** Its repo has been read-only since June 2026, so don't expect a change there.

- **Made on** 2026-12-29. The short runs in each folder and the 2-key run were made on 2026-12-30.
- **The rules came first.** [what-counts.txt](what-counts.txt) was written at 22:57 and the first gateway answered at 23:05. The file was not changed after that. Its sha256 is 92f178d519d36f0ed258a4bba6f8a1b62288e9ae8dce6d3c0f85f2aa1607304b. That it came first is our word. By its rule a cut-off answer given again is a FAULT whether it is marked or not. That word is ours, not the projects'.

## What you switch on yourself

None of the 3 keeps answers until you tell it to:

- **LiteLLM:** `cache: true` in the config ([its page](https://docs.litellm.ai/docs/proxy/caching)).
- **Bifrost:** the `semantic_cache` plugin and a store in the config, and a cache key on each request or a default one ([its page](https://docs.getbifrost.ai/features/semantic-caching)). We used its exact-match mode.
- **TensorZero:** `"tensorzero::cache_options": {"enabled": "on"}` in each request ([its page](https://www.tensorzero.com/docs/gateway/guides/inference-caching)).

We found no setting in those pages that keeps whole answers and leaves out cut-off ones, and no line that says a cut-off answer is kept.

## Who gets the half

- **LiteLLM: by default, callers on the same API key.** We asked with 2 keys. The first key got the half twice. The second key got a new call and a whole answer. With `exact_cache_scope: team`, the second key got the half too, when both keys were in 1 team. Each was run once as a stream and once not: [output-two-keys.txt](litellm/output-two-keys.txt). [LiteLLM's page](https://docs.litellm.ai/docs/proxy/caching_controls) says the same.
- **Bifrost: its page says the same of its virtual keys.** By default an entry stays with the virtual key or user that wrote it. We sent no virtual key, and its page says such requests share with each other. We did not run 2 virtual keys.
- **TensorZero:** we sent no key. We did not test whether keys change anything.

## What else was seen

- **A stream whose connection drops halfway is never kept,** by any of the 3, 24 of 24. LiteLLM and TensorZero send the first caller an error. Bifrost sent the half and then the normal end mark, with no error, 6 of 6. That was with a stand-in in Gemini's format.
- **TensorZero, a slow first model, streams:** with a limit of 2 seconds on the first words, the second model answered, and the first one still ran to its end. The log held $0.020 of the $0.022, 9 of 9. When the slow model sent its headers late, the call was closed and nothing was missing, 3 of 3.
- **LiteLLM, 2 models asked at once with `fastest_response`:** 1 of 6 requests was logged at the other model's price, and 3 of 30 in an extra probe. By our rules that is MIXED and no fault.

The rules cover 6 moments. The lines of the other 3 are at the end of each output-sealed-runs.txt. A star there means the gateway closed the call, and we don't know what a provider bills for that. LiteLLM's `6.control-hedge` is a control that failed, so the 2 lines after it that end in `-hedge` were not judged.

## 3 more gateways, with no cache to test

As shipped, each asked the model again every time, 3 calls for 3 requests: [output-no-cache.txt](output-no-cache.txt).

- **new-api 1.0.0-rc.53** and **one-api 0.6.10:** we found no answer cache in them.
- **Portkey gateway 1.15.2:** the open-source gateway ships with its cache off, and we found no page on how to switch it on. We changed its conf.json by hand to look. It then gave the half again, marked "length", 3 of 3, and its streams failed. That is no documented way to run it, so it counts for nothing here.

## What this can't show

- How often a real model stops at its limit. The stand-in does it on purpose.
- That another version, another setting or a cache that matches similar questions does the same. We tested exact matches on the versions above.
- That any of the 3 is unsafe to use, or better than another.
- What a provider bills for a call that was closed.

## Run it yourself

Each folder has a config with the cache on and a run.txt with the commands: [litellm](litellm/run.txt), [bifrost](bifrost/run.txt), [tensorzero](tensorzero/run.txt). They use this repo's stand-in, call no model and cost $0. They repeat the cut-off answer only. The scripts of the sealed runs are not here. To try a gateway of your own, see [behind a gateway with a cache](../docs/six-bad-moments.md#behind-a-gateway-with-a-cache).

| File | What it is |
|---|---|
| `output-sealed-runs.txt` | The runs the table counts, cut from the raw logs by a script |
| `output-short-run.txt` | What the commands of run.txt gave us. Bifrost used its built-in store here, and Redis in the sealed runs |
| `litellm/output-two-keys.txt` | The same question on 2 API keys |
| [what-counts.txt](what-counts.txt) | The rules, as sealed |
| [leak-check.txt](leak-check.txt) | How we searched these files for private data |

In the sealed runs LiteLLM and Bifrost spoke Gemini's format to the stand-in, and TensorZero OpenAI's. In the short runs all 3 spoke OpenAI's.
