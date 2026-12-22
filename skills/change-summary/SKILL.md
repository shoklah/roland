---
name: change-summary
description: Publish a short, visual summary of a whole change, every run of one spec, as a private artifact, covering where it stands, what the design decided, what was done, open issues and next steps. Runs only when the owner types /change-summary or says yes to its offer.
argument-hint: "[spec path]"
---

Write a synthetic summary of one change, across every run of its spec, and publish it as a private artifact. Don't add a file to the project.

Spec, if given: $ARGUMENTS

With no argument, take the change linked to the current session: the spec its run carries or its planning session wrote.

## Check before writing

Read the change itself rather than trusting memory. When the change has several runs, give this list to `sweeper` instead of reading it yourself, and write the page from its conclusion.

- The spec, and the plan's task headings against the ledgers, to see any task left to run.
- The change is every record in `~/.claude/workflow-log.jsonl` whose `spec` names that spec, not only the last: the plan record and each run record. Filter the log to them, in the spec's `project`, and print only their `path`, `archive`, `plan`, `branch`, `headline` and each finding's `went`, never the whole log. The record whose `path` is `plan` is the planning record; each other is a run.
- Their follow-ups: each finding's `went` destination, whether an issue, a session or a later run.
- For each run (not the planning record), what `/run-summary` reads for one run: its ledger, else its archived copy, and its branch's git log. Read the PRs with one `gh pr list --head <branch> --state all` per branch, or one `gh pr list --state all` filtered to the runs' branches when there are several.
- A run of the spec with no run record yet (still going): summarise it from its ledger, branch and PR, and say it is not finished, so the change is not called done while it runs.

## Write the page

Read `~/.claude/skills/run-summary/SKILL.md` and follow its **What the page contains**, **Rules** and **Finish** over the whole change, with these differences:

- **Where it stands** names every PR of the change, and right after it comes a line or two on what the design decided, read from the spec.
- **What was done** is grouped by outcome, not by run either, and there is no section per run.
- A claim may also come from the spec.
