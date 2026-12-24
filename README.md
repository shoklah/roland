<h1><img src="brand/header.svg" alt="roland" width="880"></h1>

An agentic workflow for Claude Code. It sets how a task is routed, which model does each role, how work is reviewed and when a run stops for the owner, meaning you. This repo holds the parts that enforce it: hooks, custom agents, a `CLAUDE.md` section and three scripts. It also has an installer that puts them into `~/.claude`.

It's a template. Read it, change the models, thresholds and wording to fit your setup, then install it one step at a time.

> **Not yet confirmed live.** The parts are built and tested, but a few behaviours can only be checked on a real installation. See [Not yet confirmed live](#not-yet-confirmed-live).

## Goals

- **Reliable, clean, coherent code** comes first. Tokens matter only when usage limits would change which model does the work.
- **A known path for every task,** named at the start so the owner can correct it.
- **Fable where it best protects the code,** decided by a fixed rule, not by the point in the week.
- **Each role on a chosen model and effort,** pinned by configuration wherever configuration can do it.
- **No real defect carried forward silently.**
- **Upstream skills stay unedited,** so they can still be updated. `CLAUDE.md` outranks skills, so it redirects them instead.

## The workflow

### Choosing a path

<img src="brand/diagrams/choosing-a-path.svg" alt="A new task that touches a risk area takes the Full path; otherwise a typo, docs or comment change takes Direct, a clear request of about 1 to 3 files takes Small and anything else takes Full, and a task that grows past its path steps up from Direct to Small or from Small to Full.">

At the start of every task Claude reads `get_usage` for the Fable stage and the all-model %. A risk area is auth and permissions, payments, data migrations or deletions, production infrastructure, concurrency, or a change that renames, removes or changes the meaning of something exported; an additive key or field is not one. Direct is the edit plus the automated checks; Small is TDD in the session, then `simplify`, the automated checks and one fresh `final-reviewer`.

The first message of every task names the path and why, the Fable stage, and the recommended model, and states `Goal: <name>` on its own line: a goal `workflow-report.py --goals` lists when the request continues one, else a new one-slug name (such as `ui-slice`), or `Goal: none`. If a task grows past its path, Claude stops, says so, and steps up. A session holds one change at most: a new change, a new design or spec, starts in a fresh session through `start_session`, and every `start_session` brief, a handoff's included, carries a `Goal:` line, the same goal when the task serves that goal's outcome.

### The Full path

<img src="brand/diagrams/the-full-path.svg" alt="Design and plan, the owner approving the design, plan simplify, plan review and the owner approving the plan lead to a new implementation session; for each task an implementer, the automated checks, a task review and at most 3 fix rounds run, then simplify over the whole branch and a final review lead to the owner choosing merge, PR or keep, and the run stops to ask the owner when checks keep failing or a real Critical or Important finding stays open.">

The dispatch hook refuses a final review until `simplify` has run since the previous launched final review, so step 8 can't be skipped. A `general-purpose` final review is matched by its description.

A plan can mark consecutive tasks `**Wave:** A`, at most 3 to a wave, when they change no same part of a file, use nothing a sibling adds and have tests independent of their siblings; `plan-reviewer` checks each wave. The session then runs the wave's tasks at the same time: `scripts/wave.py start` gives each task its own worktree and branch from the wave's base, and every per-task step, from the implementer to the task review and its fix rounds, runs as before in that worktree. When all are complete, `wave.py merge` merges the task branches in plan order, the session folds the implementers' `Conventions:` lines into `## Code conventions`, and `wave.py finish` removes the worktrees. One `task-reviewer` then checks the wave's whole diff for what the single-task reviews couldn't see, such as duplicate helpers or diverging patterns, as the wave check, and its findings get a task's fix rounds.

### Fix rounds

<img src="brand/diagrams/a-finding.svg" alt="A Minor finding goes to the ledger only; a Critical or Important one goes to fix rounds 1 and 2, then, still open or back unchanged, to round 3 with a fresh implementer one tier up, and ends done when fixed, as a stop to ask the owner when it is a real defect, or as a written ruling when the reviewer may be wrong.">

Tiers go `implementer-copy` → `implementer` → `implementer-escalated`. In Fable stages 2, 3 and Out an Opus implementer stays on a fresh `implementer`. Loops run only on mechanical signals, such as failing tests, and always under a cap: a reviewer can always find something.

### Test-driven development and the failing-test check

TDD is the default on the Small and Full paths. After each task the session runs `scripts/failing-test-check.py` on the task's new or changed test files, in temporary copies, so the working tree isn't touched:

1. **Control:** the tests run on the task's final code and must pass. If they don't, the result is `couldnt_run`, reported without blocking, so a broken environment never looks like a failing test.
2. **Check:** the same test files run on the code from before the task and must fail. If they pass, the tests don't cover the change, and the result is `failed`, which goes back to the implementer.

This doesn't prove the test was written first. It proves the new tests can catch the change. A task with no new behaviour (refactor, docs, config) is marked `**Failing-test check:** exempt: <reason>` in the plan.

```bash
/usr/bin/python3 -I ~/.claude/scripts/failing-test-check.py --base <task start SHA> [--repo DIR] [--test-file PATH]... [--link node_modules]... [--timeout SECONDS] -- <test command>
```

Results: `passed` exits 0, `failed` and `no_tests` exit 1, `couldnt_run` exits 3.

### Preventing over-engineering

- **The five rules,** for plans, code and fixes, outranking the skills' templates: **Simplest first** (the smallest direct change), **Reuse before writing** (use or extend what exists, never a parallel version), **Match the codebase** (its style and abstractions, no new structure), **No pattern yet** (take the simplest way and suggest any alternative to the owner) and **Decisions live in the project's `CLAUDE.md`** (one line each under `## Code conventions`).
- **Before writing:** on the Full path, `plan-simplifier` checks the plan for excess before plan review: reuse, what doesn't trace to the spec, altitude and test proportion. The planning session cuts what the spec doesn't require, and the owner sees each cut, each declined finding and any spec flags at plan approval.
- **While writing:** `karpathy-guidelines` is in every main session through the startup hook, and in implementers and reviewers through agent frontmatter.
- **After writing:** `simplify` runs once per final review, and on the Small path.
- **At review:** `final-reviewer` also lists what the spec doesn't require. That list goes to the owner, never into fix rounds, and each item is recorded as a finding.
- **The finding bar:** outside risk areas, a "this can break" finding is Critical or Important only with a shown path in this code; inside one, plausibility is enough, and a shown path makes it at least Important, even if it looks rare or benign, judged per finding. A finding naming the existing helper or pattern a change duplicates or departs from is Important, and so is a missing or contradicted `## Code conventions` entry. `fix-checker` reports a fix that closes its finding with a parallel function, a test-only parameter or more change than needed as "fixed, not proportionate", which counts as still open.

### Kits

A kit specializes the workflow for one topic, only on the tasks it fits: it adds design points, guidance for implementers, automated checks and a `kit-reviewer` pass, and never changes the path, the models, the caps or the order of steps. A kit with no `guidance`, `checklist` and `checks` is a design kit, which acts at design time only. A task may carry several kits: each kit's checks run, and one `kit-reviewer` pass reads all their checklists. A project states what every kit that looks at pages needs once, under a `- pages` entry of `## Kits`, which is no kit, and leaves `serve` out for a site the session does not start. Kits come from a separate kits repo and live in `~/.claude/kits/<name>/`; a project names the ones it uses under `## Kits` in its `CLAUDE.md`, and `scripts/kit.py show <name>` finds one by name and `scripts/kit.py list` lists them all. The startup hook puts that list in every session, so on a Small or Full request that fits a kit the project neither names nor declines, the session offers it. The rules are in `claude-md/kits.md`. Each kit's `kit.json` holds:

- `format`, `name`, `version`: the manifest's format, the kit's folder name and its version, which the run record keeps.
- `applies_when`: one sentence naming the tasks the kit fits.
- `design`: the file listing the kit's prerequisites and what the spec and design must settle.
- `guidance`: the file a kit task's implementer reads before writing.
- `checklist`: the file `kit-reviewer` reviews against.
- `checks`: the commands run after a kit task's tests pass.
- `bindings` and `stacks`: further files to read, kept to the tasks carrying their tag or the project's stack.

## Models and effort

| Role | Agent | Model | Effort |
|---|---|---|---|
| Design and plan | main session | Fable | `medium` |
| Plan simplify | `plan-simplifier` | Opus | `high` |
| Plan review | `plan-reviewer` | Fable | `high` |
| Session running implementation | main session | Opus | `medium` |
| Implementer | `implementer` | Opus | `medium` |
| Implementer when the plan holds the code | `implementer-copy` | Sonnet | `medium` |
| Round 3 from Opus | `implementer-escalated` | Fable | `high` |
| Task review | `task-reviewer` | Opus | `high` |
| A kit's own review | `kit-reviewer` | Opus | `high` |
| Re-check of listed findings | `fix-checker` | Sonnet | `medium` |
| Sweeps | `sweeper` | Haiku | `medium` |
| Run and change summaries | `summariser` | Sonnet | `medium` |
| Final review, and the Small path's reviewer | `final-reviewer` | Fable | `high`; `xhigh` in risk areas |
| The four agents `simplify` launches | `simplifier` | Opus | `high` |

### Fable stages

At task start Claude reads `get_usage`, works out the hours gone (`168 - hours_to_reset`) and projects the weekly Fable % to the reset (`% * 168 / hours gone`), counting all 168 hours of the week evenly, weekends included. The stage is read once per task, with no buffer between stages.

| Stage | Trigger | Other main sessions | Design and plan | Plan review | Final review | Advisor |
|---|---|---|---|---|---|---|
| 1 | None of the below | Owner's choice, Fable allowed | Fable at `medium` | Fable | Fable; `xhigh` in risk areas | Off |
| 2 | Projected Fable ≥ 100%, and either 24 hours gone or Fable ≥ 25% | Opus | Opus at `medium` | Opus | Opus; Fable at `xhigh` in risk areas | Off |
| 3 | Fable ≥ 90% | Opus | Opus at `medium` | Opus | Opus at `xhigh` | Off |
| Out | Fable unavailable | Opus | Opus at `medium` | Opus | Opus at `xhigh` | Off |

Claude matches its own session's model and effort to the cell for its path, in both directions, with `set_session_model` and `set_session_effort`. Stage 1 Small path work is the owner's choice and gets no switch, and an override the owner gives in words holds for the task. The session running implementation stays on Opus at `medium` in every stage.

The all-model limit is watched too, on the same pace: at a projected all-model % of 100 or more (once 24 hours are gone or it is at 25% or more) Claude warns and no new Full path run starts without the owner's OK, and at 90% none starts without it either, while Small and Direct work carries on. Nothing drops to Sonnet on its own: Claude may suggest cuts, and the owner decides. A stage 2, 3 or Out override is an explicit `model: opus` at dispatch on `plan-reviewer`, `final-reviewer` and `implementer-escalated`, with `effort: xhigh` on `final-reviewer` in stage 3 and Out, and `final-reviewer` in a risk area in stages 1 and 2 gets `model: fable` with `effort: xhigh`. `plan-simplifier` isn't in the table: it is pinned to Opus at `high` in every stage.

**Several accounts:** an owner who works on more than one Claude account writes `~/.claude/workflow-accounts.json` once, a JSON object mapping each account's organisation uuid (the `CLAUDE_CODE_ORGANIZATION_UUID` a session on that account sees) to one label. It holds personal data, so it stays out of every repo. The report shows each account by its label, and the file gates the handoff to the other account: at a stopping point, when this account's weekly all-models % is at 90 or the projected-100% warning fires and the file names another organisation, Claude offers `Hand off to other account`. On yes it writes the handoff to the ledger, commits, and prints the brief for the owner to paste into a session they open on the other account in the same worktree, at the brief's model and effort; the successor checks its worktree and branch against the brief before anything else. A 5-hour limit is waited out, never handed off.

**The pair measure, ended:** from 2026-11-11 to 2026-11-17 non-risk runs got a second, blind final review on Fable beside the Opus one. Across 15 pairs Fable found 12 Important problems Opus missed and no Critical one, so the owner moved the seat back to Fable. The reporter still reads a pair's second half, since the transcripts that hold pairs stay in the log; the dispatch hook refuses one again, like any second final review.

**The advisor trial, ended:** from 2026-11-08 the Fable advisor was on in stage 1, with implementers consulting it when stuck and each consultation leaving an `Advisor: … | changed:` note. By the checkpoint review on 2026-11-22 it had 48 calls (about 11% of that week's Fable use), all in one week, and only 7 left the note, so its effect couldn't be read; the owner turned it off in every stage. The reporter still reads past advisor calls and notes.

**The plan pairs measure, ended:** from 2026-11-22 each Full design had two plans written from the same spec, one at `medium` and one at `xhigh` by `plan-writer`, and built one. By 2026-12-20 it had 11 pairs, 9 on Opus. An `xhigh` plan cost about twice as much to write, while the runs built from each level spent about the same per task, so the analysis couldn't tell and `medium` stays. The reporter still reads past `plan_pair` records and `plan-writer` dispatches, and the agent stays installed so its pin still checks them.

## How it's enforced

<img src="brand/diagrams/what-is-checked.svg" alt="The configuration the harness checks (thirteen custom agents, the dispatch hook, the startup hook, the context cap hook and the kit offer hook) and the instructions followed but not checked (the CLAUDE.md section) both shape every session and subagent.">

| Piece | File | What it does |
|---|---|---|
| Custom agents | `agents/*.md` | Thirteen agents with model and effort pinned in frontmatter, but `plan-writer`, whose effort each dispatch sets. Each names only the tools it uses in `tools:` and sets `omitClaudeMd: true`, so it starts with no `CLAUDE.md` loaded (Claude Code 2.1.271 or later); the nine that apply project rules, the implementers and the task, final and plan reviewers, `plan-simplifier`, `simplifier` and `plan-writer`, read the project's root `CLAUDE.md` first, and `plan-writer` and `plan-reviewer` read `~/.claude/CLAUDE.md` before it. Implementers can't spawn agents; reviewers can't edit files and never consult the advisor. `sweeper`, on Haiku, is read-only the same way: it takes a lookup of five or more reads off the main session and reports only the conclusion, under 300 words, each fact with where it was read and what it couldn't verify marked, with no count line. Reviewers give each finding a category from their area's list and end with a guarded `Strengths:` section. Task and final reviewers end with a fixed `Findings: critical=N important=N minor=N [unneeded=N] strengths=N` line, `fix-checker` with `Verdicts: fixed=N not_proportionate=N open=N`, `plan-simplifier` with `Findings: cuts=N flags=N strengths=N` and `plan-reviewer` with `Findings: findings=N strengths=N`. |
| Dispatch hook | `hooks/guard-agent-dispatch.py` | PreToolUse on `Agent`. Denies a dispatch with no `model` when the type is missing or `general-purpose`, which would otherwise run silently on the main session's model. Denies a final review, `final-reviewer` or a `general-purpose` one matched by description, until the transcript shows `simplify` since the previous launched final review. Denies a plan review, `plan-reviewer` or a `general-purpose` one matched by description, until the transcript shows a launched plan simplify since the previous launched plan review. A session started by a `Handoff <n>:` brief through `start_session` also reads, for both rules, its predecessors' transcripts in its own project folder, each up to its handoff call, back along the chain; one started from a pasted brief, as after an account handoff, or from another project folder does not. Silent on everything else, never answers `allow`, fails open. |
| Startup hook | `hooks/session-start-superpowers.sh` | On `startup`, `clear` and `compact`, prints `using-superpowers`, `karpathy-guidelines` and the installed kits as `kit.py list` prints them. A missing file or a failing list is noted on stderr; the rest still loads. Combined output stays under the 10,000-character cap. |
| Commit guard | `hooks/guard-main-commit.py` | Optional. Answers `ask` for a commit landing on `main` or `master`, `deny` in bypass mode. |
| Context cap hook | `hooks/remind-context-cap.py` | `Stop`. Holds a turn that would end past the context cap (300K, or 500K on Fable) with no handoff offer made, once per turn end, and tells the session to offer the handoff with a `Hand off` button; from 450K (650K on Fable) it names compaction and a `Compact` button too. After an offer, the next hold waits until context has grown a further 50K; a compaction puts it back to the cap. If the hook fails or can't read the transcript, the turn ends. |
| Kit offer hook | `hooks/remind-kit-offer.py` | `Stop`. Holds each turn's end, once a Small or Full path is named, when an installed kit is neither named nor declined under the project's `## Kits` and the session has neither offered it (`Use it`, `Not now`, `Never here`) nor written a `Kits:` line, and names those kits. One offer or line settles the session; a session started from a plan or a handoff is left alone. If the hook fails or can't read the transcript, the turn ends. |
| `CLAUDE.md` section | `claude-md/agentic-workflow.md` | The rules above in 30 lines, installed between `<!-- agentic-workflow:start -->` and `<!-- agentic-workflow:end -->`. |
| Failing-test check | `scripts/failing-test-check.py` | See above. |
| Wave script | `scripts/wave.py` | `start` makes a worktree per task from the wave's base and keeps the linked folders out of git, `merge` merges the task branches in plan order and stops at the first conflict, `finish` removes the worktrees and branches once all are merged and clean, refusing otherwise. |
| Replay benchmark | `scripts/replay.py` | Re-runs a past final review at the commit it reviewed, under another model and effort, in a private clone with a dollar cap, and scores it blind against the original's valid findings. Rules in `claude-md/replay.md`. |
| Health check | `scripts/workflow-report.py --health` | Report-only. Checks each recorded run against transcripts and git rather than the run record: `simplify` before each final review, named agents, the dispatch hook, the startup guidelines, `Findings:` lines, conventions added, `fix_growth`, sessions that wrote no run record and have been quiet for an hour and, for schema 2 records, each step, count line, finding total, agent pin and required skill, a risk area on the Small path and a wave with no wave check, and for schema 3 plan records a required offer with no entry, and for schema 4 records each step's agent id against the launched dispatches (missing, unknown, mismatched or shared ids), and for schema 5 records each finding's category and validity, each review step's strengths, and their number against its report's count line, and for schema 8 records a missing `headline`, `goal` or, on plan and Full records, `spec` (`record_fact_missing`) or a `goal` that is not one slug (`goal_not_slug`), and, on schema 9 plan records, a complete plan pair (`plan_pair_incomplete`), and for schema 10 records the `implement` steps against the launched implementers, warning on each untied one like other steps, and for schema 12 plan records whose spec is in the kits repo a missing `kit_search` (`kit_search_missing`) or one, other than `not a new kit`, with no `skills-check` load at or before its time (`kit_search_unloaded`). For a run whose stage was read on or after the stages by pace, it flags a main session on Fable where its stage calls for Opus (`stage_model_differs`), and `agent_off_pin` reads the stage the run recorded by its day, and flags a Fable-pinned agent (`plan-reviewer`, `final-reviewer`, `implementer-escalated`) that ran on Fable in stage 2, 3 or Out, unless it is the stage 2 risk-area final review at `xhigh`. On a pinned agent's dispatch launched after the lean agent start day, it flags a start over 40,000 tokens (`agent_start_heavy`) and, for the nine agents that read the project rules first, no `CLAUDE.md` read (`project_rules_unread`), unless the run's project holds no root `CLAUDE.md` today. Over the transcripts read, it flags each model with no price (`unpriced_model`), whose cost shows as null. Per main session this week, it also flags a launched plan review with no launched plan simplify since the previous one, a typed trigger whose skill never loaded, and turn ends past the context cap with no handoff offer (`cap_no_offer`). Each problem becomes a `WARN` line in `--brief`. It also prints two information lines over this week's main transcripts, like the session checks: inline sweeps, and transcripts over the cap without a handoff. The runs `--health` and `--brief` list default to the last 7 days. |
| Report | `scripts/workflow-report.py` | Read-only. Reads transcripts and the run log; reports advisor calls, tokens and estimated cost by role, missing advisor notes, findings and fix rounds per run, and failing-test check results. `--json` prints the same data as one JSON object; `--html` writes it as one self-contained page. |

Still unenforced, by design: choosing the path, reading the stage, the fix-round cap, and whether the guidelines are followed once loaded. Naming the path and stage out loud is what lets the owner catch a wrong call.

## Tracking outcomes

- **Run record:** when a Small or Full path run finishes, the session appends one JSON line to `~/.claude/workflow-log.jsonl`. `workflow-report.py --schema` prints the format. Schema 2 records add `schema`, `started`, `plan`, `archive` and `steps`: each step that ran, with its agent, model, effort, count line and findings, each finding with its outcome (`fixed`, `applied`, `declined`, `deferred`, `ruled`, `open`, `to_owner` or `not_built`). Schema 3 records add `offers`: each skill offered during the run, with its outcome. Schema 4 records add `agent_id` to each dispatched step: the id the Agent tool returned, which names the step's subagent transcript, so the reporter ties step, dispatch and transcript without guessing. Schema 5 records add `categories`, the version of the category list, and to each finding its `category`, the reviewer's, from its step's area list, and its `validity` (`valid`, `invalid` or `unclear`), the session's call; each review step adds its `strengths`. Schema 9 plan records add `plan_pair` (which level was built, and per plan its level, path, writer, lines, tasks and spec-gap questions) and each paired plan step's `plan_effort`; a plan review finding on the plan a plan pair did not build takes the outcome `not_built`. A planning session appends a `path: "plan"` record right after the owner approves the plan. Older records stay as written and are still read.
- **Ledger and archive:** every run keeps a ledger from its first message, with a `Started:` line and one numbered line per finding (`F1`, `F2`…), updated by number when its outcome or validity changes or a fix-check gives it a verdict (the record's `verdicts`), and one per strength (`S1`, `S2`…); the record is filled from it. A Full run uses the SDD ledger and copies it to `~/.claude/workflow-archive/<date>-<branch>.md` before the workspace is deleted. A Small run keeps its ledger there from the start, and a planning session in `<date>-<branch>-plan.md`. `/` in the branch is replaced, a suffix is added when the name is taken, and the session creates the folder with `mkdir -p` on first use. The archive is local and private, and `--health` notes a recorded archive that is missing or has another `Started:` time.
- **Weekly view:** `workflow-report.py --brief` prints at most two lines, including any `STOP` the owner should see and any `WARN` from the health check.
- **Health check:** `workflow-report.py --health` runs the same checks on demand and at a measure's checkpoint. It and `--brief` read the last 7 days unless `--since` is given; `--json` and `--html` read everything.
- **JSON:** `workflow-report.py --json` prints every run in range, its steps and findings, and the totals as one JSON object with a `version`. Each WARN also comes as an object with its kind, its run or session, and its step, skill or agent; each run and session carries its transcript's title; each session also carries its start, end, project (its first working directory), `replay`, true for a replay benchmark's launcher or judge session, and the slash commands typed in it, by name and time, never their arguments; the stage table comes once under `stage_table`, and the workflow's major changes, each with its install day, title and PR, under `changes`, and the last skills check under `skills_check`: its time, whether one is due, the skills it reviewed and every recorded skill search, each match with its latest decision; each finding carries its category and validity, each review step its strengths, and the list itself comes under `categories`; each step carries its agent id, time and end, each dispatch its id, time, end, the step it is tied to, its `start_context` (its subagent transcript's first nonzero context, null with none) and whether it is a pair's second half, whose spend stays in the run and its `final_review` phase but out of the scoreboard's final review row, and a skill load the step it is. Each run and session also carries `phases`, its spend split by phase (design, plan writing, implementation, each review step, simplify, coordination, unattributed), per model with its cost per token kind and its advisor calls, which add up to its `models` and `advisor`. Each run and session also carries `context`, its main-transcript calls and their context tokens, median and max, whether a call passed its own model's cap (300K, or 500K on Fable from the day that cap was installed), the calls past it and its handoff time; `tool_results`, the characters of tool results by class; and `sweeps`, its inline and delegated sweeps; `totals.context` sums them per week. Each run, session, phase, dispatch and tied step carries `fable_pct` and `all_pct`, its estimated share of the week's Fable and all-models limits, converted from list-price cost at rates fitted each week from the transcripts' `get_usage` readings (`totals.usage`, a week without a usable rate borrowing the nearest week's); each `totals.weeks` row and scoreboard row carries `fable_pct` and `all_pct` summed over its known parts, with `pct_unknown`, how many parts were left out. A handed-off run reads its whole chain of transcripts, back through each `Handoff` session start, as one window. Every transcript row belongs to one run or to its transcript's session, so every total but `totals.usage` is a sum over the runs and sessions exported. It holds personal data: print it, never write it into a repo.
- **Cache:** the reporter keeps what it parsed from each transcript in `~/.claude/workflow-report-cache/`, by the file's size and time, so only new or grown transcripts are read again; `--no-cache` bypasses it and gives the same output. The folder is local and private. `--json --changed-since CURSOR` prints only the runs and sessions whose entry changed since the export that gave the cursor, each under a stable `key`, with the keys removed since and a new `cursor`; `--changed-since 0` starts from nothing.
- **Summaries:** every Small and Full run, and every change (all the runs of one spec), gets a private client page from the `summariser` agent, in the colours and type style of the project's own `DESIGN.md` when it has one. `scripts/summary.py` records each in `~/.claude/workflow-summaries.jsonl` (`--summaries`), which only grows, the newest line per run or change winning, and keeps the page, without its "Resume here" block, by its hash in `~/.claude/workflow-archive/summaries` (`--summary-dir`). In `--json` each run carries its `summary` (link, hash, bytes and time, `null` for none; the link alone is `null` for a page recorded without an artifact), and `change_summaries` lists the changes'. `workflow-report.py --summary-pages HASH...` prints kept pages by hash. `--health` warns `summary_missing` on a Small or Full record with none, dated from this version on and at least two days old.
- **Page:** `workflow-report.py --html [FILE]` writes the same data as one self-contained HTML page, by default `~/.claude/workflow-dashboard.html`, outside every repo. It opens from disk and stays private. `/workflow-dashboard` rebuilds it and publishes it as a private artifact, updating the same link each time; running the command is the owner's yes, and nothing else publishes it.

```bash
/usr/bin/python3 -I scripts/workflow-report.py --brief
```

```bash
/usr/bin/python3 -I scripts/workflow-report.py --since 2026-11-01
```

```bash
/usr/bin/python3 -I scripts/workflow-report.py --json --since 2026-11-01
```

```bash
/usr/bin/python3 -I scripts/workflow-report.py --html
```

### Offered skills and commands

A skill or command the owner triggers is offered at a fixed moment, or never. The session asks one yes/skip question and runs it only on yes; a skip means "not now", and the offer comes back at its next moment.

| Skill or command | When it's offered |
|---|---|
| `grill-me` | On every Full design, once, right before the owner approves it. |
| `session-summary` | At the next stopping point each time context has grown by about a third of the window since the last summary or offer, once more near auto-compact, and right before a handoff. |
| `run-summary` | Never offered: the owner types it; every run and change gets one from `summariser`. |
| `change-summary` | Never offered: the owner types it; every run and change gets one from `summariser`. |
| `handoff` | At the cap, at a stopping point, drafted so a yes costs only the switch. After a skip, it comes back once context has grown a further 50K. |
| Handoff to the other account | At a stopping point, when the weekly all-models % is at 90 or the projected-100% warning fires and `~/.claude/workflow-accounts.json` names another account. After a skip, it comes back once the weekly % has risen a further 5 points or the projected warning starts firing. A 5-hour limit is waited out, never handed off. |
| Archiving the session | Last, once nothing the owner asked of the session is left open. Never at a handoff, since the successor shares the worktree: the last session of the chain makes the offer and names the earlier ones, left for the owner to archive. An app action, not a skill: on yes the session archives itself. |
| A kit | On a Small or Full request that fits a kit the startup hook lists and the project neither names nor declines. Three answers, not yes/skip: `Use it`, `Not now` and `Never here`, as `claude-md/kits.md` says under **Suggest**. |
| `skills-check` | At the first stopping point of a fresh session whose startup hook says a check is due, more than 30 days after the last one; never in a session started from a plan, a handoff or by another session. After a skip, the next session offers it. The owner can also run `/skills-check` or `/skills-check search <topic>` at any time. |
| `summaries-catch-up` | Never offered: the daily scheduled task runs it, and the owner can type it. |
| `session-cleanup` | Never offered: the owner runs `/session-cleanup` when the sidebar holds too many sessions. It archives only what they approve from its list. |
| `workflow-dashboard` | Never offered: the owner runs `/workflow-dashboard` when they want the page, and its link stays the same, so nothing is lost by waiting. |

### The daily summaries task

A finished run gets its summary from the session that finished it. A daily scheduled task runs `/summaries-catch-up` for the rest: changes, and runs with none, at most 20 a day. Create it once this version is installed, since the command doesn't exist before:

1. In the desktop app's **Code** tab, open **Scheduled** and create a local task (**Only on this computer**), set to run daily in this repo's folder.
2. Make its instructions `/summaries-catch-up`.
3. Add the rules below to `~/.claude/settings.json`: you add them yourself, since no session, agent or installer edits permission settings.
4. Click **Run now** once and watch which prompts are left. A run that meets a prompt waits for your answer in its own session. `summary_missing` shows what stayed without a page only for Small and Full runs dated from this version on and at least two days old, not for changes or older runs.

```json
{
  "permissions": {
    "allow": [
      "Bash(/usr/bin/python3 -I ~/.claude/scripts/summary.py due)",
      "Bash(/usr/bin/python3 -I ~/.claude/scripts/summary.py records *)",
      "Bash(/usr/bin/python3 -I ~/.claude/scripts/summary.py last *)",
      "Bash(/usr/bin/python3 -I ~/.claude/scripts/summary.py record *)",
      "Bash(gh pr list *)",
      "Bash(git -C <project> worktree list)",
      "Bash(git -C <project> remote get-url origin)",
      "Bash(git -C <project> symbolic-ref --short refs/remotes/origin/HEAD)",
      "Bash(find ~/.claude/workflow-archive*)",
      "Bash(find \"<home>/.claude/workflow-archive/*)",
      "Bash(ls -l *)",
      "Bash(date '+%Y-%m-%d %H:%M:%S %Z')",
      "Read(~/.claude/workflow-archive/**)",
      "Read(/<project>/**)",
      "mcp__ccd_session_mgmt__get_usage",
      "mcp__claude-artifacts__guide",
      "mcp__claude-artifacts__publish_files",
      "mcp__claude-artifacts__get_artifact",
      "mcp__claude-artifacts__list_files"
    ]
  }
}
```

`<home>` is your home folder's absolute path. Repeat each `<project>` line for every project in your run log, with its absolute path; the doubled slash that gives in the `Read` rule is how an absolute path is written there. If a `PreToolUse` hook of yours rewrites commands, write the `Bash` rules for the rewritten command, since that is what they are matched against. On Windows the installed files name the running Python in place of `/usr/bin/python3`, so write the `summary.py` rules with that path, as [Windows](#windows) says for the settings snippet.

The rules allow no write outside the temp folder but `summary.py record`'s own line and page. Its path options come before the subcommand, so these rules don't match a call that moves them. Claude Code never lets a `find` rule approve `-delete`, `-exec` or another action that writes.

These have no rule, because a wildcard would let them write anywhere:

- `git -C <project> log` and `git -C <project> show`, which take `--output=<file>`. Every page needs them, for the branch's history and for `git -C <project> show <main>:DESIGN.md`. They run without a prompt only where Claude Code itself accepts them as read-only, which it doesn't promise for a repository outside the task's folder.
- `cp`, which copies screenshots beside the page, when there are any. The page itself needs no rule: Claude Code lets a session write in its own scratchpad folder.
- `mktemp -d`, used only when a session has no scratchpad folder.
- `/usr/bin/find`, used only to look for the ledger of a run that has none archived.

In Manual mode they can stop the run at a prompt. To run unattended, choose **Auto** as the task's permission mode where your account has it: a classifier then reviews these commands in place of a prompt, and can refuse one. A summary that fails stays due for the next day.

## Layout

```
agents/          thirteen custom agents
brand/           the mark, the README header, the diagrams' sources and renders, and the glyph outlines they're drawn with
claude-md/       the CLAUDE.md section; kits.md: the kit rules, read on demand; replay.md: the replay benchmark's rules, read on demand
hooks/           dispatch hook, startup hook, commit guard, context cap hook, kit offer hook
scripts/         failing-test check, workflow report, wave.py, kit.py, replay.py, skills_check.py, summary.py
skills/          change-summary: the /change-summary command;
                 run-summary: the /run-summary command;
                 session-cleanup: the /session-cleanup command;
                 session-summary: the /session-summary command;
                 skills-check: the /skills-check command;
                 summaries-catch-up: the /summaries-catch-up command;
                 workflow-dashboard: the /workflow-dashboard command
tools/           replay_dispatches.py: replays past dispatches through the dispatch hook;
                 render_diagrams.py: draws brand/ from its sources;
                 extract_glyphs.py: rebuilds the glyph outlines, by hand
tests/           unittest suites, run as subprocesses against temp folders;
                 kits/: a stand-in kit for kit.py's tests
install.py       the installer
DESIGN.md        roland's colours, type and shapes
```

## Requirements

- macOS or Linux, with Python 3.9 or later at `/usr/bin/python3`. Everything is standard library, run as `/usr/bin/python3 -I`. Native Windows works too, under Git Bash: see [Windows](#windows).
- Claude Code, with access to the models named in `agents/*.md`. The `CLAUDE.md` section reads usage with `mcp__ccd_session_mgmt__get_usage` and starts sessions with `start_session`, which are tools of the Claude desktop app's Code tab; elsewhere, adapt those lines. If yours differ, edit the `model:` and `effort:` lines there, the role table in `tests/test_workflow_files.py`, and the stage table in `claude-md/agentic-workflow.md`.
- The [superpowers](https://github.com/obra/superpowers) skills. The startup hook reads `~/.claude/skills/using-superpowers/SKILL.md`; a plugin install puts the skill elsewhere, so link it there or change the path in `hooks/session-start-superpowers.sh`.
- The `karpathy-guidelines` skill, from the [andrej-karpathy-skills](https://github.com/forrestchang/andrej-karpathy-skills) plugin marketplace, added as `karpathy-skills` so it sits at `~/.claude/plugins/marketplaces/karpathy-skills/`. If yours lives elsewhere, change the path in the same hook.
- Weekly usage windows: `scripts/workflow-report.py` counts weeks from Sunday 07:00 UTC (`week_start`). Set it to your own weekly reset.
- The `simplify` and `code-review` skills that ship with Claude Code.

## Installing

Clone the repo and run the suite first (see [Tests](#tests)):

```bash
git clone https://github.com/<your-github-user>/roland.git
```

```bash
cd roland
```

The installer works one step at a time, so you can check each step before the next. Every write goes through a temp file and a rename. Invalid input stops with exit 2 before anything is written.

Hooks and agents load into running sessions within seconds, so install when no important run is in progress. A new `agents` folder needs a session restart to load.

```bash
npm i -g skills@1.11.0
```

The skills check runs this pinned `skills` binary and never `npx`, and the binary is updated only on the owner's yes.

```bash
/usr/bin/python3 -I install.py snapshot
```

```bash
/usr/bin/python3 -I install.py agents
```

```bash
/usr/bin/python3 -I install.py section
```

```bash
/usr/bin/python3 -I install.py scripts
```

```bash
/usr/bin/python3 -I install.py docs
```

```bash
/usr/bin/python3 -I install.py skills
```

```bash
/usr/bin/python3 -I install.py hooks
```

The `hooks` step copies all five hooks, but it only adds the dispatch hook, the context cap hook and the kit offer hook to `~/.claude/settings.json`. To use the startup hook and the commit guard, copy their entries from `tests/settings-snippet.json` into `~/.claude/settings.json` yourself.

Before you rely on the dispatch hook, replay past dispatches to see what it would have refused:

```bash
/usr/bin/python3 -I tools/replay_dispatches.py
```

### Windows

The workflow also runs on native Windows under Git Bash, the shell Claude Code uses there. Install Git for Windows and Python 3.9 or later from python.org, then run each step above, and the suite, from Git Bash with `py -3 -I` in place of `/usr/bin/python3 -I`. Run the installer with the Python the hooks should use: it writes that interpreter's path wherever a hook command or a copied text file (the section, agents, skills, docs and the startup hook) names `/usr/bin/python3`. Python scripts are copied unchanged.

- The installer writes under your profile folder, the home Claude Code uses, and stops if `HOME` names another folder.
- `hooks` also sets `CLAUDE_CODE_USE_POWERSHELL_TOOL` to `"0"` in `settings.json`'s `env`, unless it is already set, since the workflow's commands are bash. That turns the PowerShell tool off for every session on the machine; to turn it back on, set it to `"1"` there, which `hooks` then leaves as it is.
- If Claude Code can't find Git Bash, set `CLAUDE_CODE_GIT_BASH_PATH` to its `bash.exe`, such as `C:\Program Files\Git\bin\bash.exe`.
- The commit guard entry you copy from `tests/settings-snippet.json` takes your Python's path in place of `/usr/bin/python3`, with `/` separators and in double quotes if it holds a space, and keep `$HOME`.
- After moving or upgrading Python, re-run the install steps and update the Python in `settings.json`'s hook commands by hand: `hooks` leaves an entry it already finds as it is.
- Turn long paths on, since wave worktrees nest deeply: run `git config --global core.longpaths true`, and enable Windows long paths, which the python.org installer offers on its last screen. The scripts change no git or system setting themselves.
- `--link` makes a directory junction for a folder, and a hard link, else a copy, for a file.
- To link a folder, such as the superpowers skill into `~/.claude/skills/`, make a directory junction from Command Prompt with `mklink /J <link> <target>`, which needs no Developer Mode; Git Bash's `ln -s` copies the folder instead.
- Windows is tested on GitHub Actions (see [Tests](#tests)) but hasn't yet been tried in a live Claude Code session. Reports are welcome.

## Rolling back

`snapshot` copies `settings.json`, `CLAUDE.md` and `hooks/` into `~/.agents/backups/<YYYY-MM-DD-HHMM>-workflow/` and prints the path. To undo everything, pass that path back:

```bash
/usr/bin/python3 -I install.py rollback ~/.agents/backups/<snapshot folder>
```

Rollback restores what the snapshot holds. It removes every file the installer copies that the snapshot doesn't hold. Other files stay.

## Tests

```bash
for t in tests/test_*.py; do /usr/bin/python3 -I "$t" || break; done
```

The tests run the real scripts as subprocesses against temp folders whose paths contain spaces. They may read the real `~/.claude` but never write to it. One test runs the startup hook against your real `~/.claude` to check its output stays under Claude Code's 10,000-character cap. It fails if `using-superpowers` or `karpathy-guidelines` isn't installed where the hook looks, and it's skipped on CI. GitHub Actions runs the same loop on macOS on every push and pull request, and every test file on `windows-latest` under Git Bash, with `python -I` from `setup-python`, failing at the end if any did.

`tests/test_diagrams.py` fails when a committed SVG differs from a fresh render; after changing a source, run `/usr/bin/python3 -I tools/render_diagrams.py`.

## Not yet confirmed live

These can only be confirmed on a real installation:

- Whether agent frontmatter honours `effort`. A plugin skill name in `skills:` does load: the skill's text is in the agent's context.
- What `transcript_path` the dispatch hook sees for a dispatch from a nested session.
- The shape of a real advisor row in a transcript, which `workflow-report.py` reads.
- Whether advisor calls count against the weekly Fable limit.
- Whether an implementer whose working directory is a task worktree can write its report into the session's workspace, a sibling path. If not, the report goes in the task worktree's own workspace and the session reads it there.
- Whether an implementer follows its dispatch's "every command starts in the task worktree" when each of its Bash calls starts in the session's working directory; `git -C` and the SDD scripts' `-C` are the fallback.
- Whether git's locking handles `wave.py start` and a concurrent `failing-test-check.py` adding worktrees to the same `.git`.
- What the wave check finds over the first few runs: if nothing, it can go; if a lot, the rule on shared files is too loose.

## Credits

This workflow builds on other people's work. It points to their skills and doesn't copy them:

- [superpowers](https://github.com/obra/superpowers) by Jesse Vincent (obra): brainstorming, writing-plans, subagent-driven-development, test-driven-development and the using-superpowers rules this workflow redirects.
- [`karpathy-guidelines`](https://github.com/forrestchang/andrej-karpathy-skills) by forrestchang: guidelines against over-engineering, based on Andrej Karpathy's observations on LLM coding pitfalls.
- `simplify`: the Claude Code skill that reviews changed code for reuse and simplification.

## Licence

MIT. See [LICENSE](LICENSE).
