---
name: run-summary
description: Publish a short, visual summary of a whole Small or Full run as a private artifact, across every session of its chain, covering where it stands, what was done, open issues and next steps. Runs only when the owner types /run-summary or says yes to its offer.
argument-hint: "[ledger path or branch]"
---

Write a synthetic summary of one run, across every session of its chain, and publish it as a private artifact. Don't add a file to the project.

Run, if given: $ARGUMENTS

With no argument, take the run linked to the current session: the run whose chain this session is part of, found by its ledger, else its branch, whether this session planned it, implemented it or took over by handoff.

## Check before writing

Read the run itself rather than trusting memory. When this means reading several sessions or ledgers, give this list to `sweeper` instead of reading it yourself, and write the page from its conclusion.

- The run record in `~/.claude/workflow-log.jsonl`, when one is written: filter the log to the records whose `project` and `branch` match and print only their `path`, `archive`, `plan`, `spec`, `branch` and `headline`, never the whole log. The run record is the one whose `path` is `small` or `full` and whose `archive` names this run's ledger; a `path` of `plan` is the planning record, not the result. With no run record yet (the run is still going, or this was a planning session), summarise from the ledger, branch and PR, and say the run is not finished.
- The ledger, else its archived copy once it is gone, and the plan's task headings against the ledger, reading a task's body only while it is open.
- The branch's git log, and its PR: `gh pr list --head <branch> --state all`.
- Anything still running, such as linked sessions or background agents. Their reports are claims, so check the result where you can.

## What the page contains

1. **Where it stands:** the PR, open or merged, and anything still running or not done.
2. **What was done:** grouped by outcome, not by session or in time order.
3. **Open issues and not verified:** real issues still open, and what remains unconfirmed. Leave this out when there are none.
4. **Next steps:** at most five, in order, each saying who acts.
5. **Resume here:** a block the reader can paste into a new session to carry on, in a code block with a Copy button. Keep it under about 200 words, and write it so a session with none of this context can act on it:
   - The files to read first, as absolute paths.
   - The current state, with the time it was checked.
   - The next action, and what not to do, such as decisions not to reopen or anything that needs the owner present.
   - The names of any branches, repos or linked sessions involved.

## Rules

- Write for a client, not an engineer: plain words, what changed for the person who uses the work and why it matters, technical terms explained or left out. Keep it short enough to read in about two minutes.
- No section per session, and no process detail (review findings, rulings, agents, rounds, models): the dashboard covers how the work went.
- Show the work, choosing per item:
  - a screenshot when it shows on a screen you can open (the app's running page in the browser pane, a published artifact, a kit's screens), embedded in the artifact;
  - a mockup when the screen can't be opened, marked as a mockup;
  - a diagram for a flow, a structure or a before and after.
- When nothing shows on a screen, such as a rules change, the page still carries at least one diagram of what changed.
- Read the artifacts `guide` topics on pages, design and diagrams before publishing.
- Every claim must come from a record, a ledger, git or a PR. Don't guess, and don't turn a plan into a result.

## Finish

Publish the page as a private artifact and give the link. If publishing isn't possible, put the summary in your reply and say why.
