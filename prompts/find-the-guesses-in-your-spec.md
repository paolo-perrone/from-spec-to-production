# Find the guesses in your spec

Part 4, "How to Build an LLM Gateway With Google Antigravity". A guess is a line of your spec that something outside your code decides: the
model, the cloud platform or the questions people send. No test can hold one, so find them before you build on them. This request is
not in the issue, and we have not sent it to an agent ourselves: read its table against your spec, and look for the lines it left out.
Put your own names in the angle brackets.

```text
Read <your spec> line by line. Our tests check our code against this spec. Nothing checks the spec, and some of its lines are guesses: something outside our code decides whether they hold, such as the model, the cloud platform or the questions people send.

List every guess in one table, a row each, the most expensive to get wrong first:
1. the line, quoted, with its section
2. what outside our code decides it
3. what a user would meet if it is wrong
4. what our tests say about it today, with the test's name, or "nothing"
5. the cheapest check: one command, one request or one count from our logs, and what it costs

Leave out a line our code alone decides. Count every number (a limit, a timeout, a threshold, a price), every path or port the platform serves, and every claim about how a model answers. When you are not sure who decides a line, put it in the table and say so.

Change no file, send no request to a paid service, and stop after the table.
```

Then check the first 3 rows on real traffic before you tune anything. [docs/part-4-guesses.md](../docs/part-4-guesses.md) is the same table for
our own spec: the 4 guesses we checked, and the ones we still haven't.
