---
name: change-summary
description: Publish a short, visual summary of a whole change, every run of one spec, as a private artifact, written by the summariser agent. Runs only when the owner types /change-summary.
argument-hint: "[spec path]"
---

Get one change's summary page from the `summariser` agent. It reads every run of the spec, writes the page and publishes it: never write the page yourself, and don't read the change for it.

Spec, if given: $ARGUMENTS

With no argument, take the change linked to the current session: the spec its run carries or its planning session wrote.

## Find its records

The key is the change's `spec`: its `project`, the main checkout's folder (the first line of `git worktree list`, never a worktree's), and its `path`, relative to that folder. Run:

```bash
/usr/bin/python3 -I ~/.claude/scripts/summary.py records --kind change --key '{"spec": {"project": "<project>", "path": "<path>"}}'
```

It lists every record of the spec. Which of them are runs, and what to do when the command fails, is as in **Find its record** of `~/.claude/skills/run-summary/SKILL.md`.

## Dispatch

Dispatch `summariser` with these lines as the prompt, the key the same as above:

```
kind: change
key: {"spec": {"project": "<project>", "path": "<path>"}}
record: yes
```

When the spec has no run record, keep the key and write `record: no` instead, so nothing is recorded.

## Finish

When it comes back, relay the link, or its `Failed:` line, as in **Finish** of that skill.
