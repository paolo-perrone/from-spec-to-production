# Prompts

The requests we sent the coding agent in the course, word for word, so you can send them to your own.
Each one names the issue it comes from. The ones with your names in angle brackets are for your own repo.

- [plan-the-gateway.md](plan-the-gateway.md): Part 1, the one sentence that let the agent decide everything, the `/plan` request on the spec, and our one comment on its plan.
- [build-the-endpoints.md](build-the-endpoints.md): Part 2, the request that built the 3 endpoints, and the message that fixed the one rule the tests missed.
- [find-what-the-check-misses.md](find-what-the-check-misses.md): Part 2, the agent breaks one rule at a time and reports what the check missed.
- [write-the-missing-tests.md](write-the-missing-tests.md): Part 2, the agent writes a test for each break the check missed.
- [your-own-repo.md](your-own-repo.md): Part 2, the same sweep for your repo, with your names in the angle brackets.
- [run-3-agents-in-parallel.md](run-3-agents-in-parallel.md): Part 3, the 3 requests we sent at once, one agent each for the routing, the cache and the eval runner, and the 8 steps to run them yourself.
- [split-one-job-between-2-agents.md](split-one-job-between-2-agents.md): Part 3, the same split for your repo, 2 agents, with your names in the angle brackets.
- [build-a-gateway-with-4-agents.md](build-a-gateway-with-4-agents.md): Part 4, the settings, the Gemini calls and the benchmark, one agent each at once, then the container and the deploy.
- [find-the-guesses-in-your-spec.md](find-the-guesses-in-your-spec.md): Part 4, the request that lists each line of your spec that something outside your code decides, with your names in the angle brackets. We have not sent this one.
- [ask-about-the-live-gateway.md](ask-about-the-live-gateway.md): Part 4, the 3 requests we sent once the gateway was live: record the baseline, count what the screening found, plan the health check's new path.
- [record-a-baseline-on-your-own-service.md](record-a-baseline-on-your-own-service.md): Part 4, the same baseline on your own service, through the benchmark's adapter, with your names in the angle brackets.
- [night-goal.txt](night-goal.txt): Part 5, the goal for the agent's night, as we typed it on Dec 16, word for word but for one sentence changed since, on how to describe a change, with your full paths in the angle brackets.
  It names `p99_ms_uncached`, and `decide.py` reads the p99 of every answer: the same number, because no benchmark prompt repeats.
  Fill in a copy outside the repo: `decide.py` makes no try while a file outside `gateway/` is changed. Before you send it, add 3 things it leaves out. A place for the notes it asks for, such as `<full path of your night folder>/notes.md`, in both lines that ask for them, because `decide.py` makes no try while a new file sits outside `gateway/`. `gateway/__init__.py` beside the 2 files it may not change, because `decide.py` refuses it too. And what it must never do: "Never push, deploy, delete anything outside the repo, or read a key or a credentials file."
- [allowed-commands.md](allowed-commands.md): Part 5's first stand-in, the one command the night's goal needs allowed outside the sandbox, and the 4 things the agent must never do.
- [one-hour-goal.txt](one-hour-goal.txt): Part 5's last step, one daytime hour on a number of yours, with your names in the angle brackets. We did not send this one: it is the night's goal with those 3 things in, a stop after 60 minutes, and the change left on a branch. Fill in a copy outside the repo, as with the night's goal. Before you send it, `git switch -c hour`, because `decide.py` commits a kept change on the branch you are on. Pick a check whose 3 runs fit the hour, and in the `judge.json` beside your copy of `decide.py` set `night_starts` to `"06:15"`, the same time as `last_start`, so it runs by day. `decide.py` keeps a lower `p99`, so for a number you want higher, have your `measure.sh` print its negative as `p99`. Save 10 real results before you start, to read beside 10 new ones after (`python -m measure.side_by_side` does it for this gateway).
- The requests of our 2 scheduled shifts, and the checker's, sit beside their records: [the file each of our 2 shifts followed](../shift/shift.txt), [the later one](../shift/second/shift.txt)
  with its own [ticket](../shift/second/tickets/), [the earlier one's 2 tickets](../shift/tickets/), [the health check's ticket](../builder-test/ticket.txt), and
  [the checker's 3 reads in the app](../checker-test/reads/in-the-app.txt). For your repo, start from [starter/shift.txt](../starter/shift.txt).
- [debug-one-request.txt](debug-one-request.txt): Part 7, the 9-line prompt with blanks: it asks an agent why one request failed, from a folder with its logs and code. Fill the angle brackets of lines 1 and 2.
  Each cause comes back marked PROVED or GUESS. [What we sent](../field-test/agent-debug/prompt-marked.txt) has our names in, and its line 2 says "from 3 runs of the same benchmark" where yours names hours and days. We haven't run it with yours. If your code can do more than call a model, say in line 4 what the agent must leave alone.
  For another failure, such as an answer that came back cut off, say so in lines 1 and 3: [ours for that](../field-test/agent-debug/prompt-cut.txt).
- [why-did-it-fail.txt](why-did-it-fail.txt): Part 7, the 8 lines for a log with no code beside it. They ask why each failed request in it failed, with each reason marked PROVED or GUESS. Name your log file in a line above them.

The goal of our first hour, on Dec 11, is not here: the record we hold of it leaves out its middle lines, and this folder holds only words we sent. The issue quotes the parts it uses: 10 benchmark runs, 5 of the old code and 5 of the new, and a stop after 60 minutes.
