#!/usr/bin/env bash
# A stand-in for measure.sh that calls no model and spends nothing. It prints the one line decide.py reads, with
# fixed numbers, so you can watch decide.py keep and undo changes on your own repo before a real night.
#
# From your repo's folder, on a branch of its own, because decide.py commits a kept change on the branch you are on.
# Use a judge folder of its own too, never the night's: its settings and runs would carry into the night.
#   git switch -c judge-trial
#   mkdir ../judge-trial && cp <this course's repo>/scripts/decide.py ../judge-trial/
#   cp <this course's repo>/examples/fake-measure.sh ../judge-trial/measure.sh
# Write ../judge-trial/judge.json with your repo's settings, run_usd 0 because these runs cost nothing, and
# night_starts equal to last_start, because by default no run starts from 06:15 to 19:00:
#   {"repo": "<full path of your repo>", "may_change": "<the folder the agent may change>/", "but_not": [],
#    "check": "<your test command>", "run_usd": 0, "night_starts": "06:15"}
# Then record 3 old runs that a change must beat:
#   for run in 1 2 3; do P99=138.84 ../judge-trial/measure.sh >> ../judge-trial/old.jsonl; done
# Make a small change in the folder the agent may change, and:
#   P99=150 python3 ../judge-trial/decide.py "a change that is no faster"  UNDONE
# Make another change, and:
#   python3 ../judge-trial/decide.py "a change that should stay"           KEPT, at p99 100 s
# A KEPT ends the folder's tries: decide.py judges the next change only in a new folder, against runs of the kept code.
# WORDS, CODE, COST, FAILURES, QUALITY and USD set the other numbers the same way.
# When you are done: git switch - && git branch -D judge-trial
echo "{\"p99\": ${P99:-100}, \"cost\": ${COST:-0.029142}, \"failures\": ${FAILURES:-5}, \"words\": ${WORDS:-520}," \
  "\"code\": ${CODE:-0.3897}, \"quality\": ${QUALITY:-0.85}, \"usd\": ${USD:-0}, \"commit\": \"$(git rev-parse HEAD)\"}"
