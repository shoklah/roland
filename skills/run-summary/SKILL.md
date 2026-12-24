---
name: run-summary
description: Publish a short, visual summary of a whole Small or Full run as a private artifact, written by the summariser agent across every session of the run's chain. Runs only when the owner types /run-summary.
argument-hint: "[ledger path or branch]"
---

Get one run's summary page from the `summariser` agent. It reads the run, writes the page and publishes it: never write the page yourself, and don't read the run for it.

Run, if given: $ARGUMENTS

With no argument, take the run linked to the current session: the run whose chain this session is part of, found by its ledger, else its branch, whether this session planned it, implemented it or took over by handoff.

## Find its record

Take the run's project and branch, from its ledger when you have one (an archived ledger's file name holds the branch, with `/` as `-`). The project is the main checkout's folder, the first line of `git worktree list`. Then run:

```bash
/usr/bin/python3 -I ~/.claude/scripts/summary.py records --kind run --key '{"project": "<project>", "branch": "<branch>"}'
```

It lists the branch's records, oldest first. One whose `path` is `small` or `full` is a run; one whose `path` is `plan` is the planning record, not a run. If the command fails, give its `reason` and stop: that is not an empty list.

- **The ledger is known:** the run's record is the last run whose `archive` is that ledger, matched by file name. A live ledger (`progress.md`) is archived under another name, so match it by its `Started:` line, which the archived copy keeps. With no match, the run has no record, even when the branch has other runs.
- **Take the newest run** only when nothing but a branch is known.

Some records carry a worktree's folder as `project`. When the main checkout gives no record for the run, run the command again with the folder the run worked in: the branch's worktree or the one its ledger names, then each other folder `git worktree list` shows. Only then does the run have no record.

## Dispatch

Dispatch `summariser` with these lines as the prompt. The key is the record's own `date`, `project` and `branch`, copied exactly:

```
kind: run
key: {"date": "<date>", "project": "<project>", "branch": "<branch>"}
record: yes
```

With no run record (the run is still going, or was only planned), the key is the ledger's absolute path, else the branch name, and nothing is recorded:

```
kind: run
key: <ledger path or branch>
record: no
```

## Finish

When it comes back, relay the link. If its last line starts with `Failed:`, relay that line instead.
