#!/usr/bin/python3 -I
"""Read-only report over Claude Code transcripts and the workflow run log.

Usage: workflow-report.py [--since YYYY-MM-DD] [--projects DIR] [--log FILE] [--agents DIR] [--export-stamp FILE]
                          [--cache DIR] [--no-cache] [--backfill FILE] [--accounts FILE] [--replay DIR]
                          [--skill-lock FILE] [--skills-check-last FILE] [--skills-check-searches FILE] [--kits DIR]
                          [--summaries FILE] [--summary-dir DIR]
                          [--brief | --health | --schema | --json | --goals | --summary-pages HASH [HASH ...] |
                           --html [FILE]]
                          [--changed-since CURSOR] [--now ISO]

  --projects  transcript tree (default ~/.claude/projects)
  --log       run log, one JSON run record per line (default ~/.claude/workflow-log.jsonl)
  --backfill  approved headline, spec and goal for older records, one JSON object per line keyed by date, project
              and branch; a later line replaces an earlier one whole, so a correction restates every fact; a record's
              own fact wins (default ~/.claude/workflow-log-backfill.jsonl)
  --accounts  account labels, a JSON object mapping an organisation uuid to its label; it holds personal data
              (default ~/.claude/workflow-accounts.json)
  --agents    installed agent files, whose model and effort pins --health checks (default ~/.claude/agents)
  --export-stamp  the public template's last export, {"repo", "sha", "date"}, which --brief compares with
              origin/main (default ~/.claude/workflow-export.json)
  --replay    the replay benchmark's root; a main transcript whose working directory is under it is a replay
              session (default ~/.claude/workflow-replay)
  --skill-lock  the skills lock file, whose updatedAt --json gives each lock skill (default
                $XDG_STATE_HOME/skills/.skill-lock.json when XDG_STATE_HOME is set, else ~/.agents/.skill-lock.json)
  --skills-check-last  the last skills check's result, as skills_check.py stamp writes it
              (default ~/.claude/skills-check-last.json)
  --skills-check-searches  the recorded skill searches and their decisions, one JSON object per line, as
              skills_check.py search-record appends them (default ~/.claude/skills-check-searches.jsonl)
  --kits      the installed kits, reached through kit.py, whose folders tell --health the kits repo
              (default ~/.claude/kits)
  --summaries  the recorded client summaries, one JSON object per line, as summary.py record appends them; the
              newest line of a run or change wins (default ~/.claude/workflow-summaries.jsonl)
  --summary-dir  the kept client summary pages, each named by its hash
              (default ~/.claude/workflow-archive/summaries)
  --cache     the parse cache and the export state (default ~/.claude/workflow-report-cache); files are written
              atomically and hold personal data
  --no-cache  read and write no cache; the output is the same
  --since     ignore transcript rows and run records before this date (UTC); --health and --brief default it to
              7 days before --now, --json and --html read everything
  --brief     at most 2 lines: this week's advisor share of Fable use, then this week's first WARN line (the
              unpriced_model ones come last) with a count of the rest, or else the consultations with no note, then
              any commits on main since the last template export
  --health    every WARN line for the runs since --since, from the run log, the runs' transcripts and git, for
              this week's sessions with no run record and no row in the last hour, for this week's plan reviews
              with no plan-simplifier since the previous plan review, for this week's typed triggers whose skill
              never loaded, for this week's sessions outside every run with no startup guidelines, and for this
              week's main transcripts whose turns ended past the context cap with no handoff offer (a replay session,
              one whose working directory is under --replay, gets neither the no-run-record nor the startup check),
              then one for an unreadable --accounts file (account_labels_unreadable), one for each account with
              rows since --since and no label (account_unlabeled) and one for each model the transcripts used that
              PRICES lacks (unpriced_model), or "Health: no problems"; for
              schema 2 runs it also checks the steps against the launched agents, their count lines, the agents'
              pinned model, effort and skills, and the skills the run's path requires, for schema 3 plan runs a
              required offer with no entry, and for schema 4 records each step's agent id against the launched
              dispatches, and for schema 5 records each finding's category and validity, each review step's
              strengths and their number against its report's count line, for schema 8 records a missing
              headline, goal or (plan and Full) spec, or a goal that is not one slug (goal_not_slug), for
              schema 9 plan records with a plan pair its built level, a plan per level and each plan step's
              plan_effort (plan_pair_incomplete), for schema 10 records the implement steps against the launched
              implementers, warning on each untied one like other steps, for schema 12 plan records whose spec
              project is the kits repo (its checkout holds a --kits kit's folder) a missing kit_search
              (kit_search_missing) or one, other than "not a new kit", with no skills-check load at or before its
              time (kit_search_unloaded), for a Small or Full record dated on or after the summaries' install day and
              2 or more days before --now no recorded client summary (summary_missing), and for a run whose stage was
              read on or after the stages by pace day it warns on a main session on Fable where its stage, from 2 on,
              calls for Opus (stage_model_differs), and on a pinned agent's dispatch launched after the lean agent
              start day a start over START_CAP tokens (agent_start_heavy) or, for an agent of RULES_READERS, no
              CLAUDE.md read (project_rules_unread), unless the run's project holds no root CLAUDE.md today;
              then information lines: the "fixed, not proportionate" counts, archives missing or with another
              Started: time, the runs whose git evidence is unavailable, and over this week's main transcripts the
              inline sweeps and those that went 50 or more calls past the context cap with no handoff
  --schema    print the run record schema, with the finding category list under "category_list", and exit
  --json      print one JSON object, and nothing else: "version" (1; adding keys keeps it, renaming or removing one
              bumps it), "generated", "since", "now", "categories" (the finding category list, with its version,
              tie-break rule, validity definitions and areas), "stage_table" (the main session's recommended model and
              effort, by path and stage), "changes" (the workflow's major changes, each with the day it was installed,
              its title and its PR), "skills_check" (the last skills check, read from files only: "last", its
              time, null when no check ran or its time is no %Y-%m-%dT%H:%M:%SZ time, "due", as skills_check.py due
              says, "skills", each skill it reviewed with the lock's updatedAt as lock_updated_at (null for one not
              a lock skill), [] with no result file and null for one that is not a JSON object, and "searches", every
              recorded search, oldest first, each match with its latest decision; every time is UTC ending Z, and
              a malformed value reads as null, [] for a list, an entry with no name dropped),
              "accounts" (each account any transcript row belongs to, oldest first: its key, label, newest reading's
              plan name, whether that reading has a Fable limit, null with no reading, and its first and last row
              times), "change_summaries" (each change's newest client summary, by spec: its "spec", "link" (null for
              a page with no artifact), "hash", "bytes" and "written_at", [] with none, whole in every export),
              "runs" (each record in range as written, its headline, spec, goal and kit_check_runs, its newest client
              summary (summary: the same link, hash, bytes and written_at, null on a plan record or with none), its
              window and what the window, over a handed-off run's whole chain of transcripts, shows: dispatches,
              skills, refusals, models, tokens and cost, advisor, its spend by phase, its main calls' context (with
              context.handoff_to, the key of the session handed off to, and context.by_group, the same facts per cap
              group), tool-result characters by call class and inline and delegated sweeps (counts, and sweep_list in
              time order), its WARN and information lines, later fix commits), "sessions" (each main transcript's rows
              in range outside its run windows, with their models, advisor, spend by phase, main calls' context,
              tool-result characters and sweeps (with sweep_list), and its start, end and project over the whole
              transcript, whether it is a replay session (replay), and its slash commands, never split by run windows,
              by name and time, never their
              arguments, and who started it (started_by: the starter's key and started or handoff), its goal (its
              last plain "Goal:" line naming one slug or none, else its brief's, else its newest held record's; null
              for none) and spec (its newest held record's, else the record-named spec it last wrote, else its
              starter's), its context also carrying context.handoff_to) and
              "totals" (scoreboard, weeks, context (the units' context, tool-result characters and sweeps by week,
              with by_group), context_caps (each context cap with its group, tokens and the day it applies from),
              run_time, skills, models, advisor, offers, usage, health); each WARN also as an
              object with its kind, run or session, step, skill and agent, each session's title, each step's agent
              id, time and end with the dispatch and skill load tied to it, each dispatch's "pair", whether it is a
              pair's second half, and "start_context", its subagent transcript's first nonzero context (null with
              none), and each finding's category and validity and, under a session "went", that session's key
              (null unless certain), and each review step's strengths. Each run, session, phase, dispatch and tied
              step carries fable_pct and all_pct, its estimated share of the
              week's Fable and all-models limits from list-price cost at the weekly rates totals.usage fits;
              totals.weeks and the scoreboard rows carry them summed over their known parts, with pct_unknown, how
              many parts were left out; no sum adds two accounts' points or percentages, so every percentage sum
              carries pct_by_account and every points sum points_by_account, one entry per account by its key, and a
              sum over two accounts is null beside them; each run and session lists the keys of the accounts its
              rows used under "accounts", and the top-level "accounts" names each account by key and label; each
              totals.usage row carries its account's key under "account", is dated by that account's week, its start
              the reset to the minute, and says under "fable_limit" whether that week has a Fable limit. Every
              transcript row belongs to one run or to its transcript's session, so every total but totals.usage,
              the account-wide calibration, is a sum over the runs and sessions exported. It holds personal data:
              print it, never write it into a repo
  --goals     one line per known goal, newest first: the goal, the last day it was used and how many sessions and
              records name it, from every record in the log and every goal line in every main transcript, all time,
              or "Goals: none"
  --summary-pages HASH [HASH ...]  print {"pages": {hash: html}}, the kept page of each hash --summary-dir holds; a
              value that is not 64 lower-case hex, or a page that is missing or unreadable, is left out. It reads no
              transcripts and writes nothing
  --changed-since CURSOR  with --json: print only the runs and sessions whose entry changed since the export that
              gave CURSOR, the keys removed since, and a new cursor; 0 or an unknown cursor exports everything; refused
              with --since or --no-cache
  --html      write the same data as one self-contained HTML page, with no script and nothing loaded from outside,
              to FILE (default ~/.claude/workflow-dashboard.html), and print "Wrote FILE". It holds personal data:
              never write it into a repo
  --now       ISO time to use as "now": transcript rows and run records after it are ignored (default: the current
              time)

Advisor use is read from message.usage.iterations entries of type advisor_message, once per message id.
Weeks run from Sunday 07:00 UTC. Costs are list-price estimates at each model's list price.
"""
import argparse
import bisect
import datetime
import functools
import glob
import hashlib
import heapq
import html
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time

OUTCOMES = ('fixed', 'applied', 'declined', 'deferred', 'ruled', 'open', 'to_owner', 'not_built')
DECISIONS = ('kept', 'refused')
PLAN_LEVELS = ('medium', 'xhigh')
OFFER_OUTCOMES = ('accepted', 'skipped', 'not_offered', 'updated')
REQUIRED_OFFERS = ('grill-me',)
STEP_KINDS = ('plan_simplify', 'plan_review', 'task_review', 'fix_check', 'simplify', 'final_review', 'final_fix_check',
              'kit_review', 'implement')
SCORED_KINDS = tuple(kind for kind in STEP_KINDS if kind != 'implement')  # the scoreboard's and the page's rows
KIT_RESULTS = ('passed', 'failed', 'couldnt_run')
KIT_STAGES = ('design', 'checks', 'review')
KIT_RULES = '/docs/kits.md'  # the workflow's installed kits rules file, as the end of a read path
WINDOWS = os.name == 'nt'
if WINDOWS:
    import msvcrt
else:
    import fcntl
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users
PLAN_TASK = re.compile(r'^### Task (\d+)')
PLAN_KIT = re.compile(r'^\*\*Kit:\*\* (?!exempt:)([\w-]+)(?![\w-])(?! exempt:)')

# The finding category list: its version, its tie-break rule, the validity definitions and a list per area. An id is
# permanent: a new version adds ids, retires one (kept and marked) or rewords text, and never reuses, renames or removes
# one; any change bumps the version. The reviewer agents carry their area's copy: keep them the same.
CATEGORIES = {
    'version': 2,
    'rule': 'Name the problem, not its fix. A wrong exit code is `error_handling` even when the fix adds a test; a '
            'finding is `tests` only when the code is right and its tests are missing or wrong. When two categories '
            'still fit, pick the more specific one.',
    'validity': {
        'valid': 'The problem the finding names is really there in the code or the plan, whether or not the brief '
                 'covers it; a real problem outside the brief is valid and declined as out of scope. For simplify, '
                 'the cleanup really applies.',
        'invalid': "The problem isn't there, or the reviewer misread the brief or the code.",
        'unclear': "The session can't tell without more work than the finding is worth.",
    },
    'plan': [
        {'id': 'scope', 'label': 'Scope', 'means': "The plan's work differs from the spec's: work missing, work the "
         "spec doesn't ask for (including new code where existing code would do), or a step that contradicts the "
         "spec."},
        {'id': 'task_split', 'label': 'Task split and order', 'means': "Tasks too big or too small, in the wrong "
         "order, depending on each other when they shouldn't, or grouped into a wave that breaks its rules."},
        {'id': 'spec_gap', 'label': 'Spec gap', 'means': 'The spec itself leaves out or gets wrong something the '
         'plan needs, so the plan has to guess.'},
        {'id': 'risk_missed', 'label': 'Risk missed', 'means': "A failure mode, edge case or risk area the plan "
         "doesn't handle or test."},
        {'id': 'test_plan', 'label': 'Test plan', 'means': 'Planned tests that are missing, wrong, test the wrong '
         'thing, or outweigh the code they test.'},
        {'id': 'code_facts', 'label': 'Code facts', 'means': "The plan's claims about the existing code are wrong: "
         "files, functions, signatures, commands or behaviour."},
    ],
    'implementation': [
        {'id': 'correctness', 'label': 'Correctness', 'means': 'The code does the wrong thing for some input, state '
         'or sequence.'},
        {'id': 'error_handling', 'label': 'Error handling', 'means': "A failure isn't caught, reported or recovered "
         "from as it should be: exit codes, bad input, timeouts."},
        {'id': 'data_safety', 'label': 'Data safety', 'means': 'Data can be lost, corrupted, overwritten or written '
         'in the wrong place.'},
        {'id': 'security_privacy', 'label': 'Security and privacy', 'means': 'Secrets, personal data or permissions '
         'are exposed, or untrusted input is trusted.'},
        {'id': 'reuse', 'label': 'Reuse and duplication', 'means': 'The change duplicates, bypasses or departs from '
         'an existing helper or pattern.'},
        {'id': 'conventions', 'label': 'Conventions', 'means': "The change contradicts a `## Code conventions` entry or "
         "the codebase's style, or leaves a decision it relies on unrecorded there."},
        {'id': 'simplicity', 'label': 'Simplicity', 'means': "More structure, options or code than the requirement "
         "needs, or something the spec doesn't require."},
        {'id': 'tests', 'label': 'Tests', 'means': 'Tests missing, weak, wrong, or heavier than the code they test.'},
        {'id': 'naming', 'label': 'Naming and clarity', 'means': 'Names, comments or structure that make the code '
         'hard to read.'},
        {'id': 'performance', 'label': 'Performance', 'means': 'Needless work, slowness or resource use.'},
        {'id': 'docs', 'label': 'Docs', 'means': 'README, help text, CLAUDE.md or other docs missing, wrong or '
         'stale.'},
    ],
    'kit': [
        {'id': 'kit', 'label': 'Kit finding', 'means': "A finding from a kit's own review; its `label` is the kit's own "
         "name for the rule it breaks."},
    ],
}
# Area, the step kinds whose findings it labels, the CATEGORIES list it uses.
AREAS = (('plan', ('plan_simplify', 'plan_review'), 'plan'),
         ('implementation', ('task_review', 'final_review'), 'implementation'),
         ('cleanup', ('simplify',), 'implementation'),
         ('kit', ('kit_review',), 'kit'))
STRENGTH_STEPS = ('plan_simplify', 'plan_review', 'task_review', 'final_review')
VALIDITY = tuple(CATEGORIES['validity'])


def area_ids(kind):
    """The category ids of the list the step kind's area uses, or an empty set for a kind with no area."""
    return {c['id'] for _, kinds, key in AREAS if kind in kinds for c in CATEGORIES[key]}


def category_list():
    """The finding category list as --schema prints it under "category_list" and --json as "categories"."""
    return {'version': CATEGORIES['version'], 'rule': CATEGORIES['rule'], 'validity': CATEGORIES['validity'],
            'areas': [{'area': area, 'steps': list(kinds), 'list': CATEGORIES[key]} for area, kinds, key in AREAS]}

FIX_ROUND_SUBJECT = 'fix: address review findings'

SCHEMA = {
    'schema': 'int, record format: 12; a record without it is 1',
    'date': 'ISO 8601 time the run finished',
    'started': 'ISO 8601 time the session named the run\'s path, in its first message',
    'project': 'absolute path of the project',
    'branch': 'branch the run worked on',
    'base': 'commit the branch started from',
    'head': 'last commit of the run',
    'path': '"small", "full" or "plan"; a plan record leaves out tasks, fix_rounds, failing_test, fix_growth and '
            'simplify, and base and head are optional on it',
    'plan': 'path of the plan file, on plan records and on runs that build from a plan',
    'plan_pair': '{"built": "medium"|"xhigh", the plan the run builds, "plans": [{"effort": "medium"|"xhigh", "path", '
                 '"agent_id": the plan-writer\'s first dispatch, "lines": the plan\'s lines as plan review saw it, '
                 '"tasks", "questions": the spec-gap questions its writer asked}, one per level]}, on a plan record '
                 'written under the plan pairs measure; absent otherwise (schema 9)',
    'headline': 'one line saying what the run achieved, written by the finishing session from its ledger (schema 8)',
    'spec': '{"project": absolute path of the spec\'s own project, its main checkout, "path": the spec\'s path under '
            'that project\'s root}, on plan records and Full runs; absent on a Small run with no spec (schema 8)',
    'goal': 'the goal\'s name, one slug of letters, digits, _ and -, or null for none; never left out (schema 8)',
    'kit_search': 'on a plan record whose spec.project is the kits repo (the project whose checkout holds an installed '
                  'kit\'s folder), the time of the /skills-check search the design ran, as skills_check.py '
                  'search-record printed it, or "not a new kit" for a design that adds no kit or stack (schema 12)',
    'archive': 'path of the run\'s ledger in the archive, or absent',
    'risk_area': 'bool',
    'stage': 'Fable stage: "1", "2", "3" or "out"; left out while the stages are parked (since claude-workflow#116)',
    'advisor': 'bool, advisor on during the run',
    'fable_start': 'int, weekly Fable percentage at start',
    'fable_end': 'int, weekly Fable percentage at end',
    'all_start': 'int, weekly all-model percentage at start',
    'all_end': 'int, weekly all-model percentage at end',
    'tasks': 'int',
    'fix_rounds': 'int',
    'stops': 'int, stops for the owner; the steps marked "stop" say where (schema 10), and a stop with no step that '
             'triggered it stays unmarked, so stops may exceed the marked steps',
    'final_findings': '{"critical": N, "important": N, "minor": N, "unneeded": N}: the count line of the record\'s '
                      'last final_review step; a run that reviews a late change again records each simplify, final '
                      'review, fix wave and fix-check as a step',
    'simplify': '{"ran": "agents"|"inline"|"no", "applied": N, "skipped": N}: how simplify ran ("inline" only under '
                'about 100 changed lines) and its fixes',
    'failing_test': 'list of {"task": N, "result": "passed"|"failed"|"no_tests"|"couldnt_run"|"exempt"}',
    'fix_growth': '{"task_added": N, "task_removed": N, "fix_added": N, "fix_removed": N, "unplanned_files": [paths]}: '
                  'fix_added and fix_removed are the lines added and removed by the run branch\'s own commits whose '
                  f'subject starts \'{FIX_ROUND_SUBJECT}\' (the task fix rounds, a wave\'s fix rounds and the final '
                  'review\'s fix wave), task_added and task_removed those of every other own commit, simplify\'s '
                  'included, and unplanned_files the new files the plan did not name',
    'steps': 'list of the steps that ran, in order: {"step": ' + '|'.join(f'"{k}"' for k in STEP_KINDS)
             + ', "task": N, "wave": "A" in place of "task" on the wave check (a task_review) and on the wave\'s '
             'fix_check steps, "round": N (0 is the first review, fix-checks are 1 to 3), "agent", "model", "effort" '
             '(as dispatched; agent "simplify" for the skill), "agent_id": the agentId the Agent tool returned for the '
             'step\'s dispatch, which names its subagent transcript (every kind but simplify; schema 4), "kit": the '
             'kit\'s name, on a kit_review step and on a fix-check that kit-reviewer ran (schema 6), which a record of '
             'schema 6 to 10 carries; from schema 11 such a step carries "kits": [the names of the kits whose '
             'checklists the dispatch named] in place of "kit" (schema 11), "plan_effort": '
             '"medium"|"xhigh", on each plan_simplify and plan_review step of a record carrying plan_pair, the plan it '
             'checked (schema 9), "rounds": [N, ...] on an implement step, every round it worked in order: its '
             'launch round, then each round it was resumed for (schema 10), "stop": true on the step at which the run '
             'stopped for the owner, absent on every other step: after round 3, the fix-check or review step that '
             'left a finding open; for checks that kept failing, the implement step whose checks failed (its last "rounds" '
             'entry is the stop\'s round); for a wave merge an implementer could not finish, that implement step; a '
             'stop with no such step stays unmarked (schema 10), "counts": '
             '{keys of the step\'s count line: reviews critical, important, minor, plus unneeded for the final review; '
             'plan_simplify cuts, flags; plan_review findings; fix-checks fixed, not_proportionate, open; simplify '
             'applied, skipped; kit_review critical, important, minor}, "findings" (every step but fix-checks): [{"id": "F7", '
             '"severity": "critical"|"important"|"minor", or "unneeded" for an item of the final review\'s list of '
             'what the spec doesn\'t require (or "kind": "cut"|"flag" for plan_simplify), "reported_severity": the '
             'severity the reviewer gave, only when a ruling changed it: "severity" is then the ruled one, while '
             '"counts" and "final_findings" stay the report\'s count line (schema 7), "summary", '
             '"outcome": ' + '|'.join(f'"{o}"' for o in OUTCOMES)
             + '; "not_built" for a plan review finding on the plan a plan pair did not build (schema 9), '
             '"reason" (required for declined and ruled), "closed_round": N, "category": an id from its step\'s '
             'area list in "category_list", the reviewer\'s, "validity": "valid"|"invalid"|"unclear", the '
             'session\'s, by the definitions in "category_list" (schema 5), "label": the kit\'s own name for the rule, on '
             'a kit_review finding (schema 6), "kit": the kit whose checklist line the finding breaks, on a kit_review '
             'finding (schema 11), "verdicts": the fix-checker verdicts on the finding in order, one '
             'per fix-check that gave it one; all findings\' verdicts add up to the fix-check steps\' counts, "went": '
             '{"issue": "owner/repo#N"} or {"session": "local_<id>"}, on a deferred or to_owner finding whose '
             'destination the ledger names, absent when unknown (schema 10), "decision": '
             + '|'.join(f'"{d}"' for d in DECISIONS) + ', on a to_owner finding once the owner has said, absent '
             'otherwise (schema 10)}], '
             '"strengths" (plan_simplify, plan_review, task_review and final_review; schema 5): [{"category", '
             '"summary"}], [] for none; "counts" never holds "strengths"; an "implement" step (schema 10), one per '
             'implementer Agent call in launch order (a resume is no new step), carries "task", or "wave" in its place '
             'for a wave\'s fix-round implementer, or neither for the final review\'s fix wave, "round": the round it '
             'was launched in, 0 the build and 1 to 3 the fix rounds (absent for a wave merge or the final fix wave), '
             '"rounds", "agent", "model", "effort" and "agent_id", and no counts ({}), findings or strengths; a fix the '
             'session makes itself is no step: its commits count in fix_growth and its fix-check is a step as usual}',
    'waves': 'list of {"wave": "A", "tasks": [N, ...], "conflicts": N}, one per wave in order; absent on a run with no '
             'waves. tasks still counts plan tasks, fix_rounds includes the waves\' rounds and stops counts a wave stop',
    'kits': 'list of {"name", "version", "tasks": [N, ...] the tasks marked with the kit, [] on a Small run where the kit '
            'covers the branch, "files": [the full paths the implementers\' briefs said to read: the kit\'s guidance '
            'and the bindings its tasks called for], "stages": [what the kit has among '
            + ', '.join(f'"{s}"' for s in KIT_STAGES) + '] (schema 11)}, one per kit the run used; absent on a run with none (schema 6). A design kit '
            'that applied is listed with "stages": ["design"], "tasks": [] and "files": [], one that did not apply is '
            'not listed, and an entry without "stages" is read as having all three (schema 11). A design kit is '
            'listed in the record of the session it acted in: the plan record on the Full path, the run record on '
            'the Small path',
    'kit_checks': 'list of {"kit", "task": N (absent on a Small run), "result": '
                  + '|'.join(f'"{r}"' for r in KIT_RESULTS) + '}, each kit task\'s last check result; "couldnt_run" '
                  'is a task left "kit not verified" (schema 6)',
    'kit_check_runs': 'list of {"kit", "task": N (absent on a Small run), "attempt": N (1 for the first run of that '
                      'kit\'s checks on that task, counting up), "result": '
                      + '|'.join(f'"{r}"' for r in KIT_RESULTS) + ', "base_also": true (only on a failed attempt '
                      'whose every failure the task\'s base also has)}, in the order the checks ran; the retry after '
                      'a couldnt_run and the Full path\'s catch-up run are attempts of their own, the base re-run is '
                      'not; a task\'s last attempt agrees with its kit_checks entry, a failed attempt with base_also '
                      'agreeing with passed; absent on a run with no kit (schema 10)',
    'offers': 'list of {"skill", "outcome": ' + '|'.join(f'"{o}"' for o in OFFER_OUTCOMES)
              + ', "reason" (required for not_offered)}, one per offer answered before the record is written; plan '
              'records carry ' + ' and '.join(REQUIRED_OFFERS) + '. Schema 3; absent on older records',
    'categories': 'int, the version of the finding category list the labels use, as "category_list" below prints it '
                  '(schema 5)',
}

# List prices, dollars per million tokens: input, output, cache read, 5-minute cache write, 1-hour cache write.
# From https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-21.
PRICES = {
    'claude-fable-5-2': (8.0, 40.0, 0.2, 10.0, 16.0),
    'claude-fable-5-1': (10.0, 50.0, 0.25, 12.5, 20.0),
    'claude-fable-5': (10.0, 50.0, 1.0, 12.5, 20.0),
    'claude-opus-5-6': (4.0, 20.0, 0.2, 5.0, 8.0),
    'claude-opus-5-5': (4.0, 20.0, 0.2, 5.0, 8.0),
    'claude-opus-5': (5.0, 25.0, 0.5, 6.25, 10.0),
    'claude-opus-4-8': (5.0, 25.0, 0.5, 6.25, 10.0),
    'claude-sonnet-5-6': (2.0, 10.0, 0.1, 2.5, 4.0),
    'claude-sonnet-5-5': (2.0, 10.0, 0.1, 2.5, 4.0),
    'claude-sonnet-5': (2.0, 10.0, 0.2, 2.5, 4.0),
    'claude-sonnet-4-6': (3.0, 15.0, 0.3, 3.75, 6.0),
    'claude-haiku-5-5': (0.1, 0.5, 0.01, 0.125, 0.2),
    'claude-haiku-4-5': (1.0, 5.0, 0.1, 1.25, 2.0),
}
# A model priced by prompt length: the prompt size, in input, cache-read and cache-write tokens, over which a request
# pays the second prices, laid out as in PRICES. From the same page, read on 2026-12-22.
LONG_PROMPT = {
    'claude-haiku-5-5': (100000, (0.5, 2.5, 0.05, 0.625, 1.0)),
}
DATE_SUFFIX = re.compile(r'-\d{8}$')
ADVISOR_MODEL = 'claude-fable-5-1'  # for advisor iterations that name no model
# Report label, usage field.
TOKENS = (('input', 'input_tokens'), ('output', 'output_tokens'), ('cache_read', 'cache_read_input_tokens'),
          ('cache_write', 'cache_creation_input_tokens'))
# The phases --json splits a run's or session's spend into, in the order it lists them.
PHASES = ('design', 'plan_writing', 'plan_simplify', 'plan_review', 'implement', 'task_review', 'kit_review',
          'fix_check', 'simplify', 'final_review', 'final_fix_check', 'coordination', 'unattributed')
# The main session's phase from the last of these skills it loaded, and before any of them from the run's path.
SKILL_PHASES = {'brainstorming': 'design', 'writing-plans': 'plan_writing',
                'subagent-driven-development': 'coordination', 'executing-plans': 'implement',
                'test-driven-development': 'implement'}
PATH_PHASES = {'plan': 'design', 'full': 'coordination', 'small': 'implement'}
# A subagent's phase by its agent, for an agent that is no record step.
AGENT_PHASES = {'plan-writer': 'plan_writing'}

STOP_SHARE = 25.0
# The workflow's major changes (the UTC install day, title, PR ref naming the repo), oldest first, exported whole as
# --json's "changes": a merge that changes what a session or agent must do, or starts a measure the charts show, adds
# its row in the PR, its day set in the change that merges with it; a change to what a report or record carries is
# no row. A constant dated by a change reads its day from the row here through CHANGE_DAYS, so an install day is
# written once in the script.
CHANGES = (('2026-11-09', 'Parallel waves', 'claude-workflow#3'),
           ('2026-11-09', 'Skill offers and the template export', 'claude-workflow#6'),
           ('2026-11-10', 'Finding categories, validity and strengths', 'claude-workflow#10'),
           ('2026-11-10', 'Final reviewer on Opus at high, Fable at xhigh in risk areas', 'claude-workflow#22'),
           ('2026-11-10', 'Context cap, handoff chain and sweeper', 'claude-workflow#26'),
           ('2026-11-11', 'Final review pairs', 'claude-workflow#29'),
           ('2026-11-11', 'Implementer at medium, dated pin history, narrowed risk-area words', 'claude-workflow#28'),
           ('2026-11-12', 'Context cap hook and the no-offer warning', 'claude-workflow#34'),
           ('2026-11-12', 'Kits: topic packs with a design step, checks and review', 'claude-workflow#35'),
           ('2026-11-16', "The final review's unneeded items recorded as findings", 'claude-workflow#38'),
           ('2026-11-16', "A session's own review fixes take the fix-round commit subject", 'claude-workflow#39'),
           ('2026-11-17', "A ruled severity change keeps the reviewer's severity in the record", 'claude-workflow#49'),
           ('2026-11-17', 'Final reviewer back on Fable at high; the pair measure ends', 'claude-workflow#49'),
           ('2026-11-17', "The dispatch hook refuses a pair's second half again", 'claude-workflow#50'),
           ('2026-11-17', 'Sessions offer to archive themselves once their work is done', 'claude-workflow#50'),
           ('2026-11-17', 'Fable stages by pace; the all-model limit gets the same pace rule', 'claude-workflow#57'),
           ('2026-11-17', 'Goals and one change per session', 'claude-workflow#58'),
           ('2026-11-21', 'Sessions offer a kit that fits, in any project; the startup hook lists the kits', 'claude-workflow#61'),
           ('2026-11-22', 'Plan pairs: plan writing at medium and xhigh on the same spec', 'claude-workflow#62'),
           ('2026-11-22', 'A fix-check verdict gets a ledger line per finding', 'claude-workflow#63'),
           ('2026-11-22', 'Advisor trial ends', 'claude-workflow#65'),
           ('2026-11-23', 'Lean handoff; design and plan seats at medium effort', 'claude-workflow#67'),
           ('2026-11-28', 'A quota handoff to another account', 'claude-workflow#70'),
           ('2026-11-29', 'Lean agent start: tool lists, no CLAUDE.md at start, project rules read first',
            'claude-workflow#72'),
           ('2026-11-30', 'Build steps, stops, finding destinations and kit check attempts in the record',
            'claude-workflow#73'),
           ('2026-12-03', 'Context cap at 500K on Fable', 'claude-workflow#80'),
           ('2026-12-03', 'Goal names are one slug', 'claude-workflow#83'),
           ('2026-12-04', 'Replay benchmark for the final review', 'claude-workflow#86'),
           ('2026-12-04', 'The dispatch hook reads a handoff chain', 'claude-workflow#87'),
           ('2026-12-07', "Simplify's agents start lean", 'claude-workflow#90'),
           ('2026-12-11', 'Kits: design kits, several kits on one task, shared page lines, sites already served',
            'claude-workflow#91'),
           ('2026-12-18', "The kit offer is checked at the turn's end", 'claude-workflow#93'),
           ('2026-12-20', 'Skills check: /skills-check, its offer when due, and a search before every kit design',
            'claude-workflow#96'),
           ('2026-12-20', "A Full design takes the whole pipeline, and no skill removes an app session's worktree",
            'claude-workflow#97'),
           ('2026-12-20', 'A wave marker counts only as its own line under the task heading', 'claude-workflow#98'),
           ('2026-12-20', 'Plan pairs end', 'claude-workflow#95'),
           ('2026-12-22', 'Opus and Sonnet seats named without a version', 'claude-workflow#101'),
           ('2026-12-22', 'A late change is reviewed again, and a re-check counts every listed finding',
            'claude-workflow#106'),
           ('2026-12-22', 'Run and change summaries offered', 'claude-workflow#108'),
           ('2026-12-22', 'Only the widest due summary is offered', 'claude-workflow#109'),
           ('2026-12-23', 'Every run and change gets a recorded summary', 'claude-workflow#110'),
           ('2026-12-25', 'Design, plan and round 3 on Opus; stage 2 final review at xhigh', 'claude-workflow#115'),
           ('2026-12-26', 'Review seats on Opus and Sonnet; the Fable stages parked', 'claude-workflow#116'))
CHANGE_DAYS = {ref: day for day, _, ref in CHANGES}
# Seats that moved, by agent: (the last UTC day of the old pin, its model, its effort). A dispatch on or before that
# day passes on the old pin too, since the check reads today's pins, but a Fable row doesn't cover a run whose recorded
# stage had moved the seat off Fable. A seat a stage override ran on another model has a row for that one too. A row is
# never removed.
PAST_PINS = {'final-reviewer': [(CHANGE_DAYS['claude-workflow#22'], 'fable', 'high'),
                                (CHANGE_DAYS['claude-workflow#49'], 'opus', 'high'),
                                (CHANGE_DAYS['claude-workflow#116'], 'fable', 'high'),
                                (CHANGE_DAYS['claude-workflow#116'], 'opus', 'high')],
             'plan-reviewer': [(CHANGE_DAYS['claude-workflow#116'], 'fable', 'high')],
             'task-reviewer': [(CHANGE_DAYS['claude-workflow#116'], 'opus', 'high')],
             'implementer': [(CHANGE_DAYS['claude-workflow#28'], 'opus', 'high')],
             'implementer-escalated': [(CHANGE_DAYS['claude-workflow#115'], 'fable', 'high'),
                                       (CHANGE_DAYS['claude-workflow#115'], 'opus', 'high')],
             'summariser': [(CHANGE_DAYS['claude-workflow#110'], 'haiku', 'medium')]}
# CAP_OFFER_FROM, the day the context cap hook was installed, is copied in tests/test_report.py, whose
# test_json_exports_the_dated_workflow_changes ties the copy to the row it reads here: keep them the same.
CAP_OFFER_FROM = CHANGE_DAYS['claude-workflow#34']
# The day the Fable context cap was installed: a Fable call from it on is judged by FABLE_CAP.
FABLE_CAP_FROM = CHANGE_DAYS['claude-workflow#80']
# STAGES_BY_PACE_FROM, the day the stages by pace were installed, is copied in tests/test_report.py: keep them the same.
STAGES_BY_PACE_FROM = CHANGE_DAYS['claude-workflow#57']
# PLAN_EFFORT_FROM, the day the plan seat gained its effort, is copied in tests/test_report.py: keep them the same.
PLAN_EFFORT_FROM = CHANGE_DAYS['claude-workflow#67']
# OPUS_SEATS_FROM, the day the stage 1 plan seat moved to Opus, is copied in tests/test_report.py: keep them the same.
OPUS_SEATS_FROM = CHANGE_DAYS['claude-workflow#115']
# REPLAY_SEATS_FROM, the day the review seats left Fable and the stages were parked, is copied in
# tests/test_report.py: keep them the same.
REPLAY_SEATS_FROM = CHANGE_DAYS['claude-workflow#116']
# LEAN_START_FROM, the day agents started lean and read the project rules first, is copied in tests/test_report.py:
# keep them the same. A dispatch after that day (the day's earlier ones ran before the install) is warned when its
# start is over START_CAP tokens, or, when its agent is one of RULES_READERS, whose bodies tests/test_workflow_files.py
# ties, when it read no CLAUDE.md in a project that has one (lacks_rules).
LEAN_START_FROM = CHANGE_DAYS['claude-workflow#72']
START_CAP = 40_000
RULES_READERS = frozenset({'implementer', 'implementer-copy', 'implementer-escalated', 'task-reviewer', 'final-reviewer',
                           'plan-simplifier', 'plan-writer', 'plan-reviewer', 'simplifier'})
# SUMMARIES_FROM, the day every run's client summary began to be recorded, is copied in tests/test_report.py: keep them
# the same. A Small or Full record dated from it on is warned when it has none SUMMARY_GRACE_DAYS after its date.
SUMMARIES_FROM = CHANGE_DAYS['claude-workflow#110']
SUMMARY_GRACE_DAYS = 2
FIX_WINDOW_DAYS = 14
NEVER_CONSULT = ('task-reviewer', 'final-reviewer', 'plan-reviewer', 'plan-simplifier', 'fix-checker', 'sweeper',
                 'kit-reviewer', 'plan-writer', 'simplifier')
FINDINGS = ('critical', 'important', 'minor', 'unneeded')
KIT_FINDINGS = FINDINGS[:3]  # kit-reviewer has no unneeded count
VERDICTS = ('fixed', 'not_proportionate', 'open')
# Each dispatched step kind's report: its name in WARN lines, its count line and that line's keys.
COUNT_LINES = {'plan_simplify': ('plan simplify', 'Findings', ('cuts', 'flags')),
               'plan_review': ('plan review', 'Findings', ('findings',)),
               'task_review': ('review', 'Findings', FINDINGS), 'fix_check': ('fix-check', 'Verdicts', VERDICTS),
               'final_review': ('review', 'Findings', FINDINGS), 'final_fix_check': ('fix-check', 'Verdicts', VERDICTS),
               'kit_review': ('kit review', 'Findings', KIT_FINDINGS)}


def reported(f):
    """The severity the reviewer gave finding f: a review's counts are its report's, so a finding a ruling moved
    counts under this one."""
    return f['reported_severity'] or f['severity']


# What a step's findings add up to: the count each finding adds to, and the counts they make up. Fix-checks carry no
# findings.
ADDS_UP = {'plan_simplify': (lambda f: {'cut': 'cuts', 'flag': 'flags'}.get(f['kind']), ('cuts', 'flags')),
           'plan_review': (lambda f: 'findings', ('findings',)),
           'task_review': (reported, FINDINGS),
           'simplify': (lambda f: 'applied' if f['outcome'] in ('applied', 'fixed') else 'skipped',
                        ('applied', 'skipped')),
           'final_review': (reported, FINDINGS),
           'kit_review': (reported, KIT_FINDINGS)}
TEST_RESULTS = ('passed', 'failed', 'no_tests', 'couldnt_run', 'exempt')
SIMPLIFY_RAN = ('agents', 'inline', 'no')
NOTE_RE = re.compile(r'^Advisor: .+ \| changed: (yes|no) \| .*$', re.M)
SCRIPT_RE = re.compile(r'([^/\s"\']+\.(?:py|sh))')
WRAP_UP = 'mcp__ccd_turn__wrap_up'
START_SESSION = 'mcp__ccd_session__start_session'
USAGE_TOOL = 'mcp__ccd_session_mgmt__get_usage'
# A week's usage rate is usable from MIN_POINTS points, and its all-models fit from MIN_CHUNKS chunks of pairs, each
# chunk adding pairs until it rises CHUNK_POINTS points.
MIN_POINTS = 5
CHUNK_POINTS = 5
MIN_CHUNKS = 3
# A start_session brief that starts with this hands its run off to the new session, when its result names a session or
# a proposed task card the owner may start; the new session's first user row holds the brief.
HANDOFF_MARKER = re.compile(r'^Handoff \d+:')
# The text of the user row a subagent transcript gets when its session stops the agent.
INTERRUPTED = '[Request interrupted by user'
# A ledger line that hands a run off, a leading list marker allowed, and its label; with added_handoffs, copied in
# hooks/remind-context-cap.py: keep them the same.
LEDGER_HANDOFF = re.compile(r'^(?:[-*] )?(Handoff \d+):', re.M)
# A start_session result that names the session it started or the task card it proposed.
STARTED_OR_PROPOSED = re.compile(r'session_id: local_|task_id: task_')
# The session id a start_session result names.
SESSION_ID = re.compile(r'session_id: (local_[\w-]+)')
# The context cap in claude-md/agentic-workflow.md's **Context cap** bullet, FABLE_CAP and FABLE_COMPACT_AT its
# values on Fable, and what a handoff offer is and how far it moves the next one's threshold, copied in
# hooks/remind-context-cap.py: keep them the same.
CONTEXT_CAP = 300_000
FABLE_CAP = 500_000
OFFER_STEP = 50_000
COMPACT_AT = 450_000
FABLE_COMPACT_AT = 650_000
OFFER_LABEL = re.compile(r'hand[ -]?off|compact', re.I)
ASK_USER = 'AskUserQuestion'
OVER_CAP_CALLS = 50
SWEEP_READS = 5
# A tool call's class, which its result's characters count under: tool_class gives it.
TOOL_CLASSES = ('read', 'edit', 'run', 'bash_other', 'agent', 'mcp', 'other')
SWEEP_KINDS = ('inline', 'delegated')
GIT_READ = ('log', 'diff', 'status', 'show', 'branch', 'rev-parse', 'worktree', 'ls-files', 'blame', 'remote',
            'describe', 'stash', 'tag', 'merge-base', 'rev-list', 'shortlog', 'cat-file', 'check-ignore')
READ_VERBS = ('cat', 'sed', 'grep', 'rg', 'ls', 'find', 'head', 'tail', 'wc', 'stat', 'which', 'echo', 'tree', 'diff',
              'jq', 'awk', 'sort', 'uniq', 'file', 'du', 'df', 'date', 'realpath', 'basename', 'dirname', 'cut', 'tr',
              'printf', 'type', 'gh', 'curl', 'read')
RUN_VERBS = ('python', 'python3', '/usr/bin/python3', 'pytest', 'npm', 'pnpm', 'node', 'npx', 'make', 'uv', 'cargo',
             'go', 'php', 'composer', 'docker', 'bash', 'sh', 'zsh', 'timeout')
# What a Bash command is classed after: any leading cd.
BASH_PREFIX = re.compile(r'^(?:cd\s+[^;&]*?\s*(?:&&|;)\s*)*')
# The commands whose path arguments read_calls counts as files read; read is the read command of a prefix
# BASH_PREFIX strips.
FILE_READ_VERBS = ('cat', 'head', 'tail', 'less', 'sed', 'read')
HOME_WORD = re.compile(r'^(?:~|\$HOME|\$\{HOME\})(?=/|$)')  # a path word's leading home folder
HEALTH_DAYS = 7
UNRECORDED_GRACE = datetime.timedelta(hours=1)  # a session this fresh is not yet missing its run record
GIT_TIMEOUT = 30

# Copied from hooks/guard-agent-dispatch.py, since scripts can't import each other: keep them the same.
UNNAMED_TYPES = {None, '', 'general-purpose'}
# The openings of its refusal reasons, which an Agent call's error result holds.
GUARD_REASONS = {'no_model': "This dispatch has no model and no named agent",
                 'no_simplify': "No simplify since the last final review",
                 'no_plan_simplify': "No plan-simplifier since the last plan review"}
SIMPLIFY_COMMAND = re.compile(r'\s*(<command-message>.*?</command-message>\s*)?<command-name>/simplify</command-name>', re.S)
# A general-purpose or untyped dispatch is a final review when its description says so, and is not a fix wave or a
# fix-check of one.
FINAL_REVIEW_DESCRIPTION = re.compile(r'final[ -]review', re.I)
NOT_FINAL_REVIEW = re.compile(r'fix|check', re.I)
# The same for plan reviews and plan simplifies, which NOT_FINAL_REVIEW also excludes: a check that only mentions
# plan-simplifier is not a plan simplify.
PLAN_REVIEW_DESCRIPTION = re.compile(r'plan[ -](re-?)?review', re.I)
PLAN_SIMPLIFY_DESCRIPTION = re.compile(r'plan[ -]simplif', re.I)
# A kit-reviewer dispatch whose description starts with this is a fix-check of its earlier findings.
KIT_RECHECK = re.compile(r'\s*re-?check', re.I)
# Health check: a general-purpose dispatch with one of these descriptions did a named agent's job.
TASK_REVIEW = re.compile(r're-?review|review task|task \d+ review|(spec|quality|code quality) review', re.I)
NAMED_ROLE = re.compile(r'implement|plan review|fix-?check|final[ -]review|' + TASK_REVIEW.pattern, re.I)
WORKFLOW_TYPES = ('implementer', 'implementer-copy', 'implementer-escalated', 'final-reviewer')
SEVERITY = re.compile(r'[#*_\s\d.)-]*(critical|important|minor)\b', re.I)
NOT_PROPORTIONATE = 'fixed, not proportionate'
CONVENTIONS = '## Code conventions'
WAVE_MERGE_SUBJECT = 'merge: task '  # wave.py merge's commit subject, 'merge: task %d': keep them the same
FIX_GROWTH_SLACK = 20  # lines; a recorded fix_added is off when it misses git's by more than this and by over 50%
NOT_FOUND = re.compile(r"Agent type '([^']*)' not found")
STARTUP_TAG = b'<karpathy-guidelines-session-start>'
# The session-start hook's using-superpowers block: the skill is in context without a Skill call.
SUPERPOWERS_TAG = b'<using-superpowers-session-start>'
RUN_LOG = 'workflow-log.jsonl'
# Only lines matching this can hold a dispatch, a simplify call, a record write, the startup block, an error, a skill
# load (the hook's using-superpowers block included, which it prints alone when the karpathy file is unreadable), a
# typed trigger, a spec or plan write, a session title, a handoff, a compaction, a handoff offer, a turn end, the
# Stop hook's blocking error before it, a goal line or a ledger handoff line. A typed command shows as
# <command-name>/name</command-name>.
HEALTH_NEEDLES = (b'"Agent"', b'simplify', b'workflow-log.jsonl', b'karpathy-guidelines-session-start',
                  b'using-superpowers-session-start',
                  b'"is_error":true', b'"is_error": true', b'Base directory for this skill', b'rill me',
                  b'command-name', b'docs/superpowers/', b'"custom-title"', b'start_session',
                  b'isCompactSummary', b'wrap_up', b'AskUserQuestion', b'stop_hook_summary', b'hook_blocking_error',
                  b'"Goal:', b'\\nGoal:', b'Handoff ') + ((b'docs\\\\superpowers',) if WINDOWS else ())
SKILL_LOADED = 'Base directory for this skill: '
SPECS_AND_PLANS = {'spec': 'docs/superpowers/specs/', 'plan': 'docs/superpowers/plans/'}
GOAL_LINE = re.compile(r'^Goal: *(.+?) *$', re.M)  # plain only, so a plan header's **Goal:** line is never a goal
GOAL_REMARK = re.compile(r'\s*\([^()]*\)$')
GOAL_NONE = re.compile(r'none(?![\w-])', re.I)
GOAL_SLUG = re.compile(r'[\w-]*[^\W_][\w-]*')  # one slug with at least one letter or digit


def command_re(name):
    """A typed /name command, in SIMPLIFY_COMMAND's shape; name is a pattern, spliced in as it is."""
    return re.compile(SIMPLIFY_COMMAND.pattern.replace('/simplify', '/' + name), re.S)


def bash_head(command):
    """A Bash command with the leading prefixes BASH_PREFIX matches stripped."""
    return BASH_PREFIX.sub('', command.lstrip())


def norm_path(path, windows=WINDOWS):
    """path as this OS compares it: unchanged off Windows; on Windows with each \\ as /, a leading Git Bash drive
    (/c) as c: and casefolded. For comparing only: output prints a path as read."""
    if not windows:
        return path
    return MSYS_DRIVE.sub(r'\1:', path.replace('\\', '/')).casefold()


def tool_class(name, inp, windows=WINDOWS):
    """A tool call's TOOL_CLASSES class, from its name and its input dict. A Bash call is classed by its first command
    after BASH_PREFIX: a git one by its subcommand, else by its first word; on Windows a quoted first word is read up to
    its closing quote, and one naming a path by its base name less any .exe."""
    if name in ('Read', 'Grep', 'Glob'):
        return 'read'
    if name in ('Edit', 'Write', 'NotebookEdit'):
        return 'edit'
    if name == 'Agent':
        return 'agent'
    if isinstance(name, str) and name.startswith('mcp__'):
        return 'mcp'
    if name != 'Bash':
        return 'other'
    head = bash_head(field(inp, 'command', str, ''))
    words = head.split()
    first = words[0] if words else ''
    if windows:
        quoted = re.match(r'(["\'])(.*?)\1', head)
        first = quoted.group(2) if quoted else first
        if '/' in first or '\\' in first:
            first = re.sub(r'\.exe$', '', re.split(r'[/\\]', first)[-1])
    if first == 'git':
        return 'read' if words[1:2] and words[1] in GIT_READ else 'bash_other'
    return 'read' if first in READ_VERBS else 'run' if first in RUN_VERBS else 'bash_other'


# What a typed row can hold that calls for a skill, and that skill. A command pattern is tried with match, a phrase
# with search.
TYPED_TRIGGERS = (
    (re.compile(r'\bgrill me\b', re.I), 'grill-me'),
    (command_re('grill-me'), 'grill-me'),
)
# A typed slash command, tried with match: its name only, never its arguments.
COMMAND = command_re(r'(?P<name>[^<]+)')
# The skills a schema 2 record's run window must load, by its path.
REQUIRED_SKILLS = (('plan', 'brainstorming'), ('plan', 'writing-plans'), ('full', 'subagent-driven-development'))
# What shows a skill's outcome: a spec or plan written, the record's simplify counts or failing-test results, or a run
# record written.
SKILL_OUTCOMES = {'brainstorming': 'spec', 'writing-plans': 'plan', 'simplify': 'simplify',
                  'test-driven-development': 'failing_test', 'subagent-driven-development': 'record'}
# The stage table's model and effort for a run's main session, by the record's path and stage; None is the owner's
# choice. PAST_RECOMMENDED is the table before STAGES_BY_PACE_FROM, PACE_RECOMMENDED the table from it until
# PLAN_EFFORT_FROM, when the plan seat gained its effort, PLAN_EFFORT_RECOMMENDED the table from then until
# OPUS_SEATS_FROM, when the stage 1 plan seat moved to Opus, OPUS_SEATS_RECOMMENDED the table from then until
# REPLAY_SEATS_FROM, and RECOMMENDED the table since, with the stages parked: every stage reads the same, and
# model_totals judges a run that recorded none as stage 1; stage_tables says which a run's day reads. A difference is
# counted; from STAGES_BY_PACE_FROM, a main session on Fable where its stage, from 2 on, calls for Opus is warned.
PAST_RECOMMENDED = {'full': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
                    'plan': {'1': 'fable', '2': 'fable', '3': 'opus', 'out': 'opus'},
                    'small': {'1': None, '2': 'opus', '3': 'opus', 'out': 'opus'}}
PACE_RECOMMENDED = {'full': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
                    'plan': {'1': 'fable', '2': 'opus', '3': 'opus', 'out': 'opus'},
                    'small': {'1': None, '2': 'opus', '3': 'opus', 'out': 'opus'}}
PLAN_EFFORT_RECOMMENDED = {'full': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
                           'plan': {'1': 'fable/medium', '2': 'opus/medium', '3': 'opus/medium', 'out': 'opus/medium'},
                           'small': {'1': None, '2': 'opus', '3': 'opus', 'out': 'opus'}}
OPUS_SEATS_RECOMMENDED = {'full': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
                          'plan': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
                          'small': {'1': None, '2': 'opus', '3': 'opus', 'out': 'opus'}}
RECOMMENDED = {'full': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
               'plan': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium'),
               'small': dict.fromkeys(('1', '2', '3', 'out'), 'opus/medium')}
# Each stage table with its install day, oldest first; the first has none.
STAGE_TABLES = ((None, PAST_RECOMMENDED), (STAGES_BY_PACE_FROM, PACE_RECOMMENDED),
                (PLAN_EFFORT_FROM, PLAN_EFFORT_RECOMMENDED), (OPUS_SEATS_FROM, OPUS_SEATS_RECOMMENDED),
                (REPLAY_SEATS_FROM, RECOMMENDED))
JSON_VERSION = 1
CACHE_VERSION = 24
STATE_VERSION = 1
CACHE_DIR = None  # the parse cache's folder; main sets it from --cache, and leaves it None under --no-cache
KITS_DIR = None  # the installed kits' folder; main sets it from --kits
# Copied from scripts/replay.py's --root default, since scripts can't import each other: keep them the same.
REPLAY_ROOT = os.path.expanduser('~/.claude/workflow-replay')  # the replay benchmark's root; main sets it from --replay
GRIDS = {}  # account key -> (timestamps, minute resets) of its readings whose reset parses; report_data sets it first
RATES = {}  # rates_of(totals.usage), which report_data sets first thing; empty until then, so every estimate is null
NO_FABLE = set()  # (account key, week ISO date) of each account week with no Fable limit; report_data sets it with RATES
WEEK = datetime.timedelta(days=7)
LIMITS = ('fable_pct', 'all_pct')  # the two estimated shares of the weekly limits
POINTS = ('fable_points', 'all_points')  # a run's two record points


def parse_time(value):
    """Aware UTC datetime from an ISO 8601 string or YYYY-MM-DD, or None."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace('Z', '+00:00')
    try:
        t = datetime.datetime.fromisoformat(text)
    except ValueError:
        try:
            # Python 3.9's fromisoformat needs the offset's colon: +0100 reads as +01:00.
            t = datetime.datetime.fromisoformat(re.sub(r'([+-]\d\d)(\d\d)$', r'\1:\2', text))
        except ValueError:
            try:
                t = datetime.datetime.strptime(text[:19], '%Y-%m-%dT%H:%M:%S')
            except ValueError:
                return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t.astimezone(datetime.timezone.utc)


def stamp(t):
    """t in the transcripts' timestamp form, YYYY-MM-DDTHH:MM:SS.mmmZ in UTC, so it compares as a string with theirs."""
    t = t.astimezone(datetime.timezone.utc)
    return t.strftime('%Y-%m-%dT%H:%M:%S.') + f'{t.microsecond // 1000:03d}Z'


def week_start(t):
    """Start of the week containing t; weeks run from Sunday 07:00 UTC."""
    shifted = t - datetime.timedelta(hours=7)
    days_since_sunday = (shifted.weekday() + 1) % 7
    day = shifted.date() - datetime.timedelta(days=days_since_sunday)
    return datetime.datetime(day.year, day.month, day.day, 7, tzinfo=datetime.timezone.utc)


def is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def num(value):
    return value if is_num(value) else 0


def field(obj, key, kind, default):
    """obj[key] when it has the expected type, else default. A bool is never an int, as in num."""
    value = obj.get(key)
    return value if isinstance(value, kind) and not (kind is int and isinstance(value, bool)) else default


def kind_costs(u, model):
    """The list price of each token kind of usage u on model, keyed as TOKENS labels them, or None for a model PRICES
    lacks. Cache writes are priced by lifetime when u['cache_creation'] splits them, else all at the 5-minute rate; a
    usage whose prompt is over its model's LONG_PROMPT threshold takes that row's prices."""
    name = DATE_SUFFIX.sub('', model)
    prices = PRICES.get(name)
    if prices is None:
        return None
    long_prompt = LONG_PROMPT.get(name)
    if long_prompt and context_tokens([u]) > long_prompt[0]:
        prices = long_prompt[1]
    p_input, p_output, p_read, p_5m, p_1h = prices
    split = u.get('cache_creation')
    if isinstance(split, dict):
        write_5m, write_1h = num(split.get('ephemeral_5m_input_tokens')), num(split.get('ephemeral_1h_input_tokens'))
    else:
        write_5m, write_1h = num(u.get('cache_creation_input_tokens')), 0
    return {'input': num(u.get('input_tokens')) * p_input / 1e6, 'output': num(u.get('output_tokens')) * p_output / 1e6,
            'cache_read': num(u.get('cache_read_input_tokens')) * p_read / 1e6,
            'cache_write': (write_5m * p_5m + write_1h * p_1h) / 1e6}


def cost(u, model):
    """The list price of usage u on model, the sum of its kind_costs, or None for a model PRICES lacks."""
    kinds = kind_costs(u, model)
    return None if kinds is None else sum(kinds.values())


def context_tokens(own):
    """The context of a call: the input, cache-read and cache-write tokens of the largest of its own iterations own,
    each of which samples over the whole prefix."""
    return max((sum(num(i.get(name)) for label, name in TOKENS if label != 'output') for i in own), default=0)


def read_jsonl(path, stats):
    """Yield the JSON objects in a file, counting lines that don't parse as objects."""
    try:
        f = open(path, 'rb')
    except OSError:
        return
    with f:
        for raw in f:
            if raw.isspace():
                continue
            try:
                row = json.loads(raw)
            except (ValueError, RecursionError):
                row = None
            if not isinstance(row, dict):
                stats['skipped'] += 1
                continue
            yield row


def usage_iterations(msg):
    """A message's usage dict and the dict items of its iterations."""
    usage = field(msg, 'usage', dict, {})
    return usage, [i for i in usage.get('iterations') or [] if isinstance(i, dict)]


def pct_entry(value):
    """A fresh fable_pct and all_pct both value, with an empty pct_by_account."""
    return dict(dict.fromkeys(LIMITS, value), pct_by_account=[])


def week_of(timestamp, account):
    """The start of the week of the account with key account holding a transcript timestamp, or None when it does not
    parse: with a grid in GRIDS for account, its reset at or before the timestamp, else its first, stepped back by
    whole weeks to at or before it; else its week_start."""
    t = parse_time(timestamp)
    if t is None:
        return None
    if account not in GRIDS:
        return week_start(t)
    times, resets = GRIDS[account]
    r = resets[max(bisect.bisect_right(times, timestamp) - 1, 0)]
    return r - math.ceil((r - t) / WEEK) * WEEK


def split_iterations(msg):
    """A message's executor's own iterations, its usage itself when it has none, and its advisor iterations, each
    paired with its model, ADVISOR_MODEL when it names none; fallback iterations are in neither."""
    usage, iterations = usage_iterations(msg)
    own = [i for i in iterations if i.get('type') == 'message'] if iterations else [usage]
    return own, [(i, field(i, 'model', str, '') or ADVISOR_MODEL)
                 for i in iterations if i.get('type') == 'advisor_message']


class Transcripts:
    def __init__(self, since, now, keep=None, shared=None, phase_of=None):
        """A row counts when it is in since..now and keep is None or keep(its timestamp) is true. With shared, the
        message ids, tool call and result ids and advisor failures already counted are shared's, so each counts once
        across the instances. With phase_of(path, timestamp), the phase of a message counted from a row of the
        transcript at path, each message also counts in its phase."""
        self.since = since
        self.now = now
        self.keep = keep
        self.phase_of = phase_of
        self.phases = {}
        self.advisor_ids = shared.advisor_ids if shared else set()
        self.spent_ids = shared.spent_ids if shared else set()
        self.tokens = {label: 0 for label, _ in TOKENS}
        self.advisor_cost = 0.0
        self.advisor_pct = pct_entry(0.0)
        self.models = {}
        self.unpriced = shared.unpriced if shared else set()  # the models, DATE_SUFFIX stripped, used with no price
        self.efforts = {}
        self.by_role = {}
        self.failed_ids = shared.failed_ids if shared else set()
        self.failed = {}
        self.notes = 0
        self.changed = 0
        self.missing = 0
        self.week_advisor = {}
        self.week_fable = {}
        self.hooks = {}
        self.tool_ids = shared.tool_ids if shared else set()
        self.result_ids = shared.result_ids if shared else set()
        self.main_calls = 0
        self.contexts = []  # (timestamp, context_tokens, model) of each counted main transcript message, in file order
        self.start_context = None  # the first nonzero context of a counted message, None when none had one
        self.tool_results = dict.fromkeys(TOOL_CLASSES, 0)  # main transcript tool results' characters, by call class
        self.calls = []  # (class, file, timestamp) of each main transcript tool call, in file order
        self.call_class = {}  # a main transcript tool call's id -> its class
        self.typed = 0
        self.ask_user = 0
        self.wrap_up_ask = 0
        self.assistant_rows = 0  # the assistant rows counted, before the dedup by message id
        self.last = None  # the greatest timestamp of the rows read, the since/now filter aside
        self.accounts = {}  # the account keys of the kept rows, as keys in order of first kept row

    def read_file(self, path, role, stats):
        if stale(path, self.since):
            return
        main = role is None
        file_calls = 0
        file_notes = set()
        # A message split across rows sharing its id counts once, in the unit whose window and since..now range hold
        # its row with the most output tokens among all the file's rows, and nowhere when that row is out of range.
        file_spend = {}
        parsed = file_usage(path)
        stats['skipped'] += parsed['skipped']
        has_origin = parsed['has_origin']
        if parsed['last'] is not None and (self.last is None or parsed['last'] > self.last):
            self.last = parsed['last']
        typed_human = typed_plain = 0
        for row, org in zip(parsed['rows'], row_orgs(path)):
            t = parse_time(row.get('timestamp'))
            in_range = t is None or not (self.since is not None and t < self.since or self.now is not None and t > self.now)
            kind = row.get('type')
            kept = in_range and (self.keep is None or self.keep(row['timestamp']))
            phase = self.phase_of(path, row['timestamp']) if kept and kind == 'assistant' and self.phase_of else None
            account = account_key(org)
            if kind == 'assistant':
                self.pick_spend(row, kept, file_spend, phase, main, account)
            if not kept:
                continue
            self.accounts.setdefault(account)
            if kind == 'assistant':
                self.assistant_rows += 1
                file_calls += self.assistant(row, t, role, main, file_notes, phase, account)
            elif kind == 'attachment':
                self.hook(row.get('attachment'))
            elif kind == 'user' and main and 'results' in row:
                for result in row['results']:
                    tid = result['tool_use_id']
                    if tid:
                        if tid in self.result_ids:
                            continue
                        self.result_ids.add(tid)
                    self.tool_results[self.call_class.get(tid, 'other')] += result['chars']
            elif kind == 'user' and main:
                if row['human']:
                    typed_human += 1
                else:
                    typed_plain += 1
        for mid, (_, model, own, kept, phase, timestamp, account) in file_spend.items():
            if kept and mid not in self.spent_ids:
                self.spent_ids.add(mid)
                self.count(model, own, phase, main, timestamp, account)
        # Transcripts since Claude Code 2.1.187 mark typed rows origin.kind "human"; rows without it there are
        # injected (reminders, task notifications, resumes). Older transcripts have no origin at all.
        self.typed += typed_human if has_origin else typed_plain
        self.notes += len(file_notes)
        self.changed += sum(1 for _, _, changed in file_notes if changed == 'yes')
        self.missing += max(0, file_calls - len(file_notes))

    def count(self, model, own, phase, main, timestamp, account):
        """Spend a message's own iterations, made on the account with key account, in phase, in the week of its
        timestamp, keep the first nonzero context as start_context, and in a main transcript add its context."""
        self.spend(model, own, timestamp, phase, account)
        context = context_tokens(own)
        if self.start_context is None:
            self.start_context = context or None
        if main:
            self.contexts.append((timestamp, context, model))

    def pick_spend(self, row, kept, file_spend, phase, main, account):
        """Count an assistant row's own iterations now, in phase, and in a main transcript its context, when it has no
        message id and kept is true, else keep it in file_spend when it is its message's row with the most output
        tokens so far."""
        msg = row.get('message')
        if not isinstance(msg, dict):
            return
        mid = msg.get('id')
        model = field(msg, 'model', str, '')
        # The executor's own sampling; advisor and fallback iterations are counted apart.
        own, _ = split_iterations(msg)
        timestamp = field(row, 'timestamp', str, None)
        if not mid:
            if kept:
                self.count(model, own, phase, main, timestamp, account)
            return
        output = sum(num(i.get('output_tokens')) for i in own)
        if mid not in file_spend or output > file_spend[mid][0]:
            file_spend[mid] = (output, model, own, kept, phase, timestamp, account)

    def assistant(self, row, t, role, main, file_notes, phase, account):
        msg = row.get('message')
        if not isinstance(msg, dict):
            return 0
        mid = msg.get('id')
        model = field(msg, 'model', str, '')
        on_fable = model.startswith('claude-fable')
        week = week_start(t) if t is not None else None
        content = field(msg, 'content', list, [])
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get('type')
            if btype == 'text' and isinstance(block.get('text'), str):
                for m in NOTE_RE.finditer(block['text']):
                    file_notes.add((mid, m.group(0), m.group(1)))
            elif btype == 'advisor_tool_result':
                self.advisor_result(block)
            elif btype == 'tool_use' and main:
                self.main_tool_use(block, field(row, 'timestamp', str, None))
        _, advisor = split_iterations(msg)
        effort = row.get('effort')
        if isinstance(effort, str):
            efforts = self.efforts.setdefault(model, {})
            efforts[effort] = efforts.get(effort, 0) + 1
        if not mid or mid in self.advisor_ids:
            return 0
        if not advisor:
            return 0
        self.advisor_ids.add(mid)
        label = (role or 'main') + (' on Fable' if on_fable else '')
        flagged = on_fable or role in NEVER_CONSULT
        entry = self.by_role.setdefault(label, [0, flagged])
        for i, advisor_model in advisor:
            entry[0] += 1
            for token, name in TOKENS:
                self.tokens[token] += num(i.get(name))
            dollars = cost(i, advisor_model)
            if dollars is None:
                self.note_unpriced(advisor_model, [i])
            spent = dollars or 0.0
            advisors = [self.advisor_pct]
            if phase is not None:
                phase_advisor = self.phase(phase)['advisor']
                phase_advisor['calls'] += 1
                phase_advisor['cost'] += spent
                advisors.append(phase_advisor)
            self.add_pct(advisors, advisor_model, dollars, week_of(row['timestamp'], account), account)
            self.advisor_cost += spent
            if week is not None:
                self.week_advisor[week] = self.week_advisor.get(week, 0.0) + spent
        return len(advisor)

    def spend(self, model, own, timestamp, phase, account):
        """Count the executor's own iterations own on model, made at timestamp on the account with key account, in
        phase when it is not None, and on Fable toward its week's Fable use."""
        if model not in self.models:
            priced = cost({}, model)
            self.models[model] = dict({label: 0 for label, _ in TOKENS}, cost=priced, **pct_entry(0.0))
        entry, part = self.models[model], None
        if phase is not None:
            part = self.phase(phase)['models'].get(model)
            if part is None:
                start = None if entry['cost'] is None else 0.0
                part = self.phases[phase]['models'][model] = dict(
                    {label: 0 for label, _ in TOKENS}, cost=start, cost_by_kind=kind_costs({}, model),
                    **pct_entry(0.0))
        entries = [entry] if part is None else [entry, part]
        for i in own:
            for token, name in TOKENS:
                n = num(i.get(name))
                for e in entries:
                    e[token] += n
        if entry['cost'] is None:
            if self.note_unpriced(model, own):
                self.add_pct(entries, model, None, week_of(timestamp, account), account)
            return
        spent = 0.0
        for i in own:
            kinds = kind_costs(i, model)
            spent += sum(kinds.values())
            if part is not None:
                for kind, dollars in kinds.items():
                    part['cost_by_kind'][kind] += dollars
        for e in entries:
            e['cost'] += spent
        self.add_pct(entries, model, spent, week_of(timestamp, account), account)
        t = parse_time(timestamp) if model.startswith('claude-fable') else None
        if t is not None:
            week = week_start(t)
            self.week_fable[week] = self.week_fable.get(week, 0.0) + spent

    def add_pct(self, entries, model, dollars, week, account):
        """Add dollars spent on model in week, an account week of the account with key account, None when unpriced, to
        each entry's pct_by_account entry of that account at that account week's RATES, and refold the entry: a Fable
        dollar counts toward both limits, any other only toward all models, and none toward Fable in a NO_FABLE week. A
        limit whose share is unknown becomes None and stays None."""
        day = week.date().isoformat() if week is not None else None
        rates = RATES.get((account, day))
        fable_rate, all_fable_rate, all_other_rate = rates or (None, None, None)

        def share(rate):
            return None if dollars is None or rate is None else dollars / rate

        if model.startswith('claude-fable'):
            shares = {'fable_pct': share(fable_rate), 'all_pct': share(all_fable_rate)}
        else:
            shares = {'fable_pct': None if dollars is None else 0.0, 'all_pct': share(all_other_rate)}
        if (account, day) in NO_FABLE:
            shares['fable_pct'] = None
        for e in entries:
            part = next((p for p in e['pct_by_account'] if p['account'] == account), None)
            if part is None:
                part = {'account': account, **dict.fromkeys(LIMITS, 0.0)}
                e['pct_by_account'].append(part)
            for limit, value in shares.items():
                part[limit] = None if part[limit] is None or value is None else part[limit] + value
            e.update(fold_by({p['account']: p for p in e['pct_by_account']}, LIMITS, 'pct_by_account'))

    def note_unpriced(self, model, own):
        """Note model, which PRICES lacks, as used when any of the usages own has a token, and say whether it was."""
        used = any(num(i.get(name)) for i in own for _, name in TOKENS)
        if model and used:
            self.unpriced.add(DATE_SUFFIX.sub('', model))
        return used

    def phase(self, name):
        """The models and advisor counted in phase name so far."""
        return self.phases.setdefault(name, {'models': {}, 'advisor': {'calls': 0, 'cost': 0.0, **pct_entry(0.0)}})

    def phase_list(self):
        """The phases value of --json: one entry per phase that counted a message, in PHASES order."""
        return [dict(name=name, **self.phases[name], **unit_pct(self.phases[name]['models'], self.phases[name]['advisor']))
                for name in PHASES if name in self.phases]

    def advisor_result(self, block):
        tid = block.get('tool_use_id')
        if tid and tid in self.failed_ids:
            return
        contents = block.get('content')
        for c in contents if isinstance(contents, list) else [contents]:
            if isinstance(c, dict) and c.get('error_code'):
                if tid:
                    self.failed_ids.add(tid)
                code = str(c['error_code'])
                self.failed[code] = self.failed.get(code, 0) + 1

    def main_tool_use(self, block, timestamp):
        tid = block.get('id')
        if tid:
            if tid in self.tool_ids:
                return
            self.tool_ids.add(tid)
            self.call_class[tid] = block['cls']
        self.main_calls += 1
        self.calls.append((block['cls'], block['file'], timestamp))
        name = block.get('name')
        inp = field(block, 'input', dict, {})
        if name == 'AskUserQuestion':
            self.ask_user += 1
        elif name == WRAP_UP and isinstance(inp.get('ask'), str) and inp['ask'].strip():
            self.wrap_up_ask += 1

    @staticmethod
    def is_typed(row):
        if row.get('isMeta'):
            return False
        msg = row.get('message')
        content = msg.get('content') if isinstance(msg, dict) else None
        if isinstance(content, str):
            return bool(content.strip())
        if isinstance(content, list) and content:
            return all(isinstance(b, dict) and b.get('type') == 'text' for b in content)
        return False

    @staticmethod
    def typed_by_owner(row):
        """Whether a typed row is the owner's: one with an origin only when its kind is "human", one without unless it
        is a compaction summary, which quotes typed text that was not typed again."""
        origin = row.get('origin')
        return Transcripts.is_typed(row) and (origin.get('kind') == 'human' if isinstance(origin, dict)
                                              else not row.get('isCompactSummary'))

    def hook(self, att):
        if not isinstance(att, dict) or att.get('type') != 'hook_success':
            return
        try:
            out = json.loads(att.get('stdout') or '')
        except (ValueError, TypeError, RecursionError):
            return
        spec = out.get('hookSpecificOutput') if isinstance(out, dict) else None
        if not isinstance(spec, dict):
            return
        decision = spec.get('permissionDecision')
        if decision not in ('ask', 'deny'):
            return
        command = field(att, 'command', str, '')
        found = SCRIPT_RE.findall(command)
        name = found[-1] if found else (command or str(att.get('hookName') or 'unknown'))
        reason = spec.get('permissionDecisionReason')
        key = (name, decision, reason if isinstance(reason, str) else '')
        self.hooks[key] = self.hooks.get(key, 0) + 1


def usage_rows(path):
    """What Transcripts.read_file reads of the transcript at path, in one pass: {'rows', 'has_origin', 'last',
    'first', 'cwd', 'skipped'}. A row keeps only the fields read_file reads, a text block only its notes, a tool_use
    block also its tool_class and its file, a user row's tool_result blocks their id and characters, and the reading
    of one answering an earlier USAGE_TOOL call when it parses, and a row it ignores is dropped; has_origin is
    whether any row has an origin, last the greatest row timestamp, first the least, cwd the cwd of the first row
    with a non-empty string one, and skipped the lines that are not objects. Each kept row's org is the organisation
    of the latest credential_org row before it in file order, else of the file's first, else None; orgs is
    [(timestamp, org)] of the credential_org rows in file order."""
    stats = {'skipped': 0}
    rows, has_origin, last, first, cwd = [], False, None, None, None
    orgs, kept_orgs = [], []  # kept_orgs: each kept row's org so far, None before the first credential_org row
    usage_calls = set()  # the ids of the USAGE_TOOL calls read so far
    for row in read_jsonl(path, stats):
        has_origin = has_origin or isinstance(row.get('origin'), dict)
        timestamp = row.get('timestamp')
        if isinstance(timestamp, str):
            last, first = max(last or timestamp, timestamp), min(first or timestamp, timestamp)
        if cwd is None and isinstance(row.get('cwd'), str) and row['cwd']:
            cwd = row['cwd']
        kind, msg, att = row.get('type'), row.get('message'), row.get('attachment')
        if (kind == 'attachment' and isinstance(att, dict) and att.get('type') == 'credential_org'
                and isinstance(att.get('organizationUuid'), str)):
            orgs.append((timestamp, att['organizationUuid']))
        elif kind == 'assistant' and isinstance(msg, dict):
            content = []
            for block in field(msg, 'content', list, []):
                btype = block.get('type') if isinstance(block, dict) else None
                if btype == 'text' and isinstance(block.get('text'), str):
                    notes = [m.group(0) for m in NOTE_RE.finditer(block['text'])]
                    if notes:
                        content.append({'type': btype, 'text': '\n'.join(notes)})
                elif btype == 'advisor_tool_result':
                    items = block.get('content')
                    content.append({'type': btype, 'tool_use_id': block.get('tool_use_id'),
                                    'content': [{'error_code': c['error_code']}
                                                for c in (items if isinstance(items, list) else [items])
                                                if isinstance(c, dict) and c.get('error_code')]})
                elif btype == 'tool_use':
                    name, inp = block.get('name'), field(block, 'input', dict, {})
                    if name == USAGE_TOOL and isinstance(block.get('id'), str):
                        usage_calls.add(block['id'])
                    ask = inp.get('ask')
                    content.append({'type': btype, 'id': block.get('id'), 'name': name,
                                    'input': {'ask': ask} if name == WRAP_UP and isinstance(ask, str) else {},
                                    'cls': tool_class(name, inp),
                                    'file': field(inp, 'notebook_path' if name == 'NotebookEdit' else 'file_path',
                                                  str, None)
                                    if name in ('Read', 'Edit', 'Write', 'NotebookEdit') else None})
            rows.append({'type': kind, 'timestamp': timestamp, 'effort': row.get('effort'),
                         'message': {'id': msg.get('id'), 'model': msg.get('model'), 'usage': msg.get('usage'),
                                     'content': content}})
        elif (kind == 'attachment' and isinstance(att, dict) and att.get('type') == 'hook_success'
              and 'permissionDecision' in field(att, 'stdout', str, '')):
            rows.append({'type': kind, 'timestamp': timestamp,
                         'attachment': {key: att.get(key) for key in ('type', 'stdout', 'command', 'hookName')}})
        elif kind == 'user' and Transcripts.typed_by_owner(row):
            rows.append({'type': kind, 'timestamp': timestamp, 'human': isinstance(row.get('origin'), dict)})
        elif kind == 'user' and isinstance(msg, dict):
            results = []
            for block in field(msg, 'content', list, []):
                if isinstance(block, dict) and block.get('type') == 'tool_result':
                    tid = field(block, 'tool_use_id', str, None)
                    result = {'type': 'tool_result', 'tool_use_id': tid,
                              'chars': sum(map(len, result_texts(block.get('content'))))}
                    found = usage_reading(result_text(block)) if tid in usage_calls else None
                    if found is not None:
                        result['reading'] = found
                    results.append(result)
            if results:
                rows.append({'type': kind, 'timestamp': timestamp, 'results': results})
        kept_orgs += [orgs[-1][1] if orgs else None] * (len(rows) - len(kept_orgs))
    for row, org in zip(rows, kept_orgs):
        row['org'] = org or (orgs[0][1] if orgs else None)
    return {'rows': rows, 'has_origin': has_origin, 'last': last, 'first': first, 'cwd': cwd, 'orgs': orgs,
            'skipped': stats['skipped']}


def usage_reading(text):
    """{'fable', 'all', 'plan', 'reset'} of the text of a USAGE_TOOL result: the int percentUsed of the windows
    labelled with Fable, None without one, and with all models, the plan's name and the all-models window's resetsAt
    when they are strings; None when it does not parse, its plan's status is not "ok", the all-models window is
    missing or a percentUsed is not an int."""
    try:
        plan = json.loads(text)['plan']
        windows = plan['windows'] if plan['status'] == 'ok' else []
        fable, every = (next((w for w in windows if word in w['label']), None) for word in ('Fable', 'all models'))
        found = {'fable': fable and fable['percentUsed'], 'all': every['percentUsed'],
                 'plan': field(plan, 'plan', str, None), 'reset': field(every, 'resetsAt', str, None)}
    except (ValueError, LookupError, TypeError, RecursionError):
        return None
    return found if type(found['all']) is int and (found['fable'] is None or type(found['fable']) is int) else None


@functools.lru_cache(maxsize=None)
def file_usage(path):
    """usage_rows(path) through the parse cache."""
    return cached(path, 'usage', lambda: usage_rows(path))


def is_replay(path):
    """Whether the main transcript at path is a replay session: its working directory is under REPLAY_ROOT."""
    return norm_path(file_usage(path)['cwd'] or '').startswith(norm_path(REPLAY_ROOT) + '/')


@functools.lru_cache(maxsize=None)
def account_key(org):
    """An account's key: unit_key of its organisation, None for none."""
    return None if org is None else unit_key(org)


@functools.lru_cache(maxsize=None)
def original_org(projects_root):
    """The organisation of the credential_org row with the least timestamp over all main transcripts, else None."""
    found = min(((ts, org) for p in main_transcripts(projects_root) for ts, org in file_usage(p)['orgs']
                 if isinstance(ts, str)), default=None)
    return found[1] if found else None


def latest_at(items, accepts):
    """The last of items, (timestamp, ...) tuples in time order, whose timestamp accepts(timestamp) is true, else the
    first; None with no item."""
    return next((item for item in reversed(items) if accepts(item[0])), items[0] if items else None)


def org_at(path, timestamp):
    """The organisation of the transcript at path at timestamp: its latest credential_org row at or before it, else
    its first, else for a subagent transcript its main transcript's at timestamp, else the original account's."""
    orgs = file_usage(path)['orgs']
    if orgs:
        return latest_at(orgs, lambda ts: isinstance(ts, str) and timestamp is not None and ts <= timestamp)[1]
    parts = path.split(os.sep)
    if 'subagents' in parts:
        i = parts.index('subagents')
        return org_at(os.sep.join(parts[:i - 1] + [parts[i - 1] + '.jsonl']), timestamp)
    return original_org(os.path.dirname(os.path.dirname(path)))


def read_labels(path):
    """(labels, readable) of the account labels file at path, a JSON object mapping an organisation uuid to its label:
    ({}, True) when it is missing, ({}, False) when it is not a JSON object, an entry whose key or label is not a
    non-empty string left out."""
    if not os.path.exists(path):
        return {}, True
    data = load_json_dict(path)
    if data is None:
        return {}, False
    return {org: label for org, label in data.items() if isinstance(label, str) and org and label}, True


# Copied from scripts/skills_check.py (TIME_FORMAT and TIME as SKILLS_TIME_FORMAT and SKILLS_TIME, parse_time as
# skills_time, due as skills_due), since scripts can't import each other: keep them the same.
DUE_DAYS = 30
SKILLS_TIME_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
SKILLS_TIME = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')


def skills_time(text):
    """A %Y-%m-%dT%H:%M:%SZ text as an aware UTC datetime, or None for anything else."""
    if not isinstance(text, str) or not SKILLS_TIME.match(text):
        return None
    try:
        return datetime.datetime.strptime(text, SKILLS_TIME_FORMAT).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def skills_due(last_path, now):
    try:
        with open(last_path, encoding='utf-8') as f:
            result = json.load(f)
    except (OSError, ValueError, RecursionError):
        result = None
    last = result.get('time') if isinstance(result, dict) else None
    when = skills_time(last)
    if when is None:
        return {'status': 'ok', 'due': True, 'last': None}
    return {'status': 'ok', 'due': now - when > datetime.timedelta(days=DUE_DAYS), 'last': last}


# Copied from scripts/skills_check.py, since scripts can't import each other: keep them the same.
def default_lock():
    """The skills lock file where the skills command keeps it: under $XDG_STATE_HOME when set, else ~/.agents."""
    state = os.environ.get('XDG_STATE_HOME')
    if state:
        return os.path.join(state, 'skills', '.skill-lock.json')
    return os.path.join(os.path.expanduser('~'), '.agents', '.skill-lock.json')


SKILL_KEYS = ('name', 'description', 'role', 'kind', 'source', 'version_before', 'version_after', 'upstream_changed',
              'decision', 'redirect', 'overlaps', 'conflicts')
SKILL_KINDS = ('lock', 'plugin', 'local', 'builtin')
SKILL_DECISIONS = ('updated', 'held', 'turned_off')
SEARCH_WHYS = ('kit_design', 'check', 'owner')
MATCH_DECISIONS = ('adopted', 'pointed_to', 'left')
ZONED_TIME = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)$')


def one_of(value, allowed):
    return value if value in allowed else None


def skill_source(value):
    """A source as an owner/repo or <plugin>@<marketplace> text, None for anything else, a filesystem path included."""
    return value if isinstance(value, str) and not value.startswith(('/', '\\', '~')) and not os.path.isabs(value) \
        else None


def skill_overlaps(obj, key):
    """The {'skill', 'reason'} entries of obj's list of overlaps or conflicts under key, one without a string skill
    dropped."""
    return [{'skill': o['skill'], 'reason': field(o, 'reason', str, None)} for o in field(obj, key, list, [])
            if isinstance(o, dict) and isinstance(o.get('skill'), str)]


def zoned_utc(value):
    """An ISO 8601 time with its zone as %Y-%m-%dT%H:%M:%SZ in UTC, to the second, or None for anything else."""
    m = ZONED_TIME.match(value) if isinstance(value, str) else None
    t = parse_time(m[1] + m[2]) if m else None
    return t.strftime(SKILLS_TIME_FORMAT) if t else None


def search_facts(path):
    """Each recorded search in the searches file at path, oldest first, as {'time', 'topic', 'why', 'matches'}, each
    match {'skill', 'source', 'installs', 'what', 'overlaps', 'decision'} with its latest decision line's decision; a
    search with no string topic or a match with no string skill is dropped, and a malformed value reads as absent."""
    searches, decisions = [], {}
    for row in read_jsonl(path, {'skipped': 0}):
        if 'search' in row:
            if isinstance(row['search'], str) and isinstance(row.get('skill'), str):
                decisions[(row['search'], row['skill'])] = one_of(row.get('decision'), MATCH_DECISIONS)
        elif isinstance(row.get('topic'), str):
            searches.append(row)
    out = []
    for row in searches:
        at = row.get('time') if skills_time(row.get('time')) else None
        matches = [{'skill': m['skill'], 'source': skill_source(m.get('source')),
                    'installs': m['installs'] if is_num(m.get('installs')) else None,
                    'what': field(m, 'what', str, None), 'overlaps': skill_overlaps(m, 'overlaps'),
                    'decision': decisions.get((at, m['skill']), one_of(m.get('decision'), MATCH_DECISIONS))}
                   for m in field(row, 'matches', list, []) if isinstance(m, dict) and isinstance(m.get('skill'), str)]
        out.append({'time': at, 'topic': row['topic'], 'why': one_of(row.get('why'), SEARCH_WHYS), 'matches': matches})
    return out


def skills_check_facts(files, now):
    """The last skills check from the files at files['lock'], ['last'] and ['searches']: {'last', 'due', 'skills',
    'searches'}, last and due as skills_due gives them, skills each result entry with a string name cleaned to
    SKILL_KEYS plus its lock entry's updatedAt as lock_updated_at (a lock skill's only), [] with no result file and
    None for one that is not a readable object."""
    result = load_json_dict(files['last'])
    due = skills_due(files['last'], now)
    lock = field(read_json_dict(files['lock']), 'skills', dict, {})
    skills = None if result is None and os.path.exists(files['last']) else []
    for entry in field(result or {}, 'skills', list, []):
        if not isinstance(entry, dict) or not isinstance(entry.get('name'), str):
            continue
        kind = one_of(entry.get('kind'), SKILL_KINDS)
        locked = lock.get(entry['name']) if kind == 'lock' else None
        skills.append({'name': entry['name'], 'description': field(entry, 'description', str, None),
                       'role': field(entry, 'role', str, None), 'kind': kind,
                       'source': skill_source(entry.get('source')),
                       'version_before': field(entry, 'version_before', str, None),
                       'version_after': field(entry, 'version_after', str, None),
                       'upstream_changed': field(entry, 'upstream_changed', bool, None),
                       'decision': one_of(entry.get('decision'), SKILL_DECISIONS),
                       'redirect': field(entry, 'redirect', str, None),
                       'overlaps': skill_overlaps(entry, 'overlaps'),
                       'conflicts': skill_overlaps(entry, 'conflicts'),
                       'lock_updated_at': zoned_utc(locked.get('updatedAt')) if isinstance(locked, dict) else None})
    return {'last': due['last'], 'due': due['due'], 'skills': skills, 'searches': search_facts(files['searches'])}


def account_facts(paths, now, labels, since=None):
    """{'key', 'label', 'plan', 'fable_limit', 'first', 'last'} of each account a row of the transcripts paths in
    since..now belongs to, a credential_org row included, ordered by its first row: its plan and whether it has a
    Fable limit from its newest reading, None without one, and its label from labels, else its plan's name or
    'Account', numbered from 2 among the unlabeled accounts sharing that name."""
    start, end = stamp(since) if since else None, stamp(now)
    facts = {}  # an organisation -> [first, last, (timestamp, reading) of its newest reading]
    for path in paths:
        if stale(path, since):
            continue
        parsed = file_usage(path)
        for timestamp, org, results in ([(row['timestamp'], org, row.get('results', []))
                                         for row, org in zip(parsed['rows'], row_orgs(path))]
                                        + [(ts, org, []) for ts, org in parsed['orgs']]):
            if not isinstance(timestamp, str) or start is not None and timestamp < start or timestamp > end:
                continue
            fact = facts.setdefault(org, [timestamp, timestamp, None])
            fact[0], fact[1] = min(fact[0], timestamp), max(fact[1], timestamp)
            for result in results:
                if 'reading' in result and (fact[2] is None or timestamp > fact[2][0]):
                    fact[2] = (timestamp, result['reading'])
    accounts, named = [], {}
    for org, (first, last, newest) in sorted(facts.items(), key=lambda item: item[1][0]):
        reading = newest[1] if newest else None
        plan = reading['plan'] if reading else None
        label = labels.get(org)
        if label is None:
            base = plan or 'Account'
            named[base] = named.get(base, 0) + 1
            label = base if named[base] == 1 else f'{base} {named[base]}'
        accounts.append({'key': account_key(org), 'label': label, 'plan': plan,
                         'fable_limit': None if reading is None else reading['fable'] is not None,
                         'first': first, 'last': last})
    return accounts


def account_warnings(accounts, labels, readable):
    """The warnings on the account labels: one when the file is unreadable, then one per account with a key and no
    label, named by the label it shows under."""
    keys = {account_key(org) for org in labels}
    return ([warning(problem('account_labels_unreadable',
                             'the --accounts labels file is not a JSON object; every account shows unlabeled'))]
            if not readable else []) + [
        warning(problem('account_unlabeled', f'account "{a["label"]}" has no label in the --accounts file'))
        for a in accounts if a['key'] is not None and a['key'] not in keys]


def row_orgs(path):
    """The organisation of each row of file_usage(path), in order: its own, else org_at the file's first row time."""
    parsed = file_usage(path)
    fallback = org_at(path, parsed['first'])
    return [row['org'] or fallback for row in parsed['rows']]


def stale(path, since):
    """Whether the file at path is older than since, or unreadable, when since is not None: the file's time only
    screens, as the app rewrites old transcripts' metadata rows."""
    try:
        return since is not None and os.path.getmtime(path) < since.timestamp()
    except OSError:
        return True


def usage_of(main_paths, sub_paths, since, now, stats, keep=None, shared=None, phase_of=None):
    """The Transcripts of main_paths, read with no role, and of the subagent transcripts sub_paths, read with the role
    their .meta.json names; keep, shared and phase_of as Transcripts takes them."""
    tr = Transcripts(since, now, keep, shared, phase_of)
    for path in main_paths:
        tr.read_file(path, None, stats)
    for path in sub_paths:
        tr.read_file(path, field(subagent_meta(path), 'agentType', str, '') or 'subagent', stats)
    return tr


def in_window(timestamp, start, end):
    """Whether a transcript timestamp is in the window (start, end], a start of None being open, compared as strings."""
    return (start is None or timestamp > start) and timestamp <= end


def window_owner(windows, timestamp):
    """The owner of the first of windows, (start, end, owner) sorted by end then by record index, whose (start, end]
    holds timestamp; None when none does or timestamp is not a string."""
    if not isinstance(timestamp, str):
        return None
    return next((owner for start, end, owner in windows if in_window(timestamp, start, end)), None)


def event_key(event):
    """What identifies an event across transcripts: its time, kind and value, a dispatch by its tool_use id. A forked
    session copies its parent's rows, timestamps included, so the copies share a key."""
    timestamp, kind, value = event
    return timestamp, kind, value[0] if kind == 'agent' else value


def unit_notes(tr):
    """The advisor notes of one Transcripts: how many, how many changed something, and the consultations with none."""
    return {'notes': tr.notes, 'changed': tr.changed, 'missing': tr.missing}


# Copied in hooks/remind-context-cap.py: keep them the same.
def caps(model):
    """The context cap and compaction point of a call by model: Fable's, else the default ones for any other model or
    none."""
    if isinstance(model, str) and on_model(model, 'fable'):
        return FABLE_CAP, FABLE_COMPACT_AT
    return CONTEXT_CAP, COMPACT_AT


CAP_GROUPS = ('fable', 'other')  # the cap groups of a unit's context.by_group, in their --json order


def cap_group(model):
    """A call's cap group by model: 'fable' when caps gives it the Fable cap, else 'other'."""
    return 'fable' if caps(model)[0] == FABLE_CAP else 'other'


def cap_at(model, timestamp):
    """The context cap of a call by model at timestamp: its model's (caps) from FABLE_CAP_FROM, else CONTEXT_CAP."""
    return caps(model)[0] if (timestamp or '')[:10] >= FABLE_CAP_FROM else CONTEXT_CAP


def context_caps():
    """The context caps cap_at applies, per CAP_GROUPS group: a row applies from its from day until the next row of its
    group, None meaning from the start."""
    return [{'group': 'fable', 'tokens': CONTEXT_CAP, 'from': None},
            {'group': 'fable', 'tokens': FABLE_CAP, 'from': FABLE_CAP_FROM},
            {'group': 'other', 'tokens': CONTEXT_CAP, 'from': None}]


def context_facts(contexts, events):
    """The context of a unit's main calls, contexts as Transcripts collects them: how many, their sum, median and
    largest, whether one is over its own model's cap (cap_at), the calls after the first one over it timed at or
    before the first handoff or compact event at or after it, but for one at or under a cap raised above CONTEXT_CAP,
    and that first handoff's time; None with no call. events are the main transcripts' own, so a subagent's compaction
    ends nothing. by_group gives the same facts but the handoff for each CAP_GROUPS group with calls (cap_group), its
    calls past the cap those of the unit's count in the group."""
    if not contexts:
        return None
    flags = [n > cap_at(model, t) for t, n, model in contexts]
    over = next((i for i, flag in enumerate(flags) if flag), None)
    counted, handoff = set(), None
    if over is not None:
        start = contexts[over][0] or ''
        later = [(timestamp, kind) for timestamp, kind, _ in events
                 if kind in ('handoff', 'compact') and timestamp >= start]
        end = min((timestamp for timestamp, _ in later), default=None)
        handoff = min((timestamp for timestamp, kind in later if kind == 'handoff'), default=None)
        counted = {i for i, (timestamp, n, model) in enumerate(contexts[over + 1:], over + 1)
                   if (end is None or (timestamp or '') <= end)
                   and not n <= cap_at(model, timestamp) > CONTEXT_CAP}

    def summary(held):
        tokens = [contexts[i][1] for i in held]
        return {'calls': len(tokens), 'tokens': sum(tokens), 'median_tokens': statistics.median(tokens),
                'max_tokens': max(tokens), 'over_cap': any(flags[i] for i in held),
                'calls_over_cap': len(counted.intersection(held))}
    groups = [cap_group(model) for _, _, model in contexts]
    by_group = [{'group': name, **summary(held)} for name in CAP_GROUPS
                if (held := [i for i, group in enumerate(groups) if group == name])]
    return {**summary(range(len(contexts))), 'handoff': handoff, 'by_group': by_group}


def cap_slips(contexts, events):
    """The turn ends past the threshold with no handoff offer, as (the turn end's timestamp, the tokens of the last
    context at or before it), contexts as Transcripts collects them and events a main transcript's own. The threshold
    is the larger of the latest call's own cap (cap_at) and a floor, which starts at 0, becomes the latest context plus
    OFFER_STEP at an offer or a handoff, and returns to 0 at a compaction; a held turn end or one before CAP_OFFER_FROM
    is no slip."""
    # Sorted by time, stable, a context before an event of the same time; a context can lack one.
    timeline = sorted([(t or '', 0, None, (n, cap_at(model, t))) for t, n, model in contexts]
                      + [(t or '', 1, k, v) for t, k, v in events], key=lambda item: item[:2])
    latest, cap, floor, slips = 0, CONTEXT_CAP, 0, []
    for timestamp, _, kind, value in timeline:
        if kind is None:
            latest, cap = value
        elif kind in ('offer', 'handoff'):
            floor = latest + OFFER_STEP
        elif kind == 'compact':
            floor = 0
        elif kind == 'turn_end' and not value and timestamp[:10] >= CAP_OFFER_FROM and latest > max(cap, floor):
            slips.append((timestamp, latest))
    return slips


def sweeps(calls, events, launched):
    """A unit's sweeps, in time order: inline, each run of SWEEP_READS or more consecutive read calls, calls as
    Transcripts.calls holds them, ended by the next call of another class or the end, but not by an edit of one of the
    run's files, timed by its first read; and delegated, each of its Agent dispatches to a sweeper or Explore agent
    among the launched ids, launched as {launched id: its agent id}. events are the main transcripts' own."""
    found, run = [], []
    for cls, file, timestamp in calls + [(None, None, None)]:
        if cls == 'read':
            run.append((file, timestamp))
            continue
        files = [f for f, _ in run]
        if len(run) >= SWEEP_READS and not (cls == 'edit' and file is not None and file in files):
            found.append({'kind': 'inline', 'time': run[0][1], 'files': files})
        run = []
    found += [{'kind': 'delegated', 'time': timestamp, 'agent_id': launched[value[0]],
               'description': value[1].get('description')} for timestamp, kind, value in events
              if kind == 'agent' and value[0] in launched and value[1].get('subagent_type') in ('sweeper', 'Explore')]
    return sorted(found, key=lambda sweep: sweep['time'] or '')


def sweep_counts(found):
    """The inline and delegated counts of found, a sweeps list."""
    return {kind: sum(1 for sweep in found if sweep['kind'] == kind) for kind in SWEEP_KINDS}


def unit_advisor(tr):
    """The advisor facts advisor_facts reads, from one Transcripts: calls, cost, its fable_pct and all_pct, tokens,
    calls by role, failed calls by error code and the advisor and Fable dollars by week."""
    return {'calls': sum(n for n, _ in tr.by_role.values()), 'cost': tr.advisor_cost, **tr.advisor_pct,
            'tokens': dict(tr.tokens),
            'by_role': {label: {'calls': calls, 'flagged': flagged}
                        for label, (calls, flagged) in sorted(tr.by_role.items())},
            'failed': dict(sorted(tr.failed.items())),
            'weeks': [{'week': week.date().isoformat(), 'advisor': tr.week_advisor.get(week, 0.0),
                       'fable': tr.week_fable.get(week, 0.0)}
                      for week in sorted(set(tr.week_advisor) | set(tr.week_fable))]}


def sum_advisor(advisors):
    """unit_advisor's facts summed over advisors, each in its shape."""
    total = {'calls': 0, 'cost': 0.0, 'tokens': {label: 0 for label, _ in TOKENS}, 'by_role': {}, 'failed': {}}
    weeks = {}
    for adv in advisors:
        total['calls'] += adv['calls']
        total['cost'] += adv['cost']
        for label, n in adv['tokens'].items():
            total['tokens'][label] += n
        for label, role in adv['by_role'].items():
            total['by_role'].setdefault(label, {'calls': 0, 'flagged': role['flagged']})['calls'] += role['calls']
        for code, n in adv['failed'].items():
            total['failed'][code] = total['failed'].get(code, 0) + n
        for w in adv['weeks']:
            row = weeks.setdefault(w['week'], {'week': w['week'], 'advisor': 0.0, 'fable': 0.0})
            row['advisor'] += w['advisor']
            row['fable'] += w['fable']
    return dict(total, by_role=dict(sorted(total['by_role'].items())), failed=dict(sorted(total['failed'].items())),
                weeks=[weeks[week] for week in sorted(weeks)])


def read_transcripts(root, since, now, stats):
    # Agent subagents sit in <session>/subagents, workflow subagents deeper, as subagent_transcripts finds them.
    pattern = os.path.join(glob.escape(root), '*', '*', 'subagents', '**', '*.jsonl')
    return usage_of(main_transcripts(root), sorted(glob.glob(pattern, recursive=True)), since, now, stats)


def load_json_dict(path):
    """The JSON object in the file at path, or None when it is missing, unreadable, nested too deep or not an object."""
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):  # open() raises ValueError for a path with a NUL in it.
        return None
    return data if isinstance(data, dict) else None


def read_json_dict(path):
    """load_json_dict(path), {} for None."""
    data = load_json_dict(path)
    return {} if data is None else data


def write_atomic(path, text):
    """Write text to path through a temp file in its folder, so a reader sees the old file or the new one, never part of
    one. Raises OSError on failure, and creates no folder."""
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        if WINDOWS:  # a reader holding path open makes the replace fail for a moment
            for attempt in range(5):
                try:
                    os.replace(temp, path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.1)
        else:
            os.replace(temp, path)
    except OSError:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def cached(path, part, compute):
    """compute(), kept in the parse cache under the file at path's size and time, so a later call while the file is
    unchanged reads it back. With no cache folder, or a file it can't stat, it only computes; a cache it can't write
    changes nothing. The stat comes first, so a file that grows while compute reads it is read again next time."""
    if CACHE_DIR is None:
        return compute()
    try:
        st = os.stat(path)
    except OSError:
        return compute()
    key = {'path': path, 'size': st.st_size, 'mtime_ns': st.st_mtime_ns, 'version': CACHE_VERSION}
    folder = os.path.join(CACHE_DIR, 'transcripts')
    entry = os.path.join(folder, f'{hashlib.sha256(os.fsencode(path)).hexdigest()[:16]}-{part}.json')
    stored = read_json_dict(entry)
    if 'value' in stored and all(stored.get(k) == v for k, v in key.items()):
        return stored['value']
    value = compute()
    try:
        os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        write_atomic(entry, json.dumps(dict(key, value=value)))
    except (OSError, RecursionError):  # A value nested too deep to write is computed again next time.
        pass
    return value


def subagent_meta(path):
    """The .meta.json beside a subagent transcript, or {}."""
    return read_json_dict(path[:-len('.jsonl')] + '.meta.json')


def read_category(obj, ids):
    """obj's category when it is a string among ids, else None."""
    value = field(obj, 'category', str, None)
    return value if value in ids else None


def off_list_category(obj, ids):
    """obj's category when it is a non-empty string not among ids, else None."""
    value = field(obj, 'category', str, None)
    return value if value and value not in ids else None


def read_went(finding):
    """A finding's went when it is a dict whose one key is issue or session, holding a string, else None."""
    went = field(finding, 'went', dict, {})
    return dict(went) if len(went) == 1 and any(isinstance(went.get(k), str) for k in ('issue', 'session')) else None


def read_steps(rec):
    """The record's steps, cleaned: a step that isn't a dict of a known kind is dropped, other bad values read as
    absent."""
    steps = []
    for step in field(rec, 'steps', list, []):
        if not isinstance(step, dict) or step.get('step') not in STEP_KINDS:
            continue
        ids = area_ids(step['step'])
        severities = KIT_FINDINGS if step['step'] == 'kit_review' else FINDINGS
        strengths = field(step, 'strengths', list, None) if step['step'] in STRENGTH_STEPS else None
        if strengths is not None:
            strengths = [{'category': read_category(s, ids), 'summary': field(s, 'summary', str, None)}
                         for s in strengths if isinstance(s, dict)]
        findings = [{'id': field(f, 'id', str, None), 'severity': field(f, 'severity', str, None),
                     'reported_severity': (f.get('reported_severity') if f.get('reported_severity') in severities
                                           else None),
                     'category': read_category(f, ids), 'off_list': off_list_category(f, ids),
                     'validity': f.get('validity') if f.get('validity') in VALIDITY else None,
                     'label': field(f, 'label', str, None), 'kit': field(f, 'kit', str, None),
                     'kind': field(f, 'kind', str, None), 'summary': field(f, 'summary', str, None),
                     'outcome': f.get('outcome') if f.get('outcome') in OUTCOMES else None,
                     'reason': field(f, 'reason', str, None), 'closed_round': field(f, 'closed_round', int, None),
                     'verdicts': [v for v in field(f, 'verdicts', list, []) if isinstance(v, str)],
                     'went': read_went(f),
                     'decision': f.get('decision') if f.get('decision') in DECISIONS else None}
                    for f in field(step, 'findings', list, []) if isinstance(f, dict)]
        rounds = field(step, 'rounds', list, None)
        kit, kits = field(step, 'kit', str, None), field(step, 'kits', list, None)
        steps.append({'step': step['step'], 'task': field(step, 'task', int, None),
                      'wave': field(step, 'wave', str, None), 'kit': kit,
                      'kits': ([k for k in kits if isinstance(k, str)] if kits is not None
                               else [kit] if kit is not None else []),
                      'round': field(step, 'round', int, None), 'agent': field(step, 'agent', str, None),
                      'model': field(step, 'model', str, None), 'effort': field(step, 'effort', str, None),
                      'agent_id': field(step, 'agent_id', str, None),
                      'plan_effort': step.get('plan_effort') if step.get('plan_effort') in PLAN_LEVELS else None,
                      'rounds': (None if rounds is None else
                                 [r for r in rounds if isinstance(r, int) and not isinstance(r, bool)]),
                      'stop': step.get('stop') is True,
                      'counts': {k: num(v) for k, v in field(step, 'counts', dict, {}).items()},
                      'strengths': strengths, 'findings': findings})
    return steps


def read_plan_pair(rec):
    """The record's plan pair, cleaned for the checks: None when it isn't a dict; a built level or plan effort not in
    PLAN_LEVELS reads as None, a plans that isn't a list as [] and a plan that isn't a dict is dropped."""
    pair = field(rec, 'plan_pair', dict, None)
    if pair is None:
        return None
    return {'built': pair.get('built') if pair.get('built') in PLAN_LEVELS else None,
            'plans': [{'effort': p.get('effort') if p.get('effort') in PLAN_LEVELS else None}
                      for p in field(pair, 'plans', list, []) if isinstance(p, dict)]}


def read_waves(rec):
    """The record's waves, cleaned: an entry that isn't a dict with a string wave is dropped, other bad values read as
    absent."""
    return [{'wave': w['wave'],
             'tasks': [t for t in field(w, 'tasks', list, []) if isinstance(t, int) and not isinstance(t, bool)],
             'conflicts': num(w.get('conflicts'))}
            for w in field(rec, 'waves', list, []) if isinstance(w, dict) and isinstance(w.get('wave'), str)]


def read_kits(rec):
    """The record's kits, cleaned: an entry that isn't a dict with a string name is dropped, other bad values read as
    absent; an entry with no list in stages reads as None, every stage, and a stage not in KIT_STAGES is dropped."""
    return [{'name': k['name'], 'version': field(k, 'version', str, None),
             'tasks': [t for t in field(k, 'tasks', list, []) if isinstance(t, int) and not isinstance(t, bool)],
             'files': [f for f in field(k, 'files', list, []) if isinstance(f, str)],
             'stages': (None if (stages := field(k, 'stages', list, None)) is None
                        else [s for s in stages if s in KIT_STAGES])}
            for k in field(rec, 'kits', list, []) if isinstance(k, dict) and isinstance(k.get('name'), str)]


def read_kit_checks(rec):
    """The record's kit checks, cleaned: an entry that isn't a dict with a string kit and a known result is dropped,
    a bad task reads as absent."""
    return [{'kit': c['kit'], 'task': field(c, 'task', int, None), 'result': c['result']}
            for c in field(rec, 'kit_checks', list, [])
            if isinstance(c, dict) and isinstance(c.get('kit'), str) and c.get('result') in KIT_RESULTS]


def read_kit_check_runs(rec):
    """The record's kit check attempts, cleaned: an entry that isn't a dict with a string kit, an int attempt of at
    least 1 and a known result is dropped, a bad task reads as absent and base_also is True only for true."""
    return [{'kit': c['kit'], 'task': field(c, 'task', int, None), 'attempt': c['attempt'], 'result': c['result'],
             'base_also': c.get('base_also') is True}
            for c in field(rec, 'kit_check_runs', list, [])
            if isinstance(c, dict) and isinstance(c.get('kit'), str) and field(c, 'attempt', int, 0) >= 1
            and c.get('result') in KIT_RESULTS]


def read_offers(rec):
    """The record's offers, cleaned: an entry that isn't a dict with a string skill and a known outcome is dropped, a
    bad reason reads as absent."""
    return [{'skill': o['skill'], 'outcome': o['outcome'], 'reason': field(o, 'reason', str, None)}
            for o in field(rec, 'offers', list, [])
            if isinstance(o, dict) and isinstance(o.get('skill'), str) and o.get('outcome') in OFFER_OUTCOMES]


def goal_value(value):
    """A goal value read once, after dropping its backticks, surrounding whitespace and a trailing parenthetical
    remark: '' for none (null, empty text or text starting with the word "none", any case), else the name without a
    closing . ! or ? when it is one slug (GOAL_SLUG), else None for no goal at all (a placeholder such as Goal: <name>,
    a sentence, a value that is neither null nor text)."""
    if not isinstance(value, str):
        return '' if value is None else None
    text = GOAL_REMARK.sub('', value.replace('`', '').strip())
    if not text or GOAL_NONE.match(text):
        return ''
    name = text.rstrip('.!?')
    return name if GOAL_SLUG.fullmatch(name) else None


def goal_name(value):
    """A goal's name, by goal_value, else None."""
    return goal_value(value) or None


def goal_lines(text):
    """The name of each GOAL_LINE in text by goal_value, None for none, in order, leaving out a line that states no
    goal (goal_value None)."""
    return [value or None for value in map(goal_value, GOAL_LINE.findall(text)) if value is not None]


def read_backfill(path, stats):
    """The side file's lines keyed by (date, project, branch), a later line replacing an earlier one; a line whose
    triple is not three strings is skipped and counted like a malformed line."""
    lines = {}
    for row in read_jsonl(path, stats):
        triple = tuple(run_ref(row).values())
        if None in triple:
            stats['skipped'] += 1
            continue
        lines[triple] = row
    return lines


def fill_backfill(rec, backfill):
    """Give a record before schema 8 each fact it leaves out from its backfill line; its own fact always wins."""
    if field(rec, 'schema', int, 1) < 8:
        line = backfill.get(tuple(run_ref(rec).values()), {})
        for key in ('headline', 'spec', 'goal'):
            if key not in rec and key in line:
                rec[key] = line[key]


def key_tuple(kind, key):
    """A key's strings, (date, project, branch) for a run and (project, path) for a change, or None for a bad key."""
    if kind == 'change':
        key = key.get('spec') if isinstance(key, dict) else None
    if not isinstance(key, dict):
        return None
    names = tuple(key.get(n) for n in (('project', 'path') if kind == 'change' else ('date', 'project', 'branch')))
    return names if all(isinstance(n, str) and n for n in names) else None


def read_summaries(path, stats):
    """The side file's newest line per (kind, key_tuple), counting the malformed lines; of two lines written in one
    second the later in the file wins."""
    newest = {}
    for line in read_jsonl(path, stats):
        kind, digest, size, link = (line.get(k, '') for k in ('kind', 'hash', 'bytes', 'link'))
        names = key_tuple(kind, line.get('key')) if kind in ('run', 'change') else None
        written = parse_time(line.get('written_at'))
        if (names is None or written is None or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)
                or not isinstance(size, int) or isinstance(size, bool)
                or link is not None and not (isinstance(link, str) and link)):  # null for a page with no artifact
            stats['skipped'] += 1
            continue
        if (kind, names) not in newest or written >= newest[kind, names][0]:
            account = line.get('account')
            newest[kind, names] = written, dict(line, account=account if isinstance(account, str) else None)
    return {key: line for key, (_, line) in newest.items()}


def summary_ref(line):
    """What --json gives of a side-file line: never its account."""
    return {k: line[k] for k in ('link', 'hash', 'bytes', 'written_at')}


def read_pages(folder, hashes):
    """{hash: html} for each of hashes folder keeps a readable page of; one that is not 64 lower-case hex is never
    opened."""
    pages = {}
    for digest in hashes:
        if re.fullmatch('[0-9a-f]{64}', digest):
            try:
                with open(os.path.join(folder, digest + '.html'), encoding='utf-8') as f:
                    pages[digest] = f.read()
            except (OSError, UnicodeDecodeError):
                pass
    return pages


def read_runs(log, stats, backfill, summaries):
    runs = []
    for rec in read_jsonl(log, stats):
        raw = dict(rec)
        t = parse_time(rec.get('date'))
        # Clean each record once, so the report lines below read plain fields.
        rec['_raw'] = raw
        rec['_time'] = t
        rec['_started'] = parse_time(rec.get('started'))
        rec['schema'] = field(rec, 'schema', int, 1)
        fill_backfill(rec, backfill)
        rec['steps'] = read_steps(rec)
        rec['plan_pair'] = read_plan_pair(rec)
        rec['waves'] = read_waves(rec)
        rec['kits'] = read_kits(rec)
        rec['kit_checks'] = read_kit_checks(rec)
        rec['kit_check_runs'] = read_kit_check_runs(rec)
        rec['offers'] = read_offers(rec)
        rec['categories'] = field(rec, 'categories', int, None)
        rec['advisor'] = rec.get('advisor') is True
        findings = field(rec, 'final_findings', dict, {})
        rec['final_findings'] = {k: num(findings.get(k)) for k in FINDINGS}
        rec['failing_test'] = [item for item in field(rec, 'failing_test', list, [])
                               if isinstance(item, dict) and item.get('result') in TEST_RESULTS]
        # A record without "ran" (written before it existed) is unknown, never "no".
        simplify = field(rec, 'simplify', dict, {})
        rec['simplify'] = {'ran': simplify.get('ran') if simplify.get('ran') in SIMPLIFY_RAN else None,
                           'applied': num(simplify.get('applied')), 'skipped': num(simplify.get('skipped'))}
        rec['fix_growth'] = field(rec, 'fix_growth', dict, None)
        headline = field(rec, 'headline', str, '').strip()
        rec['headline'] = headline or None
        rec['goal'] = goal_name(rec.get('goal'))
        spec = key_tuple('change', rec)
        rec['spec'] = dict(zip(('project', 'path'), spec)) if spec else None
        rec['kit_search'] = field(rec, 'kit_search', str, None)
        triple = tuple(run_ref(rec).values())
        summary = summaries.get(('run', triple)) if field(rec, 'path', str, None) in ('small', 'full') else None
        rec['summary'] = summary_ref(summary) if summary else None
        runs.append(rec)
    return runs


def git(project, *args):
    p = subprocess.run(['git', '-C', project, *args], capture_output=True, text=True, encoding='utf-8', timeout=GIT_TIMEOUT)
    if p.returncode != 0:
        raise OSError(p.stderr.strip())
    return p.stdout


def later_fixes(run):
    """Commits whose subject starts with "fix" (any case) touching any file the run's own commits (own_log)
    changed, even one they changed back, within 14 days after it."""
    project, base, head, t = run.get('project'), run.get('base'), run.get('head'), run.get('_time')
    if not all(isinstance(v, str) and v for v in (project, base, head)) or t is None or not os.path.isdir(project):
        return []
    out = own_log(project, base, head, '--name-only', '-z', '--format=')
    files = sorted({f for f in (out or '').split('\0') if f})
    if not files:
        return []
    try:
        until = t + datetime.timedelta(days=FIX_WINDOW_DAYS)
        out = git(project, 'log', '--all', '-i', '--grep=^fix', '--since=' + t.isoformat(),
                  '--until=' + until.isoformat(), '--format=%h%x09%cI%x09%s', '--', *[':(literal)' + f for f in files])
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.split('\t', 2) for line in out.splitlines() if line.count('\t') >= 2]


def git_range(project, base, head, command, *args):
    """Output of git command base..head *args in the project, or None when the folder, the range or git is unusable."""
    if (not all(isinstance(v, str) and v for v in (project, base, head)) or not os.path.isdir(project)
            or base.startswith('-') or head.startswith('-')):
        return None
    try:
        return git(project, command, f'{base}..{head}', *args)
    except (OSError, subprocess.SubprocessError):
        return None


@functools.lru_cache(maxsize=None)
def own_ranges(project, base, head):
    """The ranges holding the branch's own commits in base..head, or None: base..head itself and, for each wave.py
    merge on its first-parent line, the task branch's side ^1..^2. Never what a merge from another branch brought."""
    ranges, todo = [], [(base, head)]
    while todo:
        start, end = todo.pop()
        merges = git_range(project, start, end, 'log', '--first-parent', '--merges', '--format=%H %s')
        if merges is None:
            return None
        for sha, _, subject in (line.partition(' ') for line in merges.splitlines()):
            if subject.startswith(WAVE_MERGE_SUBJECT):
                todo.append((sha + '^1', sha + '^2'))
        ranges.append((start, end))
    return tuple(ranges)


def own_log(project, base, head, *args):
    """git log *args over the branch's own commits in base..head (own_ranges), their first-parent lines with merge
    diffs off, or None."""
    # A record's value may be any JSON: only strings reach the cached own_ranges.
    ranges = own_ranges(project, base, head) if all(isinstance(v, str) for v in (project, base, head)) else None
    if ranges is None:
        return None
    outs = [git_range(project, start, end, 'log', '--first-parent', '--diff-merges=off', *args)
            for start, end in ranges]
    return None if None in outs else ''.join(outs)


def conventions_added(project, base, head):
    """Non-blank lines added under ## Code conventions in the project's root CLAUDE.md, summed over the branch's own
    commits (own_log) in base..head, a line added and later removed included, or None."""
    # Whole-file context, so the heading above each added line is in each commit's patch.
    out = own_log(project, base, head, '-p', '--format=', '--no-color', '--no-ext-diff', '--unified=1000000',
                  '--', 'CLAUDE.md')
    if out is None:
        return None
    heading, added, body = None, 0, False
    for line in out.splitlines():
        if line.startswith('diff --git '):
            heading, body = None, False
        body = body or line.startswith('@@')
        if not body or line[:1] not in ('+', ' '):
            continue
        text = line[1:].rstrip()
        if re.match(r'#{1,2} ', text):
            heading = text
        elif heading == CONVENTIONS and line[0] == '+' and text:
            added += 1
    return added


def recompute_fix_growth(project, base, head):
    """Lines added and removed by the branch's own commits (own_log) over base..head, split into fix-round commits and
    the other commits, or None."""
    out = own_log(project, base, head, '--no-color', '--numstat', '--format=%x00%s')
    if out is None:
        return None
    growth = dict.fromkeys(('task_added', 'task_removed', 'fix_added', 'fix_removed'), 0)
    kind = 'task'
    for line in out.splitlines():
        if line.startswith('\0'):
            kind = 'fix' if line[1:].startswith(FIX_ROUND_SUBJECT) else 'task'
        elif line.count('\t') >= 2:
            added, removed, _ = line.split('\t', 2)
            growth[kind + '_added'] += int(added) if added.isdigit() else 0
            growth[kind + '_removed'] += int(removed) if removed.isdigit() else 0
    return growth


def is_final_review(tool_input):
    subagent_type = tool_input.get('subagent_type')
    if subagent_type == 'final-reviewer':
        return True
    description = tool_input.get('description')
    return (subagent_type in UNNAMED_TYPES and isinstance(description, str)
            and bool(FINAL_REVIEW_DESCRIPTION.search(description)) and not NOT_FINAL_REVIEW.search(description))


def launches_final_review(kind, value, launched):
    """Whether a transcript event of kind and value launched a final review: the event that ends a simplify span."""
    return kind == 'agent' and value[0] in launched and is_final_review(value[1])


def pair_halves(events, launched):
    """The call ids of the launched final reviews in events, in order, that are a pair's second half: a final-reviewer
    asked for a Fable model, launched when exactly one final review had launched since the last simplify (or the start
    of events) and that one was not asked for a Fable model. Judged from the dispatch inputs only. The dispatch
    hook allowed these dispatches while the pair measure ran and refuses them since claude-workflow#50; the transcripts
    that hold pairs stay in the log. The start of events counts as a simplify here."""
    def on_fable(inp):
        return on_model(inp.get('model') or '', 'fable')

    halves, finals = set(), []
    for _, kind, value in events:
        if kind == 'simplify':
            finals = []
        elif launches_final_review(kind, value, launched):
            call_id, inp = value
            if (len(finals) == 1 and inp.get('subagent_type') == 'final-reviewer' and on_fable(inp)
                    and not on_fable(finals[0])):
                halves.add(call_id)
            finals.append(inp)
    return halves


def is_plan_review(tool_input):
    subagent_type = tool_input.get('subagent_type')
    if subagent_type == 'plan-reviewer':
        return True
    description = tool_input.get('description')
    return (subagent_type in UNNAMED_TYPES and isinstance(description, str)
            and bool(PLAN_REVIEW_DESCRIPTION.search(description)) and not NOT_FINAL_REVIEW.search(description))


def is_plan_simplify(tool_input):
    subagent_type = tool_input.get('subagent_type')
    if subagent_type == 'plan-simplifier':
        return True
    description = tool_input.get('description')
    return (subagent_type in UNNAMED_TYPES and bool(tool_input.get('model')) and isinstance(description, str)
            and bool(PLAN_SIMPLIFY_DESCRIPTION.search(description)) and not NOT_FINAL_REVIEW.search(description))


def row_calls_simplify(row):
    content = row.get('message', {}).get('content')
    if row.get('type') == 'user':
        if isinstance(content, str):
            return bool(SIMPLIFY_COMMAND.match(content))
        return any(block.get('type') == 'text' and SIMPLIFY_COMMAND.match(block.get('text', '')) for block in content or [])
    if row.get('type') == 'assistant':
        return any(block.get('type') == 'tool_use' and block.get('name') == 'Skill'
                   and block.get('input', {}).get('skill') == 'simplify' for block in content or [])
    return False


def user_texts(content):
    """The texts of a user row's content: the string itself, or its text blocks when none is a tool_result."""
    if isinstance(content, str):
        return [content]
    if not isinstance(content, list) or any(block.get('type') == 'tool_result' for block in content):
        return []
    return [block['text'] for block in content if block.get('type') == 'text' and isinstance(block.get('text'), str)]


def launched_ids(row, ids):
    """(id, agent id) for the ids, among ids, that this row reports as launched: their tool_result is not an error.
    The agent id is the row's toolUseResult agentId, or None.

    Only is_error decides this, never the result's text, which may be a review that says "not found" or "denied".
    """
    content = row.get('message', {}).get('content')
    if row.get('type') != 'user' or not isinstance(content, list):
        return []
    agent_id = field(row, 'toolUseResult', dict, {}).get('agentId')
    return [(block['tool_use_id'], agent_id if isinstance(agent_id, str) else None) for block in content
            if block.get('type') == 'tool_result' and block.get('tool_use_id') in ids and block.get('is_error') is not True]


def result_texts(content):
    """A tool result's texts: its content when it is a string, else its blocks' string texts."""
    if isinstance(content, list):
        return [c['text'] for c in content if isinstance(c, dict) and isinstance(c.get('text'), str)]
    return [content] if isinstance(content, str) else []


def result_text(block):
    return ' '.join(result_texts(block.get('content')))


@functools.lru_cache(maxsize=None)
def transcript_events(path):
    """scan_events(path) through the parse cache, with its events as tuples again."""
    events, launched, startup = cached(path, 'events', lambda: scan_events(path))
    return [(t, k, tuple(v) if k in ('agent', 'session') else v) for t, k, v in events], launched, startup


def scan_events(path):
    """Read a transcript once and return (events, {launched id: its agent id or None}, has the startup block).

    Events are (timestamp, kind, value) in file order: ('simplify', None), ('agent', (id, input)), ('not_found',
    agent type), ('refused', GUARD_REASONS key), ('write', Bash command naming the run log), ('skill', name) for a
    skill's load, the row that follows a Skill call, a typed command or an agent's start with its preloaded skills,
    or the session-start hook's using-superpowers block (SUPERPOWERS_TAG in a SessionStart hook row, so once per
    start, clear or compaction),
    ('typed', skill) for a typed row matching a TYPED_TRIGGERS pattern, ('command', name) for a typed row's slash
    command, its first text that COMMAND matches, ('wrote', path) for a Write or Edit of a spec or plan, ('title',
    text) for a custom-title row, ('start', prompt) for an own_row START_SESSION call with a prompt, whatever its
    result, ('handoff', brief) at the time of any START_SESSION call whose brief starts with HANDOFF_MARKER, a fork's
    copied one included, added when its result names a session or a proposed task card (a card is the handoff made,
    as the hook counts it, though it ties a successor only once a session starts from it), ('session', (id, prompt))
    at the time of an own_row START_SESSION call with a prompt whose result names the session id,
    ('handoff', f'ledger:{label}:{target}') for the first own_row Bash, Edit or Write call that added_handoffs gives
    label for, target its file_path, or for Bash its command through expand_home, ('compact', None) for a compaction's
    summary row,
    ('goal', name or None) for each goal_lines line of an own_row assistant text block, ('offer', None) for a WRAP_UP
    call with an action label, or an ASK_USER call with an option label, that OFFER_LABEL matches, and ('turn_end',
    held) for a stop_hook_summary row, held when the line just before it is a Stop hook's hook_blocking_error attachment
    (a failed hook fills hookErrors too, after a hook_non_blocking_error one).
    A row with no timestamp takes the previous row's.
    Only lines holding one of HEALTH_NEEDLES are parsed, plus the result lines of calls still waiting for one.
    """
    events, launched, startup, timestamp = [], {}, False, ''
    pending = {}  # tool_use id -> its bytes, for Agent dispatches and start_session calls with no result yet
    start_calls = {}  # tool_use id -> its call's timestamp, brief and own_row, for the start_session calls among pending
    ledgered, home = set(), os.path.expanduser('~')  # the ledger handoff labels already written
    try:
        f = open(path, 'rb')
    except OSError:
        return events, launched, startup
    blocking = False  # whether the file's previous line was a Stop hook's blocking error
    with f:
        for line in f:
            after_block, blocking = blocking, False
            if not any(n in line for n in HEALTH_NEEDLES) and not any(needle in line for needle in pending.values()):
                continue
            try:
                row = json.loads(line)
                if isinstance(row.get('timestamp'), str):
                    timestamp = row['timestamp']
                kind, content = row.get('type'), row.get('message', {}).get('content')
                # Prompts and briefs can quote the tag; only the hook's attachment row shows the block was injected.
                startup = startup or (kind == 'attachment' and STARTUP_TAG in line)
                attachment = field(row, 'attachment', dict, {}) if kind == 'attachment' else {}
                if kind == 'attachment' and SUPERPOWERS_TAG in line:
                    # A SessionStart hook row carries the block; a queued prompt or another hook can only quote it.
                    hook = field(attachment, 'hookName', str, '')
                    if hook.startswith('SessionStart'):
                        events.append((timestamp, 'skill', 'using-superpowers'))
                if kind == 'custom-title' and isinstance(row.get('customTitle'), str):
                    events.append((timestamp, 'title', row['customTitle']))
                if kind == 'user' and row.get('isCompactSummary') is True:
                    events.append((timestamp, 'compact', None))
                if kind == 'system' and row.get('subtype') == 'stop_hook_summary':
                    events.append((timestamp, 'turn_end', after_block))
                blocking = attachment.get('type') == 'hook_blocking_error' and attachment.get('hookEvent') == 'Stop'
                if row_calls_simplify(row):
                    events.append((timestamp, 'simplify', None))
                # Only the load's own row counts, never a tool result quoting it or an attachment re-listing it.
                # An agent's preloaded skill puts a command-message block before the skill's text.
                texts = user_texts(content) if kind == 'user' else []
                skill_text = next((text for text in texts if text.startswith(SKILL_LOADED)), None)
                if skill_text is not None:
                    folder = skill_text[len(SKILL_LOADED):].split('\n', 1)[0].strip().rstrip('/')
                    events.append((timestamp, 'skill', os.path.basename(folder)))
                if texts and Transcripts.typed_by_owner(row):
                    found = [skill for pattern, skill in TYPED_TRIGGERS for text in texts
                             if (pattern.match if '<command-name>' in pattern.pattern else pattern.search)(text)]
                    events.extend((timestamp, 'typed', skill) for skill in dict.fromkeys(found))
                    command = next((m.group('name') for m in map(COMMAND.match, texts) if m), None)
                    if command is not None:
                        events.append((timestamp, 'command', command))
                if kind == 'assistant':
                    own = own_row(row, path)
                    for block in content or []:
                        if block.get('type') == 'text' and isinstance(block.get('text'), str) and own:
                            events.extend((timestamp, 'goal', goal) for goal in goal_lines(block['text']))
                        inp = block.get('input')
                        if block.get('type') != 'tool_use' or not isinstance(inp, dict):
                            continue
                        for label in added_handoffs(block) if own else []:
                            if label not in ledgered:
                                ledgered.add(label)
                                target = (expand_home(inp['command'], home) if block['name'] == 'Bash'
                                          else field(inp, 'file_path', str, ''))
                                events.append((timestamp, 'handoff', f'ledger:{label}:{target}'))
                        if block.get('name') == 'Agent' and isinstance(block.get('id'), str):
                            pending[block['id']] = block['id'].encode()
                            kept = {k: field(inp, k, str, None) for k in ('subagent_type', 'model', 'effort',
                                                                           'description')}
                            events.append((timestamp, 'agent', (block['id'], kept)))
                        elif block.get('name') == START_SESSION:
                            prompt = field(inp, 'prompt', str, '')
                            if prompt and own:
                                events.append((timestamp, 'start', prompt))
                            if isinstance(block.get('id'), str) and (HANDOFF_MARKER.match(prompt) or prompt and own):
                                pending[block['id']] = block['id'].encode()
                                start_calls[block['id']] = (timestamp, prompt, own)
                        elif block.get('name') == 'Bash' and RUN_LOG in str(inp.get('command')):
                            events.append((timestamp, 'write', inp['command']))
                        elif (block.get('name') in ('Write', 'Edit') and isinstance(inp.get('file_path'), str)
                              and any(folder in norm_path(inp['file_path']) for folder in SPECS_AND_PLANS.values())):
                            events.append((timestamp, 'wrote', inp['file_path']))
                        elif block.get('name') in (WRAP_UP, ASK_USER):
                            choices = (field(inp, 'actions', list, []) if block['name'] == WRAP_UP else
                                       [o for q in field(inp, 'questions', list, []) if isinstance(q, dict)
                                        for o in field(q, 'options', list, [])])
                            if any(OFFER_LABEL.search(field(c, 'label', str, '')) for c in choices
                                   if isinstance(c, dict)):
                                events.append((timestamp, 'offer', None))
                elif kind == 'user' and isinstance(content, list):
                    launched.update(launched_ids(row, pending.keys() - start_calls.keys()))
                    for block in content:
                        if block.get('type') != 'tool_result':
                            continue
                        if block.get('tool_use_id') in start_calls:
                            pending.pop(block['tool_use_id'])
                            called, brief, own = start_calls.pop(block['tool_use_id'])
                            text = result_text(block)
                            if HANDOFF_MARKER.match(brief) and STARTED_OR_PROPOSED.search(text):
                                events.append((called, 'handoff', brief))
                            session = SESSION_ID.search(text) if own else None
                            if session:
                                events.append((called, 'session', (session.group(1), brief)))
                            continue
                        # Only an Agent call's own error says its agent type was not found or the guard refused it.
                        dispatch = pending.pop(block.get('tool_use_id'), None)
                        errored = dispatch is not None and block.get('is_error') is True
                        text = result_text(block) if errored else ''
                        found = NOT_FOUND.search(text)
                        if found:
                            events.append((timestamp, 'not_found', found.group(1)))
                        events.extend((timestamp, 'refused', key) for key, reason in GUARD_REASONS.items()
                                      if reason in text)
            except (ValueError, AttributeError, TypeError, RecursionError):  # A torn or odd line says nothing.
                continue
    return events, launched, startup


@functools.lru_cache(maxsize=None)
def read_calls(path):
    """scan_reads(path) through the parse cache."""
    return cached(path, 'reads', lambda: scan_reads(path))


def scan_reads(path):
    """[timestamp, file_path] of every file one transcript reads, in file order: a Read call's file_path and a Bash
    call's bash_reads. A row with no timestamp takes the previous row's; only lines holding a Read or a Bash are
    parsed, and a torn or odd line is skipped."""
    calls, timestamp, home = [], '', os.path.expanduser('~')
    try:
        f = open(path, 'rb')
    except OSError:
        return calls
    with f:
        for line in f:
            if b'"Read"' not in line and b'"Bash"' not in line:
                continue
            try:
                row = json.loads(line)
                if isinstance(row.get('timestamp'), str):
                    timestamp = row['timestamp']
                if row.get('type') != 'assistant':
                    continue
                for block in row.get('message', {}).get('content') or []:
                    inp = block.get('input')
                    if block.get('type') != 'tool_use' or not isinstance(inp, dict):
                        continue
                    if block.get('name') == 'Read' and isinstance(inp.get('file_path'), str):
                        calls.append([timestamp, inp['file_path']])
                    elif block.get('name') == 'Bash' and isinstance(inp.get('command'), str):
                        calls += [[timestamp, file_path] for file_path in bash_reads(inp['command'], home)]
            except (ValueError, AttributeError, TypeError, RecursionError):
                continue
    return calls


def bash_reads(command, home):
    """The files a Bash command reads: in each of its simple commands (split at ;|& and newlines, with heredoc bodies
    dropped and each cut at its first < or >) whose first word after BASH_PREFIX is one of FILE_READ_VERBS, each
    argument but options, a leading ~, $HOME or ${HOME} standing for home, and a relative one joined to the folder of
    the last cd before it in the command; a `for` loop's variable stands for each of its words."""
    command = re.sub(r"<<-?\s*(['\"]?)(\w+)\1.*?(?:\n[ \t]*\2[ \t]*(?=\n|$)|$)", '', command, flags=re.S)
    reads, folder, loops = [], None, {}
    for part in re.split(r'[;|&\n]', command):
        words = [HOME_WORD.sub(lambda m: home, word)
                 for word in re.findall(r"[^\s'\"`()]+", re.split(r'[<>]', bash_head(part), maxsplit=1)[0])]
        if words[:1] == ['do']:
            words = words[1:]
        if words[:1] == ['for'] and words[2:3] == ['in']:
            loops['$' + words[1]] = loops['${' + words[1] + '}'] = words[3:]
        elif words[:1] == ['cd'] and words[1:]:
            folder = os.path.join(folder or '', words[1])
        elif words[:1] and words[0] in FILE_READ_VERBS:
            # A word starting with / stays as written: Windows' join would put the cd's drive in front of it.
            reads += [os.path.join(folder, word) if folder and not word.startswith('/') else word
                      for arg in words[1:] for word in loops.get(arg, [arg]) if not word.startswith('-')]
    return reads


def added_handoffs(block):
    """The LEDGER_HANDOFF labels a Bash, Edit or Write tool_use block adds, each once: those in a Bash command that
    writes a file (a > or >> redirect, not to a descriptor or /dev/null, or tee), where each quote starts a line since
    an echo quotes the line it writes, in a Write's content, or in an Edit's new_string that its old_string does not
    hold."""
    inp, name = block.get('input'), block.get('name')
    key = {'Bash': 'command', 'Write': 'content', 'Edit': 'new_string'}.get(name) if isinstance(name, str) else None
    if block.get('type') != 'tool_use' or not isinstance(inp, dict) or not isinstance(inp.get(key), str):
        return []
    if name == 'Bash' and not re.search(r'(?<![\d&>])>>?(?!&|\s*/dev/null)|\btee\b', inp[key]):
        return []
    text = re.sub('[\'"]', '\n', inp[key]) if name == 'Bash' else inp[key]
    old = inp.get('old_string') if name == 'Edit' else None
    kept = set(LEDGER_HANDOFF.findall(old)) if isinstance(old, str) else set()
    return [label for label in dict.fromkeys(LEDGER_HANDOFF.findall(text)) if label not in kept]


def expand_home(text, home):
    """text with each word's leading home folder, as HOME_WORD matches it, replaced by home; a word is a run of
    characters that are not whitespace, a quote, a backtick or =."""
    return re.sub('[^\\s\'"`=]+', lambda m: HOME_WORD.sub(lambda _: home, m.group()), text)


def transcript_title(path):
    """The transcript's last custom title, or None when it has none."""
    return next((value for _, kind, value in reversed(transcript_events(path)[0]) if kind == 'title'), None)


def main_transcripts(projects_root):
    return sorted(glob.glob(os.path.join(glob.escape(projects_root), '*', '*.jsonl')))


def own_row(row, path):
    """Whether row is the transcript's own: its sessionId is missing or the file's name, so not a fork's copy."""
    sid = row.get('sessionId')
    return sid is None or sid == os.path.basename(path)[:-len('.jsonl')]


@functools.lru_cache(maxsize=None)
def first_user_text(path):
    """The texts of the transcript's first own_row user row whose content is a string or holds text blocks, joined by
    newlines, reading no further; '' when it has none."""
    for row in read_jsonl(path, {'skipped': 0}):
        msg = row.get('message')
        texts = (result_texts(msg.get('content')) if row.get('type') == 'user' and isinstance(msg, dict)
                 and own_row(row, path) else [])
        if texts:
            return '\n'.join(texts)
    return ''


@functools.lru_cache(maxsize=None)
def briefed_map(projects_root, kind):
    """{successor path: (path, timestamp, brief)} for each event of kind ('handoff' or 'start') in the main
    transcripts: another main transcript whose first user row holds the event's brief is its successor, path the
    transcript that made the call, at the time of its latest such call at or before the successor's first row, so a
    card proposed first and never clicked yields to the call that started it; the first found by path wins. A handoff
    counts only with an own start event of the same time and brief, so a fork's copied handoff call ties no
    successor."""
    mains = main_transcripts(projects_root)
    found = {}
    for path in mains:
        events = transcript_events(path)[0]
        starts = {(timestamp, brief) for timestamp, k, brief in events if k == 'start'}
        latest = {}
        for timestamp, k, brief in events:
            if k == kind and (k == 'start' or (timestamp, brief) in starts):
                for successor in mains:
                    if (successor != path and brief in first_user_text(successor)
                            and (successor not in latest or timestamp <= (file_usage(successor)['first'] or ''))):
                        latest[successor] = (path, timestamp, brief)
        for successor, tie in latest.items():
            found.setdefault(successor, tie)
    return found


@functools.lru_cache(maxsize=None)
def ledger_map(projects_root):
    """{successor path: (predecessor path, timestamp)} for each main transcript no start_session started whose first
    user text starts with HANDOFF_MARKER: the other main transcript with the latest ledger handoff event of the same
    label before the successor's first row whose target ties to the brief, through expand_home. The brief's .md paths
    are the runs from each word start (after whitespace, a quote, a backtick or =) to the next .md, spaces included,
    so the runs overlap. A target, a Bash command or an Edit or Write's file_path, ties when the brief holds it or it
    holds one of those paths, so a relative path in the brief ties the absolute file_path ending with it; both
    are compared through norm_path."""
    mains, home = main_transcripts(projects_root), os.path.expanduser('~')
    started = briefed_map(projects_root, 'start')
    writes = [(timestamp, path, value) for path in mains for timestamp, kind, value in transcript_events(path)[0]
              if kind == 'handoff' and value.startswith('ledger:')]
    found = {}
    for successor in mains:
        marker, first = HANDOFF_MARKER.match(first_user_text(successor)), file_usage(successor)['first']
        if marker is None or successor in started or first is None:
            continue
        brief = norm_path(expand_home(first_user_text(successor), home))
        ledgers = re.findall(r'(?<![^\s\'"`=])(?=([^\s\'"`=][^\n]*?\.md))', brief)
        prefix = f'ledger:{marker.group()}'
        ties = [(timestamp, path) for timestamp, path, value in writes
                if path != successor and timestamp < first and value.startswith(prefix)
                for ledger_path in [norm_path(value[len(prefix):])]
                if ledger_path in brief or any(ledger in ledger_path for ledger in ledgers)]
        if ties:
            timestamp, path = max(ties)
            found[successor] = (path, timestamp)
    return found


@functools.lru_cache(maxsize=None)
def handoff_map(projects_root):
    """{successor path: (predecessor path, timestamp)} for each handoff in the main transcripts, by briefed_map, else
    by ledger_map."""
    return {**ledger_map(projects_root),
            **{successor: (path, timestamp)
               for successor, (path, timestamp, _) in briefed_map(projects_root, 'handoff').items()}}


@functools.lru_cache(maxsize=None)
def starter_map(projects_root):
    """{started path: (starter path, 'handoff' or 'started')} for each start_session call in the main transcripts, by
    briefed_map: 'handoff' when its brief starts with HANDOFF_MARKER; and 'handoff' for each ledger_map successor."""
    return {**{successor: (path, 'handoff') for successor, (path, _) in ledger_map(projects_root).items()},
            **{successor: (path, 'handoff' if HANDOFF_MARKER.match(brief) else 'started')
               for successor, (path, _, brief) in briefed_map(projects_root, 'start').items()}}


@functools.lru_cache(maxsize=None)
def started_sessions(projects_root):
    """{session id: (calling path, started path)} for each own start_session call whose result names the session id
    and whose brief briefed_map ties, at its time, to the transcript it started; an id is left out when its calls tie
    to more than one started transcript, together or apart."""
    started = {}
    for successor, tie in briefed_map(projects_root, 'start').items():
        started.setdefault(tie, set()).add(successor)
    found = {}
    for path in main_transcripts(projects_root):
        for timestamp, kind, value in transcript_events(path)[0]:
            if kind == 'session' and (path, timestamp, value[1]) in started:
                found.setdefault(value[0], set()).update((path, s) for s in started[path, timestamp, value[1]])
    return {sid: pairs.pop() for sid, pairs in found.items() if len(pairs) == 1}


def went_keys(steps, keys):
    """steps with each finding's session went given its key, keys' value for its session, else None."""
    return [dict(s, findings=[dict(f, went=dict(f['went'], key=keys.get(f['went']['session'])))
                              if f['went'] and 'session' in f['went'] else f for f in s['findings']])
            for s in steps]


def handoff_to(paths, context):
    """context with handoff_to, the unit_key of the session handoff_map ties from one of paths, the unit's main
    transcripts, at the earliest time at or after its handoff, else None; None when context is None."""
    if context is None:
        return None
    if context['handoff'] is None:
        return dict(context, handoff_to=None)
    projects_root = os.path.dirname(os.path.dirname(paths[0]))
    ties = [(timestamp, successor) for successor, (path, timestamp) in handoff_map(projects_root).items()
            if path in paths and timestamp >= context['handoff']]
    return dict(context, handoff_to=unit_key(min(ties)[1]) if ties else None)


def chain_paths(path):
    """[..., (predecessor, cutoff), (path, None)]: each transcript that handed off to the one after it, with the time
    of its handoff call, after which its rows are no longer the chain's, then the main transcript path, oldest first.
    It stops at a transcript no handoff started, or at one already in the chain."""
    handoffs = handoff_map(os.path.dirname(os.path.dirname(path)))
    chain = [(path, None)]
    while True:
        found = handoffs.get(chain[-1][0])
        if found is None or any(p == found[0] for p, _ in chain):
            return chain[::-1]
        chain.append(found)


def chain_windows(path, end):
    """(transcript, end) for each transcript of path's chain_paths, oldest first, its end the window's clipped to its
    cutoff."""
    return [(p, min(end, cutoff) if cutoff else end) for p, cutoff in chain_paths(path)]


def in_range(timestamp, since, now):
    """Whether a transcript timestamp is in since..now; a row without one counts."""
    t = parse_time(timestamp)
    return t is None or (since is None or t >= since) and t <= now


def refusal_counts(events):
    """How many dispatches the dispatch guard refused among events, by GUARD_REASONS key."""
    counts = {}
    for _, kind, key in events:
        if kind == 'refused':
            counts[key] = counts.get(key, 0) + 1
    return counts


def guard_refusals(projects_root, since, now):
    """How many dispatches the dispatch guard refused in the main transcripts, by GUARD_REASONS key, in since..now."""
    return refusal_counts([e for path in main_transcripts(projects_root) for e in transcript_events(path)[0]
                           if in_range(e[0], since, now)])


def run_spans(projects_root, records, now):
    """Map each record's index in records, the whole run log, to (transcript_path, start, end), as timestamps.

    end is a main-transcript Bash row that names the run log and holds the run's record. For a record with a "started"
    time, it holds the record's "started" value, as written, in JSON, Python or shell-escaped quotes, and start is
    that time. Among such rows, one that also holds the record's own "date" value wins, which tells apart records
    sharing a "started", as a plan and its implementation do; then one in a later transcript of the handoff chain
    wins over one an earlier transcript holds up to its handoff, so a draft of the record made before a handoff ends
    nothing; then the first, by transcript and row order. Otherwise end is the first row whose "head" value is the
    run's head, since the next run's record names that head again as its base, perhaps in another session, and start
    is None, the transcript's start. So a run a report leaves out still ends where its record was written, and a
    command that mentions the log without a record's "head" or "started" value ends nothing. A run whose record write
    isn't found has no span, and a span ends at now at the latest, since rows after now are ignored.

    A run then starts no earlier than each row where a span ends that an earlier transcript of its chain_paths holds
    up to that one's handoff, or that its own transcript holds before its end when the run has no "started" or that
    span shares its "started", as its own row or a fork's copy. So a handed-off run never holds an earlier run's rows,
    a run with no "started" starts where the last one before it ended, records sharing a "started" follow one
    another, a run's own "started" is kept against a record its session wrote after it, and a row that ends no span,
    such as a retry, a grep or a draft of a record in a command that names the log, moves no start.
    """
    heads = [(i, re.compile(r'"head"\s*:\s*"' + re.escape(r['head'])))
             for i, r in enumerate(records) if isinstance(r.get('head'), str) and r['head']]
    starts = [(i, re.compile(r'"started"\s*:\s*"' + re.escape(r['started']) + '"'),
               re.compile(r'"date"\s*:\s*"' + re.escape(field(r, 'date', str, '')) + '"'), stamp(r['_started']))
              for i, r in enumerate(records) if r['_started'] is not None]
    by_start = {i for i, _, _, _ in starts}
    spans, last, writes, dated = {}, stamp(now), {}, set()
    if not heads and not starts:
        return spans
    for path in main_transcripts(projects_root):
        writes[path] = []  # the times of its rows holding a record's "started" or "head", copied rows included
        for timestamp, kind, command in transcript_events(path)[0]:
            if kind != 'write':
                continue
            # A record built in a Python dict or an echo "..." string quotes its values with ' or \".
            command = command.replace('\\"', '"').replace("'", '"')
            starters = [s for s in starts if s[1].search(command)]
            for i, _, own_date, started in starters:
                has_date, held = bool(own_date.search(command)), spans.get(i)
                # whether the held row is one an earlier transcript of this one's chain holds up to its handoff
                later = held is not None and any(p == held[0] and held[2] <= cutoff
                                                 for p, cutoff in chain_paths(path)[:-1])
                if held is None or (has_date, later) > (i in dated, False):
                    spans[i] = (path, started, min(timestamp, last))
                    if has_date:
                        dated.add(i)
            owners = [i for i, written in heads if written.search(command)]
            for i in owners:
                if i not in by_start:
                    spans.setdefault(i, (path, None, min(timestamp, last)))
            if owners or starters:
                writes[path].append(min(timestamp, last))
    ends = {}  # each time a span ends at: the starts of the spans ending there
    for _, start, end in spans.values():
        ends.setdefault(end, set()).add(start)
    for i, (path, start, end) in spans.items():
        earlier = [t for p, cutoff in chain_paths(path) for t in writes.get(p, [])
                   if t in ends and (t <= cutoff if cutoff else t < end and (start is None or start in ends[t]))]
        if earlier:
            spans[i] = (path, max(earlier + ([start] if start else [])), end)
    return spans


@functools.lru_cache(maxsize=None)
def subagent_transcripts(path):
    """The subagent transcripts of the main transcript path, workflow subagents included."""
    folder = glob.escape(path[:-len('.jsonl')])
    return sorted(glob.glob(os.path.join(folder, 'subagents', '**', '*.jsonl'), recursive=True))


@functools.lru_cache(maxsize=None)
def span_events(path, start, end, chained=True):
    """(events, {launched id: its agent id or None}) of the rows timed in (start, end] of the main transcript path and
    its subagents, and when chained of every earlier transcript of its chain_paths and their subagents, each up to its
    cutoff. A session reads its own transcript only, unchained."""
    launched, per_file = {}, []
    for main, main_end in chain_windows(path, end) if chained else [(path, end)]:
        for p in [main] + subagent_transcripts(main):
            events, file_launched, _ = transcript_events(p)
            launched.update(file_launched)
            per_file.append([e for e in events if in_window(e[0], start, main_end)])
    # Rows from several transcripts merge by timestamp, as in the dispatch hook.
    return list(heapq.merge(*per_file, key=lambda e: e[0])), launched


@functools.lru_cache(maxsize=None)
def review_report(subagent_path):
    """scan_report(subagent_path) through the parse cache."""
    return cached(subagent_path, 'report', lambda: scan_report(subagent_path))


def interrupts(content):
    """Whether a user message's content is the row a stopped agent's transcript gets, INTERRUPTED alone."""
    texts = result_texts(content)
    return len(texts) == 1 and texts[0].startswith(INTERRUPTED)


def scan_report(subagent_path):
    """The input.message of the transcript's last SubagentHandback tool_use, or failing that its last assistant text;
    with no hand-back, None when its last user or assistant row is the interrupt: the session stopped the agent before
    it reported, whatever it had said until then."""
    handback, text, stopped = None, '', False
    for row in read_jsonl(subagent_path, {'skipped': 0}):
        msg = row.get('message')
        if row.get('type') not in ('user', 'assistant') or not isinstance(msg, dict):
            continue
        stopped = row['type'] == 'user' and interrupts(msg.get('content'))
        if row['type'] == 'user':
            continue
        for block in field(msg, 'content', list, []):
            if not isinstance(block, dict):
                continue
            message = field(block, 'input', dict, {}).get('message')
            if block.get('type') == 'tool_use' and block.get('name') == 'SubagentHandback' and isinstance(message, str):
                handback = message
            elif block.get('type') == 'text' and isinstance(block.get('text'), str):
                text = block['text']
    if handback is not None:
        return handback
    return None if stopped else text


@functools.lru_cache(maxsize=None)
def span_reports(path, start, end):
    """(dispatch input, subagent transcript path, report, launch time, agent id, call id) for each dispatch launched in
    the span, in order; the path and report are None when its subagent transcript isn't there, and the report alone
    when the session stopped the agent before it reported (scan_report). The agent id is the
    launch's own, else the subagent transcript's agent-<id>.jsonl name, else None."""
    events, launched = span_events(path, start, end)
    files = subagent_files([main for main, _ in chain_paths(path)])
    ids = agent_ids(launched, files)
    reports = []
    for time, kind, value in events:
        if kind == 'agent' and value[0] in launched:
            sub = files.get(value[0])
            reports.append((value[1], sub, review_report(sub) if sub else None, time, ids[value[0]], value[0]))
    return reports


def subagent_files(mains):
    """{launch id: subagent transcript path} for the subagent transcripts of the main transcripts mains, by the
    toolUseId of their .meta.json."""
    files = {}
    for p in (sub for main in mains for sub in subagent_transcripts(main)):
        tid = subagent_meta(p).get('toolUseId')
        if isinstance(tid, str):
            files[tid] = p
    return files


def agent_ids(launched, files):
    """{launched id: its agent id}: the launch's own, else its subagent transcript's agent-<id>.jsonl name, the
    transcript as files gives it, else None."""
    ids = {}
    for tid, agent_id in launched.items():
        name = os.path.basename(files[tid]) if tid in files else ''
        ids[tid] = agent_id or (name[len('agent-'):-len('.jsonl')] if name.startswith('agent-') else None)
    return ids


@functools.lru_cache(maxsize=None)
def span_dispatches(path, start, end):
    """{'inp', 'sub', 'report', 'time', 'id', 'kind', 'pair', 'stopped'} for each dispatch launched in the span, in
    order: its input, subagent transcript path, report, launch time and agent id as span_reports gives them, its step
    kind, whether it is a pair's second half and whether the session stopped it before it reported, its report None
    beside a transcript."""
    dispatches, after_final = [], False
    halves = pair_halves(*span_events(path, start, end))
    for inp, sub, report, time, agent_id, call_id in span_reports(path, start, end):
        kind = step_kind(inp, after_final)
        after_final = after_final or kind == 'final_review'
        dispatches.append({'inp': inp, 'sub': sub, 'report': report, 'time': time, 'id': agent_id, 'kind': kind,
                           'pair': call_id in halves, 'stopped': sub is not None and report is None})
    return dispatches


@functools.lru_cache(maxsize=None)
def sub_usage(sub):
    """The Transcripts of one subagent transcript, read once."""
    return usage_of([], [sub], None, None, {'skipped': 0})


def is_review(tool_input):
    """A task or final review, whose report ends with a Findings: line."""
    subagent_type, description = tool_input.get('subagent_type'), tool_input.get('description')
    return (subagent_type == 'task-reviewer' or is_final_review(tool_input)
            or subagent_type in UNNAMED_TYPES and isinstance(description, str) and bool(TASK_REVIEW.search(description)))


def step_kind(tool_input, after_final):
    """The step kind of a launched dispatch, or None; a fix-check is a final_fix_check once a final review launched."""
    if tool_input.get('subagent_type') == 'kit-reviewer':
        description = tool_input.get('description')
        if isinstance(description, str) and KIT_RECHECK.match(description):
            return 'final_fix_check' if after_final else 'fix_check'
        return 'kit_review'
    if is_final_review(tool_input):
        return 'final_review'
    if is_plan_review(tool_input):
        return 'plan_review'
    if is_plan_simplify(tool_input):
        return 'plan_simplify'
    if is_review(tool_input):
        return 'task_review'
    if tool_input.get('subagent_type') == 'fix-checker':
        return 'final_fix_check' if after_final else 'fix_check'
    if field(tool_input, 'subagent_type', str, '').startswith('implementer'):
        return 'implement'
    return None


def article(word):
    """word after its indefinite article."""
    return f"{'an' if word[0] in 'aeiou' else 'a'} {word}"


def old_kind(run, d):
    """A dispatch's kind as the run's record reads it: an implementer is no step kind before schema 10, and neither
    is a dispatch of a kind with a count line that the session stopped before it reported, since the record carries
    the dispatch that replaced it."""
    if d['kind'] == 'implement' and run['schema'] < 10 or d['stopped'] and d['kind'] in COUNT_LINES:
        return None
    return d['kind']


def step_ties(run, dispatches):
    """Each step's tie by agent id, in record order: ('tied', dispatch index) when no other step carries its agent_id
    and exactly one dispatch of the step's kind has that id; else why it has none: ('missing', None) with no agent_id,
    ('duplicate', None) when another step carries it, ('unknown', None) when no dispatch has it, and ('mismatch', the
    index of a dispatch with the id, of another kind where there is one)."""
    ids = [s['agent_id'] for s in run['steps']]
    ties = []
    for step in run['steps']:
        agent_id = step['agent_id']
        with_id = [] if agent_id is None else [j for j, d in enumerate(dispatches) if d['id'] == agent_id]
        of_kind = [j for j in with_id if dispatches[j]['kind'] == step['step']]
        if agent_id is None:
            ties.append(('missing', None))
        elif ids.count(agent_id) > 1:
            ties.append(('duplicate', None))
        elif len(of_kind) == 1:
            ties.append(('tied', of_kind[0]))
        elif not with_id:
            ties.append(('unknown', None))
        else:
            ties.append(('mismatch', next((j for j in with_id if j not in of_kind), with_id[0])))
    return ties


def ties_by_id(run, dispatches):
    """Step index to dispatch index, for each step step_ties ties."""
    return {i: j for i, (reason, j) in enumerate(step_ties(run, dispatches)) if reason == 'tied'}


def dispatch_steps(run, dispatches):
    """The step each dispatch's warnings name, by dispatch index: the record step ties_by_id ties it to, else its kind
    alone, else None for a dispatch of no step kind."""
    tied = {j: run['steps'][i] for i, j in ties_by_id(run, dispatches).items()}
    return [tied.get(j) or ({'step': kind} if (kind := old_kind(run, d)) else None) for j, d in enumerate(dispatches)]


def tie_steps(run, dispatches):
    """ties_by_id, plus each step with no agent_id whose kind has exactly one step in the record and one dispatch in
    dispatches. A step is tied only when its dispatch is certain, never by order; simplify steps have no dispatch.
    A pair's second half is tied to no step."""
    ties = {i: j for i, j in ties_by_id(run, dispatches).items() if not dispatches[j]['pair']}
    kinds = [s['step'] for s in run['steps']]
    for i, step in enumerate(run['steps']):
        same = [j for j, d in enumerate(dispatches) if old_kind(run, d) == step['step'] and not d['pair']]
        if step['agent_id'] is None and kinds.count(step['step']) == 1 and len(same) == 1:
            ties[i] = same[0]
    return ties


def count_line(report, name):
    """The key=N pairs on the report's last name: line, or None when it has none."""
    lines = re.findall(r'^[`*\s]*' + re.escape(name) + r':(.*)$', report, re.M)
    if not lines:
        return None
    return {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', lines[-1])}


def findings_line(report):
    """The counts on the report's last Findings: line, or None when it has none."""
    counts = count_line(report, 'Findings')
    return None if counts is None else {k: counts.get(k, 0) for k in FINDINGS}


def findings_text(counts):
    return ' '.join(f'{k}={v}' for k, v in counts.items())


def pairs(counts):
    """A dict as findings_text gives it, "none" when empty, or None for null."""
    return None if counts is None else findings_text(counts) or 'none'


def asks_for_conventions(report):
    """Whether the report has an Important finding that mentions ## Code conventions: on a line starting with
    Important, or under an Important heading up to the next severity or heading. A line saying the code contradicts
    an entry cites one that exists, so it asks for none."""
    severity = None
    for line in report.splitlines():
        m = SEVERITY.match(line)
        if m or line.startswith('#'):
            severity = m.group(1).lower() if m else None
        if severity == 'important' and CONVENTIONS in line and 'contradict' not in line.lower():
            return True
    return False


def count_not_proportionate(path, start, end):
    """"fixed, not proportionate" verdicts in the span's fix-checker reports."""
    return sum(report.lower().count(NOT_PROPORTIONATE) for inp, _, report, _, _, _ in span_reports(path, start, end)
               if report is not None and inp.get('subagent_type') == 'fix-checker')


# Copied from tests/test_workflow_files.py, since scripts can't import tests: keep them the same.
def frontmatter(text):
    """Reads the simple YAML used here: `key: value` lines and `- item` lists under a key with no value."""
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        raise ValueError('no frontmatter')
    end = lines.index('---', 1)
    fields, key = {}, None
    for line in lines[1:end]:
        stripped = line.strip()
        if stripped.startswith('- ') and key is not None:
            fields[key].append(stripped[2:].strip())
        elif ':' in line and not line.startswith(' '):
            key, value = line.split(':', 1)
            key, value = key.strip(), value.strip()
            fields[key] = value if value else []
        elif stripped:
            raise ValueError('unexpected frontmatter line: ' + line)
    return fields, '\n'.join(lines[end + 1:])


def read_pins(agents_dir):
    """Each agent file's model, effort and skills, by agent name; {} for a missing folder. A file whose frontmatter
    doesn't read is left out."""
    pins = {}
    for path in sorted(glob.glob(os.path.join(glob.escape(agents_dir), '*.md'))):
        try:
            with open(path, encoding='utf-8') as f:
                fields = frontmatter(f.read())[0]
        except (OSError, ValueError):
            continue
        pins[os.path.basename(path)[:-len('.md')]] = {
            'model': field(fields, 'model', str, None), 'effort': field(fields, 'effort', str, None),
            'skills': field(fields, 'skills', list, [])}
    return pins


def ran_on(tr):
    """The model and effort a dispatch's Transcripts ran on: the model with the most output tokens, and its most
    frequent effort; None for either when the transcript doesn't show it."""
    if not tr.models:
        return None, None
    model = max(tr.models, key=lambda m: tr.models[m]['output'])
    efforts = tr.efforts.get(model, {})
    return model, max(efforts, key=efforts.get) if efforts else None


def on_model(model, alias):
    """Whether the model ID is the one alias names, as an alias such as "opus" or as a model ID."""
    return model.startswith(alias) or model.startswith('claude-' + alias)


def off_request(model, effort, want_model, want_effort):
    """Whether the model and effort a transcript shows differ from the ones wanted; an unknown side never differs."""
    return bool(model and want_model and not on_model(model, want_model)
                or effort and want_effort and effort != want_effort)


def stage_cell(table, path, stage):
    """The model and effort a stage table asks of path's main session in stage, each '' when it names none."""
    return (table.get(path, {}).get(stage) or '').partition('/')[::2]


def stage_day(run):
    """The ISO day a run's stage was read: its started day, else its record's date's, else None."""
    t = run['_started'] or run['_time']
    return t.date().isoformat() if t is not None else None


def stage_tables(day):
    """The stage tables a run read on day, an ISO day or None: the last of STAGE_TABLES installed by day, with the one
    before it on its install day, and every table for None."""
    if day is None:
        return tuple(table for _, table in STAGE_TABLES)
    tables = [table for since, table in STAGE_TABLES if since is None or since <= day]
    since = STAGE_TABLES[len(tables) - 1][0]   # the install day of the last table reached
    return tuple(tables[-2:]) if since == day else (tables[-1],)


def main_ran_on(path, start, end):
    """The model and effort the main transcripts of path's chain ran on in the window (start, end], each read up to
    its own end."""
    tr = Transcripts(None, None)
    for main, main_end in chain_windows(path, end):
        tr.keep = lambda timestamp, main_end=main_end: isinstance(timestamp, str) and in_window(timestamp, start,
                                                                                                 main_end)
        tr.read_file(main, None, {'skipped': 0})
    return ran_on(tr)


def missing_required(run, events):
    """The skills REQUIRED_SKILLS asks of the run's path that no event loaded; a plan record with a plan pair needs no
    writing-plans of its own, since its plan-writers load it."""
    loaded = {value for _, kind, value in events if kind == 'skill'}
    if run.get('plan_pair') is not None:
        loaded.add('writing-plans')
    return [skill for path, skill in REQUIRED_SKILLS if run.get('path') == path and skill not in loaded]


@functools.lru_cache(maxsize=None)
def lead_in_skills(path, start):
    """The skill events of the main transcripts of path's chain up to start, each read up to its cutoff, since the
    chain's last run-log command before start: a run's first turn loads its skill before the session reads the time
    it records as "started", and a handoff may come between the two."""
    lead = []
    if start is None:
        return lead
    for main, main_end in chain_windows(path, start):
        for event in transcript_events(main)[0]:
            if in_window(event[0], None, main_end):
                if event[1] == 'write':
                    lead = []
                elif event[1] == 'skill':
                    lead.append(event)
    return lead


def agent_skills(sub):
    """The skills a subagent transcript loaded, in order."""
    return [value for _, kind, value in transcript_events(sub)[0] if kind == 'skill']


def unloaded_skills(pin, sub):
    """The skills an agent file lists that its subagent transcript never loaded, by the part of the name after any
    plugin prefix."""
    own = set(agent_skills(sub))
    return [skill for skill in pin['skills'] if skill.split(':')[-1] not in own]


def missing_skills(run, events, dispatches, pins):
    """(skill, dispatch) for each skill REQUIRED_SKILLS asks of the run that no event loaded, with dispatch None, then
    for each skill a launched agent's pin lists that its subagent transcript never loaded."""
    missing = [(skill, None) for skill in missing_required(run, events)]
    for d in dispatches:
        pin = pins.get(d['inp'].get('subagent_type'))
        if pin is not None and d['sub'] is not None:
            missing += [(skill, d) for skill in unloaded_skills(pin, d['sub'])]
    return missing


def problem(kind, text, step=None, skill=None, agent=None):
    """A WARN before its prefix: its sentence, its kind and the step, skill and agent it names. step is a record step,
    or {'step': kind} for a step kind alone, and keeps only its step, task, round and wave."""
    if step is not None:
        step = {k: step.get(k) for k in ('step', 'task', 'round', 'wave')}
    return {'kind': kind, 'text': text, 'step': step, 'skill': skill, 'agent': agent}


def run_ref(r):
    """The date, project and branch that name a run record."""
    return {key: field(r, key, str, None) for key in ('date', 'project', 'branch')}


def warning(prob, run=None, session=None, label=None):
    """A problem as a WARN: its full line, after the run's label when it has one, with the run or the session
    transcript path it belongs to."""
    return dict(prob, text=f"WARN: {label}: {prob['text']}" if label else f"WARN: {prob['text']}", run=run,
                session=session)


def texts(warnings):
    return [w['text'] for w in warnings]


def lacks_rules(run):
    """Whether the run's project folder is there and holds no root CLAUDE.md, as read today: its agents had no project
    rules to read. A folder that is gone tells nothing."""
    project = field(run, 'project', str, None)
    return project is not None and os.path.isdir(project) and not os.path.isfile(os.path.join(project, 'CLAUDE.md'))


def check_steps(run, dispatches, events, pins):
    """Problems in a schema 2 record's steps against its window's events and its span_dispatches."""
    steps = {kind: [s for s in run['steps'] if s['step'] == kind] for kind in STEP_KINDS}
    launched = {kind: [d for d in dispatches if old_kind(run, d) == kind and not d['pair']] for kind in STEP_KINDS}
    launched['simplify'] = [e for e in events if e[1] == 'simplify']
    problems = [problem('step_count_differs',
                        f'record has {len(steps[kind])} {kind} steps, transcript launched {len(launched[kind])}',
                        step={'step': kind})
                for kind in STEP_KINDS
                if len(steps[kind]) != len(launched[kind])]
    nth = [sum(s['step'] == step['step'] for s in run['steps'][:i + 1]) for i, step in enumerate(run['steps'])]
    tied = ties_by_id(run, dispatches)
    if run['schema'] >= 4:
        # Each step but simplify that step_ties leaves untied gets one WARN saying why; a shared id gets one for all the
        # steps carrying it.
        shared = set()
        for i, (step, (reason, j)) in enumerate(zip(run['steps'], step_ties(run, dispatches))):
            kind, agent_id = step['step'], step['agent_id']
            if kind == 'simplify' or reason == 'tied' or agent_id in shared:
                continue
            if reason == 'missing':
                problems.append(problem('step_agent_missing', f'{kind} step {nth[i]} has no agent id', step=step))
            elif reason == 'duplicate':
                shared.add(agent_id)
                sharing = ' and '.join(f"{s['step']} step {nth[k]}" for k, s in enumerate(run['steps'])
                                       if s['agent_id'] == agent_id)
                problems.append(problem('step_agent_duplicate', f'{sharing} share agent id {agent_id}', step=step))
            elif reason == 'unknown':
                problems.append(problem('step_agent_unknown',
                                        f"{kind} step {nth[i]}'s agent id {agent_id} matches no launched dispatch",
                                        step=step))
            else:
                problems.append(problem('step_agent_mismatch', f"{kind} step {nth[i]}'s agent id {agent_id} belongs "
                                        f"to {article(old_kind(run, dispatches[j]) or 'non-step')} dispatch",
                                        step=step,
                                        agent=dispatches[j]['inp'].get('subagent_type')))
    # A schema 4 step is checked against the dispatch ties_by_id gives it, an older one, the n-th step of a kind,
    # against the n-th launched dispatch of that kind.
    for kind, (_, name, keys) in COUNT_LINES.items():
        if run['schema'] >= 4:
            compared = [(nth[i], step, dispatches[tied[i]]) for i, step in enumerate(run['steps'])
                        if i in tied and step['step'] == kind]
        else:
            compared = [(n, step, d) for n, (step, d) in enumerate(zip(steps[kind], launched[kind]), 1)]
        for n, step, d in compared:
            line = count_line(d['report'], name) if d['report'] is not None else None
            if line is not None and any(step['counts'].get(k, 0) != line.get(k, 0) for k in keys):
                problems.append(problem('step_counts_differ',
                                        f"{kind} step {n} counts {findings_text(step['counts'])} differ from its "
                                        f"report's {findings_text(line)}", step=step))
            if (run['schema'] >= 5 and line is not None and 'strengths' in line and step['strengths'] is not None
                    and len(step['strengths']) != line['strengths']):
                problems.append(problem('step_counts_differ', f"{kind} step {n} has {len(step['strengths'])} "
                                        f"strengths, its report's count line says {line['strengths']}", step=step))
    for kind, (count_of, keys) in ADDS_UP.items():
        for n, step in enumerate(steps[kind], 1):
            tally = dict.fromkeys(keys, 0)
            for key in map(count_of, step['findings']):
                tally[key] = tally.get(key, 0) + 1
            if tally != {k: step['counts'].get(k, 0) for k in keys}:
                problems.append(problem('findings_dont_add_up', f"{kind} step {n} findings don't add up to its counts",
                                        step=step))
    if run['schema'] >= 5:
        for i, step in enumerate(run['steps']):
            kind = step['step']
            # A category off the step's list reads as absent; it is named in its own warning, not counted as missing.
            unlabelled = [f['id'] or '?' for f in step['findings']
                          if (f['category'] is None and f['off_list'] is None) or f['validity'] is None]
            if unlabelled:
                problems.append(problem('findings_unlabelled', f"{kind} step {nth[i]} findings {', '.join(unlabelled)} "
                                        f"have no category or validity", step=step))
            off_list = [f"{f['id'] or '?'} ({f['off_list']})" for f in step['findings'] if f['off_list'] is not None]
            if off_list:
                problems.append(problem('category_off_list', f"{kind} step {nth[i]} findings {', '.join(off_list)} "
                                        f"have a category off the list", step=step))
            strengths = step['strengths']
            if kind in STRENGTH_STEPS and (strengths is None or len(strengths) > 3 or any(
                    s['category'] is None or s['summary'] is None for s in strengths)):
                problems.append(problem('strengths_unrecorded', f'{kind} step {nth[i]} strengths are missing, more '
                                        f'than three, or lack a category or summary', step=step))
    verdicts = dict.fromkeys(VERDICTS, 0)
    for step in run['steps']:
        for finding in step['findings']:
            for verdict in finding['verdicts']:
                verdicts[verdict] = verdicts.get(verdict, 0) + 1
    checks = steps['fix_check'] + steps['final_fix_check']
    if verdicts != {k: sum(s['counts'].get(k, 0) for s in checks) for k in VERDICTS}:
        problems.append(problem('verdicts_dont_add_up',
                                "fix-check verdicts in findings don't add up to the fix-check steps' counts"))
    missing = missing_skills(run, events, dispatches, pins)
    problems += [problem('required_skill_missing', f'required skill {skill} did not run', skill=skill)
                 for skill, d in missing if d is None]
    # The stages by pace moved the meanings: the stage a run recorded after STAGES_BY_PACE_FROM is checked as the old
    # stage that means the same (its 2 as the old 3, its 3 as Out), on that day as either, and before it as recorded.
    raw = field(run, 'stage', str, None)
    tables = stage_tables(stage_day(run))
    after = not any(table is PAST_RECOMMENDED for table in tables)
    mapped = {'2': '3', '3': 'out'}.get(raw, raw)
    stages = tuple(raw if table is PAST_RECOMMENDED else mapped for table in tables)
    off_fable = after and raw in ('2', '3', 'out')   # the stage moved its seats off Fable
    run_day = run['_time'].date().isoformat() if run['_time'] is not None else None
    no_rules = lacks_rules(run)
    for d, step in zip(dispatches, dispatch_steps(run, dispatches)):
        inp, sub = d['inp'], d['sub']
        agent = inp.get('subagent_type')
        pin = pins.get(agent)
        if pin is None or sub is None:
            continue
        sub_tr = sub_usage(sub)
        model, effort = ran_on(sub_tr)
        # The overrides the stage allows, in the old stage names: up to and on REPLAY_SEATS_FROM, an explicit model in
        # stage 3 or Out; final-reviewer's seats (Opus at xhigh in Out, and in stage 3 for a dispatch from
        # OPUS_SEATS_FROM on, in a risk area Fable outside Out at xhigh passed up to and on REPLAY_SEATS_FROM and Opus at
        # max passed from it on in any stage, and Fable at high as a pair's second half); and, for a dispatch on or
        # before the day a seat moved, the agent's old pin from PAST_PINS, but a Fable one only when the recorded stage
        # left the seat on Fable. A model or effort the transcript doesn't show passes.
        final = agent == 'final-reviewer'
        fable = on_model(model or '', 'fable')
        day = d['time'][:10] if d['time'] else run_day
        staged = day is None or day <= REPLAY_SEATS_FROM   # the stages were still read
        effort_ok = not effort or not pin['effort'] or effort == pin['effort']
        model_ok = (not model or not pin['model'] or on_model(model, pin['model'])
                    or staged and bool(inp.get('model')) and any(stage in ('3', 'out') for stage in stages))
        opus_seat = day is None or day >= OPUS_SEATS_FROM
        risk = run.get('risk_area') is True
        max_seat = day is None or day >= REPLAY_SEATS_FROM
        opus = not model or on_model(model, 'opus')
        max_ok = risk and max_seat and opus and inp.get('effort') == effort == 'max'
        seat_ok = final and (max_ok or any((stage == 'out' or stage == '3' and opus_seat) and effort == 'xhigh' and opus
                                           or fable and stage != 'out' and risk and staged
                                           and inp.get('effort') == effort == 'xhigh'
                                           or fable and d['pair'] and effort == 'high' for stage in stages))
        fits = model_ok and effort_ok or seat_ok
        # From stage 2 on, a Fable-pinned agent is moved off Fable, so one that ran on Fable passes only on a seat.
        moved = off_fable and on_model(pin['model'] or '', 'fable') and fable
        if moved:
            fits = seat_ok
        old_ok = any(day is not None and day <= last and not (off_fable and old_model == 'fable')
                     and not off_request(model, effort, old_model, old_effort)
                     for last, old_model, old_effort in PAST_PINS.get(agent, ()))
        if not (fits or old_ok):
            why = f', but stage {raw} moves it to opus' if moved else ''
            pinned = f"{pin['model']}/{pin['effort']}" if pin['effort'] else pin['model']
            problems.append(problem('agent_off_pin', f"{agent} ran on {model}/{effort}, pinned "
                                    f"{pinned}{why}: {inp.get('description')}",
                                    step=step, agent=agent))
        problems += [problem('agent_skill_missing', f"{agent} ran without its skill {skill}: {inp.get('description')}",
                             step=step, skill=skill, agent=agent)
                     for skill, owner in missing if owner is d]
        if day is not None and day > LEAN_START_FROM:
            start = sub_tr.start_context
            if start is not None and start > START_CAP:
                problems.append(problem('agent_start_heavy', f"{agent} started at {start} tokens, over {START_CAP}: "
                                        f"{inp.get('description')}", step=step, agent=agent))
            if (agent in RULES_READERS and not no_rules
                    and not any(os.path.basename(p) == 'CLAUDE.md' for _, p in read_calls(sub))):
                problems.append(problem('project_rules_unread', f"{agent} read no CLAUDE.md: {inp.get('description')}",
                                        step=step, agent=agent))
    if run.get('risk_area') is True and run.get('path') == 'small':
        problems.append(problem('risk_area_small_path', 'risk area on the Small path'))
    checked = {s['wave'] for s in steps['task_review']}
    problems += [problem('wave_unchecked', f"wave {w['wave']} has no wave check step",
                         step={'step': 'task_review', 'wave': w['wave']})
                 for w in run['waves'] if w['wave'] not in checked]
    if run['schema'] >= 3 and run.get('path') == 'plan':
        offered = {o['skill'] for o in run['offers']}
        problems += [problem('offer_not_recorded', f'no {skill} offer recorded', skill=skill)
                     for skill in REQUIRED_OFFERS if skill not in offered]
    return problems


def plan_kits(run):
    """{kit name: [task numbers]} from the run's plan file, a relative plan joined to its project; None when the
    record has no plan or the file can't be read. A task is a "### Task N" heading, and carries a kit when a line
    before the next heading names it as PLAN_KIT reads it."""
    plan, project = field(run, 'plan', str, None), field(run, 'project', str, None)
    if plan is None or (not os.path.isabs(plan) and project is None):
        return None
    try:
        with open(os.path.join(project or '', plan), encoding='utf-8') as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    kits, task = {}, None
    for line in lines:
        if line.startswith('#'):
            found = PLAN_TASK.match(line)
            task = int(found.group(1)) if found else None
            continue
        found = PLAN_KIT.match(line)
        if task is not None and found:
            kits.setdefault(found.group(1), []).append(task)
    return kits


def check_kits(run, path, end, dispatches):
    """Problems in a schema 6 run's kits: one the plan marks or a kit review names that the record lacks (a review
    step naming no kit too), a kit task with no kit review step naming the kit or no check, each only when the
    kit's stages are None or hold review or checks, a check that did not pass, the kits rules file unread in the main
    transcripts, and a kit file no reader read, the readers being the main transcripts and the implementers."""
    problems, names = [], {k['name'] for k in run['kits']}
    planned = plan_kits(run) or {}
    problems += [problem('kit_unrecorded', f"the plan marks tasks {', '.join(map(str, tasks))} with kit {name} but "
                                           'the record names no such kit')
                 for name, tasks in planned.items() if name not in names]
    problems += [problem('kit_unrecorded', f"kit {name} was reviewed but the record names no such kit", step=s)
                 for s in run['steps'] if s['step'] == 'kit_review'
                 for name in s['kits'] or [None] if name not in names]
    for kit in run['kits']:
        name = kit['name']
        stages = KIT_STAGES if kit['stages'] is None else kit['stages']
        for t in kit['tasks'] or [None]:
            on = f' on task {t}' if t is not None else ''
            if 'review' in stages and not any(
                    s['step'] == 'kit_review' and name in s['kits'] and (t is None or s['task'] in (t, None))
                    for s in run['steps']):
                text = (f"task {t} carries kit {name} but has no kit review step" if t is not None
                        else f"kit {name} has no kit review step")
                problems.append(problem('kit_review_missing', text, step={'step': 'kit_review', 'task': t}))
            checks = [c for c in run['kit_checks'] if c['kit'] == name and (t is None or c['task'] == t)]
            if not checks and 'checks' in stages:
                problems.append(problem('kit_check_missing', f"kit {name}'s checks did not run{on}"))
            problems += [problem('kit_unverified', f"kit {name}'s checks ended {c['result']}{on}")
                         for c in checks if c['result'] != 'passed']
    if not run['kits']:
        return problems
    main_reads = [file_path for main, main_end in chain_windows(path, end)
                  for time, file_path in read_calls(main) if in_window(time, None, main_end)]
    if not any(norm_path(p).endswith(KIT_RULES) for p in main_reads):
        problems.append(problem('kit_rules_unread', 'a kit ran but the kits rules file was never read'))
    subs = [d['sub'] for d in dispatches
            if d['kind'] == 'implement' and d['sub'] is not None]
    if field(run, 'path', str, None) == 'full' and not subs:
        return problems
    read = {norm_path(os.path.normpath(p)) for p in main_reads + [p for sub in subs for _, p in read_calls(sub)]}
    problems += [problem('kit_file_unread', f"kit {kit['name']}'s file {os.path.basename(f)} was read by no "
                                            'implementer', agent='implementer')
                 for kit in run['kits'] for f in kit['files'] if norm_path(os.path.normpath(f)) not in read]
    return problems


def window_final_report(dispatches):
    """The report of the window's last final review that is no pair half, or None."""
    finals = [d['report'] for d in dispatches
              if d['report'] is not None and d['kind'] == 'final_review' and not d['pair']]
    return finals[-1] if finals else None


def record_final_report(run, dispatches):
    """The report of the record's final review: for schema 4, the dispatch tie_steps ties to its last final_review
    step, None when untied or absent; before it, window_final_report's."""
    if run['schema'] < 4:
        return window_final_report(dispatches)
    ties = tie_steps(run, dispatches)
    last = max((i for i, s in enumerate(run['steps']) if s['step'] == 'final_review'), default=None)
    return dispatches[ties[last]]['report'] if last in ties else None


def check_run(path, start, end, run, pins):
    """Problems shown by the rows timed in (start, end] of the main transcript path and its subagent transcripts, and
    for a schema 2 run its steps against them and against the agents' pins."""
    events, launched = span_events(path, start, end)
    agents = [value[1] for _, kind, value in events if kind == 'agent' and value[0] in launched]
    schema2 = run['schema'] >= 2
    dispatches = span_dispatches(path, start, end)
    ran = run['simplify']['ran']
    problems, since, simplified = [], False, False
    halves = pair_halves(events, launched)
    for _, kind, value in events:
        if kind == 'simplify':
            since = simplified = True
        elif launches_final_review(kind, value, launched) and value[0] not in halves:
            # When the record says simplify did not run, its own warning covers these.
            if not since and ran != 'no':
                problems.append(problem('final_review_without_simplify',
                                        f"final review without simplify: {value[1].get('description')}",
                                        step={'step': 'final_review'}))
            since = False
    # A schema 2 record's simplify steps are checked against the simplify calls in check_steps instead.
    recorded = None if schema2 else ran
    if recorded == 'no' and simplified:
        problems.append(problem('simplify_record_differs',
                                'record says simplify did not run but the transcript has a simplify call',
                                step={'step': 'simplify'}))
    elif recorded in ('agents', 'inline') and not simplified:
        problems.append(problem('simplify_record_differs',
                                f'record says simplify ran ({recorded}) but the transcript has no simplify call',
                                step={'step': 'simplify'}))
    problems += [problem('agent_not_found', f"agent type '{value}' not found", agent=value)
                 for _, kind, value in events if kind == 'not_found']
    for d, step in zip(dispatches, dispatch_steps(run, dispatches)):
        if d['report'] is None:
            continue
        if schema2 and d['kind'] in COUNT_LINES:
            label, name, _ = COUNT_LINES[d['kind']]
        elif is_review(d['inp']):
            label, name = 'review', 'Findings'
        else:
            continue
        if count_line(d['report'], name) is None:
            problems.append(problem('count_line_missing',
                                    f"{label} report has no {name}: line: {d['inp'].get('description')}",
                                    step=step, agent=d['inp'].get('subagent_type')))
    report = record_final_report(run, dispatches)
    found = findings_line(report) if report is not None else None
    if found is not None and found != run['final_findings']:
        problems.append(problem('final_findings_differ',
                                f"record's final_findings {findings_text(run['final_findings'])} differ from the "
                                f"final review's {findings_text(found)}", step={'step': 'final_review'}))
    unnamed = [inp for inp in agents if inp.get('subagent_type') in UNNAMED_TYPES]
    problems += [problem('named_role_by_general_purpose', f"named role by general-purpose: {inp.get('description')}",
                         agent=inp.get('subagent_type')) for inp in unnamed
                 if isinstance(inp.get('description'), str) and NAMED_ROLE.search(inp['description'])]
    problems += [problem('model_less_dispatch',
                         f"model-less general-purpose dispatch launched: {inp.get('description')}",
                         agent=inp.get('subagent_type')) for inp in unnamed if not inp.get('model')]
    if not transcript_events(path)[2]:
        problems.append(problem('startup_missing', 'startup guidelines missing from the session'))
    if schema2:
        problems += check_steps(run, dispatches, lead_in_skills(path, start) + events, pins)
    if run['schema'] >= 6 and field(run, 'path', str, None) != 'plan':
        problems += check_kits(run, path, end, dispatches)
    day, stage, run_path = stage_day(run), field(run, 'stage', str, None), field(run, 'path', str, None)
    # Stage 1 never warns, though its Full and plan cells are Opus, since the warning protects the Fable limit.
    if (day is not None and day >= STAGES_BY_PACE_FROM and stage != '1'
            and all(stage_cell(table, run_path, stage)[0] == 'opus' for table in stage_tables(day))):
        model = main_ran_on(path, start, end)[0]
        if model and on_model(model, 'fable'):
            problems.append(problem('stage_model_differs', f'main session ran on {model} in stage {stage}, which '
                                                           f'calls for opus on the {run_path} path'))
    return problems


def run_date(run):
    return run['_time'].date().isoformat() if run['_time'] is not None else 'no date'


def check_git(run, final_report):
    """Problems git shows in the run, and whether git was usable for every check that needed it: True, False, or None
    when no check needed git."""
    project, base, head = run.get('project'), run.get('base'), run.get('head')
    problems, results = [], []
    if run['fix_growth'] is not None:
        growth = recompute_fix_growth(project, base, head)
        results.append(growth is not None)
        if growth is not None:
            recorded = num(run['fix_growth'].get('fix_added'))
            off = abs(recorded - growth['fix_added'])
            if off > growth['fix_added'] / 2 and off > FIX_GROWTH_SLACK:
                problems.append(problem('fix_added_differs',
                                        f"record's fix_added {recorded} differs from git's {growth['fix_added']}"))
    if asks_for_conventions(final_report):
        added = conventions_added(project, base, head)
        results.append(added is not None)
        if added == 0:
            problems.append(problem('conventions_not_added',
                                    f'final review asked for a {CONVENTIONS} entry but the branch added none',
                                    step={'step': 'final_review'}))
    return problems, all(results) if results else None


def is_workflow_agent(tool_input):
    """An implementer or a final review, named or general-purpose: the session that dispatches one writes a record."""
    description = tool_input.get('description')
    return (tool_input.get('subagent_type') in WORKFLOW_TYPES or is_final_review(tool_input)
            or tool_input.get('subagent_type') in UNNAMED_TYPES and isinstance(description, str)
            and 'implement' in description.lower())


def span_windows(spans):
    """{transcript: [(start, end), ...]} for run_spans' spans: a span covers each transcript of its chain, from the
    span's start up to that transcript's cutoff."""
    windows = {}
    for path, start, end in spans.values():
        for p, p_end in chain_windows(path, end):
            windows.setdefault(p, []).append((start, p_end))
    return windows


def unrecorded_sessions(projects_root, spans, now):
    """(transcript path, problem) for each main transcript that launched a workflow agent this week, up to now,
    outside every run's span, but one whose last row is under UNRECORDED_GRACE old, which may still reach its
    record, and a replay session."""
    week = week_start(now)
    covered = span_windows(spans)
    out = []
    for path in main_transcripts(projects_root):
        if (file_usage(path)['last'] or '') > stamp(now - UNRECORDED_GRACE) or is_replay(path):
            continue
        events, launched, _ = transcript_events(path)
        own = covered.get(path, [])
        for timestamp, kind, value in events:
            t = parse_time(timestamp)
            if (kind == 'agent' and value[0] in launched and is_workflow_agent(value[1]) and t is not None
                    and week <= t <= now
                    and not any(in_window(timestamp, start, end) for start, end in own)):
                out.append((path, problem('unrecorded_session',
                                          f'session {os.path.basename(path)} ran workflow agents but wrote no run '
                                          'record')))
                break
    return out


def unsimplified_plan_reviews(projects_root, now):
    """(transcript path, problem) for each plan review a main transcript launched this week, up to now, with no
    launched plan simplify since the previous launched plan review."""
    week = week_start(now)
    out = []
    for path in main_transcripts(projects_root):
        events, launched, _ = transcript_events(path)
        simplified = False
        for timestamp, kind, value in events:
            t = parse_time(timestamp)
            if kind != 'agent' or value[0] not in launched or t is not None and t > now:
                continue
            simplified = simplified or is_plan_simplify(value[1])
            if is_plan_review(value[1]):
                if not simplified and t is not None and t >= week:
                    out.append((path, problem('plan_review_without_simplify',
                                              f"session {os.path.basename(path)}: plan review without "
                                              f"plan-simplifier: {value[1].get('description')}",
                                              step={'step': 'plan_review'})))
                simplified = False
    return out


def typed_triggers(events):
    """(timestamp, skill, met) for each typed trigger in a main transcript's events, met when a later event loads its
    skill."""
    return [(timestamp, skill, any(k == 'skill' and v == skill for _, k, v in events[i + 1:]))
            for i, (timestamp, kind, skill) in enumerate(events) if kind == 'typed']


def shared_triggers(events_by_path):
    """Each typed trigger in the main transcripts' events, given in path order, by its time and skill: [the
    transcripts holding it, in that order, whether any of them loads the skill later]. A forked session copies its
    parent's rows, so the copies are one trigger, typed once."""
    triggers = {}
    for path, events in events_by_path.items():
        for timestamp, skill, met in typed_triggers(events):
            entry = triggers.setdefault((timestamp, skill), [[], False])
            entry[0].append(path)
            entry[1] = entry[1] or met
    return triggers


def session_warnings(projects_root, spans, now):
    """(transcript path, problem) for each typed trigger the main transcripts hold this week, up to now, that no later
    load of its skill meets, on the transcript whose run span holds its row, else on the first transcript holding it,
    for each main transcript written this week with no run's span, over its chain, and no startup block but a replay
    session, and for each main transcript written this week with cap_slips over its own contexts and its events up to
    now, the threshold read over the whole transcript but only this week's slips kept, a slip's time counting once, on
    the first transcript by path that holds it."""
    week = week_start(now)
    covered = span_windows(spans)
    read = {path: transcript_events(path) for path in main_transcripts(projects_root)}
    upto = {path: [e for e in events if in_range(e[0], None, now)] for path, (events, _, _) in read.items()}
    triggers = shared_triggers(upto)
    # A trigger warns on the holder whose run span holds its row, else on the first holder by path.
    owners = {key: next((p for p in holders if any(in_window(key[0], start, end) for start, end in covered.get(p, []))),
                        holders[0])
              for key, (holders, _) in triggers.items()}
    out, slipped = [], set()
    for path, (_, _, startup) in read.items():
        name = os.path.basename(path)
        for (timestamp, skill), (_, met) in triggers.items():
            if owners[(timestamp, skill)] != path or met:
                continue
            t = parse_time(timestamp)
            if t is not None and t >= week:
                out.append((path, problem('typed_skill_not_loaded',
                                          f"session {name}: typed '{skill}' but {skill} never loaded", skill=skill)))
        # A session with a run gets the per-run line instead. Its rows say whether it ran this week, since a chat-only
        # session has no events; the file's time only screens, as the app rewrites old transcripts' metadata rows.
        touched = not stale(path, week)
        this_week = (file_usage(path)['last'] or '') >= stamp(week)
        if path not in covered and not startup and touched and this_week and not is_replay(path):
            out.append((path, problem('startup_missing', f'session {name}: startup guidelines missing')))
        if this_week:
            # No shared Transcripts, so a fork keeps its copied prefix and its thresholds; a slip warns once.
            contexts = usage_of([path], [], None, now, {'skipped': 0}).contexts
            slips = [s for s in cap_slips(contexts, upto[path]) if s[0] >= stamp(week) and s[0] not in slipped]
            slipped.update(t for t, _ in slips)
            if slips:
                out.append((path, problem('cap_no_offer', f'session {name}: turn ends past the context cap with no '
                                                          f'handoff offer: {len(slips)} '
                                                          f'(largest {max(n for _, n in slips) // 1000}K)')))
    return out


def context_info(projects_root, now):
    """The information lines on the main transcripts written this week, up to now: their inline sweeps, and how many
    went OVER_CAP_CALLS or more calls past the cap with no handoff; each left out when its count is 0."""
    week = stamp(week_start(now))
    inline = over = 0
    seen = Transcripts(None, None)  # a copied transcript's messages and calls count once
    for path in main_transcripts(projects_root):
        if (file_usage(path)['last'] or '') < week:
            continue
        tr = usage_of([path], [], None, now, {'skipped': 0}, shared=seen)
        events = [e for e in transcript_events(path)[0] if in_window(e[0], None, stamp(now))]
        inline += sweep_counts(sweeps(tr.calls, events, {}))['inline']
        context = context_facts(tr.contexts, events)
        over += context is not None and context['calls_over_cap'] >= OVER_CAP_CALLS and context['handoff'] is None
    return ([f'inline sweeps: {inline}'] if inline else []) + (
        [f'over the cap without a handoff: {over} transcripts'] if over else [])


def archive_line(run):
    """The information line on a schema 2 run's archive, or None when it's there with the run's Started: time."""
    try:
        with open(os.path.expanduser(run['archive']), encoding='utf-8', errors='replace') as f:
            started = [line[len('Started:'):] for line in f if line.startswith('Started:')]
    except (OSError, ValueError):  # open() raises ValueError for a path with a NUL in it.
        return 'archive missing'
    return None if parse_time(started[0] if started else None) == run['_started'] else 'archive Started: differs'


def unpriced_warnings(unpriced):
    """One warning per model of unpriced, a Transcripts' unpriced, in sorted order."""
    return [warning(problem('unpriced_model', f'{model} has no price in PRICES; its cost shows as null'))
            for model in sorted(unpriced)]


def missing_facts(run):
    """A schema 8 record's warning naming the facts it leaves out: headline, spec (on plan and Full records) and the
    goal key."""
    if run['schema'] < 8:
        return []
    names = [name for name, missing in (
        ('headline', run['headline'] is None),
        ('spec', run['spec'] is None and field(run, 'path', str, None) in ('plan', 'full')),
        ('goal', 'goal' not in run['_raw'])) if missing]
    return [problem('record_fact_missing', 'record lacks ' + ', '.join(names))] if names else []


def goal_problems(run):
    """A schema 8 record's warning when its goal is not null and goal_value reads it as no goal (a list or number
    included), so it reads as none."""
    goal = run['_raw'].get('goal')
    if run['schema'] < 8 or goal_value(goal) is not None:
        return []
    return [problem('goal_not_slug', f'record goal {goal!r} is not one slug, so it reads as none')]


def plan_pair_problems(run):
    """A schema 9 plan record's warning naming what its plan pair lacks: the built level, a plan per level, and the
    plan_effort of each plan_simplify and plan_review step."""
    if run['schema'] < 9 or field(run, 'path', str, None) != 'plan' or run['plan_pair'] is None:
        return []
    pair = run['plan_pair']
    gaps = ['built level'] if pair['built'] is None else []
    if sorted(p['effort'] or '' for p in pair['plans']) != sorted(PLAN_LEVELS):
        gaps.append('a plan per level')
    nth = [sum(s['step'] == step['step'] for s in run['steps'][:i + 1]) for i, step in enumerate(run['steps'])]
    gaps += [f"plan_effort on {step['step']} step {nth[i]}" for i, step in enumerate(run['steps'])
             if step['step'] in ('plan_simplify', 'plan_review') and step['plan_effort'] is None]
    return [problem('plan_pair_incomplete', 'plan pair lacks ' + ', '.join(gaps))] if gaps else []


# Copied from scripts/skills_check.py, since scripts can't import each other, and cached: keep them the same.
@functools.lru_cache(maxsize=None)
def kit_folders(kits):
    """The folder of every kit `kit.py list` lists under kits, as `kit.py show` gives it, links resolved; [] when a
    call fails."""
    kit_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kit.py')

    def kit(*args):
        p = subprocess.run([sys.executable, '-I', kit_py, *args, '--kits', kits], capture_output=True, text=True,
                           encoding='utf-8', timeout=60)
        if p.returncode != 0:
            raise ValueError(p.stdout + p.stderr)
        return json.loads(p.stdout)

    try:
        return [os.path.realpath(kit('show', listed['name'])['folder']) for listed in kit('list')['kits']]
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
        return []


def in_kits_repo(run):
    """Whether the run's spec project is the kits repo: its checkout holds an installed kit's folder."""
    project = norm_path(run['spec']['project']) + '/'
    return any(norm_path(folder).startswith(project) for folder in kit_folders(KITS_DIR))


def kit_search_problems(run, span):
    """A schema 12 plan record's warning when its spec is in the kits repo and it lacks kit_search, or names a time no
    skills-check load in span's chain, each transcript read up to its own end, came at or before (a value that is no
    time included); "not a new kit" passes."""
    if run['schema'] < 12 or field(run, 'path', str, None) != 'plan' or run['spec'] is None or not in_kits_repo(run):
        return []
    value = run['kit_search']
    if value is None:
        return [problem('kit_search_missing', 'plan record in the kits repo lacks kit_search')]
    if value == 'not a new kit' or not span:
        return []
    t = parse_time(value)
    if t is not None and any(kind == 'skill' and name == 'skills-check' and in_window(ts, None, stamp(t))
                             for ts, kind, name in span_events(span[0], None, span[2])[0]):
        return []
    return [problem('kit_search_unloaded', f'kit_search {value!r} has no skills-check load at or before it')]


def summary_problems(run, now):
    """A Small or Full record's warning when it is dated from SUMMARIES_FROM on, at least SUMMARY_GRACE_DAYS before now,
    and has no client summary; a record with no run key, which summary.py due never lists, gets none."""
    if (field(run, 'path', str, None) not in ('small', 'full') or run['summary'] is not None or run['_time'] is None
            or key_tuple('run', run) is None or run_date(run) < SUMMARIES_FROM
            or now - run['_time'] < datetime.timedelta(days=SUMMARY_GRACE_DAYS)):
        return []
    return [problem('summary_missing', 'no client summary recorded')]


def health(projects_root, runs, now, records, pins, spans):
    """Warnings for the problems the transcripts and git show in each run, for this week's sessions with no run
    record and for this week's plan reviews with no plan simplify, then the information lines, then each run's own
    warnings, information lines and git evidence (check_git's usable) in runs' order, then the session warnings by
    transcript path; records is the whole run log, pins the agent files' read_pins and spans the log's run_spans."""
    span_of = {id(r): spans.get(i) for i, r in enumerate(records)}
    warns, info, unavailable, per_run = [], [], 0, []
    for r in runs:
        label = f"{r.get('branch')} ({run_date(r)})"
        span = span_of.get(id(r))
        problems = check_run(*span, r, pins) if span else [problem('no_transcript', 'no session transcript found')]
        problems += missing_facts(r)
        problems += goal_problems(r)
        problems += plan_pair_problems(r)
        problems += kit_search_problems(r, span)
        problems += summary_problems(r, now)
        git_problems, usable = check_git(r, (record_final_report(r, span_dispatches(*span)) if span else None) or '')
        unavailable += usable is False
        own_warns = [warning(p, run=run_ref(r), label=label) for p in problems + git_problems]
        own_info = []
        count = count_not_proportionate(*span) if span else 0
        if count:
            own_info.append(f'{label}: {NOT_PROPORTIONATE}: {count}')
        archive = archive_line(r) if r['schema'] >= 2 and isinstance(r.get('archive'), str) and r['archive'] else None
        if archive:
            own_info.append(f'{label}: {archive}')
        warns += own_warns
        info += own_info
        per_run.append((own_warns, own_info, usable))
    if unavailable:
        info.append(f'Git evidence unavailable for {unavailable} runs')
    info += context_info(projects_root, now)
    sessions = [warning(p, session=path) for path, p in
                unrecorded_sessions(projects_root, spans, now) + unsimplified_plan_reviews(projects_root, now)
                + session_warnings(projects_root, spans, now)]
    per_session = {}
    for w in sessions:
        per_session.setdefault(w['session'], []).append(w)
    return warns + sessions, info, per_run, per_session


def run_warnings(projects_root, runs, now, records, pins, spans):
    """Warnings for these runs (simplify recorded as not run, then the health warnings), the information lines, each
    run's own warnings (its simplify warning first), information lines and git evidence, and the session warnings by
    transcript path."""
    warns, info, per_run, per_session = health(projects_root, runs, now, records, pins, spans)
    simplify = [[warning(problem('simplify_not_run', f"simplify did not run on {r.get('branch')} ({run_date(r)})",
                                 step={'step': 'simplify'}), run=run_ref(r))] if r['simplify']['ran'] == 'no' else []
                for r in runs]
    return (sum(simplify, []) + warns, info,
            [(own_simplify + own_warns, own_info, usable)
             for own_simplify, (own_warns, own_info, usable) in zip(simplify, per_run)],
            per_session)


def share_pct(advisor, fable):
    total = advisor + fable
    return 100.0 * advisor / total if total > 0 else 0.0


def share_text(advisor, fable):
    pct = share_pct(advisor, fable)
    text = f'{pct:.0f}% (${advisor:.2f} of ${advisor + fable:.2f})'
    return text + (' STOP' if pct > STOP_SHARE else '')


def trial(runs):
    """The ended advisor trial's count: its Full runs with the advisor on."""
    return f"runs {sum(1 for r in runs if r.get('path') == 'full' and r['advisor'])}"


def group_totals(group):
    """The group of runs' count, and its summed tasks, fix rounds, stops, final findings and failing-test results."""
    tot = {'runs': len(group), 'tasks': 0, 'fix_rounds': 0, 'stops': 0}
    tot.update((k, 0) for k in FINDINGS + TEST_RESULTS)
    for r in group:
        for k in ('tasks', 'fix_rounds', 'stops'):
            tot[k] += num(r.get(k))
        for k in FINDINGS:
            tot[k] += r['final_findings'][k]
        for item in r['failing_test']:
            tot[item['result']] += 1
    return tot


def group_line(name, group):
    tot = group_totals(group)
    keys = ('runs', 'tasks') + FINDINGS + ('fix_rounds', 'stops') + TEST_RESULTS
    return f'  {name} ' + ' '.join(f'{k}={tot[k]}' for k in keys)


def run_line(r):
    growth = r['fix_growth']
    found = findings_text(r['final_findings'])
    return (f"    {r.get('date')} {r.get('project')} {r.get('branch')} path={r.get('path')} {found} "
            f"fix_rounds={num(r.get('fix_rounds'))} stops={num(r.get('stops'))} simplify {r['simplify']['ran'] or 'unknown'}"
            + (f" fix +{num(growth.get('fix_added'))}/task +{num(growth.get('task_added'))}" if growth else ''))


def rate(count, calls):
    return f'{count * 1000.0 / calls:.1f}' if calls else '0.0'


def advisor_facts(adv, notes, runs):
    """Everything the full report says about the advisor, as data, from unit_advisor's facts adv and the notes counts
    {'notes', 'changed', 'missing'}."""
    weeks = []
    for w in adv['weeks']:
        share = share_pct(w['advisor'], w['fable'])
        weeks.append(dict(w, share=share, stop=share > STOP_SHARE))
    return {'calls': adv['calls'], 'tokens': adv['tokens'], 'cost': adv['cost'], 'by_role': adv['by_role'],
            'failed': adv['failed'], 'notes': notes['notes'], 'changed': notes['changed'], 'missing': notes['missing'],
            'weeks': weeks, 'trial': trial(runs)}


def full_report(tr, runs, stats, since, now, projects_root):
    out = [f"Workflow report{' since ' + since.date().isoformat() if since else ''}"]
    advisor = advisor_facts(unit_advisor(tr), unit_notes(tr), runs)
    tk = advisor['tokens']
    out.append(f"Advisor calls: calls={advisor['calls']} input={tk['input']} output={tk['output']} "
               f"cache_read={tk['cache_read']} cache_write={tk['cache_write']} cost=${advisor['cost']:.2f}")
    out.append('Advisor calls by role:')
    for label, role in advisor['by_role'].items():
        out.append(f"  {label}: calls={role['calls']}" + (' FLAG should not consult' if role['flagged'] else ''))
    out.append(f"Advisor failed calls: {pairs(advisor['failed'])}")
    out.append(f"Advisor notes: notes={advisor['notes']} changed={advisor['changed']} missing={advisor['missing']}")
    out.append('Weeks from Sunday 07:00 UTC, advisor share of Fable use:')
    for week in advisor['weeks']:
        out.append(f"  {week['week']}: " + share_text(week['advisor'], week['fable']))
    out.append(f"Advisor trial: {advisor['trial']}")
    out.append('Runs, advisor on and off:')
    for name, flag in (('advisor=on', True), ('advisor=off', False)):
        group = [r for r in runs if r['advisor'] == flag]
        out.append(group_line(name, group))
        out.extend(run_line(r) for r in group)
    out.append(f'Later fix commits within {FIX_WINDOW_DAYS} days on the same files (candidates to confirm):')
    for r in runs:
        for sha, date, subject in later_fixes(r):
            out.append(f"  {r.get('project')} {r.get('branch')}: {sha} {date} {subject}")
    out.append('Hook decisions:')
    hooks = dict(tr.hooks)
    for reason, count in guard_refusals(projects_root, since, now).items():
        key = ('guard-agent-dispatch.py', 'deny', reason)
        hooks[key] = hooks.get(key, 0) + count
    for (name, decision, reason), count in sorted(hooks.items()):
        out.append(f'  {name} {decision} x{count}: {reason}')
    calls = tr.main_calls
    out.append(f'Questions: main_calls={calls} typed={tr.typed} ({rate(tr.typed, calls)} per 1000) '
               f'ask_user_question={tr.ask_user} ({rate(tr.ask_user, calls)} per 1000) '
               f'wrap_up_ask={tr.wrap_up_ask} ({rate(tr.wrap_up_ask, calls)} per 1000)')
    out.append(f"Malformed lines: skipped={stats['skipped']}")
    return '\n'.join(out)


def warnings(projects_root, runs, now, records, pins, spans):
    """This week's WARN lines."""
    week = week_start(now)
    return texts(run_warnings(projects_root, [r for r in runs if r['_time'] is not None and r['_time'] >= week], now,
                              records, pins, spans)[0])


def template_drift(stamp_path):
    """The note that origin/main has commits since the export stamp's sha, or None when it has none or the stamp, its
    repo or git is unusable."""
    stamp = read_json_dict(stamp_path)
    out = git_range(field(stamp, 'repo', str, None), field(stamp, 'sha', str, None), 'origin/main', 'rev-list',
                    '--count')
    if not out or int(out) == 0:
        return None
    return (f"Template: {int(out)} commits on main since the last export ({field(stamp, 'date', str, '?')}), "
            'run /workflow-export')


def brief_report(tr, runs, now, records, projects_root, pins, spans, stamp_path, label_warns):
    week = week_start(now)
    warns = (warnings(projects_root, runs, now, records, pins, spans)
             + texts(label_warns + unpriced_warnings(tr.unpriced)))
    if warns:
        last = warns[0] + (f' (+{len(warns) - 1} more, run --health)' if len(warns) > 1 else '')
    else:
        last = f'Consultations with no note: {tr.missing}'
    drift = template_drift(stamp_path)
    if drift is not None:
        last += '; ' + drift
    lines = ["Advisor share of this week's Fable use: " + share_text(tr.week_advisor.get(week, 0.0),
                                                                    tr.week_fable.get(week, 0.0)),
             last]
    return '\n'.join(lines)


def spent(models):
    """The summed tokens of a Transcripts' models, and their cost; a model PRICES lacks adds tokens only."""
    return ({label: sum(m[label] for m in models.values()) for label, _ in TOKENS},
            sum(m['cost'] for m in models.values() if m['cost'] is not None))


def pct_sum(values):
    """The sum of the values, or None when any is None."""
    values = list(values)
    return None if None in values else sum(values, 0.0)


def pct_sums(parts):
    """fable_pct and all_pct, each the pct_sum of the parts' own within one account, and their pct_by_account."""
    return merge_by(parts, LIMITS, 'pct_by_account', lambda entries, limit: pct_sum(e[limit] for e in entries))


def points_sums(parts):
    """fable_points and all_points, each the summed known values of the parts within one account, and their
    points_by_account, an entry with no known value naming no account."""
    return merge_by(parts, POINTS, 'points_by_account', points, skip_unknown=True)


def fold_by(by, keys, list_key):
    """The values under keys of by, account key -> its values, as one account's: each value of the only account, None
    with two or more, beside list_key, the list of {'account', <keys>} in by's order."""
    entries = [{'account': account, **{k: values[k] for k in keys}} for account, values in by.items()]
    return {**{k: entries[0][k] if len(entries) == 1 else None for k in keys}, list_key: entries}


def merge_by(parts, keys, list_key, add, skip_unknown=False):
    """fold_by of each account's add(entries, key) over the parts' list_key entries of that account, in first-seen
    order; with no entry, add over the parts themselves beside an empty list. With skip_unknown, as the points folds
    pass it, an entry with no known value under any key adds nothing and names no account."""
    by = {}
    for p in parts:
        for e in p[list_key]:
            if not skip_unknown or any(e[k] is not None for k in keys):
                by.setdefault(e['account'], []).append(e)
    if not by:
        return {**{k: add(parts, k) for k in keys}, list_key: []}
    return fold_by({account: {k: add(entries, k) for k in keys} for account, entries in by.items()}, keys, list_key)


def unit_pct(models, advisor):
    """A unit's or a phase's fable_pct and all_pct: the pct_sum over its models entries and its advisor."""
    return pct_sums([*models.values(), advisor])


def skill_entries(events, main_events, run):
    """The skill loads in events, each with its outcome from SKILL_OUTCOMES: the path of a later spec or plan write in
    main_events, the record run's simplify counts or failing-test results, or whether events hold a record write; or
    "ran". run is None for a session with no record."""
    entries = []
    for timestamp, kind, name in events:
        if kind != 'skill':
            continue
        source = SKILL_OUTCOMES.get(name)
        if source in ('spec', 'plan'):
            folder = SPECS_AND_PLANS[source]
            outcome = next((value for t, k, value in main_events
                            if k == 'wrote' and t > timestamp and folder in norm_path(value)), None)
        elif source == 'simplify':
            outcome = {k: run['simplify'][k] for k in ('applied', 'skipped')} if run else None
        elif source == 'failing_test':
            outcome = run['failing_test'] if run else None
        elif source == 'record':
            outcome = run is not None and any(k == 'write' for _, k, _ in events)
        else:
            outcome = 'ran'
        entries.append({'name': name, 'time': timestamp, 'outcome': outcome})
    return entries


def unit_phases(path, start, end, unit_path, run_ends=(), chained=True):
    """The phase function of a run or session whose main transcript is path, over the window (start, end]: a run's,
    on path unit_path, or a session's, with unit_path None and run_ends the ends of its transcript's run windows.

    The main session's phase changes at each of its own events in the window, and when chained over every transcript
    of path's chain_paths, each up to its cutoff (a session reads its own transcript only, unchained): a skill load
    named in SKILL_PHASES, a simplify call, which starts the simplify span, and a launched final review or a run
    window's end, which ends it. A subagent transcript takes its dispatch's step kind, else its agent's phase in
    AGENT_PHASES, else implement for a general-purpose implementer, else the main session's phase at its launch; one that no
    dispatch in the window launched is unattributed.
    """
    chain = chain_windows(path, end) if chained else [(path, end)]
    mains, launched, own = {p for p, _ in chain}, {}, []
    for main, main_end in chain:
        events, main_launched, _ = transcript_events(main)
        launched.update(main_launched)
        own += [e for e in events if in_window(e[0], start, main_end)]
    first = PATH_PHASES.get(unit_path, 'unattributed')
    times, phases, loaded, in_simplify = [], [], first, False
    # A run's end sorts after the events at its time, so a simplify call or skill load at that time is the run's.
    marks = sorted(own + [(t, 'run_end', None) for t in run_ends if in_window(t, start, end)], key=lambda e: e[0])
    for timestamp, kind, value in marks:
        if kind == 'skill' and value in SKILL_PHASES:
            loaded = SKILL_PHASES[value]
        elif kind == 'simplify':
            in_simplify = True
        elif kind == 'run_end' or launches_final_review(kind, value, launched):
            in_simplify = False
        else:
            continue
        times.append(timestamp)
        phases.append('simplify' if in_simplify else loaded)

    def main_phase(timestamp):
        if not isinstance(timestamp, str):
            return 'unattributed'
        i = bisect.bisect_right(times, timestamp)
        return phases[i - 1] if i else first

    subs = None

    def phase_of(transcript, timestamp):
        nonlocal subs
        if transcript in mains:
            return main_phase(timestamp)
        if subs is None:  # read the dispatches only for a unit that counts a subagent row
            subs = {}
            for d in span_dispatches(path, start, end):
                if d['sub']:
                    # Named implementers and final reviews have a kind; is_workflow_agent picks out the
                    # general-purpose implementers here.
                    subs[d['sub']] = (d['kind'] or AGENT_PHASES.get(d['inp'].get('subagent_type'))
                                      or ('implement' if is_workflow_agent(d['inp']) else main_phase(d['time'])))
        return subs.get(transcript, 'unattributed')
    return phase_of


def run_entry(r, span, warns, info, pins, seen, keep_of, events, typed, git_evidence, original):
    """A run's record and what its window shows; the window's facts are None when it has no window. keep_of(main
    transcript path) says whether a row's timestamp in that transcript or its subagents is the run's, its window being
    the first to end among those holding it; seen is the Transcripts whose message ids every unit shares, events the
    window's events the run owns over its chain, typed the run's typed triggers, git_evidence check_git's usable and
    original the original account's key. Its record points stand on its window's one account, else original's; over
    two or more, they are None and points_by_account is the window_points of the window's readings."""
    known = r['_time'] is not None and r['_started'] is not None
    entry = {'record': r['_raw'], 'schema': r['schema'],
             'steps': [dict(s, time=None, end=None, **pct_entry(None)) for s in r['steps']],
             'final_findings': r['final_findings'],
             'simplify': r['simplify'], 'waves': r['waves'], 'kits': r['kits'],
             'kit_checks': r['kit_checks'], 'kit_check_runs': r['kit_check_runs'], 'offers': r['offers'],
             'categories': r['categories'],
             'headline': r['headline'], 'spec': r['spec'], 'goal': r['goal'],
             'summary': r['summary'],
             'minutes': (r['_time'] - r['_started']).total_seconds() / 60 if known else None,
             'window': None if span is None else dict(zip(('transcript', 'start', 'end'), span)),
             'warns': texts(warns), 'warnings': warns, 'info': info,
             'later_fixes': [dict(zip(('sha', 'date', 'subject'), fix)) for fix in later_fixes(r)],
             'typed': typed, 'git_evidence': git_evidence,
             'key': unit_key('|'.join(field(r, k, str, '') for k in ('date', 'project', 'branch')))}
    entry.update(dict.fromkeys(('dispatches', 'skills', 'missing_skills', 'refusals', 'models', 'accounts', 'phases',
                                'efforts', 'advisor', 'notes', 'main', 'title', 'context', 'tool_results', 'sweeps',
                                'sweep_list', *LIMITS)), pct_by_account=[])
    if span is None:
        entry.update(record_points(r, original), steps=went_keys(entry['steps'], {}))
        return entry
    path, start, end = span
    chain = chain_windows(path, end)
    mains = [p for p, _ in chain]
    projects_root = os.path.dirname(os.path.dirname(path))
    entry['steps'] = went_keys(entry['steps'], {sid: unit_key(started) for sid, (caller, started)
                                                in started_sessions(projects_root).items() if caller in mains})
    # The main transcripts are read first, oldest first, so their model and effort are known before the subagents are
    # added. Each file is read with its own main transcript's keep.
    tr = Transcripts(None, None, shared=seen, phase_of=unit_phases(path, start, end, field(r, 'path', str, None)))
    for main in mains:
        tr.keep = keep_of(main)
        tr.read_file(main, None, {'skipped': 0})
    model, effort = ran_on(tr)
    for main in mains:
        tr.keep = keep_of(main)
        for sub in subagent_transcripts(main):
            tr.read_file(sub, field(subagent_meta(sub), 'agentType', str, '') or 'subagent', {'skipped': 0})
    span_ds = span_dispatches(*span)
    # The required-skill checks run only on schema 2 records.
    missing = ([skill for skill, _ in missing_skills(r, lead_in_skills(path, start) + events, span_ds, pins)]
               if r['schema'] >= 2 else None)
    dispatches = []
    for d in span_ds:
        inp, sub, report, kind = d['inp'], d['sub'], d['report'], d['kind']
        name = COUNT_LINES[kind][1] if kind in COUNT_LINES else None
        sub_tr = sub_usage(sub) if sub else None
        sub_model, sub_effort = ran_on(sub_tr) if sub_tr else (None, None)
        dispatches.append({'kind': kind, 'id': d['id'], 'time': d['time'], 'end': sub_tr.last if sub_tr else None,
                           'step': None, 'agent': inp.get('subagent_type'), 'description': inp.get('description'),
                           'requested_model': inp.get('model'), 'requested_effort': inp.get('effort'),
                           'model': sub_model, 'effort': sub_effort, 'skills': agent_skills(sub) if sub else None,
                           'counts': count_line(report, name) if name and report is not None else None,
                           'models': sub_tr.models if sub_tr else None, 'pair': d['pair'],
                           'start_context': sub_tr.start_context if sub_tr else None,
                           **(pct_sums(sub_tr.models.values()) if sub_tr
                              else pct_entry(None))})
    for i, j in tie_steps(r, span_ds).items():
        entry['steps'][i].update({k: dispatches[j][k] for k in ('time', 'end', *LIMITS, 'pct_by_account')})
        dispatches[j]['step'] = i
    # The simplify step takes its time from the window's simplify call when each is the only one.
    simplify_steps = [i for i, s in enumerate(r['steps']) if s['step'] == 'simplify']
    simplify_calls = [e[0] for e in events if e[1] == 'simplify']
    simplify_step = simplify_steps[0] if len(simplify_steps) == len(simplify_calls) == 1 else None
    if simplify_step is not None:
        entry['steps'][simplify_step]['time'] = simplify_calls[0]
    # The main transcripts' own events, all of them and those the run's keep holds.
    main_events, own_events = [], []
    for main in mains:
        keep, file_events = keep_of(main), transcript_events(main)[0]
        main_events += file_events
        own_events += [e for e in file_events if keep(e[0])]
    skills = [dict(s, step=simplify_step if s['name'] == 'simplify' else None)
              for s in skill_entries(events, main_events, r)]
    if len(tr.accounts) > 1:
        readings = sorted((reading for main, main_end in chain
                           for reading in usage_readings([main], parse_time(main_end)) if keep_of(main)(reading[0])),
                          key=lambda reading: reading[0])
        entry.update(fable_points=None, all_points=None, points_by_account=window_points(readings, tr.accounts))
    else:
        entry.update(record_points(r, next(iter(tr.accounts), original)))
    found = sweeps(tr.calls, own_events, {call: aid for *_, aid, call in span_reports(*span)})
    entry.update(dispatches=dispatches, skills=skills,
                 missing_skills=missing, refusals=refusal_counts(events), models=tr.models, accounts=list(tr.accounts),
                 phases=tr.phase_list(),
                 efforts=tr.efforts, advisor=unit_advisor(tr), notes=unit_notes(tr),
                 **unit_pct(tr.models, tr.advisor_pct),
                 main={'model': model, 'effort': effort}, title=transcript_title(path),
                 context=handoff_to(mains, context_facts(tr.contexts, own_events)), tool_results=tr.tool_results,
                 sweeps=sweep_counts(found), sweep_list=found)
    return entry


def scoreboard(runs, entries, sessions, advisor, usage):
    """One row per step kind and per rule, from the runs, their entries, the session entries, the advisor_facts and the
    totals.usage rows usage. A schema 1 record adds its final review and simplify, without outcomes."""
    board = {kind: {'ran': 0, 'found': 0, 'counts': {}, 'outcomes': {}, 'tokens': {label: 0 for label, _ in TOKENS},
                    'cost': 0.0} for kind in SCORED_KINDS}
    # simplify's agents are no step kind, so no dispatch tells its spend.
    board['simplify'].update(tokens=None, cost=None, **dict.fromkeys((*LIMITS, 'pct_unknown')), pct_by_account=[])
    dispatches = {kind: [] for kind in SCORED_KINDS}

    def add(kind, counts):
        row = board[kind]
        row['ran'] += 1
        row['found'] += any(counts.values())
        for k, v in counts.items():
            row['counts'][k] = row['counts'].get(k, 0) + v

    for r, entry in zip(runs, entries):
        for step in r['steps']:
            if step['step'] not in SCORED_KINDS:
                continue
            add(step['step'], step['counts'])
            outcomes = board[step['step']]['outcomes']
            for finding in step['findings']:
                if finding['outcome']:
                    outcomes[finding['outcome']] = outcomes.get(finding['outcome'], 0) + 1
        if r['schema'] < 2:
            add('final_review', r['final_findings'])
            if r['simplify']['ran'] in ('agents', 'inline'):
                add('simplify', {k: r['simplify'][k] for k in ('applied', 'skipped')})
        for dispatch in entry['dispatches'] or []:
            if dispatch['kind'] not in board or dispatch['pair']:
                continue
            dispatches[dispatch['kind']].append(dispatch)
            if dispatch['models']:
                tokens, dollars = spent(dispatch['models'])
                row = board[dispatch['kind']]
                row['cost'] += dollars
                for label, n in tokens.items():
                    row['tokens'][label] += n
    for kind in SCORED_KINDS:
        if kind != 'simplify':
            board[kind].update(pct_total(dispatches[kind], usage))
    tot = group_totals(runs)
    guard = {}
    for unit in entries + sessions:
        for key, n in (unit['refusals'] or {}).items():
            guard[key] = guard.get(key, 0) + n
    board.update(
        failing_test={k: tot[k] for k in TEST_RESULTS},
        dispatch_guard=guard,
        advisor={'calls': advisor['calls'], 'notes': advisor['notes'], 'changed': advisor['changed'],
                 'cost': advisor['cost'],
                 'share': share_pct(advisor['cost'], sum(week['fable'] for week in advisor['weeks']))},
        startup={'with': sum(s['startup'] for s in sessions), 'without': sum(not s['startup'] for s in sessions)},
        fix_round_cap={'runs': sum(1 for r in runs
                                   if any(step['round'] == 3 for step in r['steps'] if step['step'] in SCORED_KINDS)),
                       'ruled': sum(1 for r in runs for step in r['steps'] for finding in step['findings']
                                    if finding['outcome'] == 'ruled')},
        stop_rule={'stops': tot['stops']})
    return board


def run_points(r, start, end, account):
    """A run's end - start percentage points, or None when the record lacks either number or the run spans a weekly
    usage reset: its started and date in different weeks of the account with key account, or, lacking either time,
    points that went down."""
    if not (is_num(r.get(start)) and is_num(r.get(end))):
        return None
    if r['_started'] is not None and r['_time'] is not None:
        crossed = week_of(stamp(r['_started']), account) != week_of(stamp(r['_time']), account)
    else:
        crossed = r[end] < r[start]
    return None if crossed else r[end] - r[start]


def record_points(r, account):
    """A run's fable_points and all_points, its run_points on the account with key account, and their
    points_by_account: one entry of that account, or none when the record has neither number."""
    found = {'fable_points': run_points(r, 'fable_start', 'fable_end', account),
             'all_points': run_points(r, 'all_start', 'all_end', account)}
    has = any(is_num(r.get(start)) and is_num(r.get(end))
              for start, end in (('fable_start', 'fable_end'), ('all_start', 'all_end')))
    return dict(found, points_by_account=[{'account': account, **found}] if has else [])


def window_points(readings, accounts):
    """{'account', 'fable_points', 'all_points'} of each of the accounts, then of any other account of the readings, in
    that order: the last minus the first of its readings, None with under two readings, when they are in different
    weeks of the account or when the value went down; fable_points also None when either reading has no Fable value."""
    by = {account: [] for account in accounts}
    for reading in readings:
        by.setdefault(reading[3], []).append(reading)
    found = []
    for account, own in by.items():
        first, last = (own[0], own[-1]) if own else (None, None)
        same = len(own) > 1 and week_of(first[0], account) == week_of(last[0], account)
        found.append({'account': account, **{
            key: last[i] - first[i] if same and first[i] is not None and last[i] is not None and last[i] >= first[i]
            else None for key, i in (('fable_points', 1), ('all_points', 2))}})
    return found


def points(entries, key):
    """The summed known values under key of the entries, or None when none is known."""
    known = [e[key] for e in entries if e[key] is not None]
    return sum(known) if known else None


def pct_total(parts, usage):
    """fable_pct and all_pct, each the summed known values of the parts within one account, their pct_by_account, and
    pct_unknown, how many parts lack either other than by spanning two accounts or on an account with a week of the
    totals.usage rows usage with no Fable limit."""
    no_fable = {row['account'] for row in usage if not row['fable_limit']}

    def unknown(p):
        if not p['pct_by_account']:
            return any(p[limit] is None for limit in LIMITS)
        return any(e['all_pct'] is None or e['fable_pct'] is None and e['account'] not in no_fable
                   for e in p['pct_by_account'])

    return {**merge_by(parts, LIMITS, 'pct_by_account', points), 'pct_unknown': sum(1 for p in parts if unknown(p))}


def path_counts(records):
    """The records' count by path."""
    paths = {}
    for r in records:
        path = field(r, 'path', str, 'unknown')
        paths[path] = paths.get(path, 0) + 1
    return paths


def windows_cost(entries):
    """The summed priced cost of the entries' run windows, or None when none has a window."""
    priced = [spent(entry['models'])[1] for entry in entries if entry['models'] is not None]
    return sum(priced) if priced else None


def usage_readings(paths, now):
    """(timestamp, fable, all, account, plan, reset) of each USAGE_TOOL reading in the transcripts paths at or before
    now, fable None without a Fable window and account its row's account key, once per tool use id, sorted by
    timestamp, the first kept among readings with the same timestamp."""
    end, seen, by_time = stamp(now), set(), {}
    for path in paths:
        for row, org in zip(file_usage(path)['rows'], row_orgs(path)):
            timestamp = row['timestamp']
            if row['type'] != 'user' or not isinstance(timestamp, str) or not in_window(timestamp, None, end):
                continue
            for result in row.get('results', []):
                if 'reading' in result and result['tool_use_id'] not in seen:
                    seen.add(result['tool_use_id'])
                    found = result['reading']
                    by_time.setdefault(timestamp, (timestamp, found['fable'], found['all'], account_key(org),
                                                   found['plan'], found['reset']))
    return [by_time[t] for t in sorted(by_time)]


def account_spend(paths, now):
    """(timestamp, fable_dollars, other_dollars, account) of each message in the transcripts paths, whatever unit owns
    it, account its row's account key, once per message id at its row with the most output tokens, when that row is at
    or before now; a row with no id counts alone. Its own iterations are priced under its model and its advisor
    iterations under theirs, Fable spend being a model's starting claude-fable; an unpriced model adds 0. Sorted by
    timestamp."""
    best = {}  # a message id, or a row's (path, index) when it has none -> (output, timestamp, priced usages)
    for path in paths:
        for n, (row, org) in enumerate(zip(file_usage(path)['rows'], row_orgs(path))):
            if row['type'] != 'assistant':
                continue
            msg = row['message']
            own, advisor = split_iterations(msg)
            output = sum(num(i.get('output_tokens')) for i in own)
            key = msg.get('id') or (path, n)
            if key not in best or output > best[key][0]:
                model = field(msg, 'model', str, '')
                priced = [(i, model) for i in own] + advisor
                best[key] = (output, row['timestamp'], priced, account_key(org))
    end, spend = stamp(now), []
    for _, timestamp, priced, account in best.values():
        if isinstance(timestamp, str) and in_window(timestamp, None, end):
            fable = other = 0.0
            for i, model in priced:
                dollars = cost(i, model) or 0.0
                if model.startswith('claude-fable'):
                    fable += dollars
                else:
                    other += dollars
            spend.append((timestamp, fable, other, account))
    return sorted(spend, key=lambda s: s[0])


def usage_chunks(pairs, key):
    """The pairs added in order into chunks, each closed once its points under key reach CHUNK_POINTS; a short tail is
    dropped."""
    chunks, chunk = [], None
    for p in pairs:
        chunk = p if chunk is None else {k: chunk[k] + p[k] for k in p}
        if chunk[key] >= CHUNK_POINTS:
            chunks.append(chunk)
            chunk = None
    return chunks


def usage_fit(chunks):
    """(fable_rate, other_rate) of the least-squares fit with no intercept points = fable_cost / fable_rate +
    other_cost / other_rate over the chunks, or None with under MIN_CHUNKS chunks, a determinant not above 0 or a
    coefficient not above 0."""
    if len(chunks) < MIN_CHUNKS:
        return None
    xx = sum(c['fable_cost'] ** 2 for c in chunks)
    yy = sum(c['other_cost'] ** 2 for c in chunks)
    xy = sum(c['fable_cost'] * c['other_cost'] for c in chunks)
    xp = sum(c['fable_cost'] * c['all'] for c in chunks)
    yp = sum(c['other_cost'] * c['all'] for c in chunks)
    det = xx * yy - xy * xy
    if det <= 0:
        return None
    a, b = (xp * yy - yp * xy) / det, (yp * xx - xp * xy) / det
    return (1 / a, 1 / b) if a > 0 and b > 0 else None


def account_rates(account, readings, spend):
    """Account week start -> its totals.usage row, for each week of the account with key account holding one of its
    readings or spends, with fable_limit, whether the week has a Fable limit. A row stands on the
    pairs of its consecutive readings in one week where neither percentage fell, each costing its spend in (t0, t1],
    and from them the week's Fable rate, from the pairs both of whose readings have a Fable window, and its all-models
    fit. A week's plan and Fable limit are those of its latest reading before the week's end, else its first; a week
    whose reading has no Fable window has no Fable rate and fits one all-models rate to all its spend. A week without
    its own usable rate for a limit borrows the nearest week's in its run of consecutive weeks on one plan, the
    earlier on a tie."""
    counts = {}
    for r in readings:
        week = week_of(r[0], account)
        counts[week] = counts.get(week, 0) + 1
    for s in spend:
        counts.setdefault(week_of(s[0], account), 0)
    counts.pop(None, None)
    times = [s[0] for s in spend]
    pairs, fable_pairs = {}, {}
    for (t0, f0, a0, *_), (t1, f1, a1, *_) in zip(readings, readings[1:]):
        week = week_of(t0, account)
        with_fable = f0 is not None and f1 is not None
        if week is None or week != week_of(t1, account) or with_fable and f1 < f0 or a1 < a0:
            continue
        inside = spend[bisect.bisect_right(times, t0):bisect.bisect_right(times, t1)]
        pair = {'fable': f1 - f0 if with_fable else 0, 'all': a1 - a0, 'fable_cost': sum(s[1] for s in inside),
                'other_cost': sum(s[2] for s in inside)}
        pairs.setdefault(week, []).append(pair)
        if with_fable:
            fable_pairs.setdefault(week, []).append(pair)
    def fit_error(chunks, predict, key):
        """The mean absolute difference between each chunk's points under key and predict(chunk)."""
        return statistics.mean(abs(predict(c) - c[key]) for c in chunks) if chunks else None

    rows, limited = {}, {}
    for week in sorted(counts):
        end = stamp(week + WEEK)
        last = latest_at(readings, lambda t: t < end)
        limited[week] = last is None or last[1] is not None
        week_pairs, week_fable = pairs.get(week, []), fable_pairs.get(week, [])
        fable_points = sum(p['fable'] for p in week_fable)
        fable_spent = sum((p['fable_cost'] for p in week_fable), 0.0)
        all_points = sum(p['all'] for p in week_pairs)
        fable_cost = sum((p['fable_cost'] for p in week_pairs), 0.0)
        other_cost = sum((p['other_cost'] for p in week_pairs), 0.0)
        usable = fable_points >= MIN_POINTS and fable_spent > 0 and limited[week]
        rate = fable_spent / fable_points if usable else None
        fable_chunks = usage_chunks(week_fable, 'fable')
        all_chunks = usage_chunks(week_pairs, 'all')
        if limited[week]:
            fable_rate, other_rate = usage_fit(all_chunks) or (None, None)
        else:
            total = fable_cost + other_cost
            fable_rate = other_rate = total / all_points if all_points >= MIN_POINTS and total > 0 else None
        fable = {'points': fable_points, 'cost': fable_spent, 'rate': rate, 'chunks': len(fable_chunks),
                 'error': None if rate is None else fit_error(fable_chunks, lambda c: c['fable_cost'] / rate, 'fable'),
                 'borrowed_from': None}
        all_ = {'points': all_points, 'fable_cost': fable_cost, 'other_cost': other_cost,
                'fable_rate': fable_rate, 'other_rate': other_rate, 'chunks': len(all_chunks),
                'error': None if other_rate is None else fit_error(
                    all_chunks, lambda c: c['fable_cost'] / fable_rate + c['other_cost'] / other_rate, 'all'),
                'borrowed_from': None}
        rows[week] = {'week': week.date().isoformat(), 'account': account, 'start': stamp(week),
                      'plan': None if last is None else last[4], 'fable_limit': limited[week], 'readings': counts[week], 'pairs': len(week_pairs),
                      'fable': fable, 'all': all_}
    stretch, n, plan = {}, 0, object()  # week -> the number of its run of consecutive weeks on one plan
    for week in sorted(rows):
        if rows[week]['plan'] != plan:
            n, plan = n + 1, rows[week]['plan']
        stretch[week] = n
    for limit, names in (('fable', ('rate',)), ('all', ('fable_rate', 'other_rate'))):
        own = [week for week, row in rows.items() if row[limit][names[0]] is not None]
        for week, row in rows.items():
            same = [w for w in own if stretch[w] == stretch[week]]
            if week in own or not same or limit == 'fable' and not limited[week]:
                continue
            source = min(same, key=lambda w: (abs(w - week), w))
            row[limit].update({name: rows[source][limit][name] for name in names}, chunks=None, error=None,
                              borrowed_from=source.date().isoformat())
    return rows


def usage_rates(readings, spend):
    """The totals.usage rows, account_rates of each account over its own readings and spend, both in time order,
    ordered by week start, then by account in order of its first reading or spend."""
    groups = {}  # account key -> (its readings, its spend)
    for i, items in enumerate((readings, spend)):
        for item in items:
            groups.setdefault(item[3], ([], []))[i].append(item)
    order = sorted(groups, key=lambda account: min(own[0][0] for own in groups[account] if own))
    rows = []
    for n, account in enumerate(order):
        rows += [(week, n, row) for week, row in account_rates(account, *groups[account]).items()]
    return [row for _, _, row in sorted(rows, key=lambda item: item[:2])]


def rates_of(rows):
    """(account key, week ISO date) -> (fable_rate, all_fable_rate, all_other_rate) of the totals.usage rows, each a
    float or None."""
    return {(row['account'], row['week']): (row['fable']['rate'], row['all']['fable_rate'], row['all']['other_rate'])
            for row in rows}


def median_or_none(values):
    """The median of the values that are not None, or None when there are none."""
    known = [v for v in values if v is not None]
    return statistics.median(known) if known else None


def week_rows(runs, entries, usage):
    """One row per week, from Sunday 07:00 UTC, of the runs with a date; usage is the totals.usage rows."""
    weeks = {}
    for r, entry in zip(runs, entries):
        if r['_time'] is not None:
            weeks.setdefault(week_start(r['_time']), []).append((r, entry))
    rows = []
    for week, group in sorted(weeks.items()):
        tot = group_totals([r for r, _ in group])
        rows.append({'week': week.date().isoformat(), 'runs': path_counts([r for r, _ in group]),
                     'tasks': tot['tasks'],
                     'findings': {k: tot[k] for k in FINDINGS}, 'fix_rounds': tot['fix_rounds'], 'stops': tot['stops'],
                     **points_sums([entry for _, entry in group]),
                     'cost': windows_cost([entry for _, entry in group]),
                     'minutes_per_run': median_or_none(entry['minutes'] for _, entry in group),
                     'later_fixes': sum(len(entry['later_fixes']) for _, entry in group),
                     **pct_total([entry for _, entry in group], usage)})
    return rows


def context_rows(runs, entries, sessions):
    """One row per week, from Sunday 07:00 UTC, of the units with a context, a run by its record's time and a session
    by its start: their summed calls, tokens and tool-result characters by class, their largest context, how many went
    over the cap, and their summed sweeps; by_group gives, for each CAP_GROUPS group the week's units have, its summed
    calls and tokens, its largest context and how many units went over the cap in it."""
    weeks = {}
    units = [(r['_time'], entry) for r, entry in zip(runs, entries)]
    units += [(parse_time(s['start']), s) for s in sessions]
    for t, unit in units:
        if t is not None and unit['context'] is not None:
            weeks.setdefault(week_start(t), []).append(unit)

    def summed(contexts):
        return {'calls': sum(c['calls'] for c in contexts), 'tokens': sum(c['tokens'] for c in contexts),
                'max_tokens': max(c['max_tokens'] for c in contexts),
                'units_over_cap': sum(c['over_cap'] for c in contexts)}
    rows = []
    for week, group in sorted(weeks.items()):
        parts = [g for u in group for g in u['context']['by_group']]
        by_group = [{'group': name, **summed(held)} for name in CAP_GROUPS
                    if (held := [g for g in parts if g['group'] == name])]
        rows.append({'week': week.date().isoformat(), **summed([u['context'] for u in group]), 'by_group': by_group,
                     'tool_results': {cls: sum(u['tool_results'][cls] for u in group) for cls in TOOL_CLASSES},
                     'sweeps': {k: sum(u['sweeps'][k] for u in group) for k in SWEEP_KINDS}})
    return rows


def run_time(runs, entries):
    """Full runs with waves and without: how many, how many have a run time, and their median minutes."""
    groups = {'with_waves': [], 'without_waves': []}
    for r, entry in zip(runs, entries):
        if r.get('path') == 'full':
            groups['with_waves' if r['waves'] else 'without_waves'].append(entry['minutes'])
    return {name: {'runs': len(minutes), 'timed': sum(m is not None for m in minutes),
                   'median_minutes': median_or_none(minutes)} for name, minutes in groups.items()}


def offer_totals(runs):
    """Per offered skill, by name: its outcomes, and offered as accepted plus skipped."""
    totals = {}
    for r in runs:
        for o in r['offers']:
            row = totals.setdefault(o['skill'], dict.fromkeys(('offered',) + OFFER_OUTCOMES, 0))
            row[o['outcome']] += 1
            row['offered'] += o['outcome'] in ('accepted', 'skipped')
    return dict(sorted(totals.items()))


def skill_totals(units):
    """Per skill name: the runs and sessions that loaded it, its last load, its loads by outcome (the SKILL_OUTCOMES
    source, "ran", or "none" when it produced nothing), and the times it was required and missing: a run's missing
    skill or a unit's typed trigger never met."""
    totals = {}

    def row(name):
        return totals.setdefault(name, {'runs': 0, 'last': None, 'outcomes': {}, 'missing': 0})

    for unit in units:
        skills = unit['skills'] or []
        for name in dict.fromkeys(s['name'] for s in skills):
            row(name)['runs'] += 1
        for s in skills:
            entry = row(s['name'])
            entry['last'] = max(entry['last'] or '', s['time'])
            produced = any(s['outcome'].values()) if isinstance(s['outcome'], dict) else s['outcome']
            label = SKILL_OUTCOMES.get(s['name'], 'ran') if produced else 'none'
            entry['outcomes'][label] = entry['outcomes'].get(label, 0) + 1
        for name in unit.get('missing_skills') or []:
            row(name)['missing'] += 1
        for t in unit['typed']:
            if not t['met']:
                row(t['skill'])['missing'] += 1
    return totals


def model_totals(runs, entries):
    """Per agent type, the model and effort dispatches asked for and ran on, and how many differed; per main session
    role, by the record's path, the stage table's recommendation and what the main session ran on."""
    agents = {}
    main = {path: {'recommended': recommended, 'actual': {}, 'differs': 0} for path, recommended in RECOMMENDED.items()}
    for r, entry in zip(runs, entries):
        for d in entry['dispatches'] or []:
            row = agents.setdefault(d['agent'] or 'general-purpose', {'requested': {}, 'actual': {}, 'mismatches': 0})
            for key, value in (('requested', f"{d['requested_model'] or '-'}/{d['requested_effort'] or '-'}"),
                               ('actual', f"{d['model'] or '-'}/{d['effort'] or '-'}")):
                row[key][value] = row[key].get(value, 0) + 1
            row['mismatches'] += off_request(d['model'], d['effort'], d['requested_model'], d['requested_effort'])
        row = main.get(field(r, 'path', str, None))
        if row is None or entry['main'] is None:
            continue
        model, effort = entry['main']['model'], entry['main']['effort']
        actual = f"{model or '-'}/{effort or '-'}"
        row['actual'][actual] = row['actual'].get(actual, 0) + 1
        stage, path = field(r, 'stage', str, None), field(r, 'path', str, None)
        day = stage_day(r)
        if stage is None and day is not None and day >= REPLAY_SEATS_FROM:
            stage = '1'   # the stages are parked
        row['differs'] += all(off_request(model, effort, *stage_cell(table, path, stage))
                              for table in stage_tables(day))
    return {'agents': agents, 'main': main}


def every_transcript(projects_root):
    """Every main transcript under projects_root, each followed by its subagent transcripts."""
    return [q for p in main_transcripts(projects_root) for q in [p, *subagent_transcripts(p)]]


def report_data(projects_root, records, runs, spans, pins, now, since, labels_path, skill_files, summaries):
    """The report's facts and totals, as the dict --json prints; records is the whole run log and spans its
    run_spans. Each transcript row belongs to one unit, the run whose window ends first among those holding it, else
    its transcript's session, and each total is a sum over the units. The models with no price are known once the
    units are read, so their warnings join the health warnings last, after the account label ones. It sets GRIDS,
    then RATES and NO_FABLE, first, from the account-wide calibration of every transcript, whatever since says, and lists every
    transcript's accounts with their labels from the file at labels_path, and the last skills check from the files
    skill_files names; summaries is read_summaries' lines."""
    global GRIDS, RATES, NO_FABLE
    paths = every_transcript(projects_root)
    readings = usage_readings(paths, now)
    GRIDS = {}
    for timestamp, _, _, account, _, reset in readings:
        r = parse_time(reset)
        if r is not None:
            # A reading's resetsAt jitters by under a second around the same reset: the nearest minute is the reset.
            times, resets = GRIDS.setdefault(account, ([], []))
            times.append(timestamp)
            resets.append((r + datetime.timedelta(seconds=30)).replace(second=0, microsecond=0))
    usage = usage_rates(readings, account_spend(paths, now))
    RATES = rates_of(usage)
    NO_FABLE = {(row['account'], row['week']) for row in usage if not row['fable_limit']}
    warns, info, per_run, per_session = run_warnings(projects_root, runs, now, records, pins, spans)
    # Oldest first, a record with no time last; sorted keeps log order among equals.
    order = sorted(range(len(runs)), key=lambda i: (runs[i]['_time'] is None, runs[i]['_time'] or now))
    runs, per_run = [runs[i] for i in order], [per_run[i] for i in order]
    index_of = {id(r): i for i, r in enumerate(records)}
    # Only the exported runs' windows, so each row in range belongs to one exported unit.
    exported_runs = {index_of[id(r)] for r in runs}
    # A run's window holds each transcript of its chain, up to that one's cutoff.
    windows = {}
    for i, (path, start, end) in spans.items():
        if i in exported_runs:
            for p, p_end in chain_windows(path, end):
                windows.setdefault(p, []).append((start, p_end, i))
    for path_windows in windows.values():
        path_windows.sort(key=lambda w: (w[1], w[2]))

    def owned_by(path, owner):
        """Whether a row's timestamp in the transcript path is owner's: a record index, or None for its session."""
        return lambda timestamp: window_owner(windows.get(path, []), timestamp) == owner

    events = {path: [e for e in transcript_events(path)[0] if in_range(e[0], since, now)]
              for path in main_transcripts(projects_root)}
    triggers = shared_triggers(events)
    start, end = stamp(since) if since else None, stamp(now)
    # A forked session copies its parent's rows, so an event two transcripts hold counts once, in the first unit read
    # that holds it, as a message id does: the runs are read first, then the sessions by path.
    owner_of = {}

    def unit_events(span, owner):
        """The events in the window span that are owner's, a record index or None for its session, each unclaimed one
        claimed for the transcript holding it; an event another transcript's unit claimed first is left out. A run
        reads each transcript of its chain with that transcript's own windows, so a predecessor's rows are claimed as
        the predecessor's, and its session keeps its commands; a session reads its own transcript only."""
        path, start, end = span
        chain = chain_windows(path, end) if owner is not None else [(path, end)]
        per_main = []
        for main, main_end in chain:
            keep = owned_by(main, owner)
            per_main.append([e for e in span_events(main, start, main_end, chained=False)[0]
                             if keep(e[0]) and owner_of.setdefault(event_key(e), main) == main])
        return list(heapq.merge(*per_main, key=lambda e: e[0]))

    def held(path, event):
        """Whether a unit of the transcript path claimed event, through unit_events."""
        return owner_of.get(event_key(event)) == path

    def unit_typed(path, owner):
        """The typed triggers of the unit owner in the transcript path, after unit_events claimed its events; met when
        a later event of any transcript holding the trigger loads the skill."""
        keep = owned_by(path, owner)
        return [{'skill': skill, 'time': timestamp, 'met': triggers[(timestamp, skill)][1]}
                for timestamp, skill, _ in typed_triggers(events[path])
                if keep(timestamp) and held(path, (timestamp, 'typed', skill))]

    run_events = {i: unit_events(spans[i], i) for i in (index_of[id(r)] for r in runs) if i in spans}
    original = account_key(original_org(projects_root))
    # The runs are read first, so a message a run shares with a session counts in the run.
    seen = Transcripts(None, None)
    entries = []
    for r, (own_warns, own_info, git_evidence) in zip(runs, per_run):
        i = index_of[id(r)]
        path = spans[i][0] if i in spans else None
        run_typed = [t for p, _ in chain_paths(path) for t in unit_typed(p, i)] if path else []
        entries.append(run_entry(r, spans.get(i), own_warns, own_info, pins, seen, lambda p: owned_by(p, i),
                                 run_events.get(i, []), run_typed, git_evidence, original))
    # A session holds the records whose span transcript is it or has it earlier in its handoff chain, newest first.
    holds = {}
    for i in sorted(spans, key=lambda i: (records[i]['_time'] is not None, records[i]['_time'] or now, i),
                    reverse=True):
        for p, _ in chain_paths(spans[i][0]):
            holds.setdefault(p, []).append(records[i])
    named = [(norm_path(r['spec']['project']) + '/', '/' + norm_path(r['spec']['path']), r['spec'])
             for r in records if r['spec'] is not None]

    def session_goal(path):
        """The transcript's last goal line, else its brief's when a start_session call or a ledger handoff started it,
        else the goal of the newest record it holds."""
        goals = ([value for _, kind, value in transcript_events(path)[0] if kind == 'goal']
                 or (goal_lines(first_user_text(path)) if path in starter_map(projects_root) else []))
        return goals[-1] if goals else holds[path][0]['goal'] if path in holds else None

    def session_spec(path):
        """The newest held record's spec, else the record-named spec the transcript last wrote, else its starter's,
        followed up the starters until one is already seen."""
        visited = set()
        while path is not None and path not in visited:
            visited.add(path)
            spec = holds[path][0]['spec'] if path in holds else None
            if spec is None:
                spec = next((s for _, kind, value in reversed(transcript_events(path)[0]) if kind == 'wrote'
                             for wrote in [norm_path(value)]
                             for project, suffix, s in named if wrote.startswith(project) and wrote.endswith(suffix)),
                            None)
            if spec is not None:
                return spec
            path = starter_map(projects_root).get(path, (None,))[0]
        return None

    sessions = []
    for path, main_events in events.items():
        keep = owned_by(path, None)
        tr_session = usage_of([path], subagent_transcripts(path), since, now, {'skipped': 0}, keep, seen,
                              unit_phases(path, start, end, None, [w[1] for w in windows.get(path, [])],
                                          chained=False))
        own = per_session.get(path, [])
        if path not in windows and not tr_session.assistant_rows and not own:
            continue
        rest = unit_events((path, start, end), None)
        own_events = [e for e in main_events if keep(e[0])]
        whole = file_usage(path)
        starter = starter_map(projects_root).get(path)
        found = sweeps(tr_session.calls, own_events, agent_ids(transcript_events(path)[1], subagent_files([path])))
        sessions.append({'file': path, 'start': whole['first'], 'end': whole['last'], 'project': whole['cwd'],
                         'replay': is_replay(path),
                         'commands': [{'name': v, 'time': t} for t, k, v in main_events
                                      if k == 'command' and held(path, (t, k, v))],
                         'skills': skill_entries(rest, main_events, None),
                         'typed': unit_typed(path, None),
                         'models': tr_session.models, 'accounts': list(tr_session.accounts),
                         'phases': tr_session.phase_list(), 'efforts': tr_session.efforts,
                         'advisor': unit_advisor(tr_session), 'notes': unit_notes(tr_session),
                         **unit_pct(tr_session.models, tr_session.advisor_pct),
                         'refusals': refusal_counts(rest),
                         'context': handoff_to([path], context_facts(tr_session.contexts, own_events)),
                         'tool_results': tr_session.tool_results,
                         'sweeps': sweep_counts(found), 'sweep_list': found,
                         'startup': transcript_events(path)[2], 'warns': texts(own), 'warnings': own,
                         'title': transcript_title(path), 'key': unit_key(path),
                         'started_by': None if starter is None else {'key': unit_key(starter[0]), 'how': starter[1]},
                         'goal': session_goal(path), 'spec': session_spec(path)})
    units = entries + sessions
    labels, readable = read_labels(labels_path)
    accounts = account_facts(paths, now, labels)
    warns = warns + account_warnings(accounts, labels, readable) + unpriced_warnings(seen.unpriced)
    advisor = advisor_facts(sum_advisor(u['advisor'] for u in units if u['advisor'] is not None),
                            {k: sum(u['notes'][k] for u in units if u['notes'] is not None)
                             for k in ('notes', 'changed', 'missing')}, runs)
    return {
        'version': JSON_VERSION,
        'generated': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'since': since.isoformat() if since else None,
        'now': now.isoformat(),
        'categories': category_list(),
        'stage_table': RECOMMENDED,
        'changes': [{'date': date, 'title': title, 'ref': ref} for date, title, ref in CHANGES],
        'skills_check': skills_check_facts(skill_files, now),
        'accounts': accounts,
        'change_summaries': [{'spec': dict(zip(('project', 'path'), names)), **summary_ref(line)}
                             for (kind, names), line in sorted(summaries.items(), key=lambda item: item[0])
                             if kind == 'change'],
        'runs': entries,
        'sessions': sessions,
        'totals': {'scoreboard': scoreboard(runs, entries, sessions, advisor, usage),
                   'weeks': week_rows(runs, entries, usage), 'context': context_rows(runs, entries, sessions),
                   'context_caps': context_caps(), 'run_time': run_time(runs, entries),
                   'skills': skill_totals(units),
                   'models': model_totals(runs, entries), 'advisor': advisor, 'offers': offer_totals(runs),
                   'usage': usage,
                   'health': {'warns': texts(warns), 'warnings': warns, 'info': info}},
    }


def known_goals(projects_root, records, now):
    """[(goal, the last day it was used or None, how many main transcripts name it, how many records)] for every
    goal of a record in records or of a goal line in a main transcript up to now, newest first, then by name."""
    days, transcripts, recs = {}, {}, {}
    for r in records:
        if r['goal'] is not None:
            days.setdefault(r['goal'], []).append(r['_time'])
            recs[r['goal']] = recs.get(r['goal'], 0) + 1
    for path in main_transcripts(projects_root):
        named = set()
        for timestamp, kind, goal in transcript_events(path)[0]:
            if kind == 'goal' and goal is not None and in_range(timestamp, None, now):
                days.setdefault(goal, []).append(parse_time(timestamp))
                named.add(goal)
        for goal in named:
            transcripts[goal] = transcripts.get(goal, 0) + 1
    last = {goal: max((t.date().isoformat() for t in times if t is not None), default=None)
            for goal, times in days.items()}
    return [(goal, last[goal], transcripts.get(goal, 0), recs.get(goal, 0))
            for goal in sorted(sorted(days), key=lambda g: last[g] or '', reverse=True)]


def unit_key(text):
    """A unit's stable key: the first 16 hex characters of text's SHA-256."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def read_state(folder):
    """The export state in folder's state.json, or a new one with a fresh id when it is missing or malformed. A valid
    state's sequence is an int >= 0 and each unit a dict with a string kind and hash and int changed and seen, each at
    most the sequence."""
    state = read_json_dict(os.path.join(folder, 'state.json'))
    sequence, units = field(state, 'sequence', int, -1), field(state, 'units', dict, None)
    if (field(state, 'version', int, None) == STATE_VERSION and isinstance(state.get('id'), str) and sequence >= 0
            and units is not None
            and all(isinstance(u, dict) and isinstance(u.get('kind'), str) and isinstance(u.get('hash'), str)
                    and all(field(u, k, int, None) is not None and u[k] <= sequence for k in ('changed', 'seen'))
                    for u in units.values())):
        return state
    return {'version': STATE_VERSION, 'id': os.urandom(8).hex(), 'sequence': 0, 'units': {}}


def lock_exclusive(fd):
    """Wait for an exclusive lock on the open file fd: a flock off Windows, else a lock on its first byte, retried
    since msvcrt's blocking lock gives up after about 10 seconds."""
    if not WINDOWS:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return
    os.lseek(fd, 0, 0)
    while True:
        try:
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            return
        except OSError:
            pass


def unlock(fd):
    """Release lock_exclusive's lock on fd: the first byte on Windows; off Windows closing fd releases the flock."""
    if WINDOWS:
        os.lseek(fd, 0, 0)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def changed_units(data, cursor, folder):
    """data with only the runs and sessions whose key's entries changed since the export that gave cursor, the keys
    removed since and a new cursor, after recording this export in folder's state and pruning the parse cache of
    transcripts that no longer exist, all under state.lock. A unit absent from the last export counts as changed. A
    cursor naming another state, or a sequence it hasn't reached, counts as 0: everything."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(folder, 'state.lock'), os.O_RDWR | os.O_CREAT, 0o600)
    locked = False
    try:
        lock_exclusive(fd)
        locked = True
        state = read_state(folder)
        old, n = state['sequence'], state['sequence'] + 1
        cursor_id, _, seq = cursor.partition(':')
        since = int(seq) if cursor_id == state['id'] and seq.isascii() and seq.isdigit() and int(seq) <= old else 0
        groups = {}
        for kind, name in (('run', 'runs'), ('session', 'sessions')):
            for entry in data[name]:
                groups.setdefault(entry['key'], (kind, []))[1].append(entry)
        units = state['units']
        for key, (kind, entries) in groups.items():
            text = json.dumps(entries, sort_keys=True, separators=(',', ':'))
            digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
            unit = units.get(key, {})
            changed = unit['changed'] if unit.get('hash') == digest and unit['seen'] == old else n
            units[key] = {'kind': kind, 'hash': digest, 'changed': changed, 'seen': n}
        state['sequence'] = n
        write_atomic(os.path.join(folder, 'state.json'), json.dumps(state))
        for entry in glob.glob(os.path.join(glob.escape(folder), 'transcripts', '*.json')):
            path = read_json_dict(entry).get('path')
            if isinstance(path, str) and not os.path.exists(path):
                try:
                    os.remove(entry)
                except OSError:
                    pass
    finally:
        try:
            if locked:
                unlock(fd)
        finally:
            os.close(fd)
    removed = {'run': [], 'session': []}
    if since:
        for key, unit in units.items():
            if key not in groups and unit['kind'] in removed and unit['seen'] >= since:
                removed[unit['kind']].append(key)
    return dict(data, runs=[e for e in data['runs'] if units[e['key']]['changed'] > since],
                sessions=[e for e in data['sessions'] if units[e['key']]['changed'] > since],
                cursor=f"{state['id']}:{n}",
                removed={'runs': sorted(removed['run']), 'sessions': sorted(removed['session'])})


PAGE_STYLE = ('body{font:14px/1.4 system-ui,sans-serif;margin:2em;color:#222;background:#fff}'
              'table{border-collapse:collapse;margin:.5em 0}'
              'th,td{border:1px solid #ccc;padding:2px 6px;text-align:left;vertical-align:top}'
              'tr.off td{background:#fde2e2}summary{cursor:pointer}'
              '@media (prefers-color-scheme: dark){body{color:#ddd;background:#1e1e1e}th,td{border-color:#555}'
              'tr.off td{background:#5a2626}}')


def cell(value):
    """A value as page text, escaped; a value the data holds as null shows as "–"."""
    return '–' if value is None else html.escape(str(value), quote=True)


def usd(value):
    return None if value is None else f'≈${value:.2f}'


def pct(value):
    return None if value is None else f'{value:.2f}%'


def estimate(value, unknown, mark=''):
    """A percentage estimate as page text, with mark and how many parts it left out when any."""
    text = (pct(value) or '–') + mark
    return f'{text} ({unknown} unknown)' if unknown else text


def whole(value):
    return None if value is None else f'{value:.0f}'


def table(head, rows, marked=()):
    """An HTML table of escaped cells; the rows whose index is in marked are highlighted."""
    out = ['<table><tr>' + ''.join(f'<th>{cell(h)}</th>' for h in head) + '</tr>']
    for i, row in enumerate(rows):
        out.append(('<tr class="off">' if i in marked else '<tr>') + ''.join(f'<td>{cell(v)}</td>' for v in row)
                   + '</tr>')
    return '\n'.join(out + ['</table>'])


def run_steps(run):
    """A run's waves, steps and findings, each finding with its category, validity and outcome, and its strengths;
    a schema 1 run's totals, marked "before steps"."""
    head = ('step', 'task', 'round', 'agent', 'model', 'effort', 'counts')
    if run['schema'] < 2:
        simplify = dict(run['simplify'], ran=run['simplify']['ran'] or 'unknown')
        return '<p>before steps</p>\n' + table(head, [
            ('final review', None, None, None, None, None, pairs(run['final_findings'])),
            ('simplify', None, None, None, None, None, pairs(simplify))])
    def where(s):
        return 'wave ' + s['wave'] if s['wave'] else s['task']

    steps = table(head, [(s['step'].replace('_', ' '), where(s), s['round'],
                          s['agent'], s['model'], s['effort'], pairs(s['counts'])) for s in run['steps']
                         if s['step'] in SCORED_KINDS])
    findings = [(s['step'].replace('_', ' '), f['id'], f['severity'] or f['kind'], f['category'], f['summary'],
                 f['outcome'], f['validity'], f['reason']) for s in run['steps'] for f in s['findings']]
    parts = [steps, table(('step', 'finding', 'severity or kind', 'category', 'summary', 'outcome', 'validity',
                           'reason'), findings)]
    strengths = [(s['step'].replace('_', ' '), where(s), g['category'],
                  g['summary']) for s in run['steps'] for g in s['strengths'] or ()]
    if strengths:
        parts.append(table(('step', 'task', 'category', 'strength'), strengths))
    if run['waves']:
        parts.insert(0, table(('wave', 'tasks', 'conflicts'),
                              [(w['wave'], ' '.join(map(str, w['tasks'])), w['conflicts']) for w in run['waves']]))
    return '\n'.join(parts)


def render_html(data):
    """The dashboard page, built only from report_data's dict: no script, nothing loaded from outside, every value
    escaped."""
    totals, board = data['totals'], data['totals']['scoreboard']
    runs = data['runs']
    records = [run['record'] for run in runs]
    window = pct_total(runs, totals['usage'])
    total_points = points_sums(runs)
    header = (f"<p>Generated {cell(data['generated'])}. Window {cell(data['since'])} to {cell(data['now'])}. "
              f"Runs: {cell(pairs(path_counts(records)))}. "
              f"Points: Fable {cell(total_points['fable_points'])}, "
              f"all models {cell(total_points['all_points'])}. "
              f"Estimated {cell(usd(windows_cost(runs)))}. "
              f"Estimated Fable {cell(estimate(window['fable_pct'], window['pct_unknown']))}, "
              f"all models {cell(estimate(window['all_pct'], window['pct_unknown']))}. "
              f"WARN lines: {len(totals['health']['warns'])}.</p>")

    rules = []
    for kind in SCORED_KINDS:
        row, out = board[kind], board[kind]['outcomes']
        rules.append((kind.replace('_', ' '), row['ran'], row['found'], pairs(row['counts']),
                      out.get('fixed', 0) + out.get('applied', 0), out.get('declined', 0), out.get('deferred', 0),
                      out.get('open', 0) + out.get('to_owner', 0), pairs(row['tokens']), usd(row['cost']),
                      estimate(row['fable_pct'], row['pct_unknown']), estimate(row['all_pct'], row['pct_unknown'])))
    advisor, rest = board['advisor'], (None,) * 8
    rules += [('failing-test check', sum(board['failing_test'].values()), None, pairs(board['failing_test'])) + rest,
              ('dispatch guard', None, sum(board['dispatch_guard'].values()), pairs(board['dispatch_guard'])) + rest,
              ('advisor', advisor['calls'], None,
               f"notes={advisor['notes']} changed={advisor['changed']} share={whole(advisor['share'])}%")
              + rest[:5] + (usd(advisor['cost']), None, None),
              ('startup guidelines', board['startup']['with'] + board['startup']['without'], None,
               pairs(board['startup'])) + rest,
              ('fix-round cap', None, None, pairs(board['fix_round_cap'])) + rest,
              ('stop rule', None, None, pairs(board['stop_rule'])) + rest]
    rules += [('offer ' + skill, counts['offered'], None, pairs(counts)) + rest
              for skill, counts in totals['offers'].items()]

    labels = {a['key']: a['label'] for a in data['accounts']}

    def borrowed(w, limit):
        """'*' when a totals.usage row of an account of the week row w, one its estimates or its points name, whose
        account week overlaps w's Sunday week borrowed its rate for limit, else ''."""
        accounts = {e['account'] for e in w['pct_by_account'] + w['points_by_account']}
        sunday = parse_time(w['week']) + datetime.timedelta(hours=7)
        return '*' if any(u['account'] in accounts and u[limit]['borrowed_from']
                          and abs(parse_time(u['start']) - sunday) < WEEK for u in totals['usage']) else ''

    weeks = [(w['week'], pairs(w['runs']), w['tasks'], pairs(w['findings']), w['fix_rounds'], w['stops'],
              w['fable_points'], w['all_points'], usd(w['cost']),
              estimate(w['fable_pct'], w['pct_unknown'], borrowed(w, 'fable')),
              estimate(w['all_pct'], w['pct_unknown'], borrowed(w, 'all')),
              whole(w['minutes_per_run']), w['later_fixes'])
             for w in totals['weeks']]
    calibration = [(u['week'], labels.get(u['account']), u['start'], u['readings'], u['pairs'], u['fable']['points'],
                    usd(u['fable']['rate']), pct(u['fable']['error']), u['all']['points'], usd(u['all']['fable_rate']),
                    usd(u['all']['other_rate']), pct(u['all']['error']), u['fable']['borrowed_from'],
                    u['all']['borrowed_from']) for u in totals['usage']]
    ctx = totals['context']
    context = [('context calls', sum(w['calls'] for w in ctx)), ('context tokens', sum(w['tokens'] for w in ctx)),
               ('context max tokens', max((w['max_tokens'] for w in ctx), default=None)),
               ('units over the cap', sum(w['units_over_cap'] for w in ctx))]
    context += [(f'tool-result characters: {cls}', sum(w['tool_results'][cls] for w in ctx)) for cls in TOOL_CLASSES]
    context += [(f'{k} sweeps', sum(w['sweeps'][k] for w in ctx)) for k in SWEEP_KINDS]
    skills = [(name, s['runs'], s['last'], pairs(s['outcomes']), s['missing'])
              for name, s in sorted(totals['skills'].items())]
    agents = sorted(totals['models']['agents'].items())
    sessions = sorted(totals['models']['main'].items())

    adv = totals['advisor']
    facts = [('calls', adv['calls']), ('tokens', pairs(adv['tokens'])), ('cost', usd(adv['cost']))]
    facts += [(f'calls by role: {label}', f"{role['calls']}" + (' FLAG should not consult' if role['flagged'] else ''))
              for label, role in adv['by_role'].items()]
    facts += [('failed calls', pairs(adv['failed'])),
              ('notes', pairs({k: adv[k] for k in ('notes', 'changed', 'missing')})),
              ('trial', adv['trial'])]

    groups = [(f"{run['record'].get('branch')} ({run['record'].get('date')})", run['warns'])
              for run in runs if run['warns']]
    groups += [(os.path.basename(s['file']), s['warns']) for s in data['sessions'] if s['warns']]
    used = {line for _, lines in groups for line in lines}
    groups += [(name, lines) for name, lines in (('other', [w for w in totals['health']['warns'] if w not in used]),
                                                 ('information', totals['health']['info'])) if lines]

    body = [header, '<h2>Rules and steps</h2>',
            table(('rule or step', 'ran', 'found something', 'counts', 'fixed or applied', 'declined', 'deferred',
                   'open or to the owner', 'tokens', 'estimated dollars', 'est. Fable %', 'est. all %'), rules),
            '<h2>Whole workflow</h2>',
            table(('week', 'runs', 'tasks', 'findings', 'fix rounds', 'stops', 'Fable points', 'all points',
                   'estimated dollars', 'est. Fable %', 'est. all %', 'minutes per run', 'later fix commits'), weeks),
            '<p>Usage estimates</p>',
            table(('week', 'account', 'start', 'readings', 'pairs', 'Fable points', 'Fable rate', 'Fable error',
                   'all points', 'all Fable rate', 'all other rate', 'all error', 'Fable borrowed from', 'all borrowed from'),
                  calibration),
            table(('Full runs', 'runs', 'with a run time', 'median minutes'),
                  [(name.replace('_', ' '), t['runs'], t['timed'], whole(t['median_minutes']))
                   for name, t in totals['run_time'].items()]),
            table(('fact', 'value'), context),
            '<h2>Skills</h2>', table(('skill', 'runs', 'last', 'outcomes', 'required but missing'), skills),
            '<h2>Models</h2>',
            table(('agent', 'requested', 'actual', 'mismatches'),
                  [(name, pairs(a['requested']), pairs(a['actual']), a['mismatches']) for name, a in agents],
                  {i for i, (_, a) in enumerate(agents) if a['mismatches']}),
            table(('main session', 'stage table', 'actual', 'differs'),
                  [(path, ' '.join(f'{stage}={want or "–"}' for stage, want in m['recommended'].items()),
                    pairs(m['actual']), m['differs']) for path, m in sessions],
                  {i for i, (_, m) in enumerate(sessions) if m['differs']}),
            '<h2>Advisor</h2>', table(('fact', 'value'), facts),
            table(('week', 'advisor', 'Fable', 'share', ''),
                  [(w['week'], usd(w['advisor']), usd(w['fable']), f"{whole(w['share'])}%", 'STOP' if w['stop'] else '')
                   for w in adv['weeks']]),
            '<h2>Runs</h2>']
    for run in runs:
        rec = run['record']
        known = (('path', rec.get('path')), ('schema', run['schema']), ('tasks', rec.get('tasks')),
                 ('fix_rounds', rec.get('fix_rounds')), ('stops', rec.get('stops')), ('minutes', whole(run['minutes'])),
                 ('waves', len(run['waves'])),
                 ('offers', ' '.join(f"{o['skill']}:{o['outcome']}" for o in run['offers']) or None),
                 ('cost', usd(windows_cost([run]))), ('fable_pct', pct(run['fable_pct'])),
                 ('all_pct', pct(run['all_pct'])), ('warns', len(run['warns'])))
        line = ' '.join([cell(rec.get(k)) for k in ('date', 'project', 'branch')]
                        + [f'{k}={cell(v)}' for k, v in known])
        body.append(f'<details class="run"><summary>{line}</summary>\n{run_steps(run)}\n</details>')
    body.append('<h2>Health</h2>')
    body += [f'<details class="health"><summary>{cell(name)}: {len(lines)}</summary><ul>'
             + ''.join(f'<li>{cell(line)}</li>' for line in lines) + '</ul></details>' for name, lines in groups]
    if not groups:
        body.append('<p>Health: no problems</p>')
    return '\n'.join(['<!DOCTYPE html>', '<html lang="en">', '<head>', '<meta charset="utf-8">',
                      '<title>Workflow dashboard</title>', f'<style>{PAGE_STYLE}</style>', '</head>', '<body>',
                      '<h1>Workflow dashboard</h1>'] + body + ['</body>', '</html>']) + '\n'


def main():
    global CACHE_DIR, KITS_DIR, REPLAY_ROOT
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split('\n', 2)[2])
    ap.add_argument('--since', help='YYYY-MM-DD')
    ap.add_argument('--projects', default=os.path.expanduser('~/.claude/projects'))
    ap.add_argument('--log', default=os.path.expanduser('~/.claude/workflow-log.jsonl'))
    ap.add_argument('--backfill', default=os.path.expanduser('~/.claude/workflow-log-backfill.jsonl'))
    ap.add_argument('--accounts', default=os.path.expanduser('~/.claude/workflow-accounts.json'))
    ap.add_argument('--now', help='ISO time to use as now (for tests)')
    ap.add_argument('--agents', default=os.path.expanduser('~/.claude/agents'))
    ap.add_argument('--export-stamp', default=os.path.expanduser('~/.claude/workflow-export.json'))
    ap.add_argument('--cache', default=os.path.expanduser('~/.claude/workflow-report-cache'))
    ap.add_argument('--replay', default=REPLAY_ROOT)
    ap.add_argument('--skill-lock', default=default_lock())
    ap.add_argument('--skills-check-last', default=os.path.expanduser('~/.claude/skills-check-last.json'))
    ap.add_argument('--skills-check-searches', default=os.path.expanduser('~/.claude/skills-check-searches.jsonl'))
    ap.add_argument('--kits', default=os.path.expanduser('~/.claude/kits'))
    ap.add_argument('--summaries', default=os.path.expanduser('~/.claude/workflow-summaries.jsonl'))
    ap.add_argument('--summary-dir', default=os.path.expanduser('~/.claude/workflow-archive/summaries'))
    ap.add_argument('--no-cache', action='store_true')
    ap.add_argument('--changed-since', metavar='CURSOR')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--brief', action='store_true')
    mode.add_argument('--health', action='store_true')
    mode.add_argument('--schema', action='store_true')
    mode.add_argument('--json', action='store_true')
    mode.add_argument('--goals', action='store_true')
    mode.add_argument('--summary-pages', nargs='+', metavar='HASH')
    mode.add_argument('--html', nargs='?', metavar='FILE',
                      const=os.path.expanduser('~/.claude/workflow-dashboard.html'))
    args = ap.parse_args()
    CACHE_DIR = None if args.no_cache else args.cache
    KITS_DIR = args.kits
    REPLAY_ROOT = os.path.abspath(os.path.expanduser(args.replay))  # as replay.py makes it
    if args.changed_since is not None:
        if not args.json:
            ap.error('--changed-since needs --json')
        if args.since:
            ap.error('--changed-since cannot be used with --since')
        if args.no_cache:
            ap.error('--changed-since cannot be used with --no-cache')
    if args.schema:
        print(json.dumps(dict(SCHEMA, category_list=category_list()), indent=2))
        return 0
    if args.summary_pages:
        print(json.dumps({'pages': read_pages(args.summary_dir, args.summary_pages)}))
        return 0
    since = parse_time(args.since)
    if args.since and since is None:
        ap.error('--since must be YYYY-MM-DD')
    now = parse_time(args.now) if args.now else datetime.datetime.now(datetime.timezone.utc)
    if now is None:
        ap.error('--now must be an ISO 8601 time')
    if since is None and (args.health or args.brief):
        since = now - datetime.timedelta(days=HEALTH_DAYS)
    stats = {'skipped': 0}
    backfill = read_backfill(args.backfill, stats)
    summaries = read_summaries(args.summaries, stats)
    records = [r for r in read_runs(args.log, stats, backfill, summaries) if r['_time'] is None or r['_time'] <= now]
    runs = [r for r in records if since is None or r['_time'] is None or r['_time'] >= since]
    if args.goals:
        goals = known_goals(args.projects, records, now)
        print('\n'.join(f'{goal}\tlast {day or "unknown"}\t{n} sessions\t{m} records' for goal, day, n, m in goals)
              or 'Goals: none')
        return 0
    # This must stay before any mode reads transcripts: every main transcript is parsed here first, at one stack depth
    # in every mode, so a row nested near the recursion limit parses the same whichever mode filled the cache.
    original_org(args.projects)
    pins = read_pins(args.agents)
    spans = run_spans(args.projects, records, now)
    if args.health or args.brief:
        labels, readable = read_labels(args.accounts)
        label_warns = account_warnings(account_facts(every_transcript(args.projects), now, labels, since), labels,
                                       readable)
    if args.health:
        tr = read_transcripts(args.projects, since, now, stats)
        warns, info, _, _ = run_warnings(args.projects, runs, now, records, pins, spans)
        warns += label_warns + unpriced_warnings(tr.unpriced)
        print('\n'.join((texts(warns) or ['Health: no problems']) + info))
        return 0
    if args.json or args.html:
        data = report_data(args.projects, records, runs, spans, pins, now, since, args.accounts,
                           {'lock': args.skill_lock, 'last': args.skills_check_last,
                            'searches': args.skills_check_searches}, summaries)
        if args.json:
            try:
                if args.changed_since is not None:
                    data = changed_units(data, args.changed_since, CACHE_DIR)
                print(json.dumps(data, indent=1, sort_keys=True))
                sys.stdout.flush()
            except BrokenPipeError:  # The reader stopped early; point stdout at devnull so the exit flush can't fail.
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            return 0
        with open(args.html, 'w', encoding='utf-8') as f:
            f.write(render_html(data))
        print(f'Wrote {args.html}')
        return 0
    tr = read_transcripts(args.projects, since, now, stats)
    print(brief_report(tr, runs, now, records, args.projects, pins, spans, args.export_stamp, label_warns)
          if args.brief else full_report(tr, runs, stats, since, now, args.projects))
    return 0


if __name__ == '__main__':
    sys.exit(main())
