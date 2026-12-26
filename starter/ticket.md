Job: one line, the one thing to change.

Spec line: SPEC.md section _, rule _: "copy its words here". With no SPEC.md, write the rule yourself, in one sentence.

What users lose, with the path of the file that shows it: _ of _ requests ..., counted in path/to/the-file. The path is as
seen from the agent's own folder, and the file is in there. With no request log, write who saw it, when, and how to see it again.

Done command: one command, such as `scripts/verify.sh tests/test_the_new_rule.py`

Before an agent gets this ticket, a person writes the test, then runs the done command on today's code. It has to fail on the
test's own assertion: a test nobody has written fails too, and shows nothing.
