# Replay benchmark

The replay benchmark re-runs a past final review at the commit it reviewed, under another model and effort, in a private clone with a dollar cap, and has a blind judge score each replay against the original's valid findings. Every command is `/usr/bin/python3 -I ~/.claude/scripts/replay.py <subcommand>`, writing only under `~/.claude/workflow-replay`; `run` and `probe` refuse on Windows.

- **Before a batch:**
  - Run one only when the owner asks.
  - Read `get_usage` first: with the all-models week projected at 100% or more, or at 90% used, ask the owner before launching, as for a Full run.
  - State the batch's budget in dollars, judging included, and get the owner's yes to that figure. Each invocation counts only its own spend and prints it as `spent`, a launch with no readable cost counting as its whole cap, so its `--budget` is what is left of the figure after earlier invocations' `spent`, and `run`'s also holds back each case's judge cap (default $2). `run` stops before a launch its budget can't cover.
- **Probe:** `run` refuses until `probe` has passed. A `probe` is a real launch (under $1) and needs the owner's yes each time. Report its checks and reason as printed; if one is false, change nothing and tell the owner.
- **Picking cases:** from `cases`, half whose `original.model` is `fable` and half `opus`; none with `url` or `outside` set. Prefer a `reference` of 2 or more and `commit_source: "prompt"`.
- **Reference:**
  - `prepare` writes the case's `reference.json` from the original review's valid Critical and Important findings.
  - Then show the owner the run's `later_fixes` from `/usr/bin/python3 -I ~/.claude/scripts/workflow-report.py --json` (the run whose `key` is the case).
  - Add to `reference.json`'s `items`, as `later_fix` items, only the ones the owner confirms, each `{"id": "R<n>", "source": "later_fix", "severity", "category", "summary", "sha"}`, before any replay of that case runs.
- **Order:** `prepare` each case, `run` with both variants (`--variants opus:high,fable:high`, say), `judge` each case, then `report`.
- **Reading it:**
  - The headline is `severe` over `items` per variant: reference items caught at Critical or Important, since only those enter a fix round.
  - `by_original` splits the totals by the original review's model, showing how much the `review` items favour that model.
  - One replay per variant is one sample: repeat a variant on a few cases before reading a small gap.
  - An `incomplete` or `invalid` replay, or a verdict that isn't `ok`, is run again, not read.
- **Never:** copy a report, the reference or `results.jsonl` into a repo, or into anything exported; they hold the owner's code and findings.
