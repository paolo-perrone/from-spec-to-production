# How 3 agents built streaming

On 2026-12-26, 3 agents made the gateway send its answers piece by piece, one file each, from a ticket each.

| File | What it is |
|---|---|
| [tickets/](tickets/) | The 3 tickets: the endpoint, the call to Gemini, the benchmark |
| [endpoint-plan.txt](endpoint-plan.txt) | The plan the endpoint's agent wrote before it changed anything, 58 lines. It is the agent's own text. We took our folder out of 2 links and changed nothing else |
| [start.txt](start.txt) | How the 3 were started, and what a person did after |
| [make_folders.sh](make_folders.sh), [run_together.py](run_together.py) | The script that makes a folder for each agent, and the check of the 3 files together, for $0 |

## What the plan leaves out

**A caller who leaves before the first words is nowhere in its 58 lines.** The code came out the same way: such a request leaves no log line and no cost. All 139 tests pass, and [the fault is still there](../docs/six-bad-moments.md#moment-5-the-caller-who-leaves).

To be fair to the agent, [its ticket](tickets/1-endpoint.txt) had told it to leave out half of this: "Not decided, so build nothing for it: a caller who hangs up in the middle of an answer. Say in your reply what your code does then." It said nothing of a caller who leaves before the first words.
Neither did the plan. The other 2 tickets don't mention a caller who leaves at all, and the spec the agents had was silent on it too.

So before you say go to a plan, look for each bad moment in it by name.
