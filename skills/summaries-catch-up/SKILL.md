---
name: summaries-catch-up
description: Write the client summaries that are due, for changes and for runs with none, by dispatching the summariser agent for each. Runs only from its daily scheduled task or when the owner types /summaries-catch-up.
---

Get a summary page for each change and run that needs one. The `summariser` agent reads, writes, publishes and records each page: never write one yourself.

## Check the usage

Read `get_usage`. At 90% or more of the weekly all-models limit, dispatch nothing, say so and stop: the next day's run picks up what is due.

## List what is due

```bash
/usr/bin/python3 -I ~/.claude/scripts/summary.py due
```

It prints `changes` and `runs`, each a list of keys, newest first and at most 20 in all. Take the lists as they are: add and drop nothing. If the command fails, give its `reason` and stop. If both lists are empty, say that nothing is due and stop.

## Dispatch

Dispatch one `summariser` per key, changes first, then runs, each list in its order, with at most five at once: start the next when one comes back. The prompt is these lines, the key copied exactly, with `kind: change` for a key of `changes` and `kind: run` for a key of `runs`:

```
kind: <change or run>
key: <the key, as JSON>
record: yes
```

Don't dispatch a failed one again: it stays due, so the next day's run takes it.

## Finish

Report one line per key: the spec's path or the run's branch, with its link or its `Failed:` line.
