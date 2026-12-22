---
name: session-summary
description: Publish a short summary of this session as a private artifact, covering what was done, issues and solutions, findings, and next steps. Runs only when the owner types /session-summary or says yes to its offer.
argument-hint: "[optional focus or audience]"
---

Write a synthetic summary of what has been done in this session, and publish it as a private artifact. Don't add a file to the project.

Focus or audience, if given: $ARGUMENTS

## Check before writing

Cover the whole session, including any summary of earlier parts. Then check what can be checked with a quick read, rather than trusting memory:

- Files, commits, branches, PRs and test results.
- Anything still running, such as linked sessions or background agents. Their reports are claims, so check the result where you can.

## What the page contains

1. **Where it stands:** two or three sentences on what is now true, including anything still running or not done.
2. **What was done:** grouped by outcome, not in time order.
3. **Issues and solutions:** for each real issue, the cause, the solution, and its status: fixed, worked around or open.
4. **Findings:** what was learned that outlasts this session, each with its evidence and how far to trust it.
5. **Not verified:** what remains unconfirmed. Leave this out only if nothing does.
6. **Roadmap:** at most five next steps in order, each saying who acts and what it depends on.
7. **Handoff:** a "Resume here" block the reader can paste into a new session to carry on, in a code block with a Copy button. Keep it under about 200 words, and write it so a session with none of this context can act on it:
   - The files to read first, as absolute paths.
   - The current state, with the time it was checked.
   - The next action, and what not to do, such as decisions not to reopen or anything that needs the owner present.
   - The names of any branches, repos or linked sessions involved.

## Rules

- Keep it short enough to read in about two minutes. Leave out tool calls, small steps and anything the reader doesn't need to decide or act.
- Every claim must come from something that happened in the session. Don't guess, and don't turn a plan into a result.
- Keep the design plain and easy to scan.

## Finish

Publish the page and give the link. If publishing isn't possible, put the summary in your reply and say why.
