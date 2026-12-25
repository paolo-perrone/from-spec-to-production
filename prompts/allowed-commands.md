# Allowed commands

Part 5's first stand-in: the list that answers the agent's questions while nobody is at the screen. Antigravity runs
the agent's commands in a sandbox, and a command that has to run outside it waits for a person to click unless you
allowed it before. So write the list by day, and keep it short.

## The night's list: one command

The night's goal ([night-goal.txt](night-goal.txt)) asks for one command outside the sandbox, the judge, because it
needs git and the network:

```
<full path of your repo>/.venv/bin/python <full path of your night folder>/decide.py "what you changed and why"
```

As an entry in the app's list, with your 2 paths and a `\` before each `.` in them:

```
command(regex:^<full path of your repo>/\.venv/bin/python <full path of the folder that holds your repo>/(day|night)/decide\.py "[^"`$\;&|<>]+"$)
```

`(day|night)` lets one entry serve the day's rehearsal and the night, so the rehearsal tests the entry the night
needs. Remove the entry when the night is over, because until then the app runs either folder's `decide.py` with
nobody clicking, and the `day` one has no hash to check it against. The part in quotes is the agent's description of its change: any words, and none of the characters that would
let it run a second command.

Allow that command and nothing else outside the sandbox: the goal tells the agent to run no git command and no
benchmark of its own. That one command still runs the code the agent wrote, the tests and the gateway, with your
network, your sign-in and your home folder, so give the night a Google Cloud project or key used for nothing else.
We had allowed ours before the test run on the morning of Dec 16, so when its first command failed in the sandbox
after 62 seconds, the agent asked to run it outside and went on 8 seconds later, with nobody clicking. The entry
above is ours with our paths and that night's longer judge's options taken out and `(day|night)` put in; your day's
rehearsal is its test.

## The one-hour goal's entry

[one-hour-goal.txt](one-hour-goal.txt) runs your own Python and a judge folder you name, so the night's entry does not
match it. Its entry, with your 2 paths and a `\` before each `.` in them:

```
command(regex:^<full path of your python> <full path of your judge's folder>/decide\.py "[^"`$\;&|<>]+"$)
```

It has the night entry's shape. We have not tried it in the app.

## How the app keeps the list

Antigravity keeps the commands you allowed with the project, each as a pattern over the whole command line. On our
Mac that is the file `~/.gemini/config/projects/<the project's id>.json`, under `permissionGrants`, in the list
`allow` (read on 2026-12-21). The project of our first hour, on Dec 11, held 2, the gateway's start and the
benchmark run, which that hour's agent ran outside the sandbox itself:

```
command(regex:^FAST_MODEL=gemini-4-hydrogen .* \.venv/bin/uvicorn --factory gateway\.main:make_app --host 127\.0\.0\.1 --port 8095$)
command(regex:^\.venv/bin/python -m gateway\.bench --url http://127\.0\.0\.1:8095 .*$)
```

## What it must never do

None of these goes on the list, and each goes in the goal ([README.md](README.md) says where):

1. Push to main.
2. Deploy.
3. Delete anything outside the repo.
4. Read an API key or a credentials file.

Those 4 reach past the agent's own copy of the code.

## Check the list by day

The rehearsal in "Give it a night" of [docs/overnight.md](../docs/overnight.md#give-it-a-night) passes only when the `decide.py` command runs outside the
sandbox with nobody clicking. If the app stops and asks, the list is missing that command.
