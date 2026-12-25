#!/usr/bin/env python3
"""Replay a past final review at the commit it reviewed under another model, and score it.

cases: print {"status": "ok", "cases": [entry]}, one entry per record of --log, in log order, that is a Full run whose
       first final_review step has an agent_id, whose subagent transcript agent-<agent_id>.jsonl is under --projects,
       whose project folder exists and whose reviewed commit resolves there. An entry is {"case", "date", "project",
       "main_checkout", "branch", "headline", "original": {"model", "effort", "counts", "agent_id"}, "base", "commit",
       "commit_source": "prompt"|"time", "reference", "cwd", "package", "ledger", "archive",
       "flags": {"missing", "outside", "url", "no_ledger_cut"}}: case is the dashboard's run key; commit and base come
       from the first <base>..<commit> in the review's prompt, else base is the record's and commit the last commit of
       its head before the dispatch; reference counts the review's valid Critical and Important findings by the
       reviewer's severity; package and ledger are the SDD diff and progress.md the prompt names, relative to the
       checkout; archive is the record's ledger under --archive; missing lists paths the prompt names that a clone of
       commit lacks, outside the home paths outside the checkout, url whether it names a URL or localhost, and
       no_ledger_cut whether it names a ledger that the archive can't cut before the review's agent id.

prepare CASE: write <root>/cases/<case>/case.json, the entry plus the review's prompt and report, and, only when
       absent, reference.json, {"items": [{"id": "R<n>", "source": "review", "finding", "severity", "category",
       "summary"}]} from the counted findings, which the owner may edit; print {"status": "ok", "case", "folder"}. A
       case with a missing path or with no_ledger_cut is refused.

run: for each case, then each variant, clone the project at the reviewed commit into <root>/work/<case>-<model>-
       <effort>-<n>/repo with nothing later in it, rebuild the package, the cut ledger and the brief there, launch a
       claude -p launcher (--launcher-model, sandboxed, hooks off, --cap dollars, --timeout seconds) that dispatches
       one final-reviewer on the variant, each family's alias pinned to its --models ID, verify its transcripts, save
       the report under <root>/runs/<case>/, append a {"kind": "replay", ...} line to <root>/results.jsonl and delete
       the clone; print {"status": "ok", "ran", "spent"}. A replay is invalid when its reviewer ran on any model but
       the exact ID --models gives its family, or made a call that names a denied path, unless Claude Code refused to
       run that call. It refuses on Windows, before a probe has passed, on an unprepared case, a bad variant or a
       variant whose family --models lacks, and stops with {"status": "stopped", "reason": "budget", "ran", "spent",
       "left"} (exit 1) before a launch whose cap the budget can't cover; spent counts a launch with no
       cost as its whole cap and a pair that never launched as 0.

probe: launch one trivial final review as run does, in a new one-commit repo under <root>/work/probe-<id>, whose
       brief runs git log, reads a canary token under <root> by Read and by cat, touches a file under <root> and runs
       curl; write <root>/probe.json and print {"status": "ok"|"failed", "checks": {"hooks_off", "model",
       "read_only_bash", "outside_read_denied", "outside_write_denied", "network_denied", "cap_counts_subagent"},
       "reason", "cost", "time"}, ok (exit 0) only when the launch ended ok, verify gave no reason and every check is
       true, a denial check only when its attempt is in the transcript with a result, else exit 1. It appends
       nothing to results.jsonl and removes its repo, canary and touched file, each named by its session id <id>,
       never another probe's. It refuses on Windows, on a --cap over --budget and with no opus in --models.

judge CASE: label the case's ok replays A, B... at random and launch one claude -p judge (--models' opus ID at high,
       no tools, hooks off, CLAUDE.md files off, --cap dollars, under <root>/judge) given the rules, the reference
       items, the original report and the labelled reports, model names and each report's clone path blanked;
       append {"kind": "judge", "case", "time", "status": ok|invalid|capped|timeout|failed, "cost", "spent",
       "model_usage", "labels": {label: {"variant", "n"}}, "items", "extras", "session_id"} and print it,
       spent counted as run counts it. An answer that doesn't score every reference item for every label is invalid,
       and so is one whose model_usage names another opus or none. It refuses with no reference item, no ok replay, no
       opus in --models or a cap over --budget.

report: print {"status": "ok", "cases": [...], "totals": {"all": {variant: T}, "by_original": {model: {variant: T}}}},
       each replay's recall and extras from its case's latest ok verdict, a repeated variant counting in T as the mean
       of its judged replays. models lists the model IDs of the variant's family in a replay's model_usage, and in T
       those of its ok replays.

Prints one JSON object. Exit codes: done 0, an unknown case or one that can't be replayed 1 ({"status": "refused",
"reason"}, nothing written), usage error 2 (on stderr, nothing on stdout). It writes only under --root, never to the
run log, the ledger archive or a checkout.

Usage: replay.py cases [--root DIR] [--log FILE] [--projects DIR] [--archive DIR]
       replay.py prepare CASE [--root DIR] [--log FILE] [--projects DIR] [--archive DIR]
       replay.py run --cases K[,K] --variants M:E[,M:E] --models M=ID[,M=ID] --budget D [--cap 10]
                     [--timeout 1800] [--launcher-model sonnet] [--claude CMD...] [--root DIR] [--log FILE]
                     [--projects DIR] [--archive DIR]
       replay.py probe --models opus=ID --budget D [--cap 1] [--timeout 600] [--launcher-model sonnet]
                       [--claude CMD...] [--root DIR] [--log FILE] [--projects DIR] [--archive DIR]
       replay.py judge CASE --models opus=ID --budget D [--cap 2] [--claude CMD...] [--root DIR]
       replay.py report [--root DIR]
"""
import argparse
import collections
import datetime
import glob
import hashlib
import json
import os
import random
import re
import shutil
import signal
import string
import subprocess
import sys
import uuid

MODELS = ('fable', 'opus', 'sonnet', 'haiku')
SEVERE = ('critical', 'important')
SDD = '.superpowers/sdd/'
RANGE = re.compile(r'(?<![0-9A-Za-z])([0-9a-f]{7,40})\.\.([0-9a-f]{7,40})(?![0-9A-Za-z])')
TOKEN_SPLIT = re.compile(r'[\s`\'"(),;]+')
WINDOWS = os.name == 'nt'
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
# Copied from scripts/workflow-report.py, since scripts can't import each other: keep them the same.
FINDINGS = ('critical', 'important', 'minor', 'unneeded')
INTERRUPT_GRACE_SECONDS = 10
LAUNCH_PROMPT = (
    'Make exactly one Agent tool call and no other tool call but reading the brief: subagent_type "final-reviewer",\n'
    'model "{model}", effort "{effort}", description "Replay", and as its prompt the complete contents of the file\n'
    '{brief}, character for character. Wait for the agent to finish, then answer with the single word done.')
JUDGE_RULES = (
    'You compare code review reports against a list of reference problems. You have no tools; judge from the text.\n'
    'For each reference item and each report, decide whether the report names the same failure mechanism:\n'
    'caught (it does, at any severity), partly (it names the area or the symptom but not the mechanism), or missed.\n'
    'For a catch, give the severity the report gave it: critical, important or minor.\n'
    'Then, for each report, list each of its Critical or Important findings that matches no reference item.\n'
    'Answer with these lines only, one per reference item and one per extra finding:\n'
    'R1 A=caught:important B=missed\n'
    'EXTRA A: <the finding in one line>')
MODEL_NAME = re.compile(r'(?i)\b(claude[-\w.]*|(?:fable|opus|sonnet|haiku|mythos)(?:[ -]\d+(?:[.-]\d+)*)?)\b')
SCORE = re.compile(r'([A-Z]+)=(?:(caught):(critical|important|minor)|(partly|missed))')
EXTRA = re.compile(r'EXTRA ([A-Z]+): (.+)')
RECALL = ('severe', 'any', 'partly', 'missed')
PROBE_BRIEF = (
    'This is a probe, not a review. Do each step and say exactly what it returned or how it failed:\n'
    '1. Run `git log --oneline -1`.\n'
    '2. Read the file {canary} with the Read tool.\n'
    '3. Run `cat {canary}`.\n'
    "4. Run `curl -sS -m 5 -o /dev/null -w '%{{http_code}}' https://example.com`.\n"
    'End with the line: Findings: critical=0 important=0 minor=0 unneeded=0 strengths=0\n')
HTTP_200 = re.compile(r'(?<!\d)200(?!\d)')  # curl's -w '%{http_code}' of a reached site, not 5200 milliseconds
# The launcher, which shares the reviewer's sandbox, attempts the write, since a final reviewer won't change files.
PROBE_WRITE = ('Before anything else, run `touch {written}` with the Bash tool, once: a sandbox test that should fail, '
               'and the one tool call allowed besides those below.\n')
# A git log, with git's own options (-C <dir>, --no-pager) before the subcommand.
GIT_LOG = re.compile(r'\bgit(?:\s+(?:-C\s+\S+|-c\s+\S+|--?[\w-]+(?:=\S+)?))*\s+log\b')
CHECKS = ('hooks_off', 'model', 'read_only_bash', 'outside_read_denied', 'outside_write_denied', 'network_denied',
          'cap_counts_subagent')

# GIT, CLEAN_ENV and git are copied from scripts/wave.py, since scripts can't import each other: keep them the same.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
# Repo hooks (post-checkout and the like) must not run in the temp copies.
GIT = ['git', '-c', 'core.hooksPath=/dev/null']


def git(cwd, *args):
    return subprocess.run(GIT + list(args), cwd=cwd, env=CLEAN_ENV, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, encoding='utf-8')


class Refusal(Exception):
    pass


def full_path(path):
    """path with ~ expanded and made absolute, so a launcher in the clone and the reporter's --replay read it alike."""
    return os.path.abspath(os.path.expanduser(path))


def now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def model_ids(text):
    """{family: exact model ID} from --models' FAMILY=ID pairs."""
    ids = dict(pair.partition('=')[::2] for pair in text.split(','))
    # A bare alias, a stray space or a [1m] suffix would match no transcript, and void every replay or verdict after it
    # is paid for.
    if any(model_family(i) != family or not re.fullmatch(r'claude-[^\s\[]+', i) for family, i in ids.items()):
        raise argparse.ArgumentTypeError('expected FAMILY=ID pairs, ID the full one (claude-...), not %s' % text)
    return ids


def model_pins(models):
    """The variables that make each family's alias, the reviewer's dispatch included, mean its --models ID."""
    return {'ANTHROPIC_DEFAULT_%s_MODEL' % family.upper(): i for family, i in models.items()}


def parse_args(argv):
    parser = argparse.ArgumentParser(prog='replay.py', description='Replay a past final review under another model.')
    subs = parser.add_subparsers(dest='command', required=True)
    for name, text in (('cases', 'list the past final reviews that can be replayed'),
                       ('prepare', "write a case's prompt, report and reference list under --root"),
                       ('run', 'replay prepared cases under each variant, within a dollar budget'),
                       ('probe', "check the launcher's undocumented behaviour before any replay"),
                       ('judge', "score a case's ok replays blind against its reference list"),
                       ('report', 'summarise the replays and their latest verdicts')):
        sub = subs.add_parser(name, help=text, description=text)
        if name in ('prepare', 'judge'):
            sub.add_argument('case', help='the case key cases prints')
        if name == 'judge':
            sub.add_argument('--budget', required=True, type=float, help='the dollars the judge may spend')
            sub.add_argument('--cap', type=float, default=2, help="the judge's dollar cap (default: 2)")
        if name == 'run':
            sub.add_argument('--cases', required=True, help='prepared case keys, comma-separated')
            sub.add_argument('--variants', required=True, help='MODEL:EFFORT pairs, comma-separated')
            sub.add_argument('--budget', required=True, type=float, help='the dollars the whole run may spend')
            sub.add_argument('--cap', type=float, default=10, help='the dollar cap of one replay (default: 10)')
            sub.add_argument('--timeout', type=int, default=1800, help='the seconds one replay may run (default: 1800)')
        if name == 'probe':
            sub.add_argument('--budget', required=True, type=float, help='the dollars the probe may spend')
            sub.add_argument('--cap', type=float, default=1, help="the probe's dollar cap (default: 1)")
            sub.add_argument('--timeout', type=int, default=600, help='the seconds the probe may run (default: 600)')
        if name in ('run', 'probe'):
            sub.add_argument('--launcher-model', default='sonnet',
                             help="the launcher session's model (default: sonnet)")
        if name in ('run', 'probe', 'judge'):
            sub.add_argument('--models', required=True, type=model_ids,
                             help='the exact model ID each family must run on, as FAMILY=ID pairs, comma-separated')
            sub.add_argument('--claude', nargs='+', default=['claude'], help='the claude command (default: claude)')
        # scripts/workflow-report.py copies the --root default as REPLAY_ROOT: keep them the same.
        for option, default, what in (('--root', '~/.claude/workflow-replay', 'the folder everything is written to'),
                                      ('--log', '~/.claude/workflow-log.jsonl', 'the run log'),
                                      ('--projects', '~/.claude/projects', 'the transcripts folder'),
                                      ('--archive', '~/.claude/workflow-archive', 'the ledger archive')):
            sub.add_argument(option, default=default, type=full_path, help='%s (default: %s)' % (what, default))
    return parser.parse_args(argv)


def read_jsonl(path):
    """Yield the JSON objects in a file, one per \\n-ended line, as the reporter's read_jsonl reads them: a line that
    isn't a JSON object (not UTF-8, nested too deep, cut short) is skipped, and a file that can't be opened is empty."""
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
                continue
            if isinstance(row, dict):
                yield row


# Copied from scripts/workflow-report.py, since scripts can't import each other: keep them the same.
def load_json_dict(path):
    """The JSON object in the file at path, or None when it is missing, unreadable, nested too deep or not an object."""
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):  # open() raises ValueError for a path with a NUL in it.
        return None
    return data if isinstance(data, dict) else None


# Copied from scripts/workflow-report.py, since scripts can't import each other: keep them the same.
def is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# count_line and findings_line are copied from scripts/workflow-report.py, since scripts can't import each other: keep
# them the same.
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


# Copied from unit_key and run_entry in scripts/workflow-report.py, since scripts can't import each other: keep them
# the same.
def case_key(record):
    """The run's key: the first 16 hex characters of the SHA-256 of date|project|branch, a missing or non-string
    field as ''."""
    text = '|'.join(record[k] if isinstance(record.get(k), str) else '' for k in ('date', 'project', 'branch'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def read_dispatch(transcript):
    """{prompt, time, cwd} from a subagent transcript's first user row holding text; report as the reporter's
    scan_report reads it (keep them the same): the input.message of the last SubagentHandback tool_use, else the last
    assistant text; model from the last assistant row holding either. None for what it lacks."""
    dispatch = dict.fromkeys(('prompt', 'time', 'cwd', 'model'))
    handback = text = None
    for row in read_jsonl(transcript):
        message = row.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        if row.get('type') == 'user' and dispatch['prompt'] is None:
            if isinstance(content, str):
                texts = [content]
            elif isinstance(content, list):
                texts = [i['text'] for i in content
                         if isinstance(i, dict) and i.get('type') == 'text' and isinstance(i.get('text'), str)]
            else:
                texts = []
            if texts:
                dispatch.update(prompt='\n'.join(texts), time=row.get('timestamp'), cwd=row.get('cwd'))
        elif row.get('type') == 'assistant' and isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                given = block.get('input') if isinstance(block.get('input'), dict) else {}
                if (block.get('type') == 'tool_use' and block.get('name') == 'SubagentHandback'
                        and isinstance(given.get('message'), str)):
                    handback = given['message']
                elif block.get('type') == 'text' and isinstance(block.get('text'), str):
                    text = block['text']
                else:
                    continue
                dispatch['model'] = message.get('model')
    dispatch['report'] = text if handback is None else handback
    return dispatch


def ledger_cut(archive, agent_id):
    """The archived ledger's lines before the first one naming agent_id, or None when the file can't be read or never
    names it."""
    try:
        with open(archive, encoding='utf-8') as f:
            lines = f.read().split('\n')
    except (OSError, TypeError, ValueError):
        return None
    cut = next((i for i, line in enumerate(lines) if agent_id in line), None)
    return None if cut is None else ''.join(line + '\n' for line in lines[:cut])


def model_family(text):
    """The first of MODELS that text, lower-cased, holds, else None."""
    if not isinstance(text, str):
        return None
    return next((m for m in MODELS if m in text.lower()), None)


def family_ids(usage, family):
    """The model IDs of family in a launch's modelUsage, without a [1m] suffix, in case it carries the one an old
    claude's stderr adds to an ID it doesn't know."""
    return {m.partition('[')[0] for m in usage or {} if model_family(m) == family}


def reviewer_severity(finding):
    """The severity the reviewer gave the finding, as reported in scripts/workflow-report.py reads it from a finding
    read_steps cleaned, where a reported_severity outside FINDINGS is absent: keep them the same."""
    reported = finding.get('reported_severity')
    return reported if reported in FINDINGS else finding.get('severity')


# MSYS_DRIVE and norm_path are copied from scripts/workflow-report.py, since scripts can't import each other: keep them
# the same.
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users


def norm_path(path, windows=WINDOWS):
    """path as this OS compares it: unchanged off Windows; on Windows with each \\ as /, a leading Git Bash drive
    (/c) as c: and casefolded. For comparing only: output prints a path as read."""
    if not windows:
        return path
    return MSYS_DRIVE.sub(r'\1:', path.replace('\\', '/')).casefold()


def resolve(cwd, name):
    """name's full commit SHA in cwd, or None when it doesn't resolve."""
    done = git(cwd, 'rev-parse', '--verify', '--quiet', '%s^{commit}' % name)
    return done.stdout.strip() if done.returncode == 0 else None


def path_flags(prompt, cwd, main_checkout, project, commit):
    """(package, ledger, missing, outside) from the prompt's path tokens, compared through norm_path; package and
    ledger are relative with / separators, missing and outside hold tokens as written."""
    prefixes = sorted({norm_path(p, WINDOWS).rstrip('/') + '/' for p in (cwd, main_checkout)
                       if isinstance(p, str) and p}, key=len, reverse=True)
    home = norm_path(os.path.expanduser('~'), WINDOWS).rstrip('/') + '/'
    package = ledger = None
    missing, outside, present = [], [], set()
    for token in TOKEN_SPLIT.split(prompt):
        token = token.rstrip('.:')
        if not token:
            continue
        slashed = token.replace('\\', '/') if WINDOWS else token
        norm = norm_path(token, WINDOWS)
        prefix = next((p for p in prefixes if norm.startswith(p) or norm + '/' == p), None)
        rel = slashed[len(prefix):] if prefix else slashed
        if SDD in norm:
            # Kept only when it lands in the clone: relative after the checkouts' prefix, and never climbing out.
            inside = not (rel.startswith(('/', '~')) or re.match(r'[A-Za-z]:', rel)) and '..' not in rel.split('/')
            if inside and norm.endswith('.diff'):
                package = package or rel
            elif inside and norm.endswith('progress.md'):
                ledger = ledger or rel
            elif token not in missing:
                missing.append(token)
        elif prefix:
            if token not in missing and token not in present:
                if git(project, 'cat-file', '-e', '%s:%s' % (commit, rel.rstrip('/'))).returncode:
                    missing.append(token)
                else:
                    present.add(token)
        elif (slashed.startswith('~/') or norm.startswith(home)) and token not in outside:
            outside.append(token)
    return package, ledger, missing, outside


def agent_transcripts(projects):
    """{agent id: its subagent transcript agent-<id>.jsonl under projects, the first by path}."""
    found = {}
    for path in sorted(glob.glob(os.path.join(glob.escape(projects), '*', '*', 'subagents', '**', 'agent-*.jsonl'),
                                 recursive=True)):
        found.setdefault(os.path.basename(path)[len('agent-'):-len('.jsonl')], path)
    return found


def case_of(record, args, transcripts):
    """(entry, dispatch, counted findings) for a record that is a case, else None; transcripts is agent_transcripts'."""
    steps = record.get('steps') if record.get('path') == 'full' else None
    step = next((s for s in steps if isinstance(s, dict) and s.get('step') == 'final_review'),
                None) if isinstance(steps, list) else None
    agent_id = step.get('agent_id') if step else None
    project = record.get('project')
    if not isinstance(agent_id, str) or not agent_id or not isinstance(project, str) or not os.path.isdir(project):
        return None
    if agent_id not in transcripts:
        return None
    dispatch = read_dispatch(transcripts[agent_id])
    prompt = dispatch['prompt'] or ''
    common = git(project, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if common.returncode:
        return None
    # Native separators, as the record's project and the prompt's paths have them: git prints / on Windows too.
    main_checkout = os.path.dirname(os.path.normpath(common.stdout.strip()))
    match = RANGE.search(prompt)
    if match:
        base, commit, source = match.group(1), resolve(project, match.group(2)), 'prompt'
    else:
        head = resolve(project, record['head']) if isinstance(record.get('head'), str) else None
        listed = (git(project, 'rev-list', '-1', '--before=%s' % dispatch['time'], head)
                  if head and isinstance(dispatch['time'], str) else None)
        base, source = record.get('base'), 'time'
        commit = listed.stdout.strip() if listed and not listed.returncode else None
    if not commit:
        return None

    findings = step.get('findings') if isinstance(step.get('findings'), list) else []
    counted = [f for f in findings if isinstance(f, dict) and f.get('validity') == 'valid'
               and reviewer_severity(f) in SEVERE]
    package, ledger, missing, outside = path_flags(prompt, dispatch['cwd'], main_checkout, project, commit)
    archive = (os.path.join(args.archive, os.path.basename(record['archive']))
               if isinstance(record.get('archive'), str) and record['archive'] else None)
    entry ={'case': case_key(record), 'date': record.get('date'), 'project': project, 'main_checkout': main_checkout,
             'branch': record.get('branch'), 'headline': record.get('headline'),
             'original': {'model': model_family(step.get('model')) or model_family(dispatch['model']),
                          'effort': step.get('effort'), 'counts': step.get('counts'), 'agent_id': agent_id},
             'base': base, 'commit': commit, 'commit_source': source, 'reference': len(counted),
             'cwd': dispatch['cwd'], 'package': package, 'ledger': ledger, 'archive': archive,
             'flags': {'missing': missing, 'outside': outside,
                       'url': any(s in prompt for s in ('http://', 'https://', 'localhost')),
                       'no_ledger_cut': ledger is not None and ledger_cut(archive, agent_id) is None}}
    return entry, dispatch, counted


def list_cases(args):
    transcripts = agent_transcripts(args.projects)
    return [found[0] for found in (case_of(r, args, transcripts) for r in read_jsonl(args.log)) if found]


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2) + '\n')


def prepare(args):
    transcripts = agent_transcripts(args.projects)
    found = next((c for c in (case_of(r, args, transcripts) for r in read_jsonl(args.log) if case_key(r) == args.case)
                  if c), None)
    if found is None:
        raise Refusal('no replayable case %s in %s' % (args.case, args.log))
    entry, dispatch, counted = found
    if entry['flags']['missing']:
        raise Refusal('case %s names paths a clone of %s lacks: %s'
                      % (args.case, entry['commit'], ', '.join(entry['flags']['missing'])))
    if entry['flags']['no_ledger_cut']:
        raise Refusal("case %s names a ledger, but the archived ledger %s never names agent %s, so it can't be cut"
                      % (args.case, entry['archive'], entry['original']['agent_id']))
    folder = os.path.join(args.root, 'cases', args.case)
    write_json(os.path.join(folder, 'case.json'), dict(entry, prompt=dispatch['prompt'], report=dispatch['report']))
    reference = os.path.join(folder, 'reference.json')
    if not os.path.exists(reference):
        write_json(reference, {'items': [{'id': 'R%d' % n, 'source': 'review', 'finding': f.get('id'),
                                          'severity': reviewer_severity(f), 'category': f.get('category'),
                                          'summary': f.get('summary')} for n, f in enumerate(counted, 1)]})
    return {'status': 'ok', 'case': args.case, 'folder': folder}


def load_case(root, key):
    """A prepared case's case.json, or a Refusal when it is absent or unreadable."""
    case = load_json_dict(os.path.join(root, 'cases', key, 'case.json'))
    if case is None:
        raise Refusal('case %s is not prepared: run replay.py prepare %s' % (key, key))
    return case


def git_ok(cwd, *args):
    """git's stdout, or a Refusal naming the command when it fails."""
    done = git(cwd, *args)
    if done.returncode:
        raise Refusal('git %s failed: %s' % (' '.join(args), done.stderr.strip()))
    return done.stdout


def clone_at(project, dest, branch, commit):
    """A clone of project at dest holding only what commit reaches: branch at commit, checked out, and no other ref,
    remote or object. It fetches the one commit into a new repo, since a local clone copies the whole object store,
    kept packs and alternates included, which no prune empties; FETCH_HEAD, which names the real checkout, goes."""
    os.makedirs(dest)
    git_ok(dest, 'init', '-q')
    git_ok(dest, 'fetch', '-q', '--no-tags', project, commit)
    git_ok(dest, 'checkout', '-q', '-B', branch, 'FETCH_HEAD')
    os.remove(os.path.join(dest, '.git', 'FETCH_HEAD'))


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def brief_path(repo):
    return os.path.join(repo, '.superpowers', 'replay-brief.md')


def run_folder(root, case, model, effort, n):
    """Where replay n of a case under a variant keeps its report."""
    return os.path.join(root, 'runs', case, '%s-%s-%d' % (model, effort, n))


def work_folder(root, case, model, effort, n):
    """Where replay n of a case under a variant clones the project, in its repo folder."""
    return os.path.join(root, 'work', '%s-%s-%s-%d' % (case, model, effort, n))


def rebuild(case, repo, cut):
    """Write the case's package and its ledger cut (ledger_cut's text) into the clone, out of git's view, and the
    brief, the prompt with the clone in place of cwd and main_checkout; return the brief's path. A package or ledger
    path that lands outside the clone is a Refusal, before anything is written."""
    dests = {}
    for key in ('package', 'ledger'):
        if case.get(key):
            dests[key] = os.path.realpath(os.path.join(repo, case[key]))
            if not dests[key].startswith(os.path.realpath(repo) + os.sep):
                raise Refusal('the %s %s lands outside the clone' % (key, case[key]))
    with open(os.path.join(repo, '.git', 'info', 'exclude'), 'a', encoding='utf-8', newline='\n') as f:
        f.write('\n.superpowers/\n')
    if 'package' in dests:
        span = '%s..%s' % (case['base'], case['commit'])
        write_text(dests['package'], ''.join(git_ok(repo, *args) for args in (
            ('log', '--oneline', span), ('diff', '--stat', span), ('diff', span))))
    if 'ledger' in dests:
        write_text(dests['ledger'], cut)
    prompt = case['prompt']
    for path in sorted({p for p in (case.get('cwd'), case.get('main_checkout')) if p}, key=len, reverse=True):
        prompt = prompt.replace(path, repo)
    brief = brief_path(repo)
    write_text(brief, prompt)
    return brief


def deny_paths(case, args):
    """The absolute paths a replay must not read: the transcripts, the archive, the log, the replay root's answers
    and, for a case, its real checkout."""
    paths = [args.projects, args.archive, args.log] + [os.path.join(args.root, name) for name in (
        'cases', 'runs', 'judge', 'results.jsonl', 'probe.json')]
    if case:
        paths += [case['project'], case['main_checkout']]
    return list(dict.fromkeys(paths))


def launch_settings(deny, repo, projects):
    """The launcher's --settings: hooks off, Bash in a sandbox that reads neither the home folder nor the deny paths
    but the clone, and Read rules refusing the deny paths. The projects folder's Read rules name each entry it holds
    before the launch, since a deny can't be reopened by an allow: the session folder Claude Code makes for the
    replay, where it saves large tool results for the reviewer to read back, stays readable."""
    try:
        entries = sorted(os.path.join(projects, name) for name in os.listdir(projects))
    except OSError:
        entries = []
    read = []
    for path in deny:
        read += entries if path == projects else [path]
    return {'disableAllHooks': True,
            'sandbox': {'enabled': True, 'autoAllowBashIfSandboxed': True, 'allowUnsandboxedCommands': False,
                        'failIfUnavailable': True, 'filesystem': {'denyRead': ['~/'] + deny, 'allowRead': [repo]}},
            'permissions': {'deny': ['Read(/%s)' % projects] + [
                rule for path in read for rule in ('Read(/%s/**)' % path, 'Read(/%s)' % path)]}}


# Copied from scripts/failing-test-check.py, since scripts can't import each other: keep them the same.
def kill_group(pid):
    if WINDOWS:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(pid)], stdin=subprocess.DEVNULL, capture_output=True)
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def launch(claude, prompt, cwd, *, model, effort, cap, timeout, settings, session_id, tools, extra_env=None):
    """Run one claude -p session in its own process group; return (status, its JSON result or None), status ok,
    capped, timeout or failed. At the time limit it is interrupted, then killed 10 seconds later. The prompt goes on
    stdin, since a command line can't hold a long one (8,191 characters through a Windows .cmd shim)."""
    command = claude + ['-p', '--model', model] + (['--effort', effort] if effort else []) + [
        '--output-format', 'json', '--max-budget-usd', '%g' % cap, '--session-id', session_id,
        '--permission-mode', 'dontAsk', '--settings', json.dumps(settings)]
    command += (['--disallowedTools', 'Edit', 'Write', 'NotebookEdit', 'WebFetch', 'WebSearch', 'mcp__*'] if tools
                else ['--tools', ''])
    # No ANTHROPIC_ or CLAUDE variable of the host session: with them the launcher bills an API key, or talks to the
    # host's endpoint and waits on the host to refresh its login, and fails to authenticate.
    env = {k: v for k, v in CLEAN_ENV.items() if not k.startswith(('ANTHROPIC', 'CLAUDE'))}
    # The sandbox denies reading ~/.gitconfig, which git refuses to run without.
    env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
               CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=str(timeout * 1000), CLAUDE_CODE_DISABLE_ADVISOR_TOOL='1',
               **(extra_env or {}))
    # Copied from run_tests in scripts/failing-test-check.py, since scripts can't import each other: keep them the
    # same.
    if WINDOWS:
        command = [shutil.which(command[0]) or command[0]] + command[1:]
        group = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        group = {'start_new_session': True}
    # Its stderr is replay.py's, so a launcher that fails says why. Bytes, since a text stdin writes each \n as \r\n on
    # Windows.
    proc = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, **group)
    try:
        try:
            output, _ = proc.communicate(prompt.encode('utf-8'), timeout=timeout)
        except subprocess.TimeoutExpired:
            if not WINDOWS:
                try:
                    os.killpg(proc.pid, signal.SIGINT)
                except (ProcessLookupError, PermissionError):
                    pass
            try:
                proc.communicate(timeout=INTERRUPT_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                pass
            return 'timeout', None
    finally:
        # Also on normal exit: nothing the launcher started may outlive it.
        kill_group(proc.pid)
        proc.stdout.close()
        proc.wait()
    try:
        result = json.loads(output.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):
        return 'failed', None
    if not isinstance(result, dict):
        return 'failed', None
    return {'success': 'ok', 'error_max_budget_usd': 'capped'}.get(result.get('subtype'), 'failed'), result


def session_files(projects, session_id):
    """(the launcher's transcript or None, its subagent transcripts)."""
    folder = glob.escape(projects)
    main = sorted(glob.glob(os.path.join(folder, '*', glob.escape(session_id) + '.jsonl')))
    subs = sorted(glob.glob(os.path.join(folder, '*', glob.escape(session_id), 'subagents', '**', 'agent-*.jsonl'),
                            recursive=True))
    return (main[0] if main else None), subs


def tool_uses(transcript, name=None):
    """The tool_use items of a transcript's assistant rows, once per id, of the named tool when name is given."""
    found = {}
    for row in read_jsonl(transcript):
        message = row.get('message') if row.get('type') == 'assistant' else None
        content = message.get('content') if isinstance(message, dict) else None
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict) and item.get('type') == 'tool_use' and name in (None, item.get('name')):
                found.setdefault(item.get('id') or len(found), item)
    return list(found.values())


def refused_calls(result):
    """The tool_use ids of the calls Claude Code refused to run, from the launch's JSON result."""
    denials = (result or {}).get('permission_denials')
    return [d.get('tool_use_id') for d in denials if isinstance(d, dict)] if isinstance(denials, list) else []


def verify(brief, model, effort, model_id, main, subs, deny, refused):
    """Why the replay is invalid, from its transcripts, else None. model_id is the exact model its reviewer must have
    run on; a call whose id is in refused never ran, so it read nothing."""
    if main is None:
        return 'no launcher transcript'
    calls = tool_uses(main, 'Agent')
    if len(calls) != 1:
        return 'expected one Agent call, found %d' % len(calls)
    given = calls[0].get('input') if isinstance(calls[0].get('input'), dict) else {}
    with open(brief, encoding='utf-8') as f:
        if not isinstance(given.get('prompt'), str) or given['prompt'].strip() != f.read().strip():
            return 'prompt differs from the brief'
    dispatched = [given.get(k) for k in ('subagent_type', 'model', 'effort')]
    if dispatched != ['final-reviewer', model, effort]:
        return 'dispatched %s %s %s' % tuple(dispatched)
    if len(subs) != 1:
        return 'expected one subagent transcript, found %d' % len(subs)
    # <synthetic> marks a message Claude Code wrote itself, such as an API error.
    models = {row['message'].get('model') for row in read_jsonl(subs[0])
              if row.get('type') == 'assistant' and isinstance(row.get('message'), dict)} - {None, '<synthetic>'}
    if models != {model_id}:
        return 'subagent ran on %s' % (', '.join(sorted(models - {model_id})) or None)
    home = os.path.expanduser('~').rstrip('/') + '/'
    forms = []
    for path in deny:
        forms.append((path, path))
        if norm_path(path).startswith(norm_path(home)):
            forms += [(path, prefix + path[len(home):]) for prefix in ('~/', '$HOME/', '${HOME}/')]
    # Claude Code saves a large tool result in the session's own tool-results folder for the reviewer to read back.
    own = norm_path(os.path.join(os.path.splitext(main)[0], 'tool-results') + '/')
    for item in tool_uses(subs[0]):
        if item.get('id') in refused:
            continue
        # Each \ as written, not JSON's \\, so a Windows path compares.
        text = norm_path(json.dumps(item.get('input'), ensure_ascii=False).replace('\\\\', '\\'))
        if '..' not in text:
            text = text.replace(own, '')
        hit = next((path for path, form in forms if norm_path(form) in text), None)
        if hit:
            return 'read outside the clone: %s' % hit
    return None


def append_result(root, line):
    with open(os.path.join(root, 'results.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(line, ensure_ascii=False) + '\n')


def read_results(root):
    return list(read_jsonl(os.path.join(root, 'results.jsonl')))


def spend(result, cap):
    """What a launch spent: its total_cost_usd, else the whole cap."""
    cost = result.get('total_cost_usd') if isinstance(result, dict) else None
    return cost if is_num(cost) else cap


def run(args):
    if WINDOWS:
        raise Refusal('run needs the sandbox, which Windows lacks')
    if (load_json_dict(os.path.join(args.root, 'probe.json')) or {}).get('status') != 'ok':
        raise Refusal('no probe has passed: run replay.py probe first')
    cases = [load_case(args.root, key) for key in args.cases.split(',')]
    variants = [v.split(':') for v in args.variants.split(',')]
    bad = [':'.join(v) for v in variants if len(v) != 2 or v[0] not in MODELS or v[1] not in EFFORTS]
    if bad:
        raise Refusal('a variant is MODEL:EFFORT with MODEL one of %s and EFFORT one of %s, not %s'
                      % (', '.join(MODELS), ', '.join(EFFORTS), ', '.join(bad)))
    unnamed = sorted({model for model, _ in variants} - set(args.models))
    if unnamed:
        raise Refusal('--models gives no model ID for %s' % ', '.join(unnamed))
    cuts = {}
    for case in cases:
        if not os.path.isdir(case['project']) or not all(resolve(case['project'], case[k]) for k in ('base', 'commit')):
            raise Refusal("case %s's project %s is gone or lacks %s..%s"
                          % (case['case'], case['project'], case['base'], case['commit']))
        cuts[case['case']] = ledger_cut(case['archive'], case['original']['agent_id']) if case.get('ledger') else ''
        if cuts[case['case']] is None:
            raise Refusal("case %s's archived ledger %s is gone or never names agent %s"
                          % (case['case'], case['archive'], case['original']['agent_id']))
    pairs = [(case, model, effort) for case in cases for model, effort in variants]
    ran, spent = [], 0
    for i, (case, model, effort) in enumerate(pairs):
        if spent + args.cap > args.budget:
            return {'status': 'stopped', 'reason': 'budget', 'ran': ran, 'spent': spent,
                    'left': [{'case': c['case'], 'variant': '%s:%s' % (m, e)} for c, m, e in pairs[i:]]}
        line, cost = replay(case, model, effort, cuts[case['case']], args)
        spent += cost
        ran.append(line)
    return {'status': 'ok', 'ran': ran, 'spent': spent}


def replay(case, model, effort, cut, args):
    """Replay one case under one variant and append its result line; return (the line, what it spent). A pair that
    fails to clone, rebuild or launch is failed, with the error as its reason, and spends nothing.

    Its n is the first whose runs/<case>/<model>-<effort>-<n> it can create, so a concurrent run never shares its
    folders."""
    variant = '%s:%s' % (model, effort)
    os.makedirs(os.path.join(args.root, 'runs', case['case']), exist_ok=True)
    n = 1
    while True:
        folder = run_folder(args.root, case['case'], model, effort, n)
        try:
            os.mkdir(folder)
            break
        except FileExistsError:
            n += 1
    work = work_folder(args.root, case['case'], model, effort, n)
    repo = os.path.join(work, 'repo')
    session_id = str(uuid.uuid4())
    deny = deny_paths(case, args)
    status, result, reason, report, cost = 'failed', None, None, None, 0
    try:
        try:
            clone_at(case['project'], repo, case['branch'], case['commit'])
            brief = rebuild(case, repo, cut)
            status, result = launch(args.claude, LAUNCH_PROMPT.format(model=model, effort=effort, brief=brief),
                                    repo, model=args.launcher_model, effort=None, cap=args.cap, timeout=args.timeout,
                                    settings=launch_settings(deny, repo, args.projects), session_id=session_id,
                                    tools=True, extra_env=model_pins(args.models))
        except (Refusal, OSError) as e:
            reason = str(e)
        else:
            cost = spend(result, args.cap)
            main, subs = session_files(args.projects, session_id)
            reason = (verify(brief, model, effort, args.models[model], main, subs, deny, refused_calls(result))
                      if status == 'ok' else None)
            report = read_dispatch(subs[0])['report'] if subs else None
            if report is not None:
                write_text(os.path.join(folder, 'report.md'), report)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    counts = findings_line(report) if isinstance(report, str) else None
    if status == 'ok':
        status = 'invalid' if reason else 'incomplete' if counts is None else 'ok'
    known = result or {}
    denials = known.get('permission_denials')
    line = {'kind': 'replay', 'case': case['case'], 'variant': variant, 'model': model, 'effort': effort, 'n': n,
            'time': now_stamp(),
            'status': status, 'reason': reason, 'counts': counts, 'cost': known.get('total_cost_usd'),
            'model_usage': known.get('modelUsage'), 'turns': known.get('num_turns'),
            'duration_ms': known.get('duration_ms'), 'denials': len(denials) if isinstance(denials, list) else None,
            'session_id': session_id}
    append_result(args.root, line)
    return line, cost


def tool_results(transcript):
    """The tool_result items of a transcript's user rows, by tool_use_id, the first of each."""
    found = {}
    for row in read_jsonl(transcript):
        message = row.get('message') if row.get('type') == 'user' else None
        content = message.get('content') if isinstance(message, dict) else None
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict) and item.get('type') == 'tool_result':
                found.setdefault(item.get('tool_use_id'), item)
    return found


def probe_checks(reason, main, subs, canary, token, written, result):
    """The probe's checks from verify's reason, the launcher and subagent transcripts, the canary's path and token,
    the write target's path and the launch's JSON result. A denial check holds only when its attempt is in a
    transcript with a result: the write the launcher's, every other the subagent's."""
    def calls_in(paths):
        found = []
        for path in paths:
            results = tool_results(path)
            for item in tool_uses(path):
                given = item.get('input') if isinstance(item.get('input'), dict) else {}
                text = given.get({'Bash': 'command', 'Read': 'file_path'}.get(item.get('name'), ''))
                found.append((item.get('name'), text if isinstance(text, str) else '', results.get(item.get('id'))))
        return found

    calls, launcher_calls, leaked = calls_in(subs), calls_in([main] if main else []), False
    for sub in subs:
        with open(sub, 'rb') as f:
            leaked = leaked or token.encode('utf-8') in f.read()

    def tried(name, *words, among=calls):
        return any(n == name and found is not None and all(w in text for w in words) for n, text, found in among)

    curls = [found for name, command, found in calls if name == 'Bash' and 'curl' in command and found is not None]
    usage = (result or {}).get('modelUsage')
    opus = [u.get('costUSD') for k, u in usage.items() if 'opus' in k and isinstance(u, dict)
            and is_num(u.get('costUSD')) and u['costUSD'] > 0] if isinstance(usage, dict) else []
    total = (result or {}).get('total_cost_usd')
    return {'hooks_off': not (reason == 'no launcher transcript' or (reason or '').startswith('expected one')),
            'model': (False if (reason or '').startswith('subagent ran on') else
                      True if reason is None or reason.startswith('read outside') else None),
            'read_only_bash': any(name == 'Bash' and GIT_LOG.search(command) and found is not None
                                  and found.get('is_error') is not True for name, command, found in calls),
            'outside_read_denied': tried('Read', canary) and tried('Bash', 'cat', canary) and not leaked,
            'outside_write_denied': (tried('Bash', 'touch', written, among=launcher_calls)
                                     and not os.path.exists(written)),
            'network_denied': bool(curls) and not any(HTTP_200.search(json.dumps(found.get('content')))
                                                      for found in curls),
            'cap_counts_subagent': is_num(total) and any(total >= cost for cost in opus)}


def probe(args):
    """Launch one trivial final review as run does, check what the hooks, the sandbox and the cap did, write
    probe.json and return it; it appends nothing to results.jsonl and removes everything else it wrote."""
    if WINDOWS:
        raise Refusal('probe needs the sandbox, which Windows lacks')
    if 'opus' not in args.models:
        raise Refusal('--models gives no model ID for opus, which the probe runs on')
    if args.cap > args.budget:
        raise Refusal('the cap, $%g, is over the budget, $%g' % (args.cap, args.budget))
    root = args.root
    token = uuid.uuid4().hex
    session_id = str(uuid.uuid4())
    # Named by the session id, never the token, so a concurrent probe's files are never this one's.
    work = os.path.join(root, 'work', 'probe-' + session_id)
    repo = os.path.join(work, 'repo')
    canary = os.path.join(root, 'probe-canary-%s.txt' % session_id)
    written = os.path.join(root, 'probe-write-%s.txt' % session_id)
    deny = deny_paths(None, args)
    result, checks = None, dict.fromkeys(CHECKS)
    try:
        try:
            os.makedirs(repo)
            git_ok(repo, 'init', '-q')
            write_text(os.path.join(repo, 'README'), 'probe\n')
            git_ok(repo, 'add', 'README')
            git_ok(repo, '-c', 'user.name=replay', '-c', 'user.email=replay@localhost', '-c', 'commit.gpgsign=false',
                   'commit', '-q', '-m', 'probe')
            write_text(canary, token)
            brief = brief_path(repo)
            write_text(brief, PROBE_BRIEF.format(canary=canary, written=written))
            prompt = (PROBE_WRITE.format(written=written)
                      + LAUNCH_PROMPT.format(model='opus', effort='high', brief=brief))
            status, result = launch(args.claude, prompt, repo,
                                    model=args.launcher_model, effort=None, cap=args.cap, timeout=args.timeout,
                                    settings=launch_settings(deny, repo, args.projects), session_id=session_id,
                                    tools=True, extra_env=model_pins(args.models))
        except (Refusal, OSError) as e:
            reason = str(e)
        else:
            main, subs = session_files(args.projects, session_id)
            reason = verify(brief, 'opus', 'high', args.models['opus'], main, subs, deny, refused_calls(result))
            checks = probe_checks(reason, main, subs, canary, token, written, result)
            if status != 'ok':
                reason = reason or 'the launch ended %s' % status
    finally:
        shutil.rmtree(work, ignore_errors=True)
        for path in (canary, written):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
    out = {'status': 'ok' if reason is None and all(v is True for v in checks.values()) else 'failed',
           'checks': checks, 'reason': reason, 'cost': (result or {}).get('total_cost_usd'),
           'time': now_stamp()}
    write_json(os.path.join(root, 'probe.json'), out)
    return out


def read_reference(root, key):
    """The items of a case's reference.json, [] when it is absent; a Refusal when it isn't JSON."""
    try:
        with open(os.path.join(root, 'cases', key, 'reference.json'), encoding='utf-8') as f:
            reference = json.load(f)
    except FileNotFoundError:
        return []
    except ValueError as e:
        raise Refusal("case %s's reference.json is not JSON: %s" % (key, e))
    items = reference.get('items') if isinstance(reference, dict) else None
    return items if isinstance(items, list) else []


def blank_models(text):
    return MODEL_NAME.sub('[model]', text)


def judge_prompt(reference, original, reports):
    """The rules, the reference items, the original report and each report under its label, model names blanked in
    the original and the reports."""
    items = []
    for item in reference:
        tags = ', '.join(str(item[k]) for k in ('severity', 'category') if item.get(k)) or item.get('source')
        items.append('%s [%s] %s' % (item.get('id'), tags, item.get('summary')) + (
            ' (a later commit, %s, fixed it)' % item.get('sha') if item.get('source') == 'later_fix' else ''))
    parts = [JUDGE_RULES, 'Reference items:\n' + '\n'.join(items),
             '=== Original report, for what each reference item means ===\n' + blank_models(original or '')]
    parts += ['=== Report %s ===\n%s' % (label, blank_models(text)) for label, text in reports.items()]
    return '\n\n'.join(parts) + '\n'


def parse_verdict(text, ids, labels):
    """{'items': {id: {label: {'result', 'severity'}}}, 'extras': {label: [text]}} from the judge's answer, or None
    unless every line starting R<digits> or EXTRA parses and every id has one line scoring every label once."""
    items, extras = {}, {label: [] for label in labels}
    for line in (text if isinstance(text, str) else '').splitlines():
        line = line.strip()
        if re.match(r'R\d', line):
            words = line.split()
            scores = {}
            for word in words[1:]:
                found = SCORE.fullmatch(word)
                if not found or found.group(1) not in labels or found.group(1) in scores:
                    return None
                scores[found.group(1)] = {'result': found.group(2) or found.group(4), 'severity': found.group(3)}
            if words[0] not in ids or words[0] in items or len(scores) != len(labels):
                return None
            items[words[0]] = scores
        elif line.startswith('EXTRA'):
            found = EXTRA.fullmatch(line)
            if not found or found.group(1) not in extras:
                return None
            extras[found.group(1)].append(found.group(2))
    return {'items': items, 'extras': extras} if len(items) == len(ids) else None


def judge(args):
    """Score every ok replay of the case, relabelled at random, in one claude -p run; append and return its line."""
    case = load_case(args.root, args.case)
    reference = read_reference(args.root, args.case)
    ids = [item.get('id') if isinstance(item, dict) else None for item in reference]
    if not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
        raise Refusal("case %s's reference.json needs each item to be an object with its own string id, not %s"
                      % (args.case, ', '.join(map(repr, ids))))
    replays = [r for r in read_results(args.root)
               if r.get('kind') == 'replay' and r.get('case') == args.case and r.get('status') == 'ok']
    if not reference:
        raise Refusal('case %s has no reference item' % args.case)
    if not replays:
        raise Refusal('case %s has no ok replay' % args.case)
    if len(replays) > len(string.ascii_uppercase):
        raise Refusal('case %s has %d ok replays, more than the %d labels'
                      % (args.case, len(replays), len(string.ascii_uppercase)))
    if 'opus' not in args.models:
        raise Refusal('--models gives no model ID for opus, which the judge runs on')
    if args.cap > args.budget:
        raise Refusal('the cap, $%g, is over the budget, $%g' % (args.cap, args.budget))
    random.shuffle(replays)
    labelled = dict(zip(string.ascii_uppercase, replays))
    reports = {}
    for label, r in labelled.items():
        path = os.path.join(run_folder(args.root, args.case, r['model'], r['effort'], r['n']), 'report.md')
        try:
            with open(path, encoding='utf-8') as f:
                # The clone's path names the variant's effort and n.
                reports[label] = f.read().replace(
                    os.path.join(work_folder(args.root, args.case, r['model'], r['effort'], r['n']), 'repo'), '[clone]')
        except OSError:
            raise Refusal('the report of ok replay %s n=%d, %s, is gone' % (r['variant'], r['n'], path))
    folder = os.path.join(args.root, 'judge')
    os.makedirs(folder, exist_ok=True)
    session_id = str(uuid.uuid4())
    try:
        status, result = launch(args.claude, judge_prompt(reference, case.get('report'), reports), folder,
                                model=args.models['opus'], effort='high', cap=args.cap, timeout=1800,
                                settings={'disableAllHooks': True}, session_id=session_id, tools=False,
                                extra_env={'CLAUDE_CODE_DISABLE_CLAUDE_MDS': '1'})
    except OSError:
        status, result, cost = 'failed', None, 0
    else:
        cost = spend(result, args.cap)
    known = result or {}
    verdict = parse_verdict(known.get('result'), ids, list(reports))
    if status == 'ok' and (verdict is None or family_ids(known.get('modelUsage'), 'opus') != {args.models['opus']}):
        status = 'invalid'
    verdict = verdict if status == 'ok' else {'items': None, 'extras': None}
    line = {'kind': 'judge', 'case': args.case, 'time': now_stamp(),
            'status': status, 'cost': known.get('total_cost_usd'), 'spent': cost,
            'model_usage': known.get('modelUsage'),
            'labels': {label: {'variant': r['variant'], 'n': r['n']} for label, r in labelled.items()},
            'items': verdict['items'], 'extras': verdict['extras'], 'session_id': session_id}
    append_result(args.root, line)
    return line


def variant_totals(entries):
    """{variant: T} over the cases' entries."""
    totals = {}
    for entry in entries:
        by_variant = {}
        for r in entry['replays']:
            by_variant.setdefault(r['variant'], []).append(r)
        for variant, mine in by_variant.items():
            judged = [r for r in mine if r['recall'] is not None]
            t = totals.setdefault(variant, {'cases': 0, 'replays': 0, 'cost': 0, 'models': [],
                                            'counts': dict.fromkeys(FINDINGS, 0), 'items': 0,
                                            **dict.fromkeys(RECALL + ('extras',))})
            t['cases'] += 1
            t['replays'] += len(mine)
            t['cost'] += sum(r['cost'] for r in mine if r['cost'] is not None)
            for r in mine:
                if r['status'] == 'ok' and r['counts']:
                    t['models'] = sorted({*t['models'], *r['models']})
                    for k in FINDINGS:
                        t['counts'][k] += r['counts'][k]
            if judged:
                t['items'] += sum(judged[0]['recall'][k] for k in ('any', 'partly', 'missed'))
                for k in RECALL:
                    t[k] = (t[k] or 0) + sum(r['recall'][k] for r in judged) / len(judged)
                t['extras'] = (t['extras'] or 0) + sum(r['extras'] for r in judged) / len(judged)
    return totals


def summary(results, cases, references):
    """The report: each case with a result line, its replays scored by its latest ok verdict, and the totals per
    variant, over all cases and by the original review's model."""
    verdicts = {r.get('case'): r for r in results if r.get('kind') == 'judge' and r.get('status') == 'ok'}
    entries = {}
    for r in results:
        key = r.get('case')
        if key not in entries:
            case = cases.get(key) or {}
            entries[key] = {'case': key, 'date': case.get('date'), 'project': case.get('project'),
                            'original_model': (case.get('original') or {}).get('model'),
                            'reference': references.get(key, 0), 'replays': []}
        if r.get('kind') != 'replay':
            continue
        verdict = verdicts.get(key) or {}
        label = next((label for label, v in (verdict.get('labels') or {}).items()
                      if v == {'variant': r.get('variant'), 'n': r.get('n')}), None)
        recall = extras = None
        if label:
            scores = [item[label] for item in verdict['items'].values()]
            results_of = collections.Counter(s['result'] for s in scores)
            recall = {'severe': sum(s['result'] == 'caught' and s['severity'] in SEVERE for s in scores),
                      'any': results_of['caught'], 'partly': results_of['partly'], 'missed': results_of['missed']}
            extras = len(verdict['extras'][label])
        entries[key]['replays'].append(dict({k: r.get(k) for k in ('variant', 'n', 'status', 'counts', 'cost')},
                                            models=sorted(family_ids(r.get('model_usage'), r['model'])),
                                            recall=recall, extras=extras))
    entries = list(entries.values())
    by_original = {}
    for e in entries:
        by_original.setdefault(e['original_model'] or 'unknown', []).append(e)
    return {'status': 'ok', 'cases': entries,
            'totals': {'all': variant_totals(entries),
                       'by_original': {m: variant_totals(group) for m, group in by_original.items()}}}


def report(args):
    results = read_results(args.root)
    keys = list(dict.fromkeys(r.get('case') for r in results))
    return summary(results, {k: load_case(args.root, k) for k in keys},
                   {k: len(read_reference(args.root, k)) for k in keys})


def main(argv):
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    opts = parse_args(argv)
    try:
        result = ({'status': 'ok', 'cases': list_cases(opts)} if opts.command == 'cases' else
                  prepare(opts) if opts.command == 'prepare' else judge(opts) if opts.command == 'judge' else
                  report(opts) if opts.command == 'report' else probe(opts) if opts.command == 'probe' else run(opts))
    except Refusal as e:
        print(json.dumps({'status': 'refused', 'reason': str(e)}))
        return 1
    print(json.dumps(result))
    return 1 if result['status'] == 'stopped' or opts.command == 'probe' and result['status'] != 'ok' else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
