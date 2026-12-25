# Replay benchmark

The replay benchmark re-runs a past final review at the commit it reviewed, under another model and effort, in a private clone with a dollar cap, and has a blind judge score each replay against the original's valid findings. Every command is `/usr/bin/python3 -I ~/.claude/scripts/replay.py <subcommand>`, writing only under `~/.claude/workflow-replay`; `run` and `probe` refuse on Windows.

- **Before a batch:**
  - Run one only when the owner asks.
  - Read `get_usage` first: with the all-models week projected at 100% or more, or at 90% used, ask the owner before launching, as for a Full run.
  - State the batch's budget in dollars, judging included, and get the owner's yes to that figure. Each invocation counts only its own spend and prints it as `spent`, a launch with no readable cost counting as its whole cap, so its `--budget` is what is left of the figure after earlier invocations' `spent`, and `run`'s also holds back each case's judge cap (default $2). `run` stops before a launch its budget can't cover.
- **Model versions:** `run`, `probe` and `judge` need `--models`, the exact model ID each family must run on (`opus=<id>,fable=<id>`; `probe` and `judge` need `opus`). The launch is pinned to these IDs, so an old `claude` on the PATH runs them too. Give them without a `[1m]` suffix, which `--models` refuses and `model_usage` may carry for the same ID. Take the IDs from the owner's question, never from what a launch reports. A replay whose reviewer ran on any other ID is `invalid`, so is a verdict whose `model_usage` names another Opus or none, and a probe fails its `model` check; then stop and pass a newer command through `--claude`.
- **Probe:** `run` refuses until `probe` has passed. A `probe` is a real launch (under $1) and needs the owner's yes each time. Report its checks and reason as printed; if one is false, change nothing and tell the owner. It exercises the opus pin only, so make the first `run` on another family a single case and variant.
- **Picking cases:** from `cases`, half whose `original.model` is `fable` and half `opus`; none with `url` or `outside` set. Prefer a `reference` of 2 or more and `commit_source: "prompt"`.
- **Reference:**
  - `prepare` writes the case's `reference.json` from the original review's valid Critical and Important findings.
  - Then show the owner the run's `later_fixes` from `/usr/bin/python3 -I ~/.claude/scripts/workflow-report.py --json` (the run whose `key` is the case).
  - Add to `reference.json`'s `items`, as `later_fix` items, only the ones the owner confirms, each `{"id": "R<n>", "source": "later_fix", "severity", "category", "summary", "sha"}`, before any replay of that case runs.
- **Order:** `prepare` each case, `run` with both variants (`--variants opus:high,fable:high`, say) and `--models`, `judge` each case with `--models`, then `report`.
- **Reading it:**
  - The headline is `severe` over `items` per variant: reference items caught at Critical or Important, since only those enter a fix round.
  - `models` lists the IDs of the variant's family each replay's launch used and, per variant, those of its `ok` replays: more than one ID there means its totals mix versions, unless the launcher runs on that family too. An empty list means the launch reported no model of that family (a timeout reports none at all): see the `status` and `reason` of its `results.jsonl` line.
  - `by_original` splits the totals by the original review's model, showing how much the `review` items favour that model.
  - One replay per variant is one sample: repeat a variant on a few cases before reading a small gap.
  - A call that names a denied path makes a replay `invalid` once it ran, even when the sandbox blocked that part; one Claude Code refused to run read nothing and doesn't count.
  - An `incomplete` or `invalid` replay, or a verdict that isn't `ok`, is run again, not read.
- **Never:** copy a report, the reference or `results.jsonl` into a repo, or into anything exported; they hold the owner's code and findings.
