"""Tests for the workflow report. They run the real script against a fixture transcript tree and run log in a temp folder.

Run with: /usr/bin/python3 -I tests/test_report.py
"""
import datetime
import glob
import hashlib
import importlib.util
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
# The script sits in ../scripts in the repo and in .. once installed to ~/.claude/scripts/tests.
SCRIPTS_DIR = os.path.join(HERE, '..', 'scripts') if os.path.isdir(os.path.join(HERE, '..', 'scripts')) else os.path.join(HERE, '..')
SCRIPT = os.path.join(SCRIPTS_DIR, 'workflow-report.py')
PYTHON = sys.executable
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'XDG_STATE_HOME'}
NOW = '2026-11-07T12:00:00Z'  # a Saturday; its week started Sunday 2026-11-01 07:00 UTC
OVER_CAP = {'input_tokens': 300_001, 'output_tokens': 1}  # the usage of one call past CONTEXT_CAP

# The spec's phase order, as PHASES in scripts/workflow-report.py: keep them the same.
PHASES = ('design', 'plan_writing', 'plan_simplify', 'plan_review', 'implement', 'task_review', 'kit_review',
          'fix_check', 'simplify', 'final_review', 'final_fix_check', 'coordination', 'unattributed')
# The day the pair measure was installed, the day of its row in CHANGES in scripts/workflow-report.py.
PAIRS_FROM = '2026-11-11'
# CAP_OFFER_FROM in scripts/workflow-report.py, the day the context cap hook was installed: keep them the same.
CAP_OFFER_FROM = '2026-11-12'
STAGES_BY_PACE_FROM = '2026-11-17'  # CHANGE_DAYS['claude-workflow#57'] in scripts/workflow-report.py: keep them the same.
PLAN_EFFORT_FROM = '2026-11-23'  # CHANGE_DAYS['claude-workflow#67'] in scripts/workflow-report.py: keep them the same.
LEAN_START_FROM = '2026-11-29'  # CHANGE_DAYS['claude-workflow#72'] in scripts/workflow-report.py: keep them the same.
FABLE_CAP_FROM = '2026-12-03'  # CHANGE_DAYS['claude-workflow#80'] in scripts/workflow-report.py: keep them the same.
SUMMARIES_FROM = '2026-12-23'  # CHANGE_DAYS['claude-workflow#110'] in scripts/workflow-report.py: keep them the same.
OPUS_SEATS_FROM = '2026-12-25'  # CHANGE_DAYS['claude-workflow#115'] in scripts/workflow-report.py: keep them the same.
REPLAY_SEATS_FROM = '2026-12-26'  # CHANGE_DAYS['claude-workflow#116'] in scripts/workflow-report.py: keep them the same.
AFTER_REPLAY_SEATS = (datetime.date.fromisoformat(REPLAY_SEATS_FROM) + datetime.timedelta(days=1)).isoformat()


# Copied from scripts/workflow-report.py's unit_key, so the tests compute keys apart from the script: keep them the same.
def key(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORTER = load(SCRIPT)  # for tests that call the reporter's functions

ADVISOR = {'type': 'advisor_message', 'model': 'claude-fable-5-1', 'input_tokens': 70000, 'output_tokens': 1600,
           'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}


def usage(iterations=None, input_tokens=10, output_tokens=10, cache_write=0, cache_read=0):
    u = {'input_tokens': input_tokens, 'output_tokens': output_tokens, 'cache_read_input_tokens': cache_read,
         'cache_creation_input_tokens': cache_write}
    if iterations is not None:
        u['iterations'] = iterations
    return u


def executor(input_tokens=10, output_tokens=10):
    return dict(usage(None, input_tokens, output_tokens), type='message')


def asst(mid, content=None, model='claude-opus-5-5', iterations=None, ts='2026-11-05T10:00:00.000Z', u=None, effort=None):
    row = {'type': 'assistant', 'timestamp': ts,
           'message': {'id': mid, 'model': model, 'role': 'assistant',
                       'content': content if content is not None else [{'type': 'text', 'text': 'ok'}],
                       'usage': u or usage(iterations)}}
    if effort is not None:
        row['effort'] = effort
    return row


def user(content, ts='2026-11-05T10:00:00.000Z', **extra):
    row = {'type': 'user', 'timestamp': ts, 'message': {'role': 'user', 'content': content}}
    row.update(extra)
    return row


def tool_use(tid, name, inp=None):
    return {'type': 'tool_use', 'id': tid, 'name': name, 'input': inp or {}}


def reading(tid, fable, all_, ts, text=None, plan='Max', reset='2026-11-08T07:00:00.000Z'):
    """The two rows of one get_usage call, which costs nothing, and its result: fable and all_ percent used on the
    plan, both windows resetting at reset and no Fable window when fable is None, or text when given."""
    windows = [{'label': 'Weekly · all models', 'percentUsed': all_, 'resetsAt': reset}]
    if fable is not None:
        windows.append({'label': 'Weekly · Fable', 'percentUsed': fable, 'resetsAt': reset})
    text = text or json.dumps({'plan': {'status': 'ok', 'plan': plan, 'windows': windows}})
    return [asst(tid + '-call', [tool_use(tid, 'mcp__ccd_session_mgmt__get_usage')], u=usage(None, 0, 0), ts=ts),
            user([{'type': 'tool_result', 'tool_use_id': tid, 'content': text}], ts=ts)]


ORG_A = '11111111-1111-4111-8111-111111111111'
ORG_B = '22222222-2222-4222-8222-222222222222'


def cred(org, ts='2026-11-05T09:59:00.000Z'):
    """The attachment row a session writes at start and resume, naming its account's organisation."""
    return {'type': 'attachment', 'timestamp': ts, 'attachment': {'type': 'credential_org', 'organizationUuid': org}}


def hook_row(command, stdout, ts='2026-11-05T10:00:00.000Z'):
    return {'type': 'attachment', 'timestamp': ts,
            'attachment': {'type': 'hook_success', 'hookName': 'PreToolUse:Bash', 'hookEvent': 'PreToolUse',
                           'stdout': stdout, 'command': command, 'exitCode': 0}}


def startup_row(ts='2026-11-05T10:00:00.000Z'):
    """The SessionStart hook's row that injects the startup guidelines."""
    return {'type': 'attachment', 'timestamp': ts,
            'attachment': {'type': 'hook_success', 'hookName': 'SessionStart:startup', 'stdout': STARTUP}}


def decision(dec, reason):
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': dec,
                                              'permissionDecisionReason': reason}}) + '\n'


def run_record(**over):
    rec = {'date': '2026-11-05T12:00:00Z', 'project': '/p', 'branch': 'b', 'base': 'x', 'head': 'y',
           'path': 'full', 'risk_area': False, 'stage': '1', 'advisor': True, 'fable_start': 10, 'fable_end': 20,
           'all_start': 10, 'all_end': 20, 'tasks': 1, 'fix_rounds': 0, 'stops': 0,
           'final_findings': {'critical': 0, 'important': 0, 'minor': 0, 'unneeded': 0},
           'simplify': {'ran': 'agents', 'applied': 0, 'skipped': 0}, 'failing_test': [],
           'fix_growth': {'task_added': 0, 'task_removed': 0, 'fix_added': 0, 'fix_removed': 0, 'unplanned_files': []}}
    rec.update(over)
    return rec


def fill(branch, **facts):
    """A backfill side-file line for run_record's date and project."""
    rec = run_record()
    return {'date': rec['date'], 'project': rec['project'], 'branch': branch, **facts}


def plan_record(**over):
    """A schema 2 plan record, which leaves out the fields a plan record has no use for."""
    return {k: v for k, v in run_record(path='plan', schema=2, steps=[], **over).items()
            if k not in ('tasks', 'fix_rounds', 'failing_test', 'fix_growth', 'simplify', 'base', 'head')}


def record_fields(head, base='0000aaaa', started=None, date=None):
    """The fields of a record's JSON that a command writing it holds, without the braces."""
    fields = f'"base": "{base}", "head": "{head}"' + (f', "started": "{started}"' if started else '')
    return fields + (f', "date": "{date}"' if date else '')


def section(out, title):
    """Lines of the report section that starts with `title`, up to the next unindented line."""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(title):
            body = [line]
            for nxt in lines[i + 1:]:
                if nxt and not nxt.startswith(' '):
                    break
                body.append(nxt)
            return body
    raise AssertionError(f'no section {title!r} in:\n{out}')


def phase_inputs(unit):
    """The input tokens of each of a unit's phases, by phase name."""
    return {p['name']: sum(m['input'] for m in p['models'].values()) for p in unit['phases']}


PAIR = {'built': 'xhigh', 'plans': [
    {'effort': 'medium', 'path': '/a/plan-medium.md', 'agent_id': 'a1', 'lines': 200, 'tasks': 3, 'questions': 0},
    {'effort': 'xhigh', 'path': '/p/docs/plan.md', 'agent_id': 'a2', 'lines': 320, 'tasks': 3, 'questions': 1}]}


# A process holding state.lock's first byte the way the reporter does on Windows, for 2 seconds.
HOLD_LOCK = """import msvcrt, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
print('locked', flush=True)
time.sleep(2)
os.lseek(fd, 0, 0)
msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
"""


class ReportBase(unittest.TestCase):
    """Report's fixtures, with no tests, for a class that should not run Report's tests again."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='workflow report test '))
        self.projects = os.path.join(self.root, 'projects dir')
        self.log = os.path.join(self.root, 'log dir', 'workflow-log.jsonl')
        self.backfill_path = os.path.join(self.root, 'backfill.jsonl')
        os.makedirs(self.projects)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write_lines(self, path, rows):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a') as f:
            for row in rows:
                f.write((row if isinstance(row, str) else json.dumps(row)) + '\n')

    def session(self, rows, project='-Users-me-Work-proj', sid='sess-1'):
        self.write_lines(os.path.join(self.projects, project, sid + '.jsonl'), rows)

    def subagent(self, agent_type, rows, project='-Users-me-Work-proj', sid='sess-1', aid='a1', tid='t', folder=''):
        d = os.path.join(self.projects, project, sid, 'subagents', folder)
        self.write_lines(os.path.join(d, f'agent-{aid}.jsonl'), rows)
        with open(os.path.join(d, f'agent-{aid}.meta.json'), 'w') as f:
            json.dump({'agentType': agent_type, 'description': 'd', 'toolUseId': tid, 'spawnDepth': 1}, f)

    def records(self, recs):
        self.write_lines(self.log, recs)

    def backfill(self, lines):
        self.write_lines(self.backfill_path, lines)

    def repo(self):
        """A temp git repo and change(name, message, date=None, text=None), which appends text (by default the
        message) to a file, commits it and returns the commit; change.git(*args, date=None) runs git in the repo."""
        repo = os.path.join(self.root, 'repo with spaces')
        os.makedirs(repo)

        def git(*args, date=None):
            env = dict(CLEAN_ENV)
            if date:
                env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
            return subprocess.run(['git', *args], cwd=repo, check=True, capture_output=True, text=True,
                                  encoding='utf-8', env=env).stdout.strip()

        def change(name, message, date=None, text=None):
            with open(os.path.join(repo, name), 'a') as f:
                f.write(message + '\n' if text is None else text)
            git('add', '-A')
            git('commit', '-q', '-m', message, date=date)
            return git('rev-parse', 'HEAD')

        git('init', '-q', '-b', 'main')
        git('config', 'user.email', 't@example.test')
        git('config', 'user.name', 't')
        git('config', 'commit.gpgsign', 'false')
        change.git = git
        return repo, change

    def report_args(self, *args):
        # No test reads the real ~/.claude/agents, export stamp, cache, backfill, account labels, replay root, skills
        # lock, skills check files, kits or summaries; a test's own option comes later and wins.
        return [PYTHON, '-I', SCRIPT, '--projects', self.projects, '--log', self.log, '--now', NOW,
                '--agents', os.path.join(self.root, 'no agents'), '--export-stamp', os.path.join(self.root, 'no stamp'),
                '--cache', os.path.join(self.root, 'cache'), '--backfill', self.backfill_path,
                '--accounts', os.path.join(self.root, 'accounts.json'), '--replay', os.path.join(self.root, 'replay'),
                '--skill-lock', os.path.join(self.root, 'skill-lock.json'),
                '--skills-check-last', os.path.join(self.root, 'skills-check-last.json'),
                '--skills-check-searches', os.path.join(self.root, 'skills-check-searches.jsonl'),
                '--kits', os.path.join(self.root, 'no kits'),
                '--summaries', os.path.join(self.root, 'summaries.jsonl'),
                '--summary-dir', os.path.join(self.root, 'pages'), *args]

    def report_process(self, *args, env=CLEAN_ENV):
        return subprocess.run(self.report_args(*args), capture_output=True, text=True, encoding='utf-8', env=env,
                              timeout=60)

    def run_report(self, *args, env=CLEAN_ENV):
        p = self.report_process(*args, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, '')
        return p.stdout

    def json(self, *args):
        data = json.loads(self.run_report('--json', *args))
        for unit in data['runs'] + data['sessions']:
            self.check_phases(unit)
        return data

    def check_phases(self, unit):
        """The spec's rule: a unit's phases add up to its models and its advisor."""
        if unit['models'] is None:
            self.assertIsNone(unit['phases'])
            return
        names = [p['name'] for p in unit['phases']]
        self.assertEqual(names, [n for n in PHASES if n in names])
        self.assertEqual(set().union(*(p['models'] for p in unit['phases'])), set(unit['models']))
        for model, total in unit['models'].items():
            entries = [p['models'][model] for p in unit['phases'] if model in p['models']]
            # The token kinds, TOKENS' labels in scripts/workflow-report.py: keep them the same.
            for kind in ('input', 'output', 'cache_read', 'cache_write'):
                self.assertEqual(sum(e[kind] for e in entries), total[kind])
            if total['cost'] is None:
                self.assertEqual([(e['cost'], e['cost_by_kind']) for e in entries], [(None, None)] * len(entries))
            else:
                self.assertAlmostEqual(sum(e['cost'] for e in entries), total['cost'], delta=1e-6)
                for e in entries:
                    self.assertAlmostEqual(sum(e['cost_by_kind'].values()), e['cost'], delta=1e-6)
            self.check_pct(entries, total)
        self.assertEqual(sum(p['advisor']['calls'] for p in unit['phases']), unit['advisor']['calls'])
        self.assertAlmostEqual(sum(p['advisor']['cost'] for p in unit['phases']), unit['advisor']['cost'], delta=1e-6)
        self.check_pct([p['advisor'] for p in unit['phases']], unit['advisor'])

    def check_pct(self, parts, total):
        """Each limit's parts add up to total's, and at least one is null when total's is, as only the part a rateless
        message lands in is nulled, unless total spans two accounts; and so for each account of total's pct_by_account,
        whose keys are the parts' in first-seen order."""
        for limit in ('fable_pct', 'all_pct'):
            values = [p[limit] for p in parts]
            if total[limit] is None:
                self.assertTrue(not parts or None in values or len(total['pct_by_account']) > 1, limit)
            else:
                self.assertAlmostEqual(sum(values), total[limit], delta=1e-9)
        entries = [e for p in parts for e in p['pct_by_account']]
        self.assertEqual([e['account'] for e in total['pct_by_account']],
                         list(dict.fromkeys(e['account'] for e in entries)))
        for entry in total['pct_by_account']:
            mine = [e for e in entries if e['account'] == entry['account']]
            for limit in ('fable_pct', 'all_pct'):
                values = [e[limit] for e in mine]
                if entry[limit] is None:
                    self.assertIn(None, values, limit)
                else:
                    self.assertAlmostEqual(sum(values), entry[limit], delta=1e-9)

    def kinds(self, *args, data=None):
        """The kinds of the warnings in the JSON of args, or in data when a test already has it."""
        return [w['kind'] for w in (self.json(*args) if data is None else data)['totals']['health']['warnings']]

    def html(self):
        page = os.path.join(self.root, 'page.html')
        self.run_report('--html', page)
        with open(page, encoding='utf-8') as f:
            return f.read()

    def by_account_file(self):
        return {os.path.basename(s['file']): s['accounts'] for s in self.json()['sessions']}

    def stamp(self, text):
        path = os.path.join(self.root, 'stamp.json')
        with open(path, 'w') as f:
            f.write(text)
        return path

    def calibrate(self, org=ORG_A, sid='calib'):
        """Session sid on 2026-11-02, on the account of org: Fable rate 4.0, all-models Fable rate 8.0 and other rate
        2.0, each fitting with error 0.0."""
        self.session([cred(org, '2026-11-02T09:00:00.000Z'), *reading('r0', 0, 0, '2026-11-02T10:00:00.000Z'),
                      asst('f1', model='claude-fable-5-2', u=usage(None, 5_000_000, 0), ts='2026-11-02T10:30:00.000Z'),
                      *reading('r1', 10, 5, '2026-11-02T11:00:00.000Z'),
                      asst('o1', u=usage(None, 2_500_000, 0), ts='2026-11-02T11:30:00.000Z'),
                      *reading('r2', 10, 10, '2026-11-02T12:00:00.000Z'),
                      asst('f2', model='claude-fable-5-2', u=usage(None, 5_000_000, 0), ts='2026-11-02T12:20:00.000Z'),
                      asst('o2', u=usage(None, 2_500_000, 0), ts='2026-11-02T12:30:00.000Z'),
                      *reading('r3', 20, 20, '2026-11-02T13:00:00.000Z')], project='proj', sid=sid)


class Report(ReportBase):
    def test_json_a_units_accounts_follow_its_credential_rows(self):
        self.session([cred(ORG_A, '2026-11-05T09:00:00.000Z'), asst('m1', ts='2026-11-05T09:10:00.000Z'),
                      cred(ORG_B, '2026-11-05T09:20:00.000Z'), asst('m2', ts='2026-11-05T09:30:00.000Z')])
        self.assertEqual(self.json()['sessions'][0]['accounts'], [key(ORG_A), key(ORG_B)])

    def test_rows_before_the_first_credential_row_take_its_account(self):
        self.session([asst('m1', ts='2026-11-05T09:10:00.000Z'), cred(ORG_B, '2026-11-05T09:20:00.000Z'),
                      asst('m2', ts='2026-11-05T09:30:00.000Z')])
        self.assertEqual(self.json()['sessions'][0]['accounts'], [key(ORG_B)])

    def test_a_transcript_without_credential_rows_is_the_original_account(self):
        self.session([cred(ORG_A, '2026-11-01T09:00:00.000Z'), asst('o', ts='2026-11-01T09:10:00.000Z')], sid='old')
        self.session([cred(ORG_B, '2026-11-03T09:00:00.000Z'), asst('n', ts='2026-11-03T09:10:00.000Z')], sid='new')
        self.session([asst('m', ts='2026-11-05T09:10:00.000Z')])
        self.assertEqual(self.by_account_file()['sess-1.jsonl'], [key(ORG_A)])

    def test_a_subagent_without_credential_rows_takes_its_parents_account(self):
        self.session([cred(ORG_A, '2026-11-01T09:00:00.000Z'), asst('o', ts='2026-11-01T09:10:00.000Z')], sid='old')
        self.session([cred(ORG_B, '2026-11-05T09:00:00.000Z'), asst('m', ts='2026-11-05T09:10:00.000Z')])
        self.subagent('implementer', [asst('s', ts='2026-11-05T09:20:00.000Z')])
        self.assertEqual(self.by_account_file()['sess-1.jsonl'], [key(ORG_B)])

    def test_a_forks_copied_credential_row_is_followed_in_file_order(self):
        parent = [dict(cred(ORG_A, '2026-11-05T09:00:00.000Z'), sessionId='zzzz'),
                  dict(asst('p', ts='2026-11-05T09:10:00.000Z'), sessionId='zzzz')]
        self.session(parent + [cred(ORG_B, '2026-11-05T09:20:00.000Z'), asst('f', ts='2026-11-05T09:30:00.000Z')],
                     sid='0000')
        self.assertEqual(self.by_account_file()['0000.jsonl'], [key(ORG_A), key(ORG_B)])

    def test_a_nested_subagent_without_credential_rows_takes_its_parents_account(self):
        self.session([cred(ORG_A, '2026-11-01T09:00:00.000Z'), asst('o', ts='2026-11-01T09:10:00.000Z')], sid='old')
        self.session([cred(ORG_B, '2026-11-05T09:00:00.000Z'), asst('m', ts='2026-11-05T09:10:00.000Z')])
        # a workflow subagent one folder deeper, as subagent_transcripts finds it
        self.subagent('implementer', [asst('s', ts='2026-11-05T09:20:00.000Z')], folder='workflow/run-1')
        self.assertEqual(self.by_account_file()['sess-1.jsonl'], [key(ORG_B)])

    def test_rows_with_no_known_account_count_under_a_null_account(self):
        self.session([asst('m', ts='2026-11-05T09:10:00.000Z')])
        self.assertEqual(self.by_account_file()['sess-1.jsonl'], [None])

    def test_no_organisation_uuid_reaches_the_output(self):
        self.session([cred(ORG_A), asst('m1')])
        for mode in (('--json',), ('--health',), ('--brief',)):
            self.assertNotIn(ORG_A, self.run_report(*mode))
        self.assertNotIn(ORG_A, self.html())

    def test_brief_and_health_print_under_a_latin1_locale(self):
        env = dict(CLEAN_ENV, LC_ALL='en_US.ISO8859-1', LANG='en_US.ISO8859-1')
        probe = subprocess.run([PYTHON, '-X', 'utf8=0', '-I', '-c', 'import sys; print(sys.stdout.encoding)'],
                               capture_output=True, text=True, encoding='utf-8', env=env)
        if probe.stdout.strip().lower() in ('utf-8', 'utf8'):
            self.skipTest('no en_US.ISO8859-1 locale here: Python falls back to UTF-8')
        # ≈ is in neither Latin-1 nor cp1252; the session's file name reaches both modes' first warning.
        self.session([asst('m')], sid='sess-≈')
        for mode in ('--health', '--brief'):
            args = self.report_args(mode)
            p = subprocess.run([args[0], '-X', 'utf8=0', *args[1:]], capture_output=True, env=env, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr.decode('utf-8', 'replace'))
            self.assertIn('sess-≈.jsonl', p.stdout.decode('utf-8'))

    def test_json_lists_each_account_with_its_label_plan_and_fable_limit(self):
        with open(os.path.join(self.root, 'accounts.json'), 'w') as f:
            json.dump({ORG_A: 'personal'}, f)
        self.session([cred(ORG_A, '2026-11-02T09:00:00.000Z'), *reading('r1', 5, 5, '2026-11-02T10:00:00.000Z')],
                     sid='a')
        self.session([cred(ORG_B, '2026-11-03T09:00:00.000Z'),
                      *reading('r2', None, 3, '2026-11-03T10:00:00.000Z', plan='Pro')], sid='b')
        a, b = self.json()['accounts']
        self.assertEqual({k: a[k] for k in ('key', 'label', 'plan', 'fable_limit')},
                         {'key': key(ORG_A), 'label': 'personal', 'plan': 'Max', 'fable_limit': True})
        self.assertEqual({k: b[k] for k in ('key', 'label', 'plan', 'fable_limit')},
                         {'key': key(ORG_B), 'label': 'Pro', 'plan': 'Pro', 'fable_limit': False})
        self.assertEqual((a['first'], b['last']), ('2026-11-02T09:00:00.000Z', '2026-11-03T10:00:00.000Z'))

    def test_unlabeled_accounts_sharing_a_plan_are_numbered_and_warned(self):
        for sid, org, day in (('a', ORG_A, '02'), ('b', ORG_B, '03')):
            self.session([cred(org, f'2026-11-{day}T09:00:00.000Z'),
                          *reading(sid, None, 1, f'2026-11-{day}T10:00:00.000Z', plan='Pro')], sid=sid)
        data = self.json()
        self.assertEqual([a['label'] for a in data['accounts']], ['Pro', 'Pro 2'])
        out = self.run_report('--health')
        self.assertEqual(sum('account_unlabeled' in w['kind'] for w in data['totals']['health']['warnings']), 2)
        self.assertIn('"Pro 2"', out)
        self.assertNotIn(ORG_B, out)

    def test_an_unreadable_labels_file_is_warned_and_ignored(self):
        with open(os.path.join(self.root, 'accounts.json'), 'w') as f:
            f.write('[1, 2]')
        self.session([cred(ORG_A), *reading('r1', 1, 1, '2026-11-05T10:00:00.000Z')])
        data = self.json()
        self.assertEqual(data['accounts'][0]['label'], 'Max')
        self.assertIn('account_labels_unreadable', [w['kind'] for w in data['totals']['health']['warnings']])

    def test_a_bad_or_unseen_label_entry_lists_no_account(self):
        with open(os.path.join(self.root, 'accounts.json'), 'w') as f:
            json.dump({ORG_A: 7, ORG_B: 'client A'}, f)
        self.session([cred(ORG_A), *reading('r1', 1, 1, '2026-11-05T10:00:00.000Z')])
        self.assertEqual([(a['key'], a['label']) for a in self.json()['accounts']], [(key(ORG_A), 'Max')])

    def test_the_null_account_is_listed_but_never_warned_unlabeled(self):
        self.session([asst('m', ts='2026-11-05T09:10:00.000Z')])
        data = self.json()
        self.assertEqual([(a['key'], a['label'], a['plan'], a['fable_limit']) for a in data['accounts']],
                         [(None, 'Account', None, None)])
        self.assertNotIn('account_unlabeled', [w['kind'] for w in data['totals']['health']['warnings']])

    def test_account_warnings_follow_since_but_the_accounts_list_reads_everything(self):
        self.session([cred(ORG_A, '2026-10-20T09:00:00.000Z'),
                      *reading('r1', 1, 1, '2026-10-20T10:00:00.000Z', plan='Pro')])
        self.assertEqual([a['label'] for a in self.json()['accounts']], ['Pro'])
        for mode in ('--health', '--brief'):
            self.assertNotIn('"Pro"', self.run_report(mode))
        self.assertIn('"Pro"', self.run_report('--health', '--since', '2026-10-01'))

    def test_a_result_with_no_all_models_window_is_no_reading(self):
        text = json.dumps({'plan': {'status': 'ok', 'plan': 'Pro', 'windows': [
            {'label': '5-hour limit', 'percentUsed': 3, 'resetsAt': '2026-11-05T15:00:00.000Z'}]}})
        self.session([cred(ORG_A), *reading('r1', 0, 0, '2026-11-05T10:00:00.000Z', text=text)])
        self.assertEqual(self.json()['accounts'][0]['plan'], None)

    def test_advisor_calls_counted_once_per_message_with_fable_cost(self):
        # the same message id appears on two rows
        row = asst('msg_1', iterations=[executor(), ADVISOR])
        self.session([row, row])
        out = self.run_report()
        line = section(out, 'Advisor calls:')[0]
        self.assertIn('calls=1', line)
        self.assertIn('input=70000', line)
        self.assertIn('output=1600', line)
        self.assertIn('$0.78', line)

    def test_calls_by_role_flag_roles_that_should_not_consult(self):
        # subagent meta agentType task-reviewer is flagged; implementer is not; a main session on Fable is flagged
        self.subagent('task-reviewer', [asst('m_r', iterations=[executor(), ADVISOR])], aid='r1')
        self.subagent('implementer', [asst('m_i', iterations=[executor(), ADVISOR])], aid='i1')
        self.session([asst('m_f', model='claude-fable-5-1', iterations=[executor(), ADVISOR])], sid='sess-fable')
        self.session([asst('m_o', iterations=[executor(), ADVISOR])], sid='sess-opus')
        roles = {line.strip().split(':')[0]: line for line in section(self.run_report(), 'Advisor calls by role:')[1:]}
        self.assertEqual(sorted(roles), ['implementer', 'main', 'main on Fable', 'task-reviewer'])
        self.assertIn('calls=1', roles['task-reviewer'])
        self.assertIn('FLAG', roles['task-reviewer'])
        self.assertIn('FLAG', roles['main on Fable'])
        self.assertNotIn('FLAG', roles['implementer'])
        self.assertNotIn('FLAG', roles['main'])

    def test_plan_simplifier_should_not_consult(self):
        self.subagent('plan-simplifier', [asst('m_s', iterations=[executor(), ADVISOR])], aid='s1')
        roles = {line.strip().split(':')[0]: line for line in section(self.run_report(), 'Advisor calls by role:')[1:]}
        self.assertIn('FLAG', roles['plan-simplifier'])

    def test_sweeper_should_not_consult(self):
        self.subagent('sweeper', [asst('m_s', iterations=[executor(), ADVISOR])], aid='s1')
        roles = {line.strip().split(':')[0]: line for line in section(self.run_report(), 'Advisor calls by role:')[1:]}
        self.assertIn('FLAG', roles['sweeper'])

    def test_workflow_subagent_transcripts_are_read_with_their_role(self):
        # <project>/<session>/subagents/workflows/<id>/agent-x.jsonl, with its .meta.json beside it
        d = os.path.join(self.projects, '-Users-me-Work-proj', 'sess-1', 'subagents', 'workflows', 'wf 1')
        self.write_lines(os.path.join(d, 'agent-w1.jsonl'), [asst('m_w', iterations=[executor(), ADVISOR])])
        with open(os.path.join(d, 'agent-w1.meta.json'), 'w') as f:
            json.dump({'agentType': 'workflow-subagent', 'description': 'd', 'toolUseId': 't', 'spawnDepth': 1}, f)
        out = self.run_report()
        roles = {line.strip().split(':')[0]: line for line in section(out, 'Advisor calls by role:')[1:]}
        self.assertEqual(sorted(roles), ['workflow-subagent'])
        self.assertIn('calls=1', roles['workflow-subagent'])
        self.assertIn('calls=1', section(out, 'Advisor calls:')[0])

    def test_failed_calls_by_error_code(self):
        # an advisor_tool_result whose content has error_code overloaded: 'overloaded=1'
        failed = {'type': 'advisor_tool_result', 'tool_use_id': 'srvtoolu_1',
                  'content': {'type': 'advisor_tool_result_error', 'error_code': 'overloaded'}}
        ok = {'type': 'advisor_tool_result', 'tool_use_id': 'srvtoolu_2',
              'content': {'type': 'advisor_redacted_result', 'encrypted_content': 'xx', 'stop_reason': 'end_turn'}}
        self.session([asst('m1', content=[failed]), asst('m1', content=[failed]), asst('m2', content=[ok])])
        line = section(self.run_report(), 'Advisor failed calls:')[0]
        self.assertIn('overloaded=1', line)
        self.assertNotIn('redacted', line)

    def test_notes_counted_and_missing_notes_reported(self):
        # 2 calls, 1 note with changed: yes: 'notes=1 changed=1 missing=1'
        note = 'Done.\nAdvisor: check the cache path | changed: yes | moved the lookup\nMore.'
        self.session([startup_row(), asst('m1', iterations=[executor(), ADVISOR]),
                      asst('m2', iterations=[executor(), ADVISOR]),
                      asst('m3', content=[{'type': 'text', 'text': note}]),
                      asst('m4', content=[{'type': 'text', 'text': 'Advisor: no pipe format here'}])])
        out = self.run_report()
        self.assertIn('notes=1 changed=1 missing=1', section(out, 'Advisor notes:')[0])
        self.assertIn('Consultations with no note: 1', self.run_report('--brief'))

    def test_same_note_text_in_two_messages_counts_twice(self):
        note = [{'type': 'text', 'text': 'Advisor: rerun it | changed: no | nothing'}]
        row = asst('m3', content=note)
        self.session([asst('m1', iterations=[executor(), ADVISOR]), asst('m2', iterations=[executor(), ADVISOR]),
                      row, row, asst('m4', content=note)])
        self.assertIn('notes=2 changed=0 missing=0', section(self.run_report(), 'Advisor notes:')[0])

    def test_cost_is_priced_by_model_and_cache_ttl(self):
        one_h = {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0,
                 'cache_creation_input_tokens': 1000000,
                 'cache_creation': {'ephemeral_5m_input_tokens': 0, 'ephemeral_1h_input_tokens': 1000000}}
        self.session([asst('m1', model='claude-fable-5-1', u=dict(one_h, iterations=[dict(one_h, type='message')]))])
        self.assertIn('of $20.00)', section(self.run_report(), 'Weeks from Sunday')[1])

    def test_a_split_message_counts_once_from_its_fullest_row(self):
        partial = executor(input_tokens=1000000, output_tokens=1)
        full = executor(input_tokens=1000000, output_tokens=1000000)
        self.session([asst('same', model='claude-fable-5-1', u=dict(partial, iterations=[partial])),
                      asst('same', model='claude-fable-5-1', u=dict(full, iterations=[full]))])
        self.assertIn('of $60.00)', section(self.run_report(), 'Weeks from Sunday')[1])

    def test_week_share_and_stop_flag_at_25_percent(self):
        # week starts Sunday 07:00 UTC; advisor $30 of $100 Fable: '30%' and 'STOP' in --brief
        advisor_30 = dict(ADVISOR, input_tokens=3000000, output_tokens=0)  # 3M at $10/Mtok
        self.session([
            asst('m_adv', iterations=[executor(), advisor_30], ts='2026-11-01T07:00:00.000Z'),
            asst('m_fable', model='claude-fable-5-1', u=usage([executor(input_tokens=7000000, output_tokens=0)]),
                 ts='2026-11-06T09:00:00.000Z'),
            # one minute before the week starts: belongs to the previous week
            asst('m_old', model='claude-fable-5-1', u=usage([executor(input_tokens=100000000, output_tokens=0)]),
                 ts='2026-11-01T06:59:00.000Z'),
        ])
        brief = self.run_report('--brief')
        self.assertLessEqual(len(brief.splitlines()), 3)
        share = brief.splitlines()[0]
        self.assertIn('30%', share)
        self.assertIn('$30.00 of $100.00', share)
        self.assertIn('STOP', share)
        weeks = section(self.run_report(), 'Weeks')
        self.assertTrue(any(line.strip().startswith('2026-11-01') and '30%' in line and 'STOP' in line
                            for line in weeks), weeks)
        self.assertTrue(any(line.strip().startswith('2026-10-25') and '0%' in line and 'STOP' not in line
                            for line in weeks), weeks)

    def test_week_share_at_or_below_25_percent_has_no_stop(self):
        advisor_25 = dict(ADVISOR, input_tokens=2500000, output_tokens=0)
        self.session([
            asst('m_adv', iterations=[executor(), advisor_25], ts='2026-11-02T07:00:00.000Z'),
            asst('m_fable', model='claude-fable-5-1', u=usage([executor(input_tokens=7500000, output_tokens=0)]),
                 ts='2026-11-06T09:00:00.000Z'),
        ])
        share = self.run_report('--brief').splitlines()[0]
        self.assertIn('25%', share)
        self.assertNotIn('STOP', share)

    def test_runs_compared_for_advisor_on_and_off(self):
        # sums findings, fix_rounds and stops per group, and derives failing_test totals from the per-task list
        self.records([
            run_record(advisor=True, tasks=2, fix_rounds=1, stops=0,
                       final_findings={'critical': 1, 'important': 2, 'minor': 0, 'unneeded': 1},
                       failing_test=[{'task': 1, 'result': 'passed'}, {'task': 2, 'result': 'failed'}]),
            run_record(advisor=True, tasks=3, fix_rounds=2, stops=1,
                       final_findings={'critical': 0, 'important': 1, 'minor': 4, 'unneeded': 0},
                       failing_test=[{'task': 1, 'result': 'passed'}, {'task': 2, 'result': 'couldnt_run'},
                                     {'task': 3, 'result': 'passed'}]),
            run_record(advisor=False, tasks=1, fix_rounds=0, stops=2,
                       final_findings={'critical': 0, 'important': 0, 'minor': 1, 'unneeded': 3},
                       failing_test=[{'task': 1, 'result': 'exempt'}, {'task': 2, 'result': 'no_tests'}]),
        ])
        groups = section(self.run_report(), 'Runs')
        on = [line for line in groups if 'advisor=on' in line]
        off = [line for line in groups if 'advisor=off' in line]
        self.assertEqual(len(on), 1, groups)
        self.assertEqual(len(off), 1, groups)
        self.assertIn('runs=2 tasks=5 critical=1 important=3 minor=4 unneeded=1 fix_rounds=3 stops=1 '
                      'passed=3 failed=1 no_tests=0 couldnt_run=1 exempt=0', on[0])
        self.assertIn('runs=1 tasks=1 critical=0 important=0 minor=1 unneeded=3 fix_rounds=0 stops=2 '
                      'passed=0 failed=0 no_tests=1 couldnt_run=0 exempt=1', off[0])

    def test_malformed_lines_are_skipped_and_counted(self):
        # truncated lines in a transcript and in the log: rc 0, 'skipped=2'
        good = json.dumps(asst('m1', iterations=[executor(), ADVISOR]))
        self.session([good[:40], good])
        self.records([json.dumps(run_record())[:30], run_record()])
        out = self.run_report()
        self.assertIn('skipped=2', out)
        self.assertIn('calls=1', section(out, 'Advisor calls:')[0])
        self.assertIn('runs=1', [line for line in section(out, 'Runs') if 'advisor=on' in line][0])

    def test_later_fix_commits_on_the_same_files_within_14_days(self):
        # real temp repo: a fix commit on a run's file at day 3 is listed; one on another file or at day 20 is not
        repo, change = self.repo()
        change('other file.txt', 'base other', '2026-09-30T10:00:00Z')
        base = change('run file.txt', 'base', '2026-09-30T11:00:00Z')
        head = change('run file.txt', 'feat: the run', '2026-10-01T10:00:00Z')
        change('run file.txt', 'fix: day three bug', '2026-10-04T12:00:00Z')
        change('run file.txt', 'FIX: shouted day five', '2026-10-06T12:00:00Z')
        change('run file.txt', 'feat: not a fix', '2026-10-07T12:00:00Z')
        change('run file.txt', 'chore: fix later in subject', '2026-10-07T13:00:00Z')
        change('other file.txt', 'fix: another file', '2026-10-04T13:00:00Z')
        change('run file.txt', 'fix: day twenty', '2026-10-21T12:00:00Z')
        self.records([run_record(date='2026-10-01T12:00:00Z', project=repo, branch='feature', base=base, head=head)])
        fixes = '\n'.join(section(self.run_report(), 'Later fix commits'))
        self.assertIn('fix: day three bug', fixes)
        self.assertIn('FIX: shouted day five', fixes)
        self.assertIn(repo, fixes)
        for absent in ('not a fix', 'fix later in subject', 'another file', 'day twenty', 'feat: the run'):
            self.assertNotIn(absent, fixes)

    def test_hook_decisions_counted_by_reason(self):
        # attachment hook_success stdout with ask or deny from each guard, grouped by hook and reason
        commit_guard = '/usr/bin/python3 -I "$HOME/.claude/hooks/guard-main-commit.py"'
        dispatch_guard = '/usr/bin/python3 -I "$HOME/.claude/hooks/guard-agent-dispatch.py"'
        rewrite = json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                                     'permissionDecisionReason': 'auto-rewrite',
                                                     'updatedInput': {'command': 'git status --short'}}})
        self.session([hook_row(commit_guard, decision('ask', 'Commit on main')),
                      hook_row(commit_guard, decision('ask', 'Commit on main')),
                      hook_row(commit_guard, decision('ask', 'Branch unknown')),
                      hook_row('other-hook run', rewrite),
                      hook_row('other-hook run', decision('allow', 'auto-rewrite')),
                      hook_row(commit_guard, 'not json')])
        self.subagent('implementer', [hook_row(dispatch_guard, decision('deny', 'No model given'))])
        hooks = section(self.run_report(), 'Hook decisions:')
        body = [line.strip() for line in hooks[1:] if line.strip()]
        self.assertEqual(sorted(body), ['guard-agent-dispatch.py deny x1: No model given',
                                        'guard-main-commit.py ask x1: Branch unknown',
                                        'guard-main-commit.py ask x2: Commit on main'])

    def test_questions_per_1000_main_session_calls(self):
        # typed messages, AskUserQuestion and wrap-up with ask, as rates
        self.session([
            user('please build it'),
            user([{'type': 'text', 'text': 'and test it'}]),
            user('<system-reminder>meta</system-reminder>', isMeta=True),
            user([{'type': 'tool_result', 'tool_use_id': 't1', 'content': 'out'}]),
            asst('m1', content=[tool_use('t1', 'Bash', {'command': 'ls'})]),
            asst('m1', content=[tool_use('t1', 'Bash', {'command': 'ls'})]),  # same block on a repeated row
            asst('m2', content=[tool_use('t2', 'AskUserQuestion', {'questions': []})]),
            asst('m3', content=[tool_use('t3', 'mcp__ccd_turn__wrap_up', {'recap': 'r', 'ask': 'Commit?'})]),
            asst('m4', content=[tool_use('t4', 'mcp__ccd_turn__wrap_up', {'recap': 'r', 'ask': ''})]),
        ])
        self.subagent('implementer', [user('subagent prompt'),
                                      asst('s1', content=[tool_use('s1t', 'AskUserQuestion', {})])])
        line = section(self.run_report(), 'Questions:')[0]
        self.assertIn('main_calls=4 typed=2 (500.0 per 1000) ask_user_question=1 (250.0 per 1000) '
                      'wrap_up_ask=1 (250.0 per 1000)', line)

    def test_typed_messages_use_origin_when_the_transcript_has_it(self):
        # newer transcripts mark typed rows origin.kind human; task notifications and injected rows are not typed
        human = {'kind': 'human'}
        self.session([
            user('please build it', origin=human),
            user('<task-notification><task-id>b1</task-id></task-notification>', origin={'kind': 'task-notification'}),
            user('<system-reminder>Linked sessions now</system-reminder>'),
            user('This session is being continued', isCompactSummary=True),
            asst('m1', content=[tool_use('t1', 'Bash', {'command': 'ls'})]),
        ], sid='new')
        # an older transcript without origin falls back to content type, still without compaction summaries
        self.session([user('older typed'), user('This session is being continued', isCompactSummary=True)], sid='old')
        self.assertIn('main_calls=1 typed=2 ', section(self.run_report(), 'Questions:')[0])

    def test_the_ended_trials_leave_the_brief_and_the_advisor_trial_stays_in_the_json(self):
        # 5 full runs with advisor true and 11 paired plans: --brief counts neither; --json keeps the advisor count
        self.records([run_record() for _ in range(5)] +
                     [run_record(path='small'), run_record(advisor=False)] +
                     [dict(plan_record(branch=f'b{i}'), schema=9, plan_pair=PAIR) for i in range(11)])
        brief = self.run_report('--brief', '--now', '2026-12-21T00:00:00Z')
        self.assertNotIn('Trial', brief)
        self.assertNotIn('CHECKPOINT', brief)
        self.assertEqual(self.json()['totals']['advisor']['trial'], 'runs 5')

    def test_since_drops_older_rows_and_runs(self):
        self.session([asst('m_old', iterations=[executor(), ADVISOR], ts='2026-10-01T10:00:00.000Z'),
                      asst('m_new', iterations=[executor(), ADVISOR], ts='2026-11-03T10:00:00.000Z')])
        self.records([run_record(date='2026-10-01T12:00:00Z'), run_record(date='2026-11-03T12:00:00Z')])
        out = self.run_report('--since', '2026-11-01')
        self.assertIn('calls=1', section(out, 'Advisor calls:')[0])
        self.assertIn('runs=1', [line for line in section(out, 'Runs') if 'advisor=on' in line][0])

    def test_now_drops_later_records_and_rows(self):
        self.session([user('typed early', ts='2026-11-05T10:00:00.000Z'),
                      user('typed late', ts='2026-11-08T10:00:00.000Z')])
        self.records([run_record(date='2026-11-08T09:00:00Z', branch='later')])
        out = self.run_report()  # NOW is 2026-11-07T12:00Z
        self.assertNotIn('later', out)
        self.assertIn('typed=1 ', out)

    def test_schema_lists_every_run_record_field(self):
        schema = json.loads(self.run_report('--schema'))
        self.assertLessEqual(set(run_record()), set(schema))
        self.assertEqual(sorted(set(schema) - set(run_record())),
                         ['archive', 'categories', 'category_list', 'goal', 'headline', 'kit_check_runs', 'kit_checks',
                          'kit_search', 'kits', 'offers', 'plan', 'plan_pair', 'schema', 'spec', 'started', 'steps', 'waves'])

    def test_schema_prints_with_stdin_closed(self):
        p = subprocess.run(['sh', '-c', '"$@" <&-', 'sh', *self.report_args('--schema')], capture_output=True,
                           text=True, encoding='utf-8', env=CLEAN_ENV, timeout=60)
        self.assertEqual((p.returncode, p.stderr), (0, ''))
        self.assertIn('plan_pair', json.loads(p.stdout))

    def test_schema_lists_the_schema_2_fields_and_outcomes(self):
        schema = json.loads(self.run_report('--schema'))
        for key in ('schema', 'started', 'plan', 'archive', 'steps'):
            self.assertIn(key, schema)
        for outcome in ('fixed', 'applied', 'declined', 'deferred', 'ruled', 'open', 'to_owner', 'not_built'):
            self.assertIn(f'"{outcome}"', schema['steps'])
        self.assertIn('(schema 9)', schema['plan_pair'])
        # ADDS_UP tallies a final review's findings by severity against its counts, "unneeded" included.
        self.assertIn('"severity": "critical"|"important"|"minor", or "unneeded" for', schema['steps'])
        self.assertIn('"plan"', schema['path'])
        # The stages are parked, so no other field asks a session for one.
        self.assertEqual([k for k, v in schema.items() if re.search(r'\bstage\b', str(v))], ['stage'])
        # verdicts_dont_add_up compares every finding's verdicts with the fix-check steps' counts.
        self.assertIn("all findings' verdicts add up to the fix-check steps' counts", schema['steps'])

    def test_schema_1_and_2_records_and_a_plan_record_are_all_read(self):
        step = {'step': 'final_review', 'agent': 'final-reviewer', 'model': 'fable', 'effort': 'high',
                'counts': {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0},
                'findings': [{'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'fixed'}]}
        plan = plan_record(started='2026-11-05T09:00:00+01:00')
        self.records([run_record(branch='old'), run_record(branch='new', schema=2, steps=[step]), plan])
        out = self.run_report()
        self.assertEqual(len([l for l in out.splitlines() if l.startswith('    2026-11-05')]), 3)
        self.assertIn('path=plan', out)
        self.assertIn('Advisor trial: runs 2\n', out)  # the two Full runs count, the plan record doesn't

    def test_malformed_steps_are_dropped_not_fatal(self):
        steps = ['not a dict', {'step': 'nope'}, {'step': 'task_review', 'task': 1, 'round': 0,
                 'counts': {'critical': '1'}, 'findings': 'not a list'}]
        self.records([run_record(schema=2, steps=steps)])
        self.assertIn('path=full', self.run_report())

    def test_schema_4_steps_carry_the_agent_id(self):
        out = self.run_report('--schema')
        schema = json.loads(out)
        self.assertEqual(schema['schema'], 'int, record format: 12; a record without it is 1')
        self.assertIn('"agent_id"', schema['steps'])
        self.assertIn('every kind but simplify', schema['steps'])

    def test_json_exports_a_records_headline_spec_and_goal(self):
        spec = {'project': '/p', 'path': 'docs/superpowers/specs/s.md'}
        self.records([run_record(schema=8, headline='Runs get titles', spec=spec, goal='ui-slice'),
                      run_record(branch='old')])
        new, old = self.json()['runs']  # same date: log order
        self.assertEqual((new['headline'], new['spec'], new['goal']), ('Runs get titles', spec, 'ui-slice'))
        self.assertEqual((old['headline'], old['spec'], old['goal']), (None, None, None))

    def test_json_takes_a_backfilled_headline_spec_and_goal(self):
        spec = {'project': '/p', 'path': 'docs/superpowers/specs/s.md'}
        self.records([run_record(branch='old')])
        self.backfill([fill('old', headline='Runs get titles', spec=spec, goal='ui-slice'),
                       fill('gone', headline='No such record', goal='x')])
        run, = self.json()['runs']
        self.assertEqual((run['headline'], run['spec'], run['goal']), ('Runs get titles', spec, 'ui-slice'))
        self.assertNotIn('goal', run['record'])
        self.assertNotIn('headline', run['record'])

    def test_a_records_own_fact_wins_over_the_backfill(self):
        self.records([run_record(schema=7, branch='own', headline='Own', goal=None)])
        self.backfill([fill('own', headline='Backfilled', goal='other', spec={'project': '/p', 'path': 's.md'})])
        run, = self.json()['runs']
        self.assertEqual((run['headline'], run['goal'], run['spec']), ('Own', None, {'project': '/p', 'path': 's.md'}))

    def test_a_later_backfill_line_replaces_an_earlier_one(self):
        self.records([run_record(branch='old')])
        self.backfill([fill('old', headline='First', goal='first'), fill('old', goal='second')])
        run, = self.json()['runs']
        self.assertEqual((run['headline'], run['goal']), (None, 'second'))  # whole line, not per fact

    def test_a_malformed_backfill_line_is_skipped(self):
        self.records([run_record(branch='old')])
        self.backfill([fill(5, goal='bad'), 'not json',
                       fill('old', goal='good')])
        self.assertEqual(self.json()['runs'][0]['goal'], 'good')
        self.assertIn('Malformed lines: skipped=2', self.run_report())

    def test_a_record_with_a_malformed_triple_is_not_backfilled(self):
        self.records([run_record(branch=[])])
        self.backfill([fill('old', goal='g')])
        self.assertIsNone(self.json()['runs'][0]['goal'])

    def test_a_malformed_backfilled_fact_reads_as_absent(self):
        self.records([run_record(branch='old')])
        self.backfill([fill('old', headline='  ', spec={'project': '/p'}, goal='None')])
        run, = self.json()['runs']
        self.assertEqual((run['headline'], run['spec'], run['goal']), (None, None, None))

    def test_goals_lists_a_backfilled_goal(self):
        self.records([run_record(branch='old')])
        self.backfill([fill('old', goal='ui-slice')])
        self.assertIn('ui-slice\t', self.run_report('--goals'))

    def test_a_schema_8_record_is_not_backfilled(self):
        self.records([run_record(schema=8, branch='f', path='small')])  # leaves out headline and goal
        self.backfill([fill('f', headline='h', goal='g')])
        run, = self.json()['runs']
        self.assertEqual((run['headline'], run['goal']), (None, None))

    def test_a_records_malformed_facts_read_as_absent(self):
        self.records([run_record(schema=8, headline='', spec={'project': '/p'}, goal='None'),
                      run_record(schema=8, headline=5, spec='docs/s.md', goal=['x']),
                      run_record(schema=8, headline='  ', spec={'project': '/p', 'path': ''}, goal='  ')])
        for run in self.json()['runs']:
            self.assertEqual((run['headline'], run['spec'], run['goal']), (None, None, None))

    def test_health_warns_on_a_schema_8_record_missing_its_facts(self):
        full = run_record(schema=8, branch='f')  # no headline, goal or spec
        small = run_record(schema=8, branch='s', path='small', headline='h', goal=None)  # complete: goal stated null
        old = run_record(schema=7, branch='o')
        self.records([full, small, old])
        warns = [w for w in self.json()['totals']['health']['warnings'] if w['kind'] == 'record_fact_missing']
        self.assertEqual([w['run'] for w in warns], [{'date': '2026-11-05T12:00:00Z', 'project': '/p', 'branch': 'f'}])
        self.assertIn('headline, spec, goal', warns[0]['text'])

    def test_health_warns_on_a_record_goal_that_is_not_one_slug(self):
        self.records([run_record(schema=8, branch=b, path='small', headline='h', goal=g)
                      for b, g in (('bad', 'UI slice'), ('ok', '`ui-slice`.'), ('none', 'none (stated)'), ('null', None),
                                   ('list', ['x']), ('number', 7))]
                     + [run_record(schema=7, branch='old', goal='UI slice')])
        warns = [w for w in self.json()['totals']['health']['warnings'] if w['kind'] == 'goal_not_slug']
        self.assertEqual([w['run']['branch'] for w in warns], ['bad', 'list', 'number'])
        self.assertIn("'UI slice'", warns[0]['text'])

    def test_a_step_agent_id_is_read_as_a_string_or_null(self):
        steps = [{'step': 'final_review', 'agent_id': 'abc123', 'counts': {}, 'findings': []},
                 {'step': 'task_review', 'agent_id': 7, 'counts': {}, 'findings': []},
                 {'step': 'simplify', 'counts': {}, 'findings': []}]
        self.records([run_record(schema=4, steps=steps)])
        self.assertEqual([s['agent_id'] for s in self.json()['runs'][0]['steps']], ['abc123', None, None])

    def test_schema_5_labels_are_cleaned_and_reach_json(self):
        steps = [
            {'step': 'plan_review', 'counts': {'findings': 3}, 'strengths': [
                {'category': 'scope', 'summary': 's'}, 'x', {'category': ['scope'], 'summary': 3}],
             'findings': [{'id': 'F1', 'category': 'code_facts', 'validity': 'valid'},
                          {'id': 'F2', 'category': 'correctness', 'validity': 'maybe'},
                          {'id': 'F3', 'category': {'a': 1}, 'validity': ['valid']}]},
            {'step': 'task_review', 'task': 1, 'round': 0, 'counts': {}, 'strengths': 'not a list',
             'findings': [{'id': 'F4', 'category': 'nope', 'validity': 'invalid'}]},
            {'step': 'simplify', 'counts': {}, 'strengths': [{'category': 'reuse', 'summary': 's'}],
             'findings': [{'id': 'F5', 'category': 'reuse', 'validity': 'unclear'}]},
            {'step': 'fix_check', 'task': 1, 'round': 1, 'counts': {},
             'findings': [{'id': 'F6', 'category': 'tests', 'validity': 'valid'}]}]
        self.records([run_record(schema=5, categories=1, steps=steps),
                      run_record(branch='old', schema=4, steps=[{'step': 'task_review', 'findings': [{'id': 'F1'}]}]),
                      run_record(branch='odd', schema=5, categories=True, steps=[])])
        runs = {r['record']['branch']: r for r in self.json()['runs']}
        new = runs['b']
        self.assertEqual(new['categories'], 1)
        self.assertEqual([[(f['category'], f['validity']) for f in s['findings']] for s in new['steps']],
                         [[('code_facts', 'valid'), (None, None), (None, None)], [(None, 'invalid')],
                          [('reuse', 'unclear')], [(None, 'valid')]])
        self.assertEqual([s['strengths'] for s in new['steps']],
                         [[{'category': 'scope', 'summary': 's'}, {'category': None, 'summary': None}], None, None, None])
        old = runs['old']['steps'][0]
        self.assertEqual((old['strengths'], old['findings'][0]['category'], old['findings'][0]['validity']),
                         (None, None, None))
        self.assertIsNone(runs['old']['categories'])
        self.assertIsNone(runs['odd']['categories'])

    def test_json_carries_the_category_list(self):
        cats = self.json()['categories']
        self.assertEqual((cats['version'], sorted(cats['validity'])), (2, ['invalid', 'unclear', 'valid']))
        self.assertTrue(cats['rule'].startswith('Name the problem, not its fix'))
        self.assertEqual([(a['area'], a['steps']) for a in cats['areas']],
                         [('plan', ['plan_simplify', 'plan_review']), ('implementation', ['task_review', 'final_review']),
                          ('cleanup', ['simplify']), ('kit', ['kit_review'])])
        plan, implementation, cleanup, kit = (a['list'] for a in cats['areas'])
        self.assertEqual(kit, [{'id': 'kit', 'label': 'Kit finding', 'means': "A finding from a kit's own review; its "
                                "`label` is the kit's own name for the rule it breaks."}])
        self.assertEqual([c['id'] for c in plan],
                         ['scope', 'task_split', 'spec_gap', 'risk_missed', 'test_plan', 'code_facts'])
        self.assertEqual([c['id'] for c in implementation],
                         ['correctness', 'error_handling', 'data_safety', 'security_privacy', 'reuse', 'conventions',
                          'simplicity', 'tests', 'naming', 'performance', 'docs'])
        self.assertEqual(cleanup, implementation)
        self.assertTrue(all(sorted(c) == ['id', 'label', 'means'] for c in plan + implementation))

    def test_schema_5_documents_the_labels_and_prints_the_list(self):
        schema = json.loads(self.run_report('--schema'))
        for name in ('"category"', '"validity"', '"strengths"'):
            self.assertIn(name, schema['steps'])
        self.assertEqual(schema['category_list'], self.json()['categories'])

    def test_schema_lists_simplify_ran_and_fix_growth(self):
        schema = json.loads(self.run_report('--schema'))
        for name in ('"ran"', '"agents"', '"inline"', '"no"'):
            self.assertIn(name, schema['simplify'])
        for name in ('task_added', 'task_removed', 'fix_added', 'fix_removed', 'unplanned_files'):
            self.assertIn(name, schema['fix_growth'])

    def test_schema_defines_final_findings_fix_growth_and_session_fixes(self):
        schema = json.loads(self.run_report('--schema'))
        self.assertIn("the count line of the record's last final_review step", schema['final_findings'])
        self.assertIn("whose subject starts 'fix: address review findings'", schema['fix_growth'])
        self.assertIn('a fix the session makes itself is no step', schema['steps'])

    def test_run_line_shows_simplify_mode_and_fix_growth(self):
        growth = {'task_added': 40, 'task_removed': 5, 'fix_added': 120, 'fix_removed': 10, 'unplanned_files': []}
        self.records([run_record(branch='feature/grow', simplify={'ran': 'inline', 'applied': 1, 'skipped': 0},
                                 fix_growth=growth)])
        line = [line for line in section(self.run_report(), 'Runs') if 'feature/grow' in line][0]
        self.assertIn('simplify inline', line)
        self.assertIn('fix +120/task +40', line)

    def test_brief_warns_when_simplify_did_not_run(self):
        # one consultation with no note, so the notes line would otherwise be there
        self.session([startup_row(), asst('m1', iterations=[executor(), ADVISOR])])
        self.records([run_record(branch='feature/skipped', simplify=RAN_NO),
                      run_record(branch='feature/last-week', date='2026-10-30T12:00:00Z',
                                 simplify=RAN_NO)])
        brief = self.run_report('--brief').splitlines()
        self.assertLessEqual(len(brief), 2)
        # the one more is this run's own "no session transcript found"; last week's run is not counted
        self.assertEqual(brief[1], 'WARN: simplify did not run on feature/skipped (2026-11-05) (+1 more, run --health)')
        self.assertEqual(self.kinds('--since', '2026-11-02'), ['simplify_not_run', 'no_transcript'])
        self.assertNotIn('Consultations with no note', '\n'.join(brief))
        self.assertIn('missing=1', section(self.run_report(), 'Advisor notes:')[0])

    def test_brief_counts_further_warnings(self):
        no = RAN_NO
        self.records([run_record(branch='one', simplify=no), run_record(branch='two', simplify=no),
                      run_record(branch='three', simplify=no)])
        brief = self.run_report('--brief').splitlines()
        self.assertEqual(len(brief), 2)
        # the 2 other simplify warnings, then the 3 runs' "no session transcript found"
        self.assertEqual(brief[1], 'WARN: simplify did not run on one (2026-11-05) (+5 more, run --health)')

    def test_brief_notes_commits_since_the_last_export(self):
        repo, change = self.repo()
        exported = change('a.txt', 'one')
        change('a.txt', 'two')
        head = change('a.txt', 'three')
        subprocess.run(['git', '-C', repo, 'update-ref', 'refs/remotes/origin/main', head], check=True, env=CLEAN_ENV)
        stamp = self.stamp(json.dumps({'repo': repo, 'sha': exported, 'date': '2026-11-08T17:44:28Z'}))
        brief = self.run_report('--brief', '--export-stamp', stamp).splitlines()
        self.assertEqual(len(brief), 2)
        self.assertTrue(brief[1].endswith(
            '; Template: 2 commits on main since the last export (2026-11-08T17:44:28Z), run /workflow-export'),
            brief[1])

    def test_brief_is_silent_without_a_usable_stamp(self):
        repo, change = self.repo()
        head = change('a.txt', 'one')
        subprocess.run(['git', '-C', repo, 'update-ref', 'refs/remotes/origin/main', head], check=True, env=CLEAN_ENV)
        date = '2026-11-08T17:44:28Z'
        cases = {
            'no stamp file': None,
            'not JSON': '{not json',
            'missing repo': json.dumps({'repo': os.path.join(self.root, 'gone'), 'sha': head, 'date': date}),
            'unknown sha': json.dumps({'repo': repo, 'sha': '0' * 40, 'date': date}),
            'template current': json.dumps({'repo': repo, 'sha': head, 'date': date}),
        }
        for name, text in cases.items():
            with self.subTest(name):
                path = os.path.join(self.root, 'missing.json') if text is None else self.stamp(text)
                brief = self.run_report('--brief', '--export-stamp', path).splitlines()
                self.assertEqual(len(brief), 2)
                self.assertNotIn('Template:', brief[1])

    def test_old_records_are_unknown_not_flagged(self):
        old = run_record(branch='feature/old', simplify={'applied': 0, 'skipped': 0})
        del old['fix_growth']
        self.records([old])
        # its only warning is the missing transcript, not "simplify did not run"
        self.assertEqual(self.run_report('--brief').splitlines()[1],
                         'WARN: feature/old (2026-11-05): no session transcript found')
        out = self.run_report()
        self.assertNotIn('WARN', out)
        line = [line for line in section(out, 'Runs') if 'feature/old' in line][0]
        self.assertIn('simplify unknown', line)
        self.assertNotIn('fix +', line)

    def test_json_has_its_version_and_top_level_keys(self):
        data = self.json()
        self.assertEqual(data['version'], 1)
        self.assertEqual(sorted(data), ['accounts', 'categories', 'change_summaries', 'changes', 'generated', 'now',
                                        'runs', 'sessions', 'since', 'skills_check', 'stage_table', 'totals', 'version'])
        self.assertEqual(sorted(data['totals']),
                         ['advisor', 'context', 'context_caps', 'health', 'models', 'offers', 'run_time', 'scoreboard', 'skills',
                          'usage', 'weeks'])
        self.assertEqual(data['now'], '2026-11-07T12:00:00+00:00')
        self.assertIsNone(data['since'])

    def test_json_exports_the_stage_table_once(self):
        data = self.json()
        self.assertEqual(data['stage_table'],
                         {path: row['recommended'] for path, row in data['totals']['models']['main'].items()})

    def test_json_exports_the_dated_workflow_changes(self):
        changes = self.json()['changes']
        self.assertEqual([sorted(row) for row in changes], [['date', 'ref', 'title']] * len(changes))
        dates = [datetime.date.fromisoformat(row['date']).isoformat() for row in changes]
        self.assertEqual(dates, sorted(dates))
        # the pair measure's start is a change, on its day
        self.assertIn({'date': PAIRS_FROM, 'title': 'Final review pairs', 'ref': 'claude-workflow#29'}, changes)
        # so is the context cap hook's
        self.assertIn({'date': CAP_OFFER_FROM, 'title': 'Context cap hook and the no-offer warning',
                       'ref': 'claude-workflow#34'}, changes)
        # and the plan pairs measure's
        self.assertIn({'date': '2026-11-22', 'title': 'Plan pairs: plan writing at medium and xhigh on the same spec',
                       'ref': 'claude-workflow#62'}, changes)
        # and the Fable context cap's
        self.assertEqual(REPORTER.FABLE_CAP_FROM, FABLE_CAP_FROM)
        self.assertIn({'date': FABLE_CAP_FROM, 'title': 'Context cap at 500K on Fable', 'ref': 'claude-workflow#80'},
                      changes)
        # and the seats named without a version
        self.assertIn({'date': '2026-12-22', 'title': 'Opus and Sonnet seats named without a version',
                       'ref': 'claude-workflow#101'}, changes)
        # and the recorded summaries'
        self.assertIn({'date': SUMMARIES_FROM, 'title': 'Every run and change gets a recorded summary',
                       'ref': 'claude-workflow#110'}, changes)

    def test_html_page_is_self_contained_and_escaped(self):
        step = {'step': 'final_review', 'counts': {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0},
                'findings': [{'id': 'F1', 'severity': 'important', 'summary': '<b>x</b> & "y"', 'outcome': 'declined',
                              'reason': 'r'}]}
        self.records([run_record(branch='old'), run_record(branch='a&b', schema=2, steps=[step])])
        page = os.path.join(self.root, 'page.html')
        self.assertIn('Wrote ' + page, self.run_report('--html', page))
        with open(page, encoding='utf-8') as f:
            html = f.read()
        self.assertTrue(html.startswith('<!DOCTYPE html>'))
        self.assertIn('<title>Workflow dashboard</title>', html)
        self.assertNotIn('<script', html)
        self.assertIsNone(re.search(r'\b(src|href)\s*=', html))
        self.assertIn('&lt;b&gt;x&lt;/b&gt; &amp; &quot;y&quot;', html)
        self.assertIn('a&amp;b', html)
        self.assertIn('before steps', html)
        self.assertNotIn('<th>strength</th>', html)
        self.assertEqual(html.count('<details class="run"'), 2)
        titles = ('Rules and steps', 'Whole workflow', 'Skills', 'Models', 'Advisor', 'Runs', 'Health')
        positions = [html.index(f'<h2>{title}</h2>') for title in titles]
        self.assertEqual(positions, sorted(positions))

    def test_run_time_compares_full_runs_with_and_without_waves(self):
        wave = [{'wave': 'A', 'tasks': [1, 2], 'conflicts': 0}]
        self.records([run_record(schema=2, started='2026-11-05T10:00:00Z', waves=wave, steps=[]),
                      run_record(schema=2, started='2026-11-05T11:00:00Z', steps=[]),
                      run_record(schema=2, started='2026-11-05T11:30:00Z', steps=[]),
                      run_record(schema=2, steps=[]),
                      run_record(schema=2, started='2026-11-05T08:00:00Z', path='small', steps=[])])
        self.assertEqual(self.json()['totals']['run_time'],
                         {'with_waves': {'runs': 1, 'timed': 1, 'median_minutes': 120.0},
                          'without_waves': {'runs': 3, 'timed': 2, 'median_minutes': 45.0}})
        html = self.html()
        self.assertIn('<tr><td>with waves</td><td>1</td><td>1</td><td>120</td></tr>', html)
        self.assertIn('<tr><td>without waves</td><td>3</td><td>2</td><td>45</td></tr>', html)

    def test_a_run_across_the_weekly_reset_has_unknown_points(self):
        self.records([run_record(),
                      run_record(fable_start=90, fable_end=5, all_start=80, all_end=6),
                      run_record(started='2026-11-01T06:00:00Z', date='2026-11-01T09:00:00Z',
                                 fable_start=30, fable_end=35, all_start=30, all_end=35)])
        data = self.json()
        self.assertEqual([(run['fable_points'], run['all_points']) for run in data['runs']],
                         [(None, None), (10, 10), (None, None)])
        weeks = data['totals']['weeks']
        self.assertEqual([(w['week'], w['fable_points'], w['all_points']) for w in weeks],
                         [('2026-11-01', 10, 10)])
        self.assertIn('Points: Fable 10, all models 10.', self.html())

    def test_html_defaults_to_the_home_dashboard_path(self):
        os.makedirs(os.path.join(self.root, '.claude'))
        with mock.patch.dict(os.environ, HOME=self.root, USERPROFILE=self.root):
            page = os.path.expanduser('~/.claude/workflow-dashboard.html')  # the reporter's --html default
        self.assertEqual(self.run_report('--html', env=dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root)),
                         f'Wrote {page}\n')
        with open(page, encoding='utf-8') as f:
            self.assertTrue(f.read().startswith('<!DOCTYPE html>'))

    def test_html_shows_a_schema_1_runs_cleaned_totals(self):
        # A count given as a string reads as 0, on the run as on the scoreboard.
        self.records([run_record(final_findings={'critical': '2', 'important': 1},
                                 simplify={'ran': 'agents', 'applied': '3', 'skipped': 1})])
        run = self.json()['runs'][0]
        self.assertEqual(run['final_findings'], {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0})
        self.assertEqual(run['simplify'], {'ran': 'agents', 'applied': 0, 'skipped': 1})
        html = self.html()
        self.assertIn('<td>critical=0 important=1 minor=0 unneeded=0</td>', html)
        self.assertIn('<td>ran=agents applied=0 skipped=1</td>', html)
        self.assertNotIn('critical=2', html)
        self.assertNotIn('applied=3', html)

    def test_html_shows_categories_validity_and_strengths(self):
        step = {'step': 'task_review', 'wave': 'A', 'round': 0, 'counts': {'critical': 0, 'important': 0, 'minor': 1},
                'findings': [{'id': 'F1', 'severity': 'minor', 'summary': 's', 'outcome': 'deferred',
                              'category': 'correctness', 'validity': 'valid'}],
                'strengths': [{'category': 'tests', 'summary': '<i>pinned</i>'}]}
        self.records([run_record(schema=5, categories=1, steps=[step])])
        html = self.html()
        self.assertIn('<th>category</th><th>summary</th><th>outcome</th><th>validity</th><th>reason</th>', html)
        self.assertIn('<td>correctness</td><td>s</td><td>deferred</td><td>valid</td>', html)
        self.assertIn('<tr><td>task review</td><td>wave A</td><td>tests</td><td>&lt;i&gt;pinned&lt;/i&gt;</td></tr>', html)

    def test_missing_inputs_give_an_empty_report(self):
        shutil.rmtree(self.projects)
        out = self.run_report()
        self.assertIn('calls=0', section(out, 'Advisor calls:')[0])
        self.assertIn('notes=0 changed=0 missing=0', out)
        self.assertIn('skipped=0', out)
        self.assertIn('main_calls=0', out)
        brief = self.run_report('--brief').splitlines()
        self.assertEqual(len(brief), 2)
        self.assertIn('0%', brief[0])
        self.assertNotIn('STOP', brief[0])
        self.assertIn('Consultations with no note: 0', brief[1])

    def test_simplify_spend_is_unknown_not_zero(self):
        # simplify's agents are no step kind, so no dispatch feeds its row
        self.records([run_record()])
        board = self.json()['totals']['scoreboard']
        self.assertEqual(board['simplify']['ran'], 1)
        self.assertIsNone(board['simplify']['tokens'])
        self.assertIsNone(board['simplify']['cost'])
        row = re.search(r'<tr><td>simplify</td><td>1</td>.*?</tr>', self.html()).group(0)
        self.assertTrue(row.endswith('<td>–</td><td>–</td></tr>'), row)

    def test_json_into_a_reader_that_stops_early_exits_cleanly(self):
        self.records([run_record(branch=f'b{i}') for i in range(400)])
        p = subprocess.Popen(self.report_args('--json'), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=CLEAN_ENV)
        self.assertEqual(len(p.stdout.read(300)), 300)
        p.stdout.close()
        stderr = p.stderr.read()
        p.stderr.close()
        self.assertEqual(p.wait(timeout=60), 0, stderr)
        self.assertEqual(stderr, b'')

    def test_a_session_has_its_transcripts_start_end_and_project(self):
        self.session([user('hi', ts='2026-11-05T10:00:00.000Z', cwd=None),
                      user('hi', ts='2026-11-05T10:00:01.000Z', cwd='/home/dev/demo'),
                      dict(asst('m1', ts='2026-11-05T10:01:00.000Z'), cwd='/home/dev/demo/.claude/worktrees/w1'),
                      {'type': 'queue-operation', 'timestamp': '2026-10-30T09:00:00.000Z'},  # out of order, before --since
                      dict(user('later', ts='2026-11-08T09:00:00.000Z'), cwd='/home/dev/other')])  # after --now
        self.session([asst('m2', ts=None)], sid='sess-2')
        facts = {os.path.basename(s['file']): {k: s[k] for k in ('start', 'end', 'project')}
                 for s in self.json('--since', '2026-11-01')['sessions']}
        self.assertEqual(facts, {'sess-1.jsonl': {'start': '2026-10-30T09:00:00.000Z', 'end': '2026-11-08T09:00:00.000Z',
                                                  'project': '/home/dev/demo'},
                                 'sess-2.jsonl': {'start': None, 'end': None, 'project': None}})

    def test_a_sessions_slash_commands_are_kept_by_name_and_time_only(self):
        human = {'origin': {'kind': 'human'}}
        at = lambda m: f'2026-11-05T10:{m:02d}:00.000Z'
        self.session([
            user('<command-name>/model</command-name>\n<command-message>model</command-message>\n'
                 '<command-args>secret-arg-text</command-args>', ts=at(0)),  # a built-in: no origin
            user('<command-message>demo-skill</command-message>\n<command-name>/demo-skill</command-name>', ts=at(2),
                 **human),
            user([{'type': 'text', 'text': '<command-name>/listed</command-name>'}], ts=at(3), **human),
            user('please run <command-name>/quoted</command-name>', ts=at(4), **human),
            user('<command-name>/meta</command-name>', ts=at(5), isMeta=True),
            user('<command-name>/summary</command-name>', ts=at(6), isCompactSummary=True),
            user('<command-name>/injected</command-name>', ts=at(7), origin={'kind': 'task-notification'}),
            user('<command-name>noslash</command-name>', ts=at(8), **human),
            asst('m1', content=[{'type': 'text', 'text': '<command-name>/echoed</command-name>'}], ts=at(10)),
            {'type': 'api-request-blob', 'timestamp': at(11),
             'message': {'role': 'user', 'content': '<command-name>/blob</command-name>'}},
            user('<command-name>/late</command-name>', ts='2026-11-08T09:00:00.000Z', **human),  # after --now
        ])
        out = self.run_report('--json')
        self.assertEqual(json.loads(out)['sessions'][0]['commands'],
                         [{'name': 'model', 'time': at(0)}, {'name': 'demo-skill', 'time': at(2)},
                          {'name': 'listed', 'time': at(3)}])
        self.assertNotIn('secret-arg-text', out)
        for path in glob.glob(os.path.join(self.root, 'cache', '**', '*.json'), recursive=True):
            with open(path) as f:
                self.assertNotIn('secret-arg-text', f.read())

    def test_a_cache_written_before_session_facts_is_read_again(self):
        self.session([dict(asst('m1'), cwd='/home/dev/demo')])
        self.json()
        for entry in glob.glob(os.path.join(self.root, 'cache', 'transcripts', '*-usage.json')):
            with open(entry) as f:
                stored = json.load(f)
            stored['version'] = 1  # CR6's, before these facts
            for name in ('first', 'cwd'):
                stored['value'].pop(name)
            with open(entry, 'w') as f:
                json.dump(stored, f)
        self.assertEqual(self.json()['sessions'][0]['project'], '/home/dev/demo')

    def test_a_sessions_project_skips_an_empty_cwd(self):
        # Claude Code writes absolute paths; an empty one would export project '' against "null, never empty".
        self.session([dict(asst('m1'), cwd=''), dict(asst('m2'), cwd='/home/dev/demo')])
        self.session([dict(asst('m3'), cwd='')], sid='sess-2')
        projects = {os.path.basename(s['file']): s['project'] for s in self.json()['sessions']}
        self.assertEqual(projects, {'sess-1.jsonl': '/home/dev/demo', 'sess-2.jsonl': None})

    def test_json_units_estimate_their_share_of_each_limit(self):
        self.calibrate()  # rates for week 2026-11-01: Fable 4.0, all-models 8.0 (Fable) and 2.0 (other)
        self.session([asst('f', model='claude-fable-5-2', u=usage(None, 1_000_000, 0), ts='2026-11-05T10:00:00.000Z'),
                      asst('o', u=usage(None, 1_000_000, 0), ts='2026-11-05T10:01:00.000Z')], project='proj')
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        fable, opus = s['models']['claude-fable-5-2'], s['models']['claude-opus-5-5']
        for got, want in ((fable['fable_pct'], 2.0), (fable['all_pct'], 1.0),   # $8 / 4, $8 / 8
                          (opus['fable_pct'], 0.0), (opus['all_pct'], 2.0),     # $4 / 2
                          (s['fable_pct'], 2.0), (s['all_pct'], 3.0)):
            self.assertAlmostEqual(got, want)

    def test_json_a_single_account_units_by_account_list_matches_its_sums(self):
        self.calibrate()
        self.session([cred(ORG_A), asst('f', model='claude-fable-5-2', u=usage(None, 1_000_000, 0),
                                        ts='2026-11-05T10:00:00.000Z'),
                      asst('o', u=usage(None, 1_000_000, 0), ts='2026-11-05T10:01:00.000Z')])
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        [entry] = s['pct_by_account']
        self.assertEqual(entry['account'], key(ORG_A))
        self.assertAlmostEqual(entry['fable_pct'], 2.0)
        self.assertAlmostEqual(entry['all_pct'], 3.0)
        self.assertEqual(len(s['models']['claude-opus-5-5']['pct_by_account']), 1)
        self.assertEqual(s['advisor']['pct_by_account'], [])

    def test_a_unit_spanning_two_accounts_has_null_sums_and_both_entries(self):
        self.calibrate()
        self.calibrate(org=ORG_B, sid='calib-b')
        self.session([cred(ORG_A, '2026-11-05T09:00:00.000Z'), asst('a', u=usage(None, 1_000_000, 0),
                                                                      ts='2026-11-05T09:10:00.000Z'),
                      cred(ORG_B, '2026-11-05T09:20:00.000Z'), asst('b', u=usage(None, 1_000_000, 0),
                                                                      ts='2026-11-05T09:30:00.000Z')])
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        self.assertEqual((s['fable_pct'], s['all_pct']), (None, None))
        self.assertEqual([e['account'] for e in s['pct_by_account']], [key(ORG_A), key(ORG_B)])
        self.assertEqual((s['models']['claude-opus-5-5']['fable_pct'], s['models']['claude-opus-5-5']['all_pct']),
                         (None, None))

    def test_an_unpriced_model_is_null_where_rates_exist(self):
        self.calibrate()
        self.session([asst('x', model='claude-unknown-1', ts='2026-11-05T10:00:00.000Z'),
                      asst('y', ts='2026-11-05T10:01:00.000Z')], project='proj')
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        self.assertIsNone(s['models']['claude-unknown-1']['fable_pct'])
        self.assertIsNotNone(s['models']['claude-opus-5-5']['all_pct'])
        self.assertEqual((s['fable_pct'], s['all_pct']), (None, None))

    def test_a_zero_token_unpriced_model_keeps_the_estimates_known(self):
        self.calibrate()
        self.session([asst('o', u=usage(None, 1_000_000, 0), ts='2026-11-05T10:00:00.000Z'),
                      asst('s', model='<synthetic>', u=usage(None, 0, 0), ts='2026-11-05T10:01:00.000Z')],
                     project='proj')
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        self.assertAlmostEqual(s['fable_pct'], 0.0)
        self.assertAlmostEqual(s['all_pct'], 2.0)  # $4 / 2

    def test_an_advisor_iteration_is_estimated_at_the_advisors_rates(self):
        self.calibrate()
        self.session([asst('a', iterations=[executor(), ADVISOR], ts='2026-11-05T10:00:00.000Z')], project='proj')
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        dollars = s['advisor']['cost']
        self.assertGreater(dollars, 0)
        self.assertAlmostEqual(s['advisor']['fable_pct'], dollars / 4)
        self.assertAlmostEqual(s['advisor']['all_pct'], dollars / 8)

    def test_no_rate_anywhere_is_null(self):
        self.session([asst('y', ts='2026-11-05T10:00:00.000Z')], project='proj')
        s = self.json()['sessions'][0]
        self.assertEqual((s['models']['claude-opus-5-5']['all_pct'], s['all_pct']), (None, None))

    def test_a_message_with_no_timestamp_is_null(self):
        self.calibrate()
        row = asst('n', ts='2026-11-05T10:00:00.000Z')
        del row['timestamp']
        self.session([asst('y', ts='2026-11-05T10:00:00.000Z'), row], project='proj')
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-1.jsonl'))
        self.assertIsNone(s['models']['claude-opus-5-5']['all_pct'])

    def test_json_usage_rates_fit_each_week(self):
        self.calibrate()
        [row] = self.json()['totals']['usage']
        self.assertEqual((row['week'], row['readings'], row['pairs']), ('2026-11-01', 4, 3))
        self.assertEqual(row['fable'], {'points': 20, 'cost': 80.0, 'rate': 4.0, 'chunks': 2, 'error': 0.0,
                                        'borrowed_from': None})
        a = row['all']
        self.assertEqual((a['points'], a['fable_cost'], a['other_cost'], a['chunks'], a['borrowed_from']),
                         (20, 80.0, 20.0, 3, None))
        self.assertAlmostEqual(a['fable_rate'], 8.0)
        self.assertAlmostEqual(a['other_rate'], 2.0)
        self.assertAlmostEqual(a['error'], 0.0)

    def test_a_reset_skips_its_pair(self):
        self.calibrate()
        # A $100 Opus message, then the limit resets to (0, 0) in the same week: that spend counts in no pair.
        self.session([asst('big', u=usage(None, 25_000_000, 0), ts='2026-11-02T14:00:00.000Z'),
                      *reading('r9', 0, 0, '2026-11-02T15:00:00.000Z')], project='proj', sid='later')
        [row] = self.json()['totals']['usage']
        self.assertEqual((row['readings'], row['pairs'], row['all']['other_cost']), (5, 3, 20.0))

    def test_a_week_without_a_usable_rate_borrows_the_nearest(self):
        self.calibrate()
        self.session([asst('old', model='claude-fable-5-2', ts='2026-10-27T10:00:00.000Z')], project='proj', sid='old')
        old, new = self.json()['totals']['usage']
        self.assertEqual(old['week'], '2026-10-25')
        self.assertEqual((old['readings'], old['pairs'], old['fable']['points']), (0, 0, 0))
        self.assertEqual((old['fable']['rate'], old['fable']['chunks'], old['fable']['error'],
                          old['fable']['borrowed_from']), (4.0, None, None, '2026-11-01'))
        self.assertEqual(old['all']['borrowed_from'], '2026-11-01')
        self.assertAlmostEqual(old['all']['other_rate'], 2.0)

    def test_no_readings_leave_the_rates_null(self):
        self.session([asst('m', model='claude-fable-5-2', ts='2026-11-05T10:00:00.000Z')], project='proj')
        [row] = self.json()['totals']['usage']
        self.assertEqual((row['fable']['rate'], row['fable']['borrowed_from'], row['all']['fable_rate'],
                          row['all']['other_rate']), (None, None, None, None))

    def test_a_message_copied_into_a_subagent_counts_once_in_calibration(self):
        self.calibrate()
        # The second Fable message, copied with more output tokens into a subagent transcript of calib.
        self.subagent('implementer', [asst('f2', model='claude-fable-5-2', u=usage(None, 5_000_000, 1),
                                           ts='2026-11-02T12:40:00.000Z')], project='proj', sid='calib')
        [row] = self.json()['totals']['usage']
        self.assertAlmostEqual(row['fable']['cost'], 80.00004)  # 1 output token at $40/M replaces the copy, not added

    def test_an_unparsable_or_failed_usage_result_is_no_reading(self):
        failed = json.dumps({'plan': {'status': 'error', 'windows': [
            {'label': 'Weekly · all models', 'percentUsed': 1}, {'label': 'Weekly · Fable', 'percentUsed': 1}]}})
        self.session([*reading('u1', 0, 0, '2026-11-02T10:00:00.000Z', text='oops'),
                      *reading('u2', 0, 0, '2026-11-02T11:00:00.000Z', text=failed),
                      asst('m', ts='2026-11-02T12:00:00.000Z')], project='proj')
        self.assertEqual(self.json()['totals']['usage'][0]['readings'], 0)

    def test_a_thin_or_fable_free_week_borrows(self):
        self.calibrate()
        # Week 2026-11-08 (after --now is moved to 2026-11-14): 3 Fable points only, and Opus spend only.
        self.session([*reading('t0', 0, 0, '2026-11-09T10:00:00.000Z'),
                      asst('t1', model='claude-fable-5-2', u=usage(None, 1_500_000, 0), ts='2026-11-09T10:30:00.000Z'),
                      *reading('t2', 3, 1, '2026-11-09T11:00:00.000Z'),
                      asst('t3', u=usage(None, 5_000_000, 0), ts='2026-11-09T11:30:00.000Z'),
                      *reading('t4', 3, 9, '2026-11-09T12:00:00.000Z')], project='proj', sid='thin')
        data = json.loads(self.run_report('--json', '--now', '2026-11-14T12:00:00Z'))
        thin = next(w for w in data['totals']['usage'] if w['week'] == '2026-11-08')
        self.assertEqual((thin['fable']['points'], thin['fable']['borrowed_from'], thin['fable']['rate']),
                         (3, '2026-11-01', 4.0))
        self.assertEqual((thin['all']['borrowed_from'], thin['all']['chunks'], thin['all']['error']),
                         ('2026-11-01', None, None))

    def test_a_fable_free_week_borrows_the_all_models_fit(self):
        self.calibrate()
        # Week 2026-11-08: three Opus-only chunks, so the fit's determinant is 0.
        rows = [*reading('z0', 0, 0, '2026-11-09T10:00:00.000Z')]
        for n in range(1, 4):
            rows += [asst(f'z{n}-opus', u=usage(None, 2_500_000, 0), ts=f'2026-11-09T1{n}:30:00.000Z'),
                     *reading(f'z{n}', 0, 5 * n, f'2026-11-09T1{n}:59:00.000Z')]
        self.session(rows, project='proj', sid='opus')
        data = json.loads(self.run_report('--json', '--now', '2026-11-14T12:00:00Z'))
        week = next(w for w in data['totals']['usage'] if w['week'] == '2026-11-08')
        self.assertEqual((week['all']['borrowed_from'], week['all']['chunks'], week['all']['error']),
                         ('2026-11-01', None, None))

    def test_json_usage_rows_are_fitted_per_account(self):
        self.calibrate()
        self.session([cred(ORG_B, '2026-11-03T09:00:00.000Z'), *reading('b0', 0, 0, '2026-11-03T10:00:00.000Z'),
                      asst('bo', u=usage(None, 25_000_000, 0), ts='2026-11-03T10:30:00.000Z'),  # $100 Opus
                      *reading('b1', 0, 10, '2026-11-03T11:00:00.000Z')], sid='b')
        rows = {r['account']: r for r in self.json()['totals']['usage']}
        self.assertAlmostEqual(rows[key(ORG_A)]['all']['other_rate'], 2.0)
        self.assertEqual((rows[key(ORG_B)]['pairs'], rows[key(ORG_B)]['all']['other_cost']), (1, 100.0))

    def test_a_rate_is_never_borrowed_from_another_account(self):
        self.calibrate()
        self.session([cred(ORG_B, '2026-10-27T09:00:00.000Z'), asst('x', ts='2026-10-27T10:00:00.000Z')], sid='b')
        b = next(r for r in self.json()['totals']['usage'] if r['account'] == key(ORG_B))
        self.assertEqual((b['all']['other_rate'], b['all']['borrowed_from']), (None, None))

    def test_an_account_without_a_fable_window_fits_one_rate(self):
        tue = '2026-11-10T21:00:00.000Z'
        self.session([cred(ORG_B, '2026-11-04T09:00:00.000Z'),
                      *reading('p0', None, 0, '2026-11-04T10:00:00.000Z', plan='Pro', reset=tue),
                      asst('o', u=usage(None, 2_500_000, 0), ts='2026-11-04T10:30:00.000Z'),            # $10
                      *reading('p1', None, 5, '2026-11-04T11:00:00.000Z', plan='Pro', reset=tue)])
        [row] = self.json()['totals']['usage']
        self.assertEqual((row['fable']['rate'], row['plan'], row['start']), (None, 'Pro', '2026-11-03T21:00:00.000Z'))
        self.assertAlmostEqual(row['all']['other_rate'], 2.0)
        self.assertAlmostEqual(row['all']['fable_rate'], 2.0)

    def test_a_plan_change_stops_borrowing(self):
        self.calibrate()  # Max, week of 2026-11-01
        self.session([cred(ORG_A, '2026-11-09T09:00:00.000Z'),
                      *reading('p0', None, 0, '2026-11-09T10:00:00.000Z', plan='Pro', reset='2026-11-15T07:00:00.000Z'),
                      asst('x', ts='2026-11-09T10:30:00.000Z')], sid='later')
        later = [r for r in self.json('--now', '2026-11-10T12:00:00Z')['totals']['usage'] if r['plan'] == 'Pro'][0]
        self.assertEqual(later['all']['borrowed_from'], None)

    def test_a_week_before_a_plan_change_borrows_within_its_own_plan(self):
        self.calibrate()  # Max readings in the week of 2026-11-01
        self.session([cred(ORG_A, '2026-11-09T09:00:00.000Z'),
                      *reading('p0', None, 0, '2026-11-09T10:00:00.000Z', plan='Pro',
                               reset='2026-11-15T07:00:00.000Z')], sid='later')
        self.session([asst('old', ts='2026-10-27T10:00:00.000Z')], sid='old')  # no reading, before the Max readings
        rows = self.json('--now', '2026-11-10T12:00:00Z')['totals']['usage']
        old = next(r for r in rows if r['week'] == '2026-10-25')
        self.assertEqual((old['plan'], old['all']['borrowed_from']), ('Max', '2026-11-01'))

    def test_a_reset_that_jitters_by_under_a_second_keeps_one_account_week(self):
        jitter = ['2026-11-08T07:00:00.370Z', '2026-11-08T06:59:59.758Z', '2026-11-08T07:00:00.035Z',
                  '2026-11-08T06:59:59.550Z']
        self.session([cred(ORG_A, '2026-11-02T09:00:00.000Z'),
                      *reading('r0', 0, 0, '2026-11-02T10:00:00.000Z', reset=jitter[0]),
                      asst('f1', model='claude-fable-5-2', u=usage(None, 5_000_000, 0), ts='2026-11-02T10:30:00.000Z'),
                      *reading('r1', 10, 5, '2026-11-02T11:00:00.000Z', reset=jitter[1]),
                      asst('o1', u=usage(None, 2_500_000, 0), ts='2026-11-02T11:30:00.000Z'),
                      *reading('r2', 10, 10, '2026-11-02T12:00:00.000Z', reset=jitter[2]),
                      asst('f2', model='claude-fable-5-2', u=usage(None, 5_000_000, 0), ts='2026-11-02T12:20:00.000Z'),
                      asst('o2', u=usage(None, 2_500_000, 0), ts='2026-11-02T12:30:00.000Z'),
                      *reading('r3', 20, 20, '2026-11-02T13:00:00.000Z', reset=jitter[3])], project='proj')
        self.records([run_record(started='2026-11-02T10:05:00Z', date='2026-11-02T12:55:00Z')])
        data = self.json()
        [row] = data['totals']['usage']
        self.assertEqual((row['week'], row['start'], row['pairs']), ('2026-11-01', '2026-11-01T07:00:00.000Z', 3))
        self.assertAlmostEqual(row['fable']['rate'], 4.0)
        self.assertEqual(data['runs'][0]['fable_points'], 10)

    def test_a_plan_that_comes_back_borrows_only_within_its_own_run_of_weeks(self):
        self.calibrate()  # Max, week of 2026-11-01, with its own rates
        self.session([cred(ORG_A, '2026-11-09T09:00:00.000Z'),
                      *reading('p0', None, 0, '2026-11-09T10:00:00.000Z', plan='Pro', reset='2026-11-15T07:00:00.000Z'),
                      *reading('m0', 0, 0, '2026-11-16T10:00:00.000Z', reset='2026-11-22T07:00:00.000Z')], sid='later')
        rows = self.json('--now', '2026-11-17T12:00:00Z')['totals']['usage']
        back = next(r for r in rows if r['week'] == '2026-11-15')
        self.assertEqual((back['plan'], back['all']['borrowed_from'], back['fable']['borrowed_from']),
                         ('Max', None, None))

    def test_an_unparsable_reset_falls_back_to_sunday_weeks(self):
        self.session([cred(ORG_A), *reading('r1', 1, 1, '2026-11-05T10:00:00.000Z', reset='soon')])
        [row] = self.json()['totals']['usage']
        self.assertEqual(row['start'], '2026-11-01T07:00:00.000Z')

    def test_plan_pair_reads_into_the_json_record_and_steps(self):
        steps = [{'step': 'plan_simplify', 'plan_effort': 'xhigh', 'counts': {'cuts': 1, 'flags': 0}, 'findings': []},
                 {'step': 'plan_review', 'plan_effort': 'xhigh', 'counts': {'findings': 0}, 'findings': []},
                 {'step': 'plan_simplify', 'plan_effort': 'medium', 'counts': {'cuts': 2, 'flags': 1}, 'findings': []},
                 {'step': 'plan_review', 'plan_effort': 'medium', 'counts': {'findings': 1}, 'findings': [
                     {'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'not_built', 'validity': 'valid'}]}]
        self.records([dict(plan_record(), schema=9, plan_pair=PAIR, steps=steps)])
        run = self.json()['runs'][0]
        self.assertEqual(run['record']['plan_pair'], PAIR)
        self.assertEqual([s['plan_effort'] for s in run['steps']], ['xhigh', 'xhigh', 'medium', 'medium'])
        self.assertEqual(run['steps'][3]['findings'][0]['outcome'], 'not_built')
        self.assertNotIn('plan_pair_incomplete', [w['kind'] for w in run['warnings']])

    def test_plan_pair_of_the_wrong_shape_reads_as_absent_and_warns(self):
        bad = [{'built': 'high', 'plans': [{'effort': 'medium'}, {'effort': 'xhigh'}]},
               {'built': 'medium', 'plans': 'x'},
               {'built': 'medium', 'plans': [{'effort': 'medium'}, 'x']},
               {'built': 'medium', 'plans': [{'effort': 'medium'}, {'effort': 'medium'}]},
               {'built': 'medium', 'plans': [{'effort': 'medium'}, {'effort': 'high'}]},
               {'built': 'medium', 'plans': [{}, {}]}]
        self.records([dict(plan_record(branch=f'b{i}'), schema=9, plan_pair=p) for i, p in enumerate(bad)]
                     + [dict(plan_record(branch='s'), schema=9, plan_pair='x')])
        kinds = [w['kind'] for w in self.json()['totals']['health']['warnings']]
        self.assertEqual(kinds.count('plan_pair_incomplete'), 6)  # a non-dict plan_pair is absent: no warning

    def test_a_paired_plan_step_without_plan_effort_warns(self):
        self.records([dict(plan_record(), schema=9, plan_pair=PAIR,
                           steps=[{'step': 'plan_review', 'counts': {'findings': 0}, 'findings': []}])])
        texts = [w['text'] for w in self.json()['totals']['health']['warnings'] if w['kind'] == 'plan_pair_incomplete']
        self.assertEqual(len(texts), 1)
        self.assertIn('plan_effort on plan_review step 1', texts[0])


STARTUP = '<karpathy-guidelines-session-start>guidelines</karpathy-guidelines-session-start>'
NOT_FOUND = "Agent type 'final-reviewer' not found. Available agents: general-purpose, Explore"
NO_RAN_KEY = {'applied': 0, 'skipped': 0}  # an old record, from before simplify.ran
RAN_NO = {'ran': 'no', 'applied': 0, 'skipped': 0}
SIMPLIFY_STEP = {'step': 'simplify', 'counts': {'applied': 0, 'skipped': 0}, 'findings': []}
FINAL_STEP = {'step': 'final_review', 'counts': {'critical': 0, 'important': 0, 'minor': 0, 'unneeded': 0},
              'findings': []}
CLEAN = 'Findings: critical=0 important=0 minor=0 unneeded=0'
# The row a stopped subagent's transcript ends with; an agent stopped at a tool call gets the longer one.
INTERRUPT_ROWS = ('[Request interrupted by user]', '[Request interrupted by user for tool use]')
ASKS_FOR_CONVENTION = ('### Important\n\n1. The new helper is a convention: record it under `## Code conventions`.\n\n'
                       'Findings: critical=0 important=1 minor=0 unneeded=0')
AFTER_CUTOVER = {'date': '2026-11-11T00:00:00Z'}  # a run dated on PAIRS_FROM
PAIR_NOW = ('--now', '2026-11-11T12:00:00Z')


class HealthRows(ReportBase):
    """--health reads transcripts: rows get increasing timestamps, and each run ends at its record-writing Bash row.
    HealthCheck's fixtures, with no tests."""

    def setUp(self):
        super().setUp()
        self.clock = 0
        self.day = '2026-11-05'

    def ts(self):
        self.clock += 1
        return f'{self.day}T10:{self.clock // 60:02d}:{self.clock % 60:02d}.000Z'

    def startup(self):
        return startup_row(self.ts())

    def simplify(self):
        return asst('simplify-' + str(self.clock), content=[tool_use('s' + str(self.clock), 'Skill', {'skill': 'simplify'})],
                    ts=self.ts())

    def agent(self, tid, error=None, agent_id=None, **inp):
        """An Agent dispatch and its tool_result: an error when error is given, else a launched agent's report, whose
        row carries agent_id as its toolUseResult's agentId when given."""
        result = {'type': 'tool_result', 'tool_use_id': tid, 'content': error or 'report'}
        if error:
            result['is_error'] = True
        extra = {} if agent_id is None else {'toolUseResult': {'agentId': agent_id}}
        return [asst('m-' + tid, content=[tool_use(tid, 'Agent', dict(inp, prompt='p'))], ts=self.ts()),
                user([result], ts=self.ts(), **extra)]

    def handoff(self, prompt='Handoff 1: go', result='(session_id: local_9999, name: n)', sid=None):
        """A start_session call whose brief is prompt, and its result, by default naming the session it started, its
        rows carrying sid as their sessionId when given. The app's session id never names the new session's
        transcript; the brief in its first user row, as briefed writes it, does."""
        tid = f'h{self.clock}'
        rows = [asst('a-' + tid, [tool_use(tid, 'mcp__ccd_session__start_session', {'prompt': prompt})], ts=self.ts()),
                user([{'type': 'tool_result', 'tool_use_id': tid, 'content': result}], ts=self.ts())]
        if sid is not None:
            for row in rows:
                row['sessionId'] = sid
        return rows

    def briefed(self, prompt='Handoff 1: go'):
        """The first user row of a session that start_session started with the brief prompt."""
        return user(f'Task (from the session that started this one):\n{prompt}', ts=self.ts())

    def record_write(self, head, base='0000aaaa', started=None, command=None, date=None):
        """The Bash row that appends the record with head to the log: an echo of its JSON, or command when given."""
        fields = record_fields(head, base, started, date)
        command = command or f'echo \'{{{fields}}}\' >> "$HOME/.claude/workflow-log.jsonl"'
        return asst('w-' + head, content=[tool_use('w' + head, 'Bash', {'command': command})], ts=self.ts())

    def loaded(self, name):
        """The row a skill load writes."""
        return user([{'type': 'text', 'text': f'Base directory for this skill: /x/skills/{name}\n\n# {name}'}],
                    ts=self.ts(), isMeta=True)

    def said(self, tokens):
        """A main-session message of tokens input tokens and no output."""
        return asst(f'said-{self.clock}', u=usage(None, tokens, 0), ts=self.ts())

    def health(self, *args):
        """The problem lines of --health. Information lines are checked by the tests about them."""
        return [line for line in self.run_report('--health', *args).splitlines() if line.startswith(('WARN', 'Health'))]

    def reviewed(self, tid, report, handback=None, sub_model=None, sub_effort=None, u=None, sid='sess-1', **inp):
        """A launched dispatch whose subagent transcript, under the main transcript sid, ends with report as its last
        text, then a SubagentHandback whose message is handback when one is given. Its rows run on sub_model and
        sub_effort when given, and its report row has usage u when given."""
        ran = dict({'model': sub_model} if sub_model else {}, effort=sub_effort)
        rows = [asst('r-' + tid, content=[{'type': 'text', 'text': report}], ts=self.ts(), u=u, **ran)]
        if handback is not None:
            rows.append(asst('h-' + tid, content=[tool_use('hb' + tid, 'SubagentHandback', {'message': handback})],
                             ts=self.ts(), **ran))
        self.subagent(inp.get('subagent_type') or 'general-purpose', rows, project='proj', sid=sid, aid=tid, tid=tid)
        return self.agent(tid, **inp)

    def stopped(self, tid, said=None, resumed=None, sid='sess-1', **inp):
        """A launched dispatch the session stopped: its subagent transcript holds a tool call, after the text said when
        given, then an interrupt row, the longer one after said, and then the text resumed when the agent was
        continued."""
        content = ([{'type': 'text', 'text': said}] if said else []) + [tool_use('b' + tid, 'Bash', {'command': 'x'})]
        rows = [asst('r-' + tid, content=content, ts=self.ts()), user([{'type': 'text', 'text': INTERRUPT_ROWS[bool(said)]}], ts=self.ts())]
        if resumed is not None:
            rows.append(asst('c-' + tid, content=[{'type': 'text', 'text': resumed}], ts=self.ts()))
        self.subagent(inp.get('subagent_type') or 'general-purpose', rows, project='proj', sid=sid, aid=tid, tid=tid)
        return self.agent(tid, **inp)

    def pair(self, fable_report=CLEAN, fable_effort='high', between=lambda: [], sid='sess-1'):
        """An Opus final review fr of 70000 input tokens, the rows between() builds once it is written (so their times
        follow its rows), then a Fable one fp of 50000, launched as a final-reviewer with model fable and effort
        fable_effort."""
        return (self.reviewed('fr', CLEAN, sub_model='claude-opus-5-5', sub_effort='high', u=usage(None, 70000, 0),
                              sid=sid, subagent_type='final-reviewer', description='Final review')
                + between()
                + self.reviewed('fp', fable_report, sub_model='claude-fable-5-1', sub_effort=fable_effort,
                                u=usage(None, 50000, 0), sid=sid, subagent_type='final-reviewer',
                                description='Final review', model='fable', effort=fable_effort))

    def pair_session(self, sid, day=PAIRS_FROM):
        """A main transcript sid holding a startup, a simplify and a pair, its rows timed on day (YYYY-MM-DD)."""
        rows = [self.startup(), self.simplify()] + self.pair(sid=sid)
        self.session([dict(row, timestamp=day + row['timestamp'][10:]) for row in rows], project='proj', sid=sid)


class HealthCheck(HealthRows):
    def test_brief_no_longer_counts_pairs_now_the_measure_is_ruled(self):
        later = (datetime.date.fromisoformat(PAIRS_FROM) + datetime.timedelta(days=2)).isoformat()
        self.pair_session('one')
        brief = self.run_report('--brief', '--now', later + 'T12:00:00Z')
        self.assertNotIn('pairs:', brief)
        self.assertEqual(len(brief.splitlines()), 2)

    def handed_off(self, calls, brief=None):
        """An old session aaaa that dispatches an implementer, then makes calls, (prompt, result) pairs of
        start_session calls whose result row is left out when result is None, then writes one more row; and a new
        session bbbb, whose first user row holds brief, by default every call's brief, that runs the final review and
        writes the record of a run started before both."""
        started = '2026-11-05T10:00:00Z'
        old = [asst('a1', ts=self.ts())]
        old += self.reviewed('im', 'DONE', sid='aaaa', subagent_type='implementer', description='Implement Task 1')
        for n, (prompt, result) in enumerate(calls):
            old.append(asst(f'call{n}', [tool_use(f'h{n}', 'mcp__ccd_session__start_session',
                                                  {'prompt': prompt, 'background': 'x' * 80})], ts=self.ts()))
            if result is not None:
                old.append(user([{'type': 'tool_result', 'tool_use_id': f'h{n}', 'content': result}], ts=self.ts()))
        old.append(asst('a3', ts=self.ts()))  # after the handoff: the old session's own row
        self.session(old, project='proj', sid='aaaa')
        self.last_session('\n'.join(prompt for prompt, _ in calls) if brief is None else brief, started)

    def last_session(self, brief, started, date=None):
        """A session bbbb whose first user row holds brief, that runs the final review and writes the record of the
        run that started at started, its command holding date when given, and that record in the log."""
        new = [self.briefed(brief)]
        new += self.reviewed('fr', 'ok\nFindings: critical=0 important=0 minor=0 unneeded=0 strengths=0', sid='bbbb',
                             subagent_type='final-reviewer', description='Final review')
        new.append(self.record_write('c0ffee01', started=started, date=date))
        self.session(new, project='proj', sid='bbbb')
        steps = [{'step': 'final_review', 'agent_id': 'fr', 'findings': [], 'strengths': [],
                  'counts': {'critical': 0, 'important': 0, 'minor': 0, 'unneeded': 0}}]
        self.records([run_record(head='c0ffee01', started=started, schema=4, steps=steps)])

    def silent_case(self):
        rows = [self.startup(), self.simplify()]
        rows += self.agent('fr', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        for family in 'BCDEF':
            rows += self.agent('gp' + family, subagent_type='general-purpose', model='fable',
                               description=f'Final review of family {family} diff')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(branch='migration/x', head='c0ffee01', simplify=NO_RAN_KEY)])

    def test_guard_refusals_are_counted_in_hook_decisions(self):
        reason = 'No simplify since the last final review in this session\'s transcript. Run the simplify skill.'
        rows = self.agent('fr', error=reason, subagent_type='final-reviewer', description='Final review')
        rows += self.agent('gp', error='This dispatch has no model and no named agent, so it would run',
                           subagent_type='general-purpose', description='x')
        self.session(rows, project='proj')
        hooks = section(self.run_report(), 'Hook decisions:')
        self.assertIn('  guard-agent-dispatch.py deny x1: no_simplify', hooks)
        self.assertIn('  guard-agent-dispatch.py deny x1: no_model', hooks)
        self.assertEqual(section(self.run_report('--since', '2026-11-06'), 'Hook decisions:'), ['Hook decisions:'])

    def test_the_known_silent_case_is_flagged(self):
        self.silent_case()
        out = self.health()
        prefix = 'WARN: migration/x (2026-11-05): '
        self.assertTrue(all(line.startswith(prefix) for line in out), out)
        unsimplified = [line for line in out if 'final review without simplify' in line]
        self.assertEqual(unsimplified, [prefix + f'final review without simplify: Final review of family {f} diff'
                                        for f in 'CDEF'])
        self.assertEqual(len([line for line in out if 'not found' in line]), 1)
        self.assertEqual(len([line for line in out if 'named role by general-purpose' in line]), 5)
        self.assertEqual(len(out), 10, out)

    def test_two_runs_in_one_session_are_kept_apart(self):
        rows = [self.startup()]
        rows += self.agent('fr1', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('aaaa1111'))
        rows += self.agent('fr2', subagent_type='final-reviewer', description='Final review of the second run')
        rows.append(self.record_write('bbbb2222'))
        self.session(rows, project='proj')
        self.records([run_record(branch='one', head='aaaa1111', simplify=NO_RAN_KEY),
                      run_record(branch='two', head='bbbb2222', simplify=NO_RAN_KEY)])
        self.assertEqual(self.health(), [
            "WARN: one (2026-11-05): agent type 'final-reviewer' not found",
            'WARN: two (2026-11-05): final review without simplify: Final review of the second run',
        ])
        self.assertEqual(self.kinds(), ['agent_not_found', 'final_review_without_simplify'])

    def test_titles_come_from_the_last_custom_title_row(self):
        def title_row(text):
            return {'type': 'custom-title', 'customTitle': text, 'sessionId': 's'}
        rows = [self.startup(), title_row('First name'), self.simplify(), title_row(7), title_row('Second name')]
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                              subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'))
        self.session(rows, project='proj')
        self.session([title_row('Chat'), asst('x', ts='2026-11-05T11:00:00.000Z')], project='proj', sid='sess-2')
        self.session([asst('y', ts='2026-11-05T11:00:00.000Z')], project='proj', sid='sess-3')
        self.records([run_record(head='c0ffee01', schema=2, started='2026-11-05T10:00:00Z', steps=[]),
                      run_record(head='nowhere', branch='lost')])
        data = self.json()
        self.assertEqual([r['title'] for r in data['runs']], ['Second name', None])
        self.assertEqual(sorted((os.path.basename(s['file']), s['title']) for s in data['sessions']),
                         [('sess-1.jsonl', 'Second name'), ('sess-2.jsonl', 'Chat'), ('sess-3.jsonl', None)])

    def test_a_run_ends_where_its_head_is_written_not_where_it_is_the_next_base(self):
        # run two's session sorts first, and its record names run one's head as its base
        first = [self.startup()] + self.agent('im1', subagent_type='implementer', description='Implement Task 1')
        first += self.agent('fr1', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        first.append(self.record_write('aaaa1111'))
        self.session(first, project='proj', sid='sess-b')
        second = [self.startup()] + self.agent('fr2', subagent_type='final-reviewer',
                                               description='Final review of the second run')
        second.append(self.record_write('bbbb2222', base='aaaa1111'))
        self.session(second, project='proj', sid='sess-a')
        self.records([run_record(branch='one', head='aaaa1111', simplify=NO_RAN_KEY),
                      run_record(branch='two', head='bbbb2222', simplify=NO_RAN_KEY)])
        self.assertEqual(self.health(), [
            "WARN: one (2026-11-05): agent type 'final-reviewer' not found",
            'WARN: two (2026-11-05): final review without simplify: Final review of the second run',
        ])

    def test_next_record_naming_the_head_as_its_base_does_not_take_the_run(self):
        rows = [self.startup()]
        rows += self.agent('fr1', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('aaaa1111'))
        rows.append(self.record_write('bbbb2222', base='aaaa1111'))
        self.session(rows, project='proj')
        self.records([run_record(branch='one', head='aaaa1111', simplify=NO_RAN_KEY),
                      run_record(branch='two', head='bbbb2222', base='aaaa1111', simplify=NO_RAN_KEY)])
        self.assertEqual(self.health(), ["WARN: one (2026-11-05): agent type 'final-reviewer' not found"])

    def two_runs_with_an_error_in_the_first(self, first_date, second_date):
        rows = [self.startup()]
        rows += self.agent('fr1', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('aaaa1111'))
        rows.append(self.record_write('bbbb2222', base='aaaa1111'))
        self.session(rows, project='proj')
        self.records([run_record(branch='one', head='aaaa1111', date=first_date, simplify=NO_RAN_KEY),
                      run_record(branch='two', head='bbbb2222', base='aaaa1111', date=second_date, simplify=NO_RAN_KEY)])

    def test_a_previous_run_before_since_still_ends_at_its_record_write(self):
        self.two_runs_with_an_error_in_the_first('2026-11-06T12:00:00Z', '2026-11-07T10:00:00Z')
        self.assertEqual(self.health('--since', '2026-11-07'), ['Health: no problems'])

    def test_a_previous_run_last_week_still_ends_at_its_record_write(self):
        self.two_runs_with_an_error_in_the_first('2026-10-30T12:00:00Z', '2026-11-05T12:00:00Z')
        self.assertEqual(self.run_report('--brief').splitlines()[1], 'Consultations with no note: 0')

    def probe_then_run(self, started=None):
        """A not-found probe at 10:00:03Z, then from 10:00:31Z a simplify, a final review and the record write."""
        rows = [self.startup()]
        rows += self.agent('probe', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        self.clock = 30
        rows += [self.simplify()] + self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01', started=started))
        self.session(rows, project='proj')

    def test_a_schema_2_run_starts_at_started_not_at_the_session_start(self):
        started = '2026-11-05T11:00:30+01:00'  # 10:00:30Z, after the probe's rows
        self.probe_then_run(started)
        final = FINAL_STEP
        simplify = SIMPLIFY_STEP
        self.records([run_record(head='c0ffee01', path='small', schema=2, started=started, steps=[simplify, final])])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_two_records_sharing_a_started_each_end_at_their_own_write(self):
        # A plan and its implementation in one session, the second record carrying the first one's "started".
        started, plan_date, full_date = '2026-11-05T10:00:00Z', '2026-11-05T11:00:00Z', '2026-11-05T12:00:00Z'
        rows = [self.startup(), self.loaded('brainstorming'), self.loaded('writing-plans'),
                self.record_write('p1a40001', started=started, date=plan_date),
                self.loaded('subagent-driven-development'), self.simplify()]
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('fu110001', started=started, date=full_date))
        self.session(rows, project='proj')
        plan = plan_record(branch='plan-rec', started=started, date=plan_date)
        full = run_record(branch='full-run', head='fu110001', schema=2, started=started, date=full_date,
                          steps=[SIMPLIFY_STEP, FINAL_STEP])
        self.records([plan, full])
        self.assertEqual(self.health(), ['Health: no problems'])
        windows = {r['record']['branch']: r['window'] for r in self.json()['runs']}
        plan_end = '2026-11-05T10:00:04.000Z'
        self.assertEqual((windows['plan-rec']['start'], windows['plan-rec']['end']),
                         ('2026-11-05T10:00:00.000Z', plan_end))
        # The second run starts where the first one's record was written, so neither holds the other's rows.
        self.assertEqual((windows['full-run']['start'], windows['full-run']['end']),
                         (plan_end, '2026-11-05T10:00:09.000Z'))

    def test_a_skill_loaded_before_started_counts_until_an_earlier_log_command(self):
        # The first turn loads the skill, then the session reads the time it records as "started".
        rows = [self.startup(), self.loaded('subagent-driven-development')]
        self.clock = 10
        rows.append(self.simplify())
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:05Z'))
        # A later run in the same session loads nothing: the load before the first record is not its own.
        self.clock = 30
        rows.append(self.simplify())
        rows += self.agent('f2', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee02', base='c0ffee01', started='2026-11-05T10:00:25Z'))
        self.session(rows, project='proj')
        steps = [SIMPLIFY_STEP, FINAL_STEP]
        self.records([run_record(branch='one', head='c0ffee01', schema=2, started='2026-11-05T10:00:05Z', steps=steps),
                      run_record(branch='two', base='c0ffee01', head='c0ffee02', schema=2,
                                 started='2026-11-05T10:00:25Z', steps=steps)])
        self.assertEqual(self.health(),
                         ['WARN: two (2026-11-05): required skill subagent-driven-development did not run'])
        missing = {r['record']['branch']: r['missing_skills'] for r in self.json()['runs']}
        self.assertEqual(missing, {'one': [], 'two': ['subagent-driven-development']})

    def missing_after_a_handoff(self, old):
        """The missing skills, by branch, of a Full run r1 that a session bbbb records with a "started" of 10:00:08Z,
        after every row of old, its handoff predecessor aaaa's rows."""
        self.session(old, project='proj', sid='aaaa')
        self.clock = 10
        new = [self.briefed(), self.simplify()]
        new += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        new.append(self.record_write('c0ffee01', started='2026-11-05T10:00:08Z'))
        self.session(new, project='proj', sid='bbbb')
        self.records([run_record(branch='r0', head='c0ffee00'),
                      run_record(branch='r1', head='c0ffee01', schema=2, started='2026-11-05T10:00:08Z',
                                 steps=[SIMPLIFY_STEP, FINAL_STEP])])
        return {r['record']['branch']: r['missing_skills'] for r in self.json()['runs']}['r1']

    def test_a_skill_loaded_in_a_handoff_predecessor_before_started_counts(self):
        # The predecessor loads the skill and hands off; the successor reads the time it records as "started" later.
        missing = self.missing_after_a_handoff([self.startup(), self.loaded('subagent-driven-development')]
                                               + self.handoff())
        self.assertEqual(missing, [])
        self.assertNotIn('required_skill_missing', self.kinds())

    def test_a_predecessors_skill_before_its_own_log_command_does_not_count(self):
        old = [self.startup(), self.loaded('subagent-driven-development'), self.record_write('c0ffee00')]
        self.assertEqual(self.missing_after_a_handoff(old + self.handoff()), ['subagent-driven-development'])

    def test_a_predecessors_skill_after_its_handoff_does_not_count(self):
        old = [self.startup()] + self.handoff() + [self.loaded('subagent-driven-development')]
        self.assertEqual(self.missing_after_a_handoff(old), ['subagent-driven-development'])

    def test_a_schema_1_run_still_starts_at_the_session_start(self):
        # The same rows without "started": the probe is inside the run, as today.
        self.probe_then_run()
        self.records([run_record(head='c0ffee01')])
        self.assertTrue(any('not found' in line for line in self.health()))

    def test_a_plan_record_and_a_small_run_in_one_session_keep_their_own_rows(self):
        plan_started, small_started = '2026-11-05T10:00:01Z', '2026-11-05T10:00:40Z'
        rows = [self.startup(), self.loaded('brainstorming'), self.loaded('writing-plans')]
        self.clock = 19
        rows.append(self.record_write('', started=plan_started))  # 10:00:20Z
        # A simplify between the two windows belongs to neither run.
        self.clock = 24
        rows.append(self.simplify())
        self.clock = 40
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('sma11001', started=small_started))
        self.session(rows, project='proj')
        plan = plan_record(branch='plan-rec', started=plan_started)
        final = FINAL_STEP
        small = run_record(branch='small-run', head='sma11001', path='small', schema=2, started=small_started,
                           simplify=NO_RAN_KEY, steps=[final])
        self.records([plan, small])
        self.assertEqual(self.health(), ['WARN: small-run (2026-11-05): final review without simplify: Final review'])

    def test_clean_run_has_no_problems(self):
        rows = [self.startup(), self.simplify()]
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_command_reading_the_log_and_naming_the_head_does_not_start_the_run(self):
        rows = [self.startup(), self.simplify()]
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        command = 'echo "fix wave c0ffee01" >> notes.md; tail -1 "$HOME/.claude/workflow-log.jsonl"'
        rows.append(asst('read', content=[tool_use('read', 'Bash', {'command': command})], ts=self.ts()))
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_not_found_text_in_another_tools_error_is_not_flagged(self):
        rows = [self.startup(), self.simplify()]
        rows.append(asst('grep', content=[tool_use('grep', 'Bash', {'command': 'grep -n "not found" plan.md'})],
                         ts=self.ts()))
        rows.append(user([{'type': 'tool_result', 'tool_use_id': 'grep', 'is_error': True, 'content': NOT_FOUND}],
                         ts=self.ts()))
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_record_says_ran_but_transcript_has_no_simplify(self):
        self.session([self.startup(), self.record_write('c0ffee01')], project='proj')
        self.records([run_record(head='c0ffee01', simplify={'ran': 'inline', 'applied': 1, 'skipped': 0})])
        self.assertEqual(self.health(), [
            'WARN: b (2026-11-05): record says simplify ran (inline) but the transcript has no simplify call'])
        self.assertEqual(self.kinds(), ['simplify_record_differs'])

    def test_record_says_no_but_transcript_has_simplify(self):
        self.session([self.startup(), self.simplify(), self.record_write('c0ffee01')], project='proj')
        self.records([run_record(head='c0ffee01', simplify=RAN_NO)])
        self.assertEqual(self.health(), [
            'WARN: simplify did not run on b (2026-11-05)',
            'WARN: b (2026-11-05): record says simplify did not run but the transcript has a simplify call'])

    def test_ran_no_is_warned_once(self):
        rows = [self.startup()]
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', simplify=RAN_NO)])
        self.assertEqual(self.health(), ['WARN: simplify did not run on b (2026-11-05)'])
        self.assertEqual(self.run_report('--brief').splitlines()[1], 'WARN: simplify did not run on b (2026-11-05)')

    def test_missing_startup_guidelines_is_flagged(self):
        self.session([self.simplify(), self.record_write('c0ffee01')], project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): startup guidelines missing from the session'])

    def test_modelless_general_purpose_dispatch_that_launched_is_flagged(self):
        rows = [self.startup()]
        rows += self.agent('gp', subagent_type='general-purpose', description='Explore the code')
        rows += self.agent('untyped', error='denied by hook', description='Look around')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', simplify=NO_RAN_KEY)])
        self.assertEqual(self.health(), [
            'WARN: b (2026-11-05): model-less general-purpose dispatch launched: Explore the code'])
        self.assertEqual(self.kinds(), ['model_less_dispatch'])

    def test_sdd_template_descriptions_count_as_named_roles(self):
        launched = ['Implement Task 2: x', 'Review Task 2 (spec + quality)', 'Re-review Task 2 fix round 1',
                    'Spec review Task 1', 'Code quality review Task 1']
        main = [self.startup()]
        for i, description in enumerate(launched[:3]):
            main += self.agent(f'gp{i}', subagent_type='general-purpose', model='opus', description=description)
        main += self.agent('denied', error='denied by hook', subagent_type='general-purpose', model='opus',
                           description='Implement Task 3: y')
        # one from a subagent and one from a workflow subagent, both inside the run's span
        self.subagent('implementer', self.agent('gp3', subagent_type='general-purpose', model='opus',
                                                description=launched[3]), project='proj')
        self.write_lines(os.path.join(self.projects, 'proj', 'sess-1', 'subagents', 'workflows', 'w1', 'agent-w.jsonl'),
                         self.agent('gp4', subagent_type='general-purpose', model='opus', description=launched[4]))
        main.append(self.record_write('c0ffee01'))
        self.session(main, project='proj')
        self.records([run_record(head='c0ffee01', simplify=NO_RAN_KEY)])
        self.assertEqual(sorted(self.health()),
                         sorted(f'WARN: b (2026-11-05): named role by general-purpose: {d}' for d in launched))
        self.assertEqual(self.kinds(), ['named_role_by_general_purpose'] * len(launched))

    def test_run_with_no_record_write_warns(self):
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): no session transcript found'])

    def test_a_record_written_in_python_or_shell_quotes_still_ends_its_run(self):
        """A record built in a Python dict or an echo "..." string quotes its values with ' or \\"."""
        python = ('/usr/bin/python3 -c "import json; print(json.dumps({\'started\': \'2026-11-05T10:00:00Z\', '
                  '\'head\': \'c0ffee01\'}))" >> ~/.claude/workflow-log.jsonl')
        escaped = 'echo "{\\"head\\": \\"c0ffee02\\"}" >> ~/.claude/workflow-log.jsonl'
        self.session([self.startup(), self.simplify(), self.record_write('c0ffee01', command=python)], project='proj')
        self.session([self.startup(), self.simplify(), self.record_write('c0ffee02', command=escaped)], project='proj',
                     sid='sess-2')
        self.records([run_record(head='c0ffee01', started='2026-11-05T10:00:00Z'),
                      run_record(head='c0ffee02', branch='b2')])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_brief_shows_first_warning_and_count(self):
        self.silent_case()
        # last week's run, within --health's 7 days, shows in --health but is not counted in this week's brief
        self.records([run_record(branch='old', head='dead0001', date='2026-11-01T05:00:00Z')])
        health = self.health()
        self.assertEqual(len(health), 11)
        self.assertIn('WARN: old (2026-11-01): no session transcript found', health)
        brief = self.run_report('--brief').splitlines()
        self.assertEqual(len(brief), 2)
        self.assertEqual(brief[1], health[0] + ' (+9 more, run --health)')


    def test_review_without_findings_line_is_flagged(self):
        rows = [self.startup(), self.simplify()]
        rows += self.reviewed('tr1', 'Looks fine. The Findings: line comes later.', subagent_type='task-reviewer',
                              description='Review Task 1')
        rows += self.reviewed('tr2', 'Done.\n`Findings: critical=0 important=0 minor=1`', subagent_type='task-reviewer',
                              description='Review Task 2')
        rows += self.reviewed('gp', 'All good.', subagent_type='general-purpose', model='opus',
                              description='Re-review Task 2 fix round 1')
        # not reviews: their reports need no Findings: line
        rows += self.reviewed('im', 'Implemented.', subagent_type='implementer', description='Implement Task 3')
        rows += self.reviewed('fc', 'Finding 1: fixed.', subagent_type='fix-checker', description='Fix-check Task 2')
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', subagent_type='final-reviewer',
                              description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), [
            'WARN: b (2026-11-05): review report has no Findings: line: Review Task 1',
            'WARN: b (2026-11-05): review report has no Findings: line: Re-review Task 2 fix round 1',
            'WARN: b (2026-11-05): named role by general-purpose: Re-review Task 2 fix round 1',
        ])

    def stopped_then_rerun(self, **stop):
        """A run whose session stops a final review and a kit review, stop being stopped's said or resumed, then runs
        simplify and both reviews again, and records one step of each."""
        rows = [self.startup(), self.simplify()]
        rows += self.stopped('f0', subagent_type='final-reviewer', description='Final review', **stop)
        rows += self.stopped('k0', subagent_type='kit-reviewer', description='Kit review', **stop)
        rows.append(self.simplify())
        rows += self.reviewed('fr', CLEAN, subagent_type='final-reviewer', description='Final review again')
        rows += self.reviewed('kr', 'Findings: critical=0 important=0 minor=0', subagent_type='kit-reviewer',
                              description='Kit review again')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        kit = {'step': 'kit_review', 'agent_id': 'kr', 'counts': {'critical': 0, 'important': 0, 'minor': 0},
               'findings': []}
        self.records([run_record(head='c0ffee01', path='small', schema=4,
                                 steps=[SIMPLIFY_STEP, SIMPLIFY_STEP, dict(FINAL_STEP, agent_id='fr'), kit])])

    def test_a_dispatch_stopped_before_its_report_is_no_step_and_misses_no_count_line(self):
        self.stopped_then_rerun()
        self.assertEqual(self.health(), ['Health: no problems'])
        # each keeps its kind, and so its phase and scoreboard row, and is no step
        [run] = self.json()['runs']
        self.assertEqual([(d['kind'], d['step']) for d in run['dispatches']],
                         [('final_review', None), ('kit_review', None), ('final_review', 2), ('kit_review', 3)])

    def test_a_stopped_review_leaves_a_step_without_an_agent_id_tied_to_its_rerun(self):
        rows = [self.startup(), self.simplify()]
        rows += self.stopped('f0', subagent_type='final-reviewer', description='Final review')
        rows.append(self.simplify())
        rows += self.reviewed('fr', CLEAN, subagent_type='final-reviewer', description='Final review again')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', path='small', schema=2,
                                 steps=[SIMPLIFY_STEP, SIMPLIFY_STEP, FINAL_STEP])])
        self.assertEqual(self.health(), ['Health: no problems'])
        self.assertEqual([d['step'] for d in self.json()['runs'][0]['dispatches']], [None, 2])

    def test_a_stopped_implementer_is_still_the_step_its_launch_recorded(self):
        # An implement step has no count line: the record carries one per launch, a stopped one included.
        rows = [self.startup(), self.loaded('subagent-driven-development')]
        rows += self.stopped('i0', subagent_type='implementer', description='Implement Task 1')
        rows += self.reviewed('i1', 'DONE', subagent_type='implementer', description='Implement Task 1 again')
        rows.append(self.simplify())
        rows += self.reviewed('fr', CLEAN, subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        steps = [{'step': 'implement', 'agent_id': 'i0'}, {'step': 'implement', 'agent_id': 'i1'}, SIMPLIFY_STEP,
                 dict(FINAL_STEP, agent_id='fr')]
        self.records([run_record(head='c0ffee01', schema=10, steps=steps)])
        kinds = self.kinds()
        self.assertNotIn('step_count_differs', kinds)
        self.assertNotIn('step_agent_mismatch', kinds)
        self.assertEqual([d['step'] for d in self.json()['runs'][0]['dispatches']], [0, 1, 3])

    def test_a_dispatch_stopped_after_some_text_is_stopped_all_the_same(self):
        self.stopped_then_rerun(said='Reading the diff first.')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_stopped_dispatch_that_was_continued_reports_like_any_other(self):
        self.stopped_then_rerun(resumed='Looks fine.')
        self.assertEqual(self.health(), [
            'WARN: b (2026-11-05): review report has no Findings: line: Final review',
            'WARN: b (2026-11-05): kit review report has no Findings: line: Kit review',
            'WARN: b (2026-11-05): record has 1 final_review steps, transcript launched 2',
            'WARN: b (2026-11-05): record has 1 kit_review steps, transcript launched 2'])

    def test_findings_line_is_read_from_the_handback_message(self):
        rows = [self.startup(), self.simplify()]
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                              handback='Report.\nFindings: critical=0 important=1 minor=2 unneeded=0',
                              subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), [
            "WARN: b (2026-11-05): record's final_findings critical=0 important=0 minor=0 unneeded=0 differ from the "
            "final review's critical=0 important=1 minor=2 unneeded=0"])

    def test_record_findings_must_match_the_final_reviewers_line(self):
        rows = [self.startup(), self.simplify()]
        rows += self.reviewed('fr1', 'Findings: critical=0 important=2 minor=0 unneeded=0', subagent_type='final-reviewer',
                              description='Final review')
        rows.append(self.simplify())
        rows += self.reviewed('fr2', 'Findings: critical=0 important=0 minor=1 unneeded=1', subagent_type='final-reviewer',
                              description='Final review after the fix wave')
        rows += self.reviewed('fc', 'Finding 1: fixed.\nFindings: critical=0 important=5 minor=0 unneeded=0',
                              subagent_type='general-purpose', model='opus', description='Fix-check final review findings')
        rows.append(self.record_write('c0ffee01'))
        # the second run's record matches its final review
        rows.append(self.simplify())
        rows += self.reviewed('fr3', 'Findings: critical=1 important=0 minor=0 unneeded=0', subagent_type='final-reviewer',
                              description='Final review')
        rows.append(self.record_write('c0ffee02'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', final_findings={'critical': 0, 'important': 2, 'minor': 0, 'unneeded': 0}),
                      run_record(branch='two', head='c0ffee02',
                                 final_findings={'critical': 1, 'important': 0, 'minor': 0, 'unneeded': 0})])
        self.assertEqual(self.health(), [
            "WARN: b (2026-11-05): record's final_findings critical=0 important=2 minor=0 unneeded=0 differ from the "
            "final review's critical=0 important=0 minor=1 unneeded=1",
            'WARN: b (2026-11-05): named role by general-purpose: Fix-check final review findings'])
        self.assertEqual(self.kinds(), ['final_findings_differ', 'named_role_by_general_purpose'])

    def final_step(self, agent_id, **counts):
        return dict(FINAL_STEP, agent_id=agent_id, counts=dict(FINAL_STEP['counts'], **counts))

    def two_final_reviews(self, second='Findings: critical=0 important=0 minor=1 unneeded=1', command=None):
        """A session with a final review fr1 reporting important=2, then a late change's fr2 reporting second
        (minor=1 unneeded=1 by default), each after a simplify, and the record write of c0ffee01 (command when
        given)."""
        rows = [self.startup(), self.simplify()]
        rows += self.reviewed('fr1', 'Findings: critical=0 important=2 minor=0 unneeded=0',
                              subagent_type='final-reviewer', description='Final review')
        rows.append(self.simplify())
        rows += self.reviewed('fr2', second, subagent_type='final-reviewer', description='Final review of the late change')
        rows.append(self.record_write('c0ffee01', command=command))
        self.session(rows, project='proj')

    def test_final_findings_are_the_last_final_review_steps(self):
        steps = [SIMPLIFY_STEP, self.final_step('fr1', important=2), SIMPLIFY_STEP,
                 self.final_step('fr2', minor=1, unneeded=1)]
        last = {'critical': 0, 'important': 0, 'minor': 1, 'unneeded': 1}
        for found, warns in ((last, 0), ({'critical': 0, 'important': 2, 'minor': 0, 'unneeded': 0}, 1),
                             ({'critical': 0, 'important': 2, 'minor': 1, 'unneeded': 1}, 1)):
            with self.subTest(found=found):
                self.tearDown()  # records() appends to the log
                self.setUp()
                self.two_final_reviews()
                self.records([run_record(head='c0ffee01', schema=4, steps=steps, final_findings=found)])
                self.assertEqual(self.kinds().count('final_findings_differ'), warns)

    def test_records_sharing_a_window_compare_with_their_own_final_review(self):
        command = ('echo \'{"base": "0000aaaa", "head": "c0ffee01"}\n{"base": "0000aaaa", "head": "c0ffee02"}\' '
                   '>> "$HOME/.claude/workflow-log.jsonl"')
        for important, warns in ((2, 0), (1, 1)):
            with self.subTest(important=important):
                self.tearDown()  # records() appends to the log
                self.setUp()
                self.two_final_reviews('Findings: critical=1 important=0 minor=0 unneeded=0', command)
                self.records([
                    run_record(branch='one', head='c0ffee01', schema=4,
                               final_findings={'critical': 0, 'important': important, 'minor': 0, 'unneeded': 0},
                               steps=[SIMPLIFY_STEP, self.final_step('fr1', important=2)]),
                    run_record(branch='two', head='c0ffee02', schema=4,
                               final_findings={'critical': 1, 'important': 0, 'minor': 0, 'unneeded': 0},
                               steps=[SIMPLIFY_STEP, self.final_step('fr2', critical=1)])])
                self.assertEqual(self.kinds().count('final_findings_differ'), warns)
                differ = [line for line in self.health() if 'final_findings' in line]
                self.assertEqual(len(differ), warns)
                for line in differ:
                    self.assertTrue(line.endswith("differ from the final review's critical=0 important=2 minor=0 "
                                                  "unneeded=0"), line)

    def one_final_review_run(self, steps):
        """A session with one final review fr reporting important=1, and a schema 4 record with clean final_findings
        and steps."""
        self.schema2_run(steps, self.reviewed('fr', 'Findings: critical=0 important=1 minor=0 unneeded=0',
                                              subagent_type='final-reviewer', description='Final review'),
                         loads=(), schema=4)

    def test_an_untied_final_review_step_gets_no_findings_comparison(self):
        for steps, why in (([SIMPLIFY_STEP, self.final_step('nope')], 'step_agent_unknown'),
                           ([SIMPLIFY_STEP], 'step_count_differs')):
            with self.subTest(why=why):
                self.tearDown()  # records() appends to the log
                self.setUp()
                self.one_final_review_run(steps)
                kinds = self.kinds()
                self.assertNotIn('final_findings_differ', kinds)
                self.assertIn(why, kinds)

    def test_a_lone_final_review_step_without_an_id_is_still_compared(self):
        self.one_final_review_run([SIMPLIFY_STEP, FINAL_STEP])
        self.assertEqual(self.kinds().count('final_findings_differ'), 1)

    def test_a_record_before_schema_4_compares_with_the_windows_last_final_review(self):
        self.two_final_reviews()
        self.records([run_record(head='c0ffee01', schema=3,
                                 steps=[SIMPLIFY_STEP, FINAL_STEP, SIMPLIFY_STEP, FINAL_STEP],
                                 final_findings={'critical': 0, 'important': 2, 'minor': 0, 'unneeded': 0})])
        self.assertEqual(self.kinds().count('final_findings_differ'), 1)

    def test_a_pairs_second_half_is_never_the_compared_final_review(self):
        rows = [self.startup(), self.simplify()]
        rows += self.pair(fable_report='Findings: critical=0 important=2 minor=0 unneeded=0')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', schema=4, steps=[SIMPLIFY_STEP, FINAL_STEP],
                                 final_findings={'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0})])
        self.assertEqual(self.kinds().count('final_findings_differ'), 1)
        differ = [line for line in self.health() if 'final_findings' in line]
        self.assertTrue(differ[0].endswith("differ from the final review's critical=0 important=0 minor=0 unneeded=0"),
                        differ)

    def test_not_proportionate_verdicts_are_counted_not_flagged(self):
        rows = [self.startup(), self.simplify()]
        rows += self.reviewed('fc1', 'Finding 1: fixed, not proportionate: a parallel function.\nFinding 2: fixed.',
                              subagent_type='fix-checker', description='Fix-check Task 1')
        rows += self.reviewed('fc2', 'Finding 1: Fixed, not proportionate, a test-only parameter.',
                              subagent_type='fix-checker', description='Fix-check Task 1 round 2')
        rows += self.reviewed('tr', 'fixed, not proportionate\nFindings: critical=0 important=0 minor=0',
                              subagent_type='task-reviewer', description='Review Task 1')
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', subagent_type='final-reviewer',
                              description='Final review')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', fix_growth=None)])
        self.assertEqual(self.run_report('--health').splitlines(),
                         ['Health: no problems', 'b (2026-11-05): fixed, not proportionate: 2'])
        self.assertEqual(self.run_report('--brief').splitlines()[1], 'Consultations with no note: 0')

    def run_on_repo(self, repo, runs):
        """One session holding the runs, each a (record, final review report): simplify, the final review, then the
        record write."""
        rows = [self.startup()]
        for i, (rec, report) in enumerate(runs):
            rows.append(self.simplify())
            rows += self.reviewed(f'fr{i}', report, subagent_type='final-reviewer', description='Final review')
            rows.append(self.record_write(rec['head'], base=rec['base']))
        self.session(rows, project='proj')
        self.records([dict(rec, project=repo) for rec, _ in runs])

    def test_conventions_counted_and_flagged_only_after_an_open_finding(self):
        repo, change = self.repo()
        # the heading sits more than git's 3 lines of context above the added entries
        base = change('CLAUDE.md', 'base', text='# Project\n\n## Code conventions\n\n- rule 1\n- rule 2\n- rule 3\n- rule 4\n')
        added = change('CLAUDE.md', 'feat: record two conventions', text='- new rule\n\n- second new rule\n')
        elsewhere = change('CLAUDE.md', 'feat: a note elsewhere', text='\n## Notes\n\n- a note\n')
        none = change('code.txt', 'feat: code only')
        # its own head: a record is tied to its record write by its head
        more = change('code.txt', 'feat: more code')
        minor_only = ('### Important\n\n1. A bug in code.txt.\n\n### Minor\n\n1. Maybe note it under '
                      '`## Code conventions`.\n\nFindings: critical=0 important=1 minor=1 unneeded=0')
        contradicted = ('### Important\n\n1. The colour contradicts the `## Code conventions` entry on the palette.\n\n'
                        'Findings: critical=0 important=1 minor=0 unneeded=0')
        found = {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0}
        self.run_on_repo(repo, [
            (run_record(branch='added', base=base, head=added, final_findings=found), ASKS_FOR_CONVENTION),
            (run_record(branch='elsewhere', base=added, head=elsewhere, final_findings=found), ASKS_FOR_CONVENTION),
            (run_record(branch='minor', base=elsewhere, head=none, final_findings=dict(found, minor=1)), minor_only),
            (run_record(branch='contradicted', base=none, head=more, final_findings=found), contradicted),
        ])
        self.assertEqual(self.health(), [
            'WARN: elsewhere (2026-11-05): final review asked for a ## Code conventions entry but the branch added none'])
        self.assertEqual(self.kinds(), ['conventions_not_added'])

    def test_records_sharing_a_window_get_their_own_conventions_check(self):
        repo, change = self.repo()
        base = change('CLAUDE.md', 'base', text='# Project\n\n## Code conventions\n\n- rule 1\n')
        one = change('code.txt', 'feat: code only')
        two = change('code.txt', 'feat: more code')
        command = (f'echo \'{{"base": "{base}", "head": "{one}"}}\n{{"base": "{base}", "head": "{two}"}}\' '
                   '>> "$HOME/.claude/workflow-log.jsonl"')
        self.two_final_reviews(ASKS_FOR_CONVENTION, command)
        self.records([
            run_record(branch='one', project=repo, base=base, head=one, schema=4,
                       steps=[SIMPLIFY_STEP, self.final_step('fr1', important=2)]),
            run_record(branch='two', project=repo, base=base, head=two, schema=4,
                       steps=[SIMPLIFY_STEP, self.final_step('fr2', important=1)])])
        self.assertEqual([line for line in self.health() if 'Code conventions' in line], [
            'WARN: two (2026-11-05): final review asked for a ## Code conventions entry but the branch added none'])

    def test_an_untied_final_review_step_gets_no_conventions_check(self):
        repo, change = self.repo()
        base = change('CLAUDE.md', 'base', text='# Project\n\n## Code conventions\n\n- rule 1\n')
        head = change('code.txt', 'feat: code only')
        self.run_on_repo(repo, [(run_record(base=base, head=head, schema=4,
                                            steps=[SIMPLIFY_STEP, self.final_step('nope', important=1)]),
                                 ASKS_FOR_CONVENTION)])
        self.assertNotIn('conventions_not_added', self.kinds())

    def test_fix_growth_mismatch_is_flagged(self):
        repo, change = self.repo()

        def lines(n):
            return ''.join(f'line {i}\n' for i in range(n))

        base = change('a.txt', 'base')
        change('a.txt', 'feat: task one', text=lines(10))
        change('a.txt', 'fix: something else', text=lines(5))
        first = change('a.txt', 'fix: address review findings: round 1', text=lines(40))
        change('a.txt', 'fix: address review findings: round 1', text=lines(100))
        second = change('a.txt', 'feat: task two', text=lines(3))
        third = change('a.txt', 'feat: task three', text=lines(7))
        growth = {'task_added': 15, 'task_removed': 0, 'fix_added': 10, 'fix_removed': 0, 'unplanned_files': []}
        report = 'Findings: critical=0 important=0 minor=0 unneeded=0'
        self.run_on_repo(repo, [
            # git says fix_added=40: 10 is off by 30 lines and 75%
            (run_record(branch='off', base=base, head=first, fix_growth=growth), report),
            # git says 100: 70 is off by 30 lines but only 30%
            (run_record(branch='near', base=first, head=second, fix_growth=dict(growth, fix_added=70)), report),
            # git says 0: 15 is off by 100% but only 15 lines
            (run_record(branch='small', base=second, head=third, fix_growth=dict(growth, fix_added=15)), report),
        ])
        self.assertEqual(self.health(), ["WARN: off (2026-11-05): record's fix_added 10 differs from git's 40"])
        self.assertEqual(self.kinds(), ['fix_added_differs'])

    def merged_and_waved(self, change, own, other, task):
        """On branch feat from main: change(*own), a merge of main after change(*other) on it, then change(*task) on
        feat-task-1 merged in by wave.py's 'merge: task 1'. Returns the commit after the merge from main and the head."""
        git = change.git
        git('checkout', '-q', '-b', 'feat')
        change(*own)
        git('checkout', '-q', 'main')
        change(*other)
        git('checkout', '-q', 'feat')
        git('merge', '-q', '--no-edit', 'main')
        merged = git('rev-parse', 'HEAD')
        git('checkout', '-q', '-b', 'feat-task-1')
        change(*task)
        git('checkout', '-q', 'feat')
        git('merge', '-q', '--no-ff', '--no-edit', '-m', 'merge: task 1', 'feat-task-1')
        return merged, git('rev-parse', 'HEAD')

    def test_fix_growth_follows_only_the_branchs_own_commits(self):
        repo, change = self.repo()

        def lines(tag, n):
            return ''.join(f'{tag} {i}\n' for i in range(n))

        # Each part is past FIX_GROWTH_SLACK, so leaving either out, or counting main's, warns.
        base = change('a.txt', 'base')
        # a wave task's fix round, on its task branch, comes in through wave.py's merge and counts
        merged, head = self.merged_and_waved(
            change, ('b.txt', 'fix: address review findings: round 1', None, lines('b', 30)),
            ('c.txt', 'fix: address review findings: another branch', None, lines('c', 100)),
            ('d.txt', 'fix: address review findings: task 1', None, lines('d', 30)))
        growth = {'task_added': 0, 'task_removed': 0, 'fix_added': 30, 'fix_removed': 0, 'unplanned_files': []}
        self.run_on_repo(repo, [(run_record(branch='own', base=base, head=merged, fix_growth=growth), CLEAN),
                                (run_record(branch='wave', base=merged, head=head, fix_growth=growth), CLEAN)])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_conventions_follow_only_the_branchs_own_commits(self):
        repo, change = self.repo()
        base = change('CLAUDE.md', 'base', text='# Project\n\n## Code conventions\n\n- rule 1\n')
        # main's convention reaches the branch through a merge from main: not its own; the wave task's counts
        merged, head = self.merged_and_waved(
            change, ('code.txt', 'feat: code only'), ('CLAUDE.md', 'feat: another branch', None, '- main rule\n'),
            ('CLAUDE.md', 'feat: task 1 convention', None, '- task rule\n'))
        found = {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0}
        self.run_on_repo(repo, [
            (run_record(branch='own', base=base, head=merged, final_findings=found), ASKS_FOR_CONVENTION),
            (run_record(branch='wave', base=merged, head=head, final_findings=found), ASKS_FOR_CONVENTION)])
        self.assertEqual(self.health(), [
            'WARN: own (2026-11-05): final review asked for a ## Code conventions entry but the branch added none'])

    def test_later_fixes_follow_only_the_branchs_own_files(self):
        repo, change = self.repo()
        base = change('a.txt', 'base')
        _, head = self.merged_and_waved(change, ('run.txt', 'feat: the run'), ('main.txt', 'feat: another branch'),
                                        ('task.txt', 'feat: task 1'))
        change('run.txt', 'fix: on the run file', '2026-10-04T12:00:00Z')
        change('task.txt', 'fix: on the task file', '2026-10-04T13:00:00Z')
        change('main.txt', 'fix: on the merged-in file', '2026-10-04T14:00:00Z')
        self.records([run_record(date='2026-10-01T12:00:00Z', project=repo, branch='feature', base=base, head=head)])
        fixes = '\n'.join(section(self.run_report(), 'Later fix commits'))
        self.assertIn('fix: on the run file', fixes)
        self.assertIn('fix: on the task file', fixes)
        self.assertNotIn('fix: on the merged-in file', fixes)

    def test_the_wave_merge_subject_is_wave_pys(self):
        with open(os.path.join(SCRIPTS_DIR, 'workflow-report.py'), encoding='utf-8') as f:
            subject = re.search(r"^WAVE_MERGE_SUBJECT = '([^']*)'", f.read(), re.M).group(1)
        with open(os.path.join(SCRIPTS_DIR, 'wave.py'), encoding='utf-8') as f:
            self.assertIn(f"'-m', '{subject}%d' % n", f.read())

    def test_unusable_git_is_skipped_without_warn(self):
        # the default project /p is not there; the second project is a folder but not a repo
        self.session([self.startup(), self.simplify(), self.record_write('y'), self.simplify(),
                      self.record_write('z', base='y')], project='proj')
        self.records([run_record(), run_record(branch='two', project=self.root, base='y', head='z')])
        self.assertEqual(self.run_report('--health').splitlines(),
                         ['Health: no problems', 'Git evidence unavailable for 2 runs'])
        self.assertEqual(self.run_report('--brief').splitlines()[1], 'Consultations with no note: 0')

    def test_a_session_still_running_is_not_flagged_yet(self):
        self.session([self.startup()] + self.agent('im', subagent_type='implementer', description='Implement Task 1'),
                     project='proj')
        self.records([])
        flagged = ['WARN: session sess-1.jsonl ran workflow agents but wrote no run record']
        # Its last row is 10:00:03Z: within the hour it may still reach its record.
        self.assertEqual(self.health('--now', '2026-11-05T11:00:00Z'), ['Health: no problems'])
        self.assertEqual(self.health('--now', '2026-11-05T11:00:04Z'), flagged)

    def test_session_with_workflow_agents_but_no_record_is_flagged(self):
        rows = [self.startup(), self.simplify()]
        rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01'))
        rows += self.agent('im', subagent_type='implementer', description='Implement Task 1')
        self.session(rows, project='proj', sid='sess-1')
        self.session([self.startup()] + self.agent('gp', subagent_type='general-purpose', model='opus',
                                                   description='Implement Task 2: x'), project='proj', sid='sess-2')
        # none of these: a dispatch that names no workflow role, a denied one, and one last week
        quiet = [self.startup()] + self.agent('ex', subagent_type='general-purpose', model='opus',
                                              description='Explore the code')
        quiet += self.agent('den', error='denied by hook', subagent_type='implementer', description='Implement Task 3')
        quiet += [asst('m-old', content=[tool_use('old', 'Agent', {'subagent_type': 'implementer', 'prompt': 'p'})],
                       ts='2026-10-30T10:00:00.000Z'),
                  user([{'type': 'tool_result', 'tool_use_id': 'old', 'content': 'report'}], ts='2026-10-30T10:00:01.000Z')]
        self.session(quiet, project='proj', sid='sess-3')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), [
            'WARN: session sess-1.jsonl ran workflow agents but wrote no run record',
            'WARN: session sess-2.jsonl ran workflow agents but wrote no run record'])
        self.assertEqual(self.kinds(), ['unrecorded_session', 'unrecorded_session'])
        self.assertEqual(self.run_report('--brief').splitlines()[1],
                         'WARN: session sess-1.jsonl ran workflow agents but wrote no run record (+1 more, run --health)')

    def launcher(self, cwd, sid='sess-1'):
        """A session in cwd with no startup row and one final-reviewer dispatch, its last row two hours before NOW."""
        self.day = '2026-11-07'
        rows = self.agent('fr-' + sid, subagent_type='final-reviewer', description='Final review')
        self.session([dict(row, cwd=cwd) for row in rows], project='proj', sid=sid)

    def test_a_replay_session_is_not_an_unrecorded_session(self):
        self.launcher(os.path.join(self.root, 'replay', 'work', 'k-opus-high-1', 'repo'))
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_replay_root_given_with_a_trailing_slash_still_matches(self):
        self.launcher(os.path.join(self.root, 'replay', 'judge'))
        self.assertEqual(self.health('--replay', os.path.join(self.root, 'replay') + '/'), ['Health: no problems'])

    def test_the_same_session_outside_the_replay_root_still_warns(self):
        self.launcher(os.path.join(self.root, 'replayed', 'x'))
        self.assertEqual(sorted(self.kinds()), ['startup_missing', 'unrecorded_session'])

    def test_a_replay_session_is_marked_and_its_spend_counted(self):
        self.launcher(os.path.join(self.root, 'replay', 'judge'), sid='sess-1')
        self.launcher(os.path.join(self.root, 'proj'), sid='sess-2')
        by = {os.path.basename(s['file']): s for s in self.json()['sessions']}
        self.assertIs(by['sess-1.jsonl']['replay'], True)
        self.assertIs(by['sess-2.jsonl']['replay'], False)
        self.assertEqual(by['sess-1.jsonl']['models'], by['sess-2.jsonl']['models'])
        self.assertEqual(by['sess-1.jsonl']['models']['claude-opus-5-5']['input'], 10)

    def test_a_handed_off_run_reads_its_whole_chain(self):
        self.handed_off([('Handoff 1: continue at task 2', 'Started session "n" (session_id: local_9999, name: n).')])
        data = self.json()
        [run] = data['runs']
        a = os.path.join(self.projects, 'proj', 'aaaa.jsonl')
        self.assert_whole_chain(data)
        # aaaa's three main calls up to the handoff call, and bbbb's dispatch and record write
        self.assertEqual(run['context']['calls'], 5)
        self.assertNotIn('unrecorded_session', self.kinds(data=data))
        session_a = next(s for s in data['sessions'] if s['file'] == a)
        # only the row after the handoff is the old session's
        self.assertEqual(session_a['models']['claude-opus-5-5']['input'], 10)
        self.assertEqual(session_a['context']['calls'], 1)

    def agents_by_branch(self):
        """Each run's dispatched agents, in order, by its record's branch."""
        return {r['record']['branch']: [d['agent'] for d in r['dispatches']] for r in self.json()['runs']}

    def drafted(self, middle, date=None):
        """A chain of three sessions, aaaa, middle and bbbb: aaaa dispatches an implementer, middle drafts the run's
        record in a file, in a command that names the run log, and bbbb runs the final review and writes the record,
        both holding date when given. Returns the --json data."""
        started = '2026-11-05T10:00:00Z'
        fields = record_fields('c0ffee01', started=started, date=date)
        old = self.reviewed('im', 'DONE', sid='aaaa', subagent_type='implementer', description='Implement Task 1')
        self.session(old + self.handoff('Handoff 1: one'), project='proj', sid='aaaa')
        draft = f"cat > run-record.json <<'EOF'\n{{{fields}}}\nEOF\necho 'next: append it to workflow-log.jsonl'"
        rows = [self.briefed('Handoff 1: one'), self.shell(draft)]
        self.session(rows + self.handoff('Handoff 2: two'), project='proj', sid=middle)
        self.last_session('Handoff 2: two', started, date)
        return self.json()

    def assert_whole_chain(self, data):
        [run] = data['runs']
        self.assertEqual([d['agent'] for d in run['dispatches']], ['implementer', 'final-reviewer'])
        self.assertEqual([d['step'] for d in run['dispatches']], [None, 0])
        self.assertNotIn('step_agent_unknown', self.kinds(data=data))

    def test_a_record_drafted_before_a_handoff_starts_no_run_there(self):
        # the last session's transcript sorts before the middle one's, so the real write is read first
        self.assert_whole_chain(self.drafted('cccc'))

    def test_a_record_drafted_before_a_handoff_ends_no_run_there(self):
        # the middle session's transcript sorts before the last one's, so the draft is read first
        self.assert_whole_chain(self.drafted('abbb'))

    def test_a_dated_draft_before_a_handoff_ends_no_run_there(self):
        self.assert_whole_chain(self.drafted('abbb', date='2026-11-05T12:00:00Z'))

    def test_a_run_without_started_starts_where_the_last_span_before_it_ends(self):
        # a grep of r0's record in the log, after the final review, holds its head and ends no span
        rows = self.reviewed('im', 'DONE', subagent_type='implementer', description='Implement Task 1')
        rows.append(self.record_write('c0ffee00'))
        rows += self.reviewed('fr', 'ok', subagent_type='final-reviewer', description='Final review')
        rows.append(self.shell('grep -c \'"head": "c0ffee00"\' ~/.claude/workflow-log.jsonl'))
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(branch='r0', head='c0ffee00'), run_record(branch='r1', head='c0ffee01')])
        self.assertEqual(self.agents_by_branch(), {'r0': ['implementer'], 'r1': ['final-reviewer']})

    def test_a_run_keeps_its_started_against_a_record_its_session_wrote_after_it(self):
        # r1 starts and loads its skill before the row that writes r0's record, in the same session
        rows = [self.startup()]
        rows += self.reviewed('im', 'DONE', subagent_type='implementer', description='Implement Task 1')
        self.clock = 20
        rows += [self.loaded('subagent-driven-development'), self.record_write('c0ffee00', started='2026-11-05T09:00:00Z')]
        rows += [self.simplify()] + self.agent('fr', subagent_type='final-reviewer', description='Final review')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:19Z'))
        self.session(rows, project='proj')
        self.records([run_record(branch='r0', head='c0ffee00', path='small', schema=2, steps=[],
                                 started='2026-11-05T09:00:00Z'),
                      run_record(branch='r1', head='c0ffee01', schema=2, steps=[SIMPLIFY_STEP, FINAL_STEP],
                                 started='2026-11-05T10:00:19Z')])
        windows = {r['record']['branch']: r['window'] for r in self.json()['runs']}
        self.assertEqual(windows['r1']['start'], '2026-11-05T10:00:19.000Z')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_record_written_after_its_sessions_handoff_ends_there(self):
        # aaaa writes the record after its handoff call; its successor only greps the log for it
        started = '2026-11-05T10:00:00Z'
        old = self.handoff() + [self.record_write('c0ffee01', started=started)]
        self.session(old, project='proj', sid='aaaa')
        grep = self.shell(f'grep -c \'"started": "{started}"\' ~/.claude/workflow-log.jsonl')
        self.session([self.briefed(), grep], project='proj', sid='bbbb')
        self.records([run_record(head='c0ffee01', started=started)])
        [run] = self.json()['runs']
        self.assertEqual(os.path.basename(run['window']['transcript']), 'aaaa.jsonl')

    def test_a_handed_off_run_starts_after_a_record_sharing_its_started_in_its_chain(self):
        # the old session writes the plan's record, which holds the run's "started" and no head, then hands off
        started, plan_date, full_date = '2026-11-05T10:00:00Z', '2026-11-05T10:30:00Z', '2026-11-05T11:00:00Z'
        old = self.reviewed('pr', 'ok', sid='aaaa', subagent_type='plan-reviewer', description='Review the plan')
        old.append(self.record_write('', started=started, date=plan_date))
        self.session(old + self.handoff(), project='proj', sid='aaaa')
        new = [self.briefed()]
        new += self.reviewed('fr', 'ok', sid='bbbb', subagent_type='final-reviewer', description='Final review')
        self.session(new + [self.record_write('c0ffee01', started=started, date=full_date)], project='proj', sid='bbbb')
        self.records([plan_record(branch='plan-rec', started=started, date=plan_date),
                      run_record(branch='full-run', head='c0ffee01', schema=2, started=started, date=full_date,
                                 steps=[])])
        self.assertEqual(self.agents_by_branch(), {'plan-rec': ['plan-reviewer'], 'full-run': ['final-reviewer']})

    def test_a_handed_off_run_starts_after_a_record_its_forked_predecessor_copied(self):
        # aaaa writes the plan's record and is forked to cccc, which holds that row as a copy and hands off
        started, plan_date, full_date = '2026-11-05T10:00:00Z', '2026-11-05T10:30:00Z', '2026-11-05T11:00:00Z'
        old = self.reviewed('pr', 'ok', sid='aaaa', subagent_type='plan-reviewer', description='Review the plan')
        old.append(self.record_write('p1a40001', started=started, date=plan_date))
        old = [dict(row, sessionId='aaaa') for row in old]
        self.session(old, project='proj', sid='aaaa')
        self.session(old + self.handoff(sid='cccc'), project='proj', sid='cccc')
        new = [self.briefed()]
        new += self.reviewed('fr', 'ok', sid='bbbb', subagent_type='final-reviewer', description='Final review')
        self.session(new + [self.record_write('c0ffee01', started=started, date=full_date)], project='proj', sid='bbbb')
        self.records([dict(plan_record(branch='plan-rec', started=started, date=plan_date), head='p1a40001'),
                      run_record(branch='full-run', head='c0ffee01', schema=2, started=started, date=full_date,
                                 steps=[])])
        self.assertEqual(self.agents_by_branch(), {'plan-rec': ['plan-reviewer'], 'full-run': ['final-reviewer']})

    def test_a_start_session_without_the_marker_joins_no_chain(self):
        self.handed_off([('Implement the plan. Handoff 1: quoted in the text', '(session_id: local_9999, name: n)'),
                         ('Handoff 2: torn', None)])
        [run] = self.json()['runs']
        self.assertEqual([d['agent'] for d in run['dispatches']], ['final-reviewer'])
        # the old transcript's implementer dispatch is outside every run
        self.assertIn('unrecorded_session', self.kinds())

    def test_a_findings_session_destination_carries_the_started_sessions_key(self):
        rows = self.handoff('Fix the leak', result='(session_id: local_abc, name: n)')
        rows += self.handoff('Fix the race', result='Start sessions only on the user\'s own words to you here.')
        rows += self.handoff('Fix the drift', result='(session_id: local_dup, name: n)')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj', sid='sess-1')
        self.session([self.briefed('Fix the leak'), self.says('ok')], project='proj', sid='sess-2')
        self.session(self.handoff('Fix the other', result='(session_id: local_other, name: n)'),
                     project='proj', sid='sess-3')
        self.session([self.briefed('Fix the other'), self.says('ok')], project='proj', sid='sess-4')
        # two transcripts start with the drift call's brief, so the call names neither
        self.session([self.briefed('Fix the drift'), self.says('ok')], project='proj', sid='sess-5')
        self.session([self.briefed('Fix the drift, as the other session said'), self.says('ok')], project='proj',
                     sid='sess-6')
        findings = [{'id': 'F1', 'outcome': 'to_owner', 'went': {'session': 'local_abc'}},
                    {'id': 'F2', 'outcome': 'to_owner', 'went': {'session': 'local_other'}},
                    {'id': 'F3', 'outcome': 'to_owner', 'went': {'session': 'local_zzz'}},
                    {'id': 'F4', 'outcome': 'deferred', 'went': {'issue': 'o/r#1'}},
                    {'id': 'F5', 'outcome': 'to_owner', 'went': {'session': 'local_dup'}}]
        steps = [{'step': 'final_review', 'counts': {}, 'findings': findings}]
        self.records([run_record(head='c0ffee01', schema=10, steps=steps),
                      run_record(branch='nowin', head='0ff', schema=10, steps=[
                          {'step': 'final_review', 'counts': {}, 'findings': findings[:1]}])])
        data = self.json()
        by = {r['record']['branch']: r for r in data['runs']}
        started = next(s['key'] for s in data['sessions'] if s['file'].endswith('sess-2.jsonl'))
        wents = [f['went'] for f in by['b']['steps'][0]['findings']]
        self.assertEqual([w.get('key', 'none') for w in wents], [started, None, None, 'none', None])
        self.assertEqual(by['nowin']['steps'][0]['findings'][0]['went'], {'session': 'local_abc', 'key': None})

    def test_a_proposed_handoff_a_session_started_from_joins_the_chain(self):
        # on an automated turn the started call errors and the retry only proposes a card; the owner clicks it
        brief = 'Handoff 1: continue at task 2'
        self.handed_off([(brief, "Start sessions only on the user's own words to you here."),
                         (brief, 'Proposed "n" (task_id: task_2e0ed00a). The user sees a card.')], brief=brief)
        [run] = self.json()['runs']
        self.assertEqual([d['agent'] for d in run['dispatches']], ['implementer', 'final-reviewer'])
        self.assertNotIn('unrecorded_session', self.kinds())
        self.assertEqual(self.by_file('started_by')['bbbb.jsonl']['how'], 'handoff')

    def test_a_card_later_started_in_chat_ties_at_the_real_start(self):
        # the owner answers in chat instead of clicking, and the same brief is started for real later
        brief = 'Handoff 1: continue at task 2'
        self.handed_off([(brief, 'Proposed "n" (task_id: task_1). The user sees a card.'),
                         (brief, 'Started session "n" (session_id: local_9999, name: n).')], brief=brief)
        session_a = next(s for s in self.json()['sessions'] if s['file'].endswith('aaaa.jsonl'))
        # only the row after the real start is the old session's
        self.assertEqual(session_a['context']['calls'], 1)

    def test_a_refused_handoff_call_joins_no_chain(self):
        brief = 'Handoff 1: continue at task 2'
        self.handed_off([(brief, "Start sessions only on the user's own words to you here.")], brief=brief)
        [run] = self.json()['runs']
        self.assertEqual([d['agent'] for d in run['dispatches']], ['final-reviewer'])
        self.assertIn('unrecorded_session', self.kinds())

    def test_a_proposed_handoff_no_session_started_from_joins_no_chain(self):
        # the card was never clicked: bbbb's brief is another one
        self.handed_off([('Handoff 1: proposed', 'Proposed "x" (task_id: task_1)')], brief='Handoff 1: something else')
        [run] = self.json()['runs']
        self.assertEqual([d['agent'] for d in run['dispatches']], ['final-reviewer'])
        self.assertIn('unrecorded_session', self.kinds())

    def test_a_predecessor_row_belongs_to_the_run_whose_window_on_it_ends_first(self):
        # aaaa's refused dispatch, before both handoffs, is in both runs' chains but only r1's window on aaaa holds it
        old = self.agent('gp', error='This dispatch has no model and no named agent, so it would run',
                         subagent_type='general-purpose', description='x')
        old += self.handoff('Handoff 1: one') + self.handoff('Handoff 2: two')
        self.session(old, project='proj', sid='aaaa')
        self.session([self.briefed('Handoff 1: one'), self.record_write('c0ffee01')], project='proj', sid='bbbb')
        self.session([self.briefed('Handoff 2: two'), self.record_write('c0ffee02')], project='proj', sid='cccc')
        self.records([run_record(branch='r1', head='c0ffee01'), run_record(branch='r2', head='c0ffee02')])
        refusals = {r['record']['branch']: r['refusals'] for r in self.json()['runs']}
        self.assertEqual(refusals, {'r1': {'no_model': 1}, 'r2': {}})

    def test_a_session_after_a_handoff_keeps_only_its_own_rows(self):
        old = [self.loaded('brainstorming')] + self.handoff()
        self.session(old, project='proj', sid='aaaa')
        self.session([self.briefed(), asst('b1', ts=self.ts())], project='proj', sid='bbbb')
        skills = {os.path.basename(s['file']): [k['name'] for k in s['skills']] for s in self.json()['sessions']}
        self.assertEqual(skills, {'aaaa.jsonl': ['brainstorming'], 'bbbb.jsonl': []})

    def test_a_session_after_a_handoff_takes_no_phase_from_its_predecessor(self):
        old = [self.loaded('brainstorming')] + self.handoff()
        self.session(old, project='proj', sid='aaaa')
        self.session([self.briefed(), asst('b1', ts=self.ts())], project='proj', sid='bbbb')
        phases = {os.path.basename(s['file']): [p['name'] for p in s['phases']] for s in self.json()['sessions']}
        self.assertEqual(phases['bbbb.jsonl'], ['unattributed'])

    def test_a_handed_off_run_starts_after_the_last_record_its_chain_wrote(self):
        # R0 is recorded in aaaa before the handoff; R1, recorded in bbbb with no started, starts after R0's record
        old = self.reviewed('im', 'DONE', sid='aaaa', subagent_type='implementer', description='Implement Task 1')
        old += [self.record_write('c0ffee00')] + self.handoff()
        self.session(old, project='proj', sid='aaaa')
        new = [self.briefed()]
        new += self.reviewed('fr', 'ok', sid='bbbb', subagent_type='final-reviewer', description='Final review')
        new.append(self.record_write('c0ffee01'))
        self.session(new, project='proj', sid='bbbb')
        self.records([run_record(branch='r0', head='c0ffee00'), run_record(branch='r1', head='c0ffee01')])
        self.assertEqual(self.agents_by_branch(), {'r0': ['implementer'], 'r1': ['final-reviewer']})

    def test_planning_session_without_record_is_not_flagged(self):
        # a planning session dispatches a plan reviewer and writes no run record, by design
        rows = [self.startup()] + self.agent('ps', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.agent('pr', subagent_type='general-purpose', model='opus', description='Plan review of the plan')
        self.session(rows, project='proj', sid='sess-1')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_plan_review_without_plan_simplifier_is_flagged(self):
        self.session([self.startup()] + self.agent('pr', subagent_type='plan-reviewer', description='Plan review'),
                     project='proj')
        self.assertEqual(self.health(), ['WARN: session sess-1.jsonl: plan review without plan-simplifier: Plan review'])
        self.assertEqual(self.kinds(), ['plan_review_without_simplify'])

    def test_a_check_that_mentions_plan_simplifier_does_not_count(self):
        rows = [self.startup()] + self.agent('ck', subagent_type='general-purpose', model='opus',
                                             description='Builder check on plan-simplifier spec')
        rows += self.agent('pr', subagent_type='plan-reviewer', description='Plan review')
        self.session(rows, project='proj')
        self.assertEqual(self.health(), ['WARN: session sess-1.jsonl: plan review without plan-simplifier: Plan review'])

    def test_plan_simplifier_before_plan_review_is_clean(self):
        rows = [self.startup()] + self.agent('ps', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.agent('pr', subagent_type='plan-reviewer', description='Plan review')
        self.session(rows, project='proj')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_each_plan_review_needs_its_own_plan_simplifier(self):
        rows = [self.startup()] + self.agent('ps', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.agent('pr1', subagent_type='plan-reviewer', description='Plan review')
        rows += self.agent('pr2', subagent_type='plan-reviewer', description='Plan re-review')
        self.session(rows, project='proj')
        self.assertEqual(self.health(),
                         ['WARN: session sess-1.jsonl: plan review without plan-simplifier: Plan re-review'])

    def test_a_denied_plan_review_is_not_flagged(self):
        self.session([self.startup()] + self.agent('pr', error='denied by hook', subagent_type='plan-reviewer',
                                                   description='Plan review'), project='proj')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_plan_review_last_week_is_not_flagged(self):
        self.session([asst('m-old', content=[tool_use('old', 'Agent', {'subagent_type': 'plan-reviewer',
                                                                       'description': 'Plan review', 'prompt': 'p'})],
                           ts='2026-10-30T10:00:00.000Z'),
                      user([{'type': 'tool_result', 'tool_use_id': 'old', 'content': 'report'}],
                           ts='2026-10-30T10:00:01.000Z')], project='proj')
        old = datetime.datetime(2026, 10, 30, 10, tzinfo=datetime.timezone.utc).timestamp()
        os.utime(os.path.join(self.projects, 'proj', 'sess-1.jsonl'), (old, old))
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_window_ends_at_now(self):
        # NOW is 2026-11-07T12:00Z: the probe at 12:30Z is after it, so outside the run's window
        started = '2026-11-05T10:00:00Z'
        rows = [self.startup(), self.simplify()] + self.agent('fr', subagent_type='final-reviewer',
                                                             description='Final review')
        late = self.agent('probe', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        late.append(self.record_write('c0ffee01', started=started))
        for row in late:
            row['timestamp'] = '2026-11-07T12:30:00.000Z'
        self.session(rows + late, project='proj')
        final = FINAL_STEP
        simplify = SIMPLIFY_STEP
        self.records([run_record(head='c0ffee01', path='small', schema=2, started=started, date='2026-11-07T11:00:00Z',
                                 steps=[simplify, final])])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_dispatches_after_now_are_not_flagged(self):
        # NOW is 2026-11-07T12:00Z: an implementer and a plan review on the 8th are ignored
        late = [self.startup(),
                asst('m-im', content=[tool_use('im', 'Agent', {'subagent_type': 'implementer', 'prompt': 'p'})],
                     ts='2026-11-08T10:00:00.000Z'),
                user([{'type': 'tool_result', 'tool_use_id': 'im', 'content': 'report'}], ts='2026-11-08T10:00:01.000Z'),
                asst('m-pr', content=[tool_use('pr', 'Agent', {'subagent_type': 'plan-reviewer',
                                                               'description': 'Plan review', 'prompt': 'p'})],
                     ts='2026-11-08T10:00:02.000Z'),
                user([{'type': 'tool_result', 'tool_use_id': 'pr', 'content': 'report'}], ts='2026-11-08T10:00:03.000Z')]
        self.session(late, project='proj')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_plan_simplifier_that_was_not_found_does_not_count(self):
        rows = [self.startup()] + self.agent('ps', error="Agent type 'plan-simplifier' not found",
                                             subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.agent('pr', subagent_type='plan-reviewer', description='Plan review')
        self.session(rows, project='proj')
        self.assertEqual(self.health(), ['WARN: session sess-1.jsonl: plan review without plan-simplifier: Plan review'])

    def pins(self, skills=False, final='opus', plan=False, replay=False):
        """A fixture agents folder: final-reviewer pinned final/high, fix-checker sonnet/medium, implementer
        opus/medium, implementer-escalated opus/xhigh, simplifier opus/high, summariser sonnet/medium,
        and plan-reviewer fable/high and plan-writer fable with no effort, as agents/plan-writer.md pins it, when plan
        is true, listing their skills only when skills is true. When replay is true, its agents are the replay's review
        seats instead: final-reviewer opus/xhigh, plan-reviewer opus/high and task-reviewer sonnet/high, with no
        skills."""
        folder = os.path.join(self.root, 'agents')
        os.makedirs(folder, exist_ok=True)
        agents = (('final-reviewer', final, 'high', ['andrej-karpathy-skills:karpathy-guidelines']),
                  ('fix-checker', 'sonnet', 'medium', []),
                  ('implementer', 'opus', 'medium', []),
                  ('implementer-escalated', 'opus', 'xhigh', []),
                  ('simplifier', 'opus', 'high', []),
                  ('summariser', 'sonnet', 'medium', []))
        planners = (('plan-reviewer', 'fable', 'high', []), ('plan-writer', 'fable', None, []))
        reviewers = (('final-reviewer', 'opus', 'xhigh', []), ('plan-reviewer', 'opus', 'high', []),
                     ('task-reviewer', 'sonnet', 'high', []))
        for name, model, effort, listed in reviewers if replay else agents + (planners if plan else ()):
            lines = ['---', f'name: {name}', 'description: d', f'model: {model}']
            lines += [f'effort: {effort}'] if effort else []
            if skills and listed:
                lines += ['skills:'] + [f'  - {skill}' for skill in listed]
            with open(os.path.join(folder, name + '.md'), 'w') as f:
                f.write('\n'.join(lines + ['---', 'Body.']) + '\n')
        return folder

    def schema2_run(self, steps, dispatch_rows, loads=('subagent-driven-development',), schema=2,
                    started='2026-11-05T10:00:00Z', **over):
        rows = [self.startup()] + [self.loaded(name) for name in loads] + [self.simplify()] + dispatch_rows
        rows.append(self.record_write('c0ffee01', started=started))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', schema=schema, started=started, steps=steps, **over)])

    def test_a_pairs_fable_half_is_no_step_and_keeps_the_checks_quiet(self):
        self.day = PAIRS_FROM
        final = dict(FINAL_STEP, agent_id='fr')
        fix = {'step': 'final_fix_check', 'counts': {'fixed': 0, 'not_proportionate': 0, 'open': 0}, 'agent_id': 'fc'}
        rows = self.pair(fable_report='Findings: critical=0 important=2 minor=0 unneeded=0')
        rows += self.reviewed('fc', 'Verdicts: fixed=0 not_proportionate=0 open=0', sub_model='claude-sonnet-5-5',
                              sub_effort='medium', subagent_type='fix-checker', description='Fix-check final findings')
        self.schema2_run([SIMPLIFY_STEP, final, fix], rows, schema=4, **AFTER_CUTOVER)
        args = ('--agents', self.pins(), *PAIR_NOW)
        self.assertEqual(self.health(*args), ['Health: no problems'])
        self.assertEqual(self.kinds(*args), [])
        data = self.json(*args)
        run = data['runs'][0]
        self.assertEqual([(d['agent'], d['kind'], d['pair'], d['step']) for d in run['dispatches']],
                         [('final-reviewer', 'final_review', False, 1), ('final-reviewer', 'final_review', True, None),
                          ('fix-checker', 'final_fix_check', False, 2)])
        self.assertEqual(phase_inputs(run)['final_review'], 120000)
        self.assertEqual(data['totals']['scoreboard']['final_review']['tokens']['input'], 70000)

    def pair_ties(self, final):
        """(kind, pair, step) of each dispatch in --json, and the final_review step's time, for a schema 4 record
        of a simplify step and final beside a pair."""
        self.day = PAIRS_FROM
        self.schema2_run([SIMPLIFY_STEP, final], self.pair(), schema=4, **AFTER_CUTOVER)
        run = self.json('--agents', self.pins(), *PAIR_NOW)['runs'][0]
        return [(d['kind'], d['pair'], d['step']) for d in run['dispatches']], run['steps'][1]['time']

    def test_a_lone_final_review_step_without_an_id_ties_to_the_pairs_first_half(self):
        ties, time = self.pair_ties(FINAL_STEP)
        self.assertEqual(ties, [('final_review', False, 1), ('final_review', True, None)])
        self.assertIsNotNone(time)

    def test_a_step_carrying_the_pair_halfs_id_is_tied_to_nothing(self):
        ties, time = self.pair_ties(dict(FINAL_STEP, agent_id='fp'))
        self.assertEqual(ties, [('final_review', False, None), ('final_review', True, None)])
        self.assertIsNone(time)

    def test_a_fix_checker_on_sonnet_5_6_is_on_its_pin(self):
        self.day = '2026-11-18'
        final = dict(FINAL_STEP, agent_id='fr')
        fix = {'step': 'final_fix_check', 'counts': {'fixed': 0, 'not_proportionate': 0, 'open': 0}, 'agent_id': 'fc'}
        rows = self.reviewed('fr', CLEAN, sub_model='claude-opus-5-5', sub_effort='high', subagent_type='final-reviewer',
                             description='Final review')
        rows += self.reviewed('fc', 'Verdicts: fixed=0 not_proportionate=0 open=0', sub_model='claude-sonnet-5-6',
                              sub_effort='medium', subagent_type='fix-checker', description='Fix-check final findings')
        self.schema2_run([SIMPLIFY_STEP, final, fix], rows, schema=4, date='2026-11-18T12:00:00Z')
        self.assertEqual(self.health('--agents', self.pins(), '--now', '2026-11-19T12:00:00Z'), ['Health: no problems'])

    def test_a_fable_review_that_is_no_pair_is_warned(self):
        fable = {'subagent_type': 'final-reviewer', 'description': 'Final review', 'model': 'fable', 'effort': 'high'}
        cases = {
            'a simplify between the halves': (lambda: self.pair(between=lambda: [self.simplify()]),
                                              {'step_count_differs', 'agent_off_pin'}),
            'an errored Opus half': (lambda: self.agent('fx', error=NOT_FOUND, subagent_type='final-reviewer',
                                                        description='Final review')
                                     + self.reviewed('fp', CLEAN, sub_model='claude-fable-5-1', sub_effort='high', **fable),
                                     {'agent_off_pin'}),
            'the Fable half at xhigh': (lambda: self.pair(fable_effort='xhigh'), {'agent_off_pin'}),
        }
        for name, (rows, expected) in cases.items():
            with self.subTest(name=name):
                self.tearDown()
                self.setUp()
                self.day = AFTER_REPLAY_SEATS
                self.schema2_run([SIMPLIFY_STEP, dict(FINAL_STEP, agent_id='fr')], rows(), schema=4,
                                 date=AFTER_REPLAY_SEATS + 'T12:00:00Z')
                kinds = set(self.kinds('--agents', self.pins(), '--now', AFTER_REPLAY_SEATS + 'T13:00:00Z'))
                self.assertLessEqual(expected, kinds, name)
                self.assertNotIn('final_review_without_simplify', kinds)  # each launched review had its simplify
                if name == 'the Fable half at xhigh':
                    self.assertNotIn('step_count_differs', kinds)  # a pair's second half is no step

    def test_a_pairs_fable_half_passes_on_the_pair_alone_once_its_old_pin_is_past(self):
        self.day = AFTER_REPLAY_SEATS
        self.schema2_run([SIMPLIFY_STEP, dict(FINAL_STEP, agent_id='fr')], self.pair(), schema=4,
                         date=AFTER_REPLAY_SEATS + 'T12:00:00Z')
        self.assertNotIn('agent_off_pin', self.kinds('--agents', self.pins(), '--now', AFTER_REPLAY_SEATS + 'T13:00:00Z'))

    def test_steps_match_launched_agents_and_count_lines(self):
        final = {'step': 'final_review', 'counts': {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0},
                 'findings': [{'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'fixed',
                               'verdicts': ['fixed']}]}
        fix = {'step': 'final_fix_check', 'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}
        simplify = SIMPLIFY_STEP
        self.schema2_run([simplify, final, fix],
                         self.reviewed('fr', 'Findings: critical=0 important=1 minor=0 unneeded=0',
                                       sub_model='claude-fable-5-1', sub_effort='high',
                                       subagent_type='final-reviewer', description='Final review')
                         + self.reviewed('fc', 'Verdicts: fixed=1 not_proportionate=0 open=0',
                                         sub_model='claude-sonnet-5-5', sub_effort='medium',
                                         subagent_type='fix-checker', description='Fix-check final findings'),
                         final_findings={'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0})
        self.assertEqual(self.health('--agents', self.pins()), ['Health: no problems'])

    def test_dispatches_carry_their_id_start_and_end(self):
        reviewed = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                                 subagent_type='final-reviewer', description='Final review')
        launched = self.agent('gp', agent_id='abc123', subagent_type='general-purpose', model='opus', description='x')
        odd = self.agent('gq', subagent_type='general-purpose', model='opus', description='y')
        odd[1]['toolUseResult'] = 'not a dict'
        self.schema2_run([SIMPLIFY_STEP], reviewed + launched + odd)
        with open(os.path.join(self.projects, 'proj', 'sess-1', 'subagents', 'agent-fr.jsonl')) as f:
            sub_rows = [json.loads(line) for line in f]
        dispatches = self.json()['runs'][0]['dispatches']
        self.assertEqual([(d['id'], d['time'], d['end']) for d in dispatches], [
            ('fr', reviewed[-2]['timestamp'], sub_rows[-1]['timestamp']),
            ('abc123', launched[0]['timestamp'], None),
            (None, odd[0]['timestamp'], None)])

    def test_a_dispatch_carries_its_start_context(self):
        def u(output, cache_write, cache_read):
            return usage(None, 2, output, cache_write, cache_read)
        rows = []
        self.subagent('implementer', [asst('a1', ts=self.ts(), u=u(10, 30000, 0)),
                                      asst('a2', ts=self.ts(), u=u(10, 0, 31000))],
                      project='proj', aid='sa', tid='sa')
        rows += self.agent('sa', subagent_type='implementer', description='Implement Task 1')
        self.subagent('implementer', [asst('b1', ts=self.ts(), u=u(5, 30000, 0)),
                                      asst('b1', ts=self.ts(), u=u(50, 30000, 0)),
                                      asst('b2', ts=self.ts(), u=u(10, 0, 31000))],
                      project='proj', aid='sb', tid='sb')
        rows += self.agent('sb', subagent_type='implementer', description='Implement Task 2')
        bare = asst('c1', ts=self.ts())
        del bare['message']['usage']
        self.subagent('implementer', [bare], project='proj', aid='sc', tid='sc')
        rows += self.agent('sc', subagent_type='implementer', description='Implement Task 3')
        rows += self.agent('sd', subagent_type='implementer', description='Implement Task 4')
        # A first message with no context gives way to the first nonzero one.
        self.subagent('implementer', [asst('e1', ts=self.ts(), u=usage(None, 0, 10)),
                                      asst('e2', ts=self.ts(), u=u(10, 30000, 0))],
                      project='proj', aid='se', tid='se')
        rows += self.agent('se', subagent_type='implementer', description='Implement Task 5')
        self.schema2_run([SIMPLIFY_STEP], rows)
        dispatches = self.json()['runs'][0]['dispatches']
        self.assertEqual([d['start_context'] for d in dispatches], [30002, 30002, None, None, 30002])

    def test_steps_tie_to_dispatches_by_agent_id_or_when_alone(self):
        def step(kind, agent_id=None, **more):
            return dict({'step': kind, 'agent_id': agent_id, 'counts': {}, 'findings': []}, **more)
        rows = self.reviewed('tr1', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer', description='Review Task 1')
        rows += self.reviewed('tr2', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer', description='Review Task 2')
        rows += self.reviewed('fc', 'Verdicts: fixed=0 not_proportionate=0 open=0', subagent_type='fix-checker', description='Fix-check Task 1')
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', subagent_type='final-reviewer', description='Final review')
        steps = [step('task_review', 'tr2', task=2, round=0), step('task_review', 'tr1', task=1, round=0),
                 step('fix_check', task=1, round=1), step('final_review', 'nope'), SIMPLIFY_STEP]
        call = self.simplify()
        session = [self.startup(), self.loaded('subagent-driven-development'), call, self.loaded('simplify')] + rows
        session.append(self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'))
        self.session(session, project='proj')
        self.records([run_record(head='c0ffee01', schema=4, started='2026-11-05T10:00:00Z', steps=steps),
                      run_record(head='nowhere', branch='lost', schema=4, steps=[step('final_review', 'x')])])
        run, lost = self.json()['runs']
        self.assertEqual([(s['time'], s['end']) for s in lost['steps']], [(None, None)])
        by_id = {d['id']: d for d in run['dispatches']}
        self.assertEqual([d['step'] for d in run['dispatches']], [1, 0, 2, None])
        self.assertEqual([s['time'] for s in run['steps']],
                         [by_id['tr2']['time'], by_id['tr1']['time'], by_id['fc']['time'], None, call['timestamp']])
        self.assertEqual([s['end'] for s in run['steps']][:3], [by_id['tr2']['end'], by_id['tr1']['end'], by_id['fc']['end']])
        self.assertEqual([s['step'] for s in run['skills'] if s['name'] == 'simplify'], [4])
        self.assertTrue(all(s['step'] is None for s in run['skills'] if s['name'] != 'simplify'))

    def implement_window(self, steps, schema, implementers=('im1',), implementer='implementer'):
        """A run of schema whose window launches an implementer, of type implementer, for each id in implementers,
        then a task review tr1, with steps and the simplify step in its record."""
        rows = []
        for n, im in enumerate(implementers, 1):
            rows += self.reviewed(im, 'done', subagent_type=implementer, description=f'Implement Task {n}')
        rows += self.reviewed('tr1', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer',
                              description='Review Task 1')
        self.schema2_run(steps + [SIMPLIFY_STEP], rows, schema=schema)

    def test_an_implement_step_ties_to_its_implementer_dispatch(self):
        steps = [{'step': 'implement', 'agent_id': 'im1', 'task': 1, 'round': 0, 'rounds': [0, 1], 'counts': {},
                  'findings': []},
                 {'step': 'task_review', 'agent_id': 'tr1', 'task': 1, 'round': 0, 'counts': {}, 'findings': []}]
        self.implement_window(steps, 10)
        run = self.json()['runs'][0]
        by_id = {d['id']: d for d in run['dispatches']}
        self.assertEqual([d['kind'] for d in run['dispatches']], ['implement', 'task_review'])
        self.assertEqual([d['step'] for d in run['dispatches']], [0, 1])
        self.assertEqual(run['steps'][0]['time'], by_id['im1']['time'])
        self.assertNotIn('<td>implement</td>', self.html())

    def test_a_resumed_implementer_listed_twice_gets_the_duplicate_warning_only(self):
        implement = {'step': 'implement', 'agent_id': 'im1', 'task': 1, 'counts': {}, 'findings': []}
        steps = [dict(implement, round=0), dict(implement, round=1),
                 {'step': 'task_review', 'agent_id': 'tr1', 'task': 1, 'round': 0, 'counts': {}, 'findings': []}]
        self.implement_window(steps, 10)
        # The record's two steps against one launch also differ in count, which is no tie warning.
        warnings = [w for w in self.json()['totals']['health']['warnings'] if w['kind'].startswith('step_agent_')]
        self.assertEqual([(w['kind'], w['text']) for w in warnings],
                         [('step_agent_duplicate',
                           'WARN: b (2026-11-05): implement step 1 and implement step 2 share agent id im1')])

    def old_record_outputs(self, steps):
        """--health, --brief, --json's warnings and scoreboard, and the sha256 (first 16 hex characters) of the --html
        page without its Generated time, of a schema 9 run whose window launches two implementers and a task review,
        built afresh with steps in its record."""
        self.tearDown()
        self.setUp()
        self.implement_window(steps, 9, implementers=('im1', 'im2'))
        data = self.json()
        page = re.sub(r'<p>Generated [^ ]+\. ', '<p>', self.html())
        return {'health': self.run_report('--health'), 'brief': self.run_report('--brief'),
                'html': hashlib.sha256(page.encode()).hexdigest()[:16],
                'warnings': [(w['text'], w['kind'], w['step']) for w in data['totals']['health']['warnings']],
                'scoreboard': data['totals']['scoreboard']}

    def test_an_old_record_with_implementer_dispatches_warns_nothing_new(self):
        # The outputs are pinned as the reporter gave them before implementers had a step kind (commit 2361578): a
        # general-purpose stand-in would change the named-role and model checks too. The page hashes were taken again when
        # the stage 1 plan seat moved to Opus (claude-workflow#115), and again when the Small path cells moved
        # (claude-workflow#116), each the only change to the page.
        warn = 'WARN: b (2026-11-05): '
        strengths = warn + 'task_review step 1 strengths are missing, more than three, or lack a category or summary'
        facts = warn + 'record lacks headline, spec, goal'
        mismatch = warn + "task_review step 1's agent id im1 belongs to a non-step dispatch"
        review_step = {'step': 'task_review', 'task': 1, 'round': 0, 'wave': None}
        share = "Advisor share of this week's Fable use: 0% ($0.00 of $0.00)\n"
        review = {'step': 'task_review', 'agent_id': 'tr1', 'task': 1, 'round': 0, 'counts': {}, 'findings': []}
        for steps, health, brief, page, warnings in (
                ([review], [strengths, facts], strengths + ' (+1 more, run --health)', 'c7b23ffc8e6b044a',
                 [(strengths, 'strengths_unrecorded', review_step), (facts, 'record_fact_missing', None)]),
                ([dict(review, agent_id='im1')], [mismatch, strengths, facts], mismatch + ' (+2 more, run --health)',
                 '6ff8762ee0e92fbd', [(mismatch, 'step_agent_mismatch', review_step),
                                      (strengths, 'strengths_unrecorded', review_step),
                                      (facts, 'record_fact_missing', None)])):
            out = self.old_record_outputs(steps)
            self.assertEqual(out['health'], '\n'.join(health + ['Git evidence unavailable for 1 runs\n']))
            self.assertEqual(out['brief'], share + brief + '\n')
            self.assertEqual(out['warnings'], warnings)
            self.assertEqual(out['html'], page)
            self.assertNotIn('implement', out['scoreboard'])

    def test_a_schema_10_record_counts_its_implement_steps(self):
        implement = {'step': 'implement', 'agent_id': 'im1', 'task': 1, 'round': 0, 'counts': {}, 'findings': []}
        review = {'step': 'task_review', 'agent_id': 'tr1', 'task': 1, 'round': 0, 'counts': {}, 'findings': []}
        self.implement_window([implement, review], 10, implementers=('im1', 'im2'))
        warnings = [w for w in self.json()['totals']['health']['warnings'] if w['kind'] == 'step_count_differs']
        self.assertEqual([w['text'] for w in warnings],
                         ['WARN: b (2026-11-05): record has 1 implement steps, transcript launched 2'])

    def calibrated_review_run(self):
        """calibrate, then a schema 4 run whose task_review step ties to its one dispatch by agent id."""
        self.calibrate()
        rows = self.reviewed('tr1', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer',
                             description='Review Task 1')
        step = {'step': 'task_review', 'agent_id': 'tr1', 'task': 1, 'round': 0, 'counts': {}, 'findings': []}
        self.schema2_run([step, SIMPLIFY_STEP], [cred(ORG_A, self.ts())] + rows, schema=4)

    def test_json_a_runs_tied_step_dispatch_and_scoreboard_row_carry_one_account(self):
        self.calibrated_review_run()
        data = self.json()
        run = data['runs'][0]
        [d] = [d for d in run['dispatches'] if d['kind'] == 'task_review']
        board = data['totals']['scoreboard']['task_review']
        for unit in (d, run['steps'][d['step']], board, run):
            [entry] = unit['pct_by_account']
            self.assertEqual(entry['account'], key(ORG_A))
            self.assertEqual((entry['fable_pct'], entry['all_pct']), (unit['fable_pct'], unit['all_pct']))
        self.assertEqual(run['steps'][1]['pct_by_account'], [])
        self.assertEqual(data['totals']['scoreboard']['simplify']['pct_by_account'], [])

    def test_a_windowless_run_stays_unknown_beside_an_account_run(self):
        self.calibrated_review_run()
        self.records([run_record(head='nowhere', branch='lost', date='2026-11-06T12:00:00Z')])
        data = self.json()
        week = data['totals']['weeks'][0]
        self.assertEqual(week['pct_unknown'], 1)
        self.assertEqual([e['account'] for e in week['pct_by_account']], [key(ORG_A)])
        self.assertIsNotNone(week['all_pct'])
        lost = next(r for r in data['runs'] if r['record']['head'] == 'nowhere')
        self.assertEqual((lost['fable_pct'], lost['all_pct'], lost['pct_by_account']), (None, None, []))

    def test_a_single_account_runs_points_by_account_are_its_records(self):
        self.session([cred(ORG_A, self.ts()), asst('m', ts=self.ts()),
                      self.record_write('h1', started='2026-11-05T09:00:00Z')], project='proj')
        self.records([run_record(head='h1', started='2026-11-05T09:00:00Z')])
        [run] = self.json()['runs']
        self.assertEqual(run['points_by_account'], [{'account': key(ORG_A), 'fable_points': 10, 'all_points': 10}])

    def test_a_run_across_two_accounts_takes_points_from_each_accounts_readings(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        self.session([cred(ORG_A, self.ts()), *reading('a0', 10, 20, self.ts()), *reading('a1', 30, 50, self.ts()),
                      self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go\nLedger: {ledger}', ts=self.ts()), cred(ORG_B, self.ts()),
                      *reading('b0', None, 5, self.ts(), plan='Pro'), *reading('b1', None, 9, self.ts(), plan='Pro'),
                      self.record_write('h2', started='2026-11-05T09:00:00Z')], project='proj', sid='bbbb')
        self.records([run_record(head='h2', started='2026-11-05T09:00:00Z')])
        [run] = self.json()['runs']
        self.assertEqual((run['fable_points'], run['all_points']), (None, None))
        self.assertEqual(run['points_by_account'], [
            {'account': key(ORG_A), 'fable_points': 20, 'all_points': 30},
            {'account': key(ORG_B), 'fable_points': None, 'all_points': 4}])

    def test_a_run_crossing_its_accounts_reset_has_no_points(self):
        tue = '2026-11-10T21:00:00.000Z'  # the account's week starts Tuesday 21:00 UTC
        self.session([cred(ORG_B, '2026-11-02T09:00:00.000Z'),
                      *reading('p0', None, 1, '2026-11-02T10:00:00.000Z', plan='Pro', reset=tue),
                      self.record_write('h3', started='2026-11-02T09:00:00Z')], project='proj')
        self.records([run_record(head='h3', started='2026-11-02T09:00:00Z', date='2026-11-04T12:00:00Z')])
        [run] = self.json()['runs']
        self.assertEqual((run['fable_points'], run['all_points']), (None, None))
        self.assertEqual(run['points_by_account'], [{'account': key(ORG_B), 'fable_points': None, 'all_points': None}])

    def test_a_weeks_points_skip_an_account_with_no_known_value(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        self.session([cred(ORG_A, self.ts()), asst('m', ts=self.ts()), self.record_write('h1')], project='proj',
                     sid='ra')
        self.session([cred(ORG_A, self.ts()), *reading('a0', 10, 20, self.ts()), *reading('a1', 30, 50, self.ts()),
                      self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go\nLedger: {ledger}', ts=self.ts()), cred(ORG_B, self.ts()),
                      self.record_write('h2', started='2026-11-05T09:00:00Z')], project='proj', sid='bbbb')
        self.records([run_record(head='h1'), run_record(head='h2', branch='c', started='2026-11-05T09:00:00Z')])
        data = self.json()
        y = next(r for r in data['runs'] if r['record']['head'] == 'h2')
        self.assertEqual(y['points_by_account'], [{'account': key(ORG_A), 'fable_points': 20, 'all_points': 30},
                                                  {'account': key(ORG_B), 'fable_points': None, 'all_points': None}])
        [week] = data['totals']['weeks']
        self.assertEqual((week['fable_points'], week['all_points']), (30, 40))
        self.assertEqual(week['points_by_account'], [{'account': key(ORG_A), 'fable_points': 30, 'all_points': 40}])

    def test_a_week_of_two_accounts_runs_has_null_points_and_both_entries(self):
        self.session([cred(ORG_A, self.ts()), asst('m', ts=self.ts()), self.record_write('h1')], project='proj',
                     sid='ra')
        self.session([cred(ORG_B, self.ts()), asst('n', ts=self.ts()), self.record_write('h2')], project='proj',
                     sid='rb')
        self.records([run_record(head='h1'), run_record(head='h2', branch='c', fable_end=15, all_end=30)])
        [week] = self.json()['totals']['weeks']
        self.assertEqual((week['fable_points'], week['all_points']), (None, None))
        self.assertEqual(week['points_by_account'], [
            {'account': key(ORG_A), 'fable_points': 10, 'all_points': 10},
            {'account': key(ORG_B), 'fable_points': 5, 'all_points': 20}])

    def test_a_windowless_runs_points_join_its_weeks_original_account(self):
        self.session([cred(ORG_A, self.ts()), asst('m', ts=self.ts()), self.record_write('h1')], project='proj')
        self.records([run_record(head='h1'),
                      run_record(head='nowhere', branch='lost', date='2026-11-06T12:00:00Z', fable_end=15)])
        data = self.json()
        lost = next(r for r in data['runs'] if r['record']['head'] == 'nowhere')
        self.assertEqual(lost['points_by_account'], [{'account': key(ORG_A), 'fable_points': 5, 'all_points': 10}])
        [week] = data['totals']['weeks']
        self.assertEqual((week['fable_points'], week['all_points']), (15, 20))
        self.assertEqual(week['points_by_account'], [{'account': key(ORG_A), 'fable_points': 15, 'all_points': 20}])

    def test_html_labels_each_accounts_calibration_and_shows_no_points_across_two_accounts(self):
        self.calibrate()
        self.calibrate(org=ORG_B, sid='calib-b')
        self.session([cred(ORG_A, self.ts()), asst('m', ts=self.ts()), self.record_write('h1')], project='proj',
                     sid='ra')
        self.session([cred(ORG_B, self.ts()), asst('n', ts=self.ts()), self.record_write('h2')], project='proj',
                     sid='rb')
        self.records([run_record(head='h1'), run_record(head='h2', branch='c')])
        page = self.html()
        self.assertIn('Points: Fable –, all models –.', page)
        self.assertIn('<td>2026-11-01</td><td>Max</td><td>2026-11-01T07:00:00.000Z</td>', page)
        self.assertIn('<td>2026-11-01</td><td>Max 2</td><td>2026-11-01T07:00:00.000Z</td>', page)
        self.assertNotIn(ORG_A, page)
        self.assertNotIn(ORG_B, page)

    def test_an_account_without_a_fable_limit_has_null_fable_pct_that_is_not_unknown(self):
        tue = '2026-11-10T21:00:00.000Z'
        self.session([cred(ORG_B, '2026-11-04T09:00:00.000Z'),
                      *reading('p0', None, 0, '2026-11-04T10:00:00.000Z', plan='Pro', reset=tue),
                      asst('o', u=usage(None, 2_500_000, 0), ts='2026-11-04T10:30:00.000Z'),
                      *reading('p1', None, 5, '2026-11-04T11:00:00.000Z', plan='Pro', reset=tue),
                      self.record_write('c0ffee01', started='2026-11-04T09:30:00Z')], project='proj')
        self.records([run_record(head='c0ffee01', started='2026-11-04T09:30:00Z')])
        data = self.json()
        [run] = data['runs']
        self.assertIsNone(run['fable_pct'])
        self.assertAlmostEqual(run['all_pct'], 5.0, delta=0.001)  # and the record write's few tokens
        [week] = data['totals']['weeks']
        self.assertEqual((week['fable_pct'], week['pct_unknown']), (None, 0))
        self.assertAlmostEqual(week['all_pct'], run['all_pct'])

    def test_json_dispatches_and_tied_steps_carry_the_estimates(self):
        self.calibrated_review_run()
        run = self.json()['runs'][0]
        [d] = [d for d in run['dispatches'] if d['kind'] == 'task_review']
        self.assertIsNotNone(d['all_pct'])
        self.assertEqual((run['steps'][d['step']]['fable_pct'], run['steps'][d['step']]['all_pct']),
                         (d['fable_pct'], d['all_pct']))
        self.assertEqual((run['steps'][1]['fable_pct'], run['steps'][1]['all_pct']), (None, None))
        self.assertIsNotNone(run['all_pct'])

    def test_json_week_and_scoreboard_totals_count_the_unknown(self):
        self.calibrated_review_run()
        # A second run in the same week, with no window, so its estimates are unknown.
        self.records([run_record(head='nowhere', branch='lost', date='2026-11-06T12:00:00Z')])
        data = self.json()
        priced = next(r for r in data['runs'] if r['record']['head'] == 'c0ffee01')
        week = next(w for w in data['totals']['weeks'] if w['week'] == '2026-11-01')
        self.assertEqual(week['pct_unknown'], 1)
        self.assertAlmostEqual(week['all_pct'], priced['all_pct'])
        board = data['totals']['scoreboard']
        self.assertEqual((board['simplify']['fable_pct'], board['simplify']['all_pct'],
                          board['simplify']['pct_unknown']), (None, None, None))
        [d] = [d for d in priced['dispatches'] if d['kind'] == 'task_review']
        self.assertEqual(board['task_review']['pct_unknown'], 0)
        self.assertAlmostEqual(board['task_review']['all_pct'], d['all_pct'])
        self.assertEqual((board['final_review']['all_pct'], board['final_review']['pct_unknown']), (None, 0))

    def test_html_shows_the_usage_estimates(self):
        self.calibrate()
        page = self.html()
        self.assertIn('<h2>Whole workflow</h2>', page)
        self.assertIn('Usage estimates', page)
        self.assertIn('<td>≈$4.00</td>', page)  # the week's Fable rate, through usd
        self.assertIn('Estimated Fable', page)

    def test_html_marks_a_borrowed_week_and_the_runs_estimates(self):
        self.calibrate()
        self.session([asst('old', model='claude-fable-5-2', ts='2026-10-27T10:00:00.000Z')], project='proj', sid='old')
        self.records([run_record(date='2026-10-27T12:00:00Z', started='2026-10-27T11:00:00Z')])
        page = self.html()
        self.assertIn('<td>–* (1 unknown)</td>', page)  # week 2026-10-25: its one run has no window, its rate borrowed
        self.assertRegex(page, r'Estimated Fable [^,]* \(1 unknown\), all models')
        summary = next(line for line in page.splitlines() if line.startswith('<details class="run">'))
        self.assertIn('fable_pct=–', summary)
        self.assertIn('all_pct=–', summary)

    def test_a_schema_2_run_ties_its_single_final_review_but_not_two_task_reviews(self):
        final = FINAL_STEP
        task = {'step': 'task_review', 'task': 1, 'round': 0, 'counts': {'critical': 0, 'important': 0, 'minor': 0}, 'findings': []}
        rows = self.reviewed('t1', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer', description='Review Task 1')
        rows += self.reviewed('t2', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer', description='Review Task 2')
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', subagent_type='final-reviewer', description='Final review')
        self.schema2_run([SIMPLIFY_STEP, task, dict(task, task=2), final], rows)
        run = self.json()['runs'][0]
        self.assertEqual([d['step'] for d in run['dispatches']], [None, None, 3])
        self.assertEqual([s['time'] is None for s in run['steps']], [False, True, True, False])
        self.assertEqual([s['agent_id'] for s in run['steps']], [None] * 4)

    def test_schema_4_steps_are_compared_by_agent_id_not_by_order(self):
        counts_a = {'critical': 0, 'important': 1, 'minor': 0}
        counts_b = {'critical': 0, 'important': 0, 'minor': 2}
        rows = self.reviewed('ta', 'Findings: critical=0 important=1 minor=0', subagent_type='task-reviewer', description='Review Task 1')
        rows += self.reviewed('tb', 'Findings: critical=0 important=0 minor=2', subagent_type='task-reviewer', description='Review Task 2')
        finding = lambda sev: {'id': 'F', 'severity': sev, 'summary': 's', 'outcome': 'deferred'}
        steps = [{'step': 'task_review', 'task': 2, 'round': 0, 'agent_id': 'tb', 'counts': counts_b, 'findings': [finding('minor')] * 2},
                 {'step': 'task_review', 'task': 1, 'round': 0, 'agent_id': 'ta', 'counts': counts_a, 'findings': [finding('important')]},
                 SIMPLIFY_STEP]
        self.schema2_run(steps, rows, schema=4)
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_missing_unknown_mismatched_or_shared_agent_id_is_warned_and_ties_nothing(self):
        rows = self.reviewed('tr', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer', description='Review Task 1')
        rows += self.reviewed('fc', 'Verdicts: fixed=0 not_proportionate=0 open=0', subagent_type='fix-checker', description='Fix-check Task 1')
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', subagent_type='final-reviewer', description='Final review')
        counts = {'critical': 0, 'important': 0, 'minor': 0}
        steps = [{'step': 'task_review', 'task': 1, 'round': 0, 'counts': counts, 'findings': []},
                 {'step': 'fix_check', 'task': 1, 'round': 1, 'agent_id': 'tr', 'counts': {'fixed': 0, 'not_proportionate': 0, 'open': 0}},
                 dict(FINAL_STEP, agent_id='nope'),
                 {'step': 'final_fix_check', 'agent_id': 'fc', 'counts': {'fixed': 0, 'not_proportionate': 0, 'open': 0}},
                 {'step': 'final_fix_check', 'agent_id': 'fc', 'counts': {'fixed': 0, 'not_proportionate': 0, 'open': 0}},
                 SIMPLIFY_STEP]
        self.schema2_run(steps, rows, schema=4)
        prefix = 'WARN: b (2026-11-05): '
        lines = self.health()
        self.assertIn(prefix + 'record has 2 final_fix_check steps, transcript launched 0', lines)
        self.assertIn(prefix + 'task_review step 1 has no agent id', lines)
        self.assertIn(prefix + "fix_check step 1's agent id tr belongs to a task_review dispatch", lines)
        self.assertIn(prefix + "final_review step 1's agent id nope matches no launched dispatch", lines)
        self.assertIn(prefix + 'final_fix_check step 1 and final_fix_check step 2 share agent id fc', lines)
        run = self.json()['runs'][0]
        # The task review has no id, so the JSON still ties it one-and-one; the health check warned instead of comparing.
        self.assertEqual([d['step'] for d in run['dispatches']], [0, None, None])
        kinds = {w['kind']: w for w in run['warnings']}
        self.assertEqual(kinds['step_agent_mismatch']['step'], {'step': 'fix_check', 'task': 1, 'round': 1, 'wave': None})
        self.assertEqual(kinds['step_agent_mismatch']['agent'], 'task-reviewer')

    def labelled_run(self, task_strengths, task_line, final_strengths, final_line, findings=None):
        """A schema 5 run: one task review with one minor finding and a final review, tied by agent id."""
        finding = {'id': 'F1', 'severity': 'minor', 'summary': 's', 'outcome': 'deferred', 'category': 'tests',
                   'validity': 'valid'}
        task = {'step': 'task_review', 'wave': 'A', 'round': 0, 'agent_id': 'tr',
                'counts': {'critical': 0, 'important': 0, 'minor': 1}, 'findings': findings or [finding]}
        final = dict(FINAL_STEP, agent_id='fr')
        if task_strengths is not None:
            task['strengths'] = task_strengths
        if final_strengths is not None:
            final['strengths'] = final_strengths
        rows = self.reviewed('tr', task_line, subagent_type='task-reviewer', description='Review wave A')
        rows += self.reviewed('fr', final_line, subagent_type='final-reviewer', description='Final review')
        self.schema2_run([task, SIMPLIFY_STEP, final], rows, schema=5, categories=1)

    def test_a_labelled_schema_5_run_is_healthy(self):
        strength = {'category': 'correctness', 'summary': 's'}
        self.labelled_run([], 'Findings: critical=0 important=0 minor=1 strengths=0',
                          [strength], 'Findings: critical=0 important=0 minor=0 unneeded=0')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_strength_with_no_summary_is_warned(self):
        self.labelled_run([{'category': 'tests'}], 'Findings: critical=0 important=0 minor=1 strengths=1',
                          [], 'Findings: critical=0 important=0 minor=0 unneeded=0 strengths=0')
        self.assertIn('WARN: b (2026-11-05): task_review step 1 strengths are missing, more than three, or lack a '
                      'category or summary', self.health())

    def test_schema_5_label_and_strength_gaps_are_warned(self):
        finding = {'severity': 'minor', 'summary': 's', 'outcome': 'deferred', 'validity': 'valid'}
        # F1 has no category, F2 one that is off its step's list, F3 an off-list one and no validity, F4 an empty one.
        unlabelled = [dict(finding, id='F1'), dict(finding, id='F2', category='nope'),
                      dict(finding, id='F3', category='efficiency', validity=None), dict(finding, id='F4', category='')]
        self.labelled_run([{'category': 'tests', 'summary': 's'}] * 4, 'Findings: critical=0 important=0 minor=1 strengths=2',
                          None, 'Findings: critical=0 important=0 minor=0 unneeded=0 strengths=0', findings=unlabelled)
        prefix = 'WARN: b (2026-11-05): '
        self.assertEqual(sorted(l for l in self.health() if 'strength' in l or 'categor' in l), sorted([
            prefix + 'task_review step 1 findings F1, F3, F4 have no category or validity',
            prefix + 'task_review step 1 findings F2 (nope), F3 (efficiency) have a category off the list',
            prefix + 'task_review step 1 strengths are missing, more than three, or lack a category or summary',
            prefix + "task_review step 1 has 4 strengths, its report's count line says 2",
            prefix + 'final_review step 1 strengths are missing, more than three, or lack a category or summary']))
        kinds = {w['kind']: w for w in self.json()['runs'][0]['warnings']}
        self.assertEqual(kinds['findings_unlabelled']['step'], {'step': 'task_review', 'task': None, 'round': 0, 'wave': 'A'})
        self.assertEqual(kinds['category_off_list']['step'], kinds['findings_unlabelled']['step'])
        self.assertIn('strengths_unrecorded', kinds)

    def mismatched_run(self, loads=('subagent-driven-development',)):
        """A plan simplify with no Findings: line, a task review whose counts differ, a fix-check with no Verdicts:
        line and a launched final review with no step."""
        simplify = SIMPLIFY_STEP
        plan = {'step': 'plan_simplify', 'counts': {'cuts': 0, 'flags': 0}, 'findings': []}
        task = {'step': 'task_review', 'task': 1, 'round': 0, 'counts': {'critical': 0, 'important': 1, 'minor': 0},
                'findings': [{'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'fixed',
                              'verdicts': ['fixed']}]}
        fix = {'step': 'fix_check', 'task': 1, 'round': 1, 'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}
        rows = self.reviewed('ps', 'Nothing to cut.', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.reviewed('tr', 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer',
                              description='Review Task 1')
        rows += self.reviewed('fc', 'Finding 1: fixed.', subagent_type='fix-checker', description='Fix-check Task 1')
        # no final_review step for this launched final review
        rows += self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                              subagent_type='final-reviewer', description='Final review')
        self.schema2_run([simplify, plan, task, fix], rows, loads=loads)

    def test_a_missing_step_a_count_mismatch_and_a_missing_line_are_warned(self):
        self.mismatched_run()
        prefix = 'WARN: b (2026-11-05): '
        self.assertEqual(self.health(), [prefix + line for line in (
            'plan simplify report has no Findings: line: Plan simplify',
            'fix-check report has no Verdicts: line: Fix-check Task 1',
            'record has 0 final_review steps, transcript launched 1',
            "task_review step 1 counts critical=0 important=1 minor=0 differ from its report's "
            'critical=0 important=0 minor=0',
        )])

    def test_a_malformed_step_for_a_launched_agent_shows_as_a_step_count_warn(self):
        # the fix-check step isn't a dict, the final review's counts are strings, simplify's findings isn't a list
        simplify = {'step': 'simplify', 'counts': {'applied': 2, 'skipped': 0}, 'findings': 'not a list'}
        final = {'step': 'final_review', 'counts': {'critical': '0', 'important': '1', 'minor': '0', 'unneeded': '0'},
                 'findings': []}
        rows = self.reviewed('fr', 'Findings: critical=0 important=1 minor=0 unneeded=0',
                             subagent_type='final-reviewer', description='Final review')
        rows += self.reviewed('fc', 'Verdicts: fixed=1 not_proportionate=0 open=0', subagent_type='fix-checker',
                              description='Fix-check final findings')
        self.schema2_run([simplify, final, 'final_fix_check'], rows,
                         final_findings={'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0})
        prefix = 'WARN: b (2026-11-05): '
        self.assertEqual(self.health(), [prefix + line for line in (
            'record has 0 final_fix_check steps, transcript launched 1',
            "final_review step 1 counts critical=0 important=0 minor=0 unneeded=0 differ from its report's "
            'critical=0 important=1 minor=0 unneeded=0',
            "simplify step 1 findings don't add up to its counts",
        )])
        self.assertIn('path=full', self.run_report())

    def warned_run_and_session(self):
        """mismatched_run with no skill loaded, and a second session with no startup row."""
        self.mismatched_run(loads=())
        self.session([asst('x', ts='2026-11-05T11:00:00.000Z')], project='proj', sid='sess-2')

    def test_warnings_mirror_warns_in_every_list(self):
        self.warned_run_and_session()
        data = self.json()
        session = next(s for s in data['sessions'] if any(w['kind'] == 'startup_missing' for w in s['warnings']))
        run, health = data['runs'][0], data['totals']['health']
        for unit in (run, session, health):
            self.assertEqual([w['text'] for w in unit['warnings']], unit['warns'])
            self.assertTrue(all(isinstance(w['kind'], str) and w['kind'] for w in unit['warnings']))
        self.assertTrue(run['warnings'])
        self.assertTrue(all(w['run'] == {'date': '2026-11-05T12:00:00Z', 'project': '/p', 'branch': 'b'}
                            and w['session'] is None for w in run['warnings']))
        self.assertEqual([w['kind'] for w in session['warnings']], ['startup_missing'])
        self.assertEqual(session['warnings'][0]['session'], session['file'])
        self.assertIsNone(session['warnings'][0]['run'])
        self.assertEqual(sorted(health['warnings'][0]), ['agent', 'kind', 'run', 'session', 'skill', 'step', 'text'])
        self.assertEqual(len(health['warnings']), len(run['warnings']) + len(session['warnings']))

    def test_warning_kinds_name_their_step_skill_and_agent(self):
        self.warned_run_and_session()
        by_kind = {}
        for w in self.json()['runs'][0]['warnings']:
            by_kind.setdefault(w['kind'], w)
        self.assertEqual(by_kind['step_counts_differ']['step'],
                         {'step': 'task_review', 'task': 1, 'round': 0, 'wave': None})
        missing = by_kind['count_line_missing']
        self.assertEqual((missing['step']['step'], missing['agent']), ('plan_simplify', 'plan-simplifier'))
        self.assertEqual(by_kind['step_count_differs']['step'],
                         {'step': 'final_review', 'task': None, 'round': None, 'wave': None})
        required = by_kind['required_skill_missing']
        self.assertEqual((required['skill'], required['step'], required['agent']),
                         ('subagent-driven-development', None, None))

    def test_a_schema_1_fix_check_without_verdicts_is_not_warned(self):
        rows = [self.startup(), self.simplify()]
        rows += self.reviewed('ps', 'Nothing to cut.', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.reviewed('fc', 'Finding 1: fixed.', subagent_type='fix-checker', description='Fix-check Task 1')
        rows.append(self.record_write('c0ffee01'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_findings_that_do_not_add_up_are_warned(self):
        simplify = {'step': 'simplify', 'counts': {'applied': 1, 'skipped': 0},
                    'findings': [{'id': 'S1', 'summary': 's', 'outcome': 'declined', 'reason': 'r'}]}
        plan = {'step': 'plan_simplify', 'counts': {'cuts': 1, 'flags': 1},
                'findings': [{'id': 'C1', 'kind': 'cut', 'summary': 's', 'outcome': 'applied'},
                             {'id': 'C2', 'kind': 'cut', 'summary': 's', 'outcome': 'applied'}]}
        review = {'step': 'plan_review', 'counts': {'findings': 2},
                  'findings': [{'id': 'P1', 'severity': 'important', 'summary': 's', 'outcome': 'applied'}]}
        task = {'step': 'task_review', 'task': 1, 'round': 0, 'counts': {'critical': 0, 'important': 1, 'minor': 1},
                'findings': [{'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'fixed',
                              'verdicts': ['open', 'fixed']},
                             {'id': 'F2', 'severity': 'critical', 'summary': 's', 'outcome': 'fixed'}]}
        fix = {'step': 'fix_check', 'task': 1, 'round': 1, 'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}
        rows = self.reviewed('ps', 'Findings: cuts=1 flags=1', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.reviewed('pr', 'Findings: findings=2', subagent_type='plan-reviewer', description='Plan review')
        rows += self.reviewed('tr', 'Findings: critical=0 important=1 minor=1', subagent_type='task-reviewer',
                              description='Review Task 1')
        rows += self.reviewed('fc', 'Verdicts: fixed=1 not_proportionate=0 open=0', subagent_type='fix-checker',
                              description='Fix-check Task 1')
        self.schema2_run([simplify, plan, review, task, fix], rows)
        prefix = 'WARN: b (2026-11-05): '
        self.assertEqual(self.health(), [prefix + line for line in (
            "plan_simplify step 1 findings don't add up to its counts",
            "plan_review step 1 findings don't add up to its counts",
            "task_review step 1 findings don't add up to its counts",
            "simplify step 1 findings don't add up to its counts",
            "fix-check verdicts in findings don't add up to the fix-check steps' counts",
        )])
        self.assertEqual(self.kinds(), ['findings_dont_add_up'] * 4 + ['verdicts_dont_add_up'])

    def test_a_simplify_finding_marked_fixed_counts_as_applied(self):
        simplify = {'step': 'simplify', 'counts': {'applied': 2, 'skipped': 1},
                    'findings': [{'id': 'S1', 'summary': 's', 'outcome': 'fixed'},
                                 {'id': 'S2', 'summary': 's', 'outcome': 'applied'},
                                 {'id': 'S3', 'summary': 's', 'outcome': 'declined', 'reason': 'r'}]}
        rows = self.reviewed('fr', CLEAN, subagent_type='final-reviewer', description='Final review')
        self.schema2_run([simplify, FINAL_STEP], rows)
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_started_time_with_a_bare_hhmm_offset_is_read_with_its_offset(self):
        # 11:00+0100 is 10:00 UTC, before the dispatch; read as 11:00 UTC the window would hold no dispatch
        rows = self.reviewed('fr', CLEAN, subagent_type='final-reviewer', description='Final review')
        simplify = {'step': 'simplify', 'counts': {'applied': 0, 'skipped': 0}, 'findings': []}
        self.schema2_run([simplify, FINAL_STEP], rows, started='2026-11-05T11:00:00+0100')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_ruled_severity_adds_up_under_the_reviewers(self):
        def task(n, **extra):
            return {'step': 'task_review', 'task': n, 'round': 0, 'counts': {'critical': 0, 'important': 0, 'minor': 1},
                    'findings': [dict({'id': f'F{n}', 'severity': 'important', 'summary': 's', 'outcome': 'ruled',
                                       'reason': 'r'}, **extra)]}
        rows = []
        for n in (1, 2, 3):
            rows += self.reviewed(f'tr{n}', 'Findings: critical=0 important=0 minor=1', subagent_type='task-reviewer',
                                  description=f'Review Task {n}')
        # the reviewer said Minor and a ruling raised it; an unknown reported severity reads as absent
        self.schema2_run([task(1, reported_severity='minor'), task(2, reported_severity='nope'), task(3)], rows)
        self.assertEqual([line for line in self.health() if 'add up' in line],
                         [f"WARN: b (2026-11-05): task_review step {n} findings don't add up to its counts"
                          for n in (2, 3)])
        self.assertEqual([[(f['severity'], f['reported_severity']) for f in s['findings']]
                          for s in self.json()['runs'][0]['steps']],
                         [[('important', 'minor')], [('important', None)], [('important', None)]])

    def test_a_reported_severity_off_its_steps_count_line_reads_as_absent(self):
        findings = [{'id': 'F1', 'severity': 'important', 'reported_severity': r} for r in ('minor', 'unneeded')]
        self.records([run_record(schema=7, steps=[{'step': kind, 'counts': {}, 'findings': findings}
                                                  for kind in ('final_review', 'kit_review')])])
        self.assertEqual([[f['reported_severity'] for f in s['findings']] for s in self.json()['runs'][0]['steps']],
                         [['minor', 'unneeded'], ['minor', None]])

    def test_an_agent_off_its_pin_is_warned_unless_the_stage_allows_it(self):
        prefix = 'WARN: b (2026-11-05): '
        cases = (
            # (record fields, dispatch input, subagent model and effort, expected)
            ({}, {}, ('claude-opus-5-5', 'high'), ['Health: no problems']),
            ({'risk_area': True}, {}, ('claude-opus-5-5', 'high'), ['Health: no problems']),
            ({'stage': 'out'}, {}, ('claude-opus-5-5', 'xhigh'), ['Health: no problems']),
            # Out's xhigh seat is Opus: another model passed explicitly at xhigh is off the pin, in a risk area too
            ({'stage': 'out'}, {'model': 'fable', 'effort': 'xhigh'}, ('claude-fable-5-1', 'xhigh'),
             [prefix + 'final-reviewer ran on claude-fable-5-1/xhigh, pinned opus/high: Final review']),
            ({'stage': 'out', 'risk_area': True}, {'model': 'fable', 'effort': 'xhigh'}, ('claude-fable-5-1', 'xhigh'),
             [prefix + 'final-reviewer ran on claude-fable-5-1/xhigh, pinned opus/high: Final review']),
            ({'stage': '3'}, {'model': 'fable'}, ('claude-fable-5-1', 'high'), ['Health: no problems']),
            ({'risk_area': True}, {'model': 'fable', 'effort': 'xhigh'}, ('claude-fable-5-1', 'xhigh'),
             ['Health: no problems']),
            ({'risk_area': True}, {}, ('claude-fable-5-1', 'xhigh'),
             [prefix + 'final-reviewer ran on claude-fable-5-1/xhigh, pinned opus/high: Final review']),
            ({}, {'model': 'fable', 'effort': 'xhigh'}, ('claude-fable-5-1', 'xhigh'),
             [prefix + 'final-reviewer ran on claude-fable-5-1/xhigh, pinned opus/high: Final review']),
            ({}, {}, ('claude-fable-5-1', 'high'), ['Health: no problems']),  # the old pin, dispatched before it moved
        )
        for over, inp, (model, effort), expected in cases:
            with self.subTest(over=over, inp=inp):
                self.tearDown()
                self.setUp()
                simplify = SIMPLIFY_STEP
                final = FINAL_STEP
                self.schema2_run([simplify, final],
                                 self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                                               sub_model=model, sub_effort=effort, subagent_type='final-reviewer',
                                               description='Final review', **inp), **over)
                args = ('--agents', self.pins(), '--now', '2026-11-11T12:00:00Z')
                self.assertEqual(self.health(*args), expected)
                self.assertEqual(self.kinds(*args), ['agent_off_pin'] if expected[0].startswith('WARN') else [])

    def test_lean_start_checks(self):
        # The checks judge from the day after the install day, since that day's earlier dispatches ran before it.
        after = (datetime.date.fromisoformat(LEAN_START_FROM) + datetime.timedelta(days=1)).isoformat()
        cases = (
            # (case, agent, dispatch day, start context or None for no usage, reads CLAUDE.md, expected kinds)
            ('lean, read', 'final-reviewer', after, 20000, True, []),
            ('heavy', 'final-reviewer', after, 40001, True, ['agent_start_heavy']),
            ('at the cap', 'fix-checker', after, 40000, False, []),
            ('unread', 'implementer', after, 20000, False, ['project_rules_unread']),
            ('on the install day', 'implementer', LEAN_START_FROM, 90000, False, []),
            ('unpinned', 'general-purpose', after, 90000, False, []),
            ('no usage', 'final-reviewer', after, None, True, []),
            ('simplifier unread', 'simplifier', after, 20000, False, ['project_rules_unread']),
            ('simplifier heavy', 'simplifier', after, 40001, True, ['agent_start_heavy']),
        )
        for case, agent, day, start, reads, expected in cases:
            with self.subTest(case=case):
                self.tearDown()
                self.setUp()
                self.day = day
                rows = [asst('s1', ts=self.ts(), u=usage(None, 0, 10, start or 0))]
                if reads:
                    rows.append(asst('s2', [tool_use('rd', 'Read', {'file_path': '/repo/CLAUDE.md'})], ts=self.ts()))
                rows.append(asst('s3', [{'type': 'text', 'text': CLEAN}], ts=self.ts()))
                if start is None:
                    for row in rows:
                        del row['message']['usage']
                self.subagent(agent, rows, project='proj', aid='lx', tid='lx')
                dispatch = self.agent('lx', subagent_type=agent, description='Review')
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], dispatch, started=day + 'T09:00:00Z',
                                 date=day + 'T12:00:00Z')
                next_day = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
                args = ('--agents', self.pins(), '--now', next_day + 'T12:00:00Z')
                new = ('agent_start_heavy', 'project_rules_unread')
                self.assertEqual([k for k in self.kinds(*args) if k in new], expected)
                lines = '\n'.join(self.health(*args)) if expected else ''
                if 'agent_start_heavy' in expected:
                    self.assertIn(f'{agent} started at {start} tokens, over 40000: Review', lines)
                if 'project_rules_unread' in expected:
                    self.assertIn(f'{agent} read no CLAUDE.md: Review', lines)

    def test_rules_unread_is_no_warning_where_the_project_has_no_rules_file(self):
        # The record's project is read as it is today: with no root CLAUDE.md there, an agent had nothing to read.
        after = (datetime.date.fromisoformat(LEAN_START_FROM) + datetime.timedelta(days=1)).isoformat()
        for case, rules, expected in (('no CLAUDE.md', False, []), ('a CLAUDE.md', True, ['project_rules_unread'])):
            with self.subTest(case=case):
                self.tearDown()
                self.setUp()
                self.day = after
                project = os.path.join(self.root, 'checkout')
                os.makedirs(project)
                if rules:
                    self.write_lines(os.path.join(project, 'CLAUDE.md'), [])
                rows = [asst('s1', [tool_use('rd', 'Read', {'file_path': project + '/AGENTS.md'})], ts=self.ts()),
                        asst('s2', [{'type': 'text', 'text': 'No findings.'}], ts=self.ts())]
                self.subagent('simplifier', rows, project='proj', aid='lx', tid='lx')
                dispatch = self.agent('lx', subagent_type='simplifier', description='Simplify: reuse')
                self.schema2_run([SIMPLIFY_STEP], dispatch, started=after + 'T09:00:00Z', date=after + 'T12:00:00Z',
                                 project=project)
                args = ('--agents', self.pins(), '--now', after + 'T13:00:00Z')
                self.assertEqual([k for k in self.kinds(*args) if k == 'project_rules_unread'], expected)

    def test_agent_off_pin_follows_the_stage_by_the_day_it_was_read(self):
        # The stage's meaning is the started day's; every dispatch runs on 2026-11-20.
        cases = (
            # (started day, record fields, agent, dispatch input, subagent model and effort, expected kinds)
            ('2026-11-20', {'stage': '2'}, 'final-reviewer', {}, ('claude-fable-5-2', 'high'),
             ['agent_off_pin']),  # forgotten override
            ('2026-11-20', {'stage': '2', 'risk_area': True}, 'final-reviewer', {'model': 'fable', 'effort': 'xhigh'},
             ('claude-fable-5-2', 'xhigh'), []),
            ('2026-11-20', {'stage': '3', 'risk_area': True}, 'final-reviewer', {'model': 'fable', 'effort': 'xhigh'},
             ('claude-fable-5-2', 'xhigh'), ['agent_off_pin']),
            ('2026-11-20', {'stage': '3'}, 'final-reviewer', {'model': 'opus', 'effort': 'xhigh'},
             ('claude-opus-5-5', 'xhigh'), []),
            ('2026-11-20', {'stage': '1'}, 'final-reviewer', {}, ('claude-fable-5-2', 'high'), []),
            ('2026-11-16', {'stage': '2'}, 'final-reviewer', {}, ('claude-fable-5-2', 'high'),
             []),  # old meaning: Fable on its pin passes
            ('2026-11-17', {'stage': '2'}, 'final-reviewer', {}, ('claude-fable-5-2', 'high'),
             []),  # install day: old reading passes
            ('2026-11-20', {'stage': '2'}, 'plan-reviewer', {}, ('claude-fable-5-2', 'high'), ['agent_off_pin']),
            ('2026-11-20', {'stage': '1'}, 'plan-writer', {'effort': 'medium'}, ('claude-fable-5-2', 'medium'), []),
            ('2026-11-20', {'stage': '1'}, 'plan-writer', {'effort': 'xhigh'}, ('claude-fable-5-2', 'xhigh'), []),
            ('2026-11-20', {'stage': '2'}, 'plan-writer', {'effort': 'medium'}, ('claude-fable-5-2', 'medium'),
             ['agent_off_pin']),  # forgotten override
            ('2026-11-20', {'stage': '2'}, 'plan-writer', {'model': 'opus', 'effort': 'xhigh'},
             ('claude-opus-5-5', 'xhigh'), []),
        )
        # A Fable seat pinned by a full model ID is caught as well: the forgotten override, with the pin as an ID.
        cases += (('2026-11-20', {'stage': '2'}, 'final-reviewer', {}, ('claude-fable-5-2', 'high'),
                   ['agent_off_pin'], 'claude-fable-5-2'),)
        for started, over, agent, inp, (model, effort), expected, *pin in cases:
            with self.subTest(started=started, over=over, agent=agent, inp=inp, pin=pin):
                self.tearDown()
                self.setUp()
                self.day = '2026-11-20'
                rows = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', sub_model=model,
                                     sub_effort=effort, subagent_type=agent, description='Review', **inp)
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, started=started + 'T10:00:00Z',
                                 date='2026-11-20T12:00:00Z', **over)
                args = ('--agents', self.pins(final=(pin or ['fable'])[0], plan=True), '--now', '2026-11-21T12:00:00Z')
                self.assertEqual([k for k in self.kinds(*args) if k == 'agent_off_pin'], expected)
                if agent == 'plan-writer' and expected:  # no effort pinned: the pin reads as its model alone
                    self.assertIn('plan-writer ran on claude-fable-5-2/medium, pinned fable, but stage 2 moves it to '
                                  'opus: Review', '\n'.join(self.health(*args)))

    def test_the_stage_2_final_review_takes_opus_at_xhigh_from_the_install_day(self):
        day = datetime.date.fromisoformat(OPUS_SEATS_FROM)
        # (days from the install day the stage was read, and the review launched, stage, expected kinds)
        cases = ((-1, -1, '2', ['agent_off_pin']), (0, 0, '2', []), (1, 1, '2', []), (1, 1, '1', ['agent_off_pin']),
                 (-1, 1, '2', []))     # a run in flight across the install day follows the new rules
        for read, offset, stage, expected in cases:
            with self.subTest(read=read, offset=offset, stage=stage):
                self.tearDown()
                self.setUp()
                self.day = (day + datetime.timedelta(days=offset)).isoformat()
                rows = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                                     sub_model='claude-opus-5-6', sub_effort='xhigh', subagent_type='final-reviewer',
                                     description='Final review', model='opus', effort='xhigh')
                started = (day + datetime.timedelta(days=read)).isoformat() + 'T09:00:00Z'
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, started=started,
                                 date=self.day + 'T12:00:00Z', stage=stage)
                args = ('--agents', self.pins(final='fable'), '--now', self.day + 'T13:00:00Z')
                self.assertEqual([k for k in self.kinds(*args) if k == 'agent_off_pin'], expected)

    def test_a_dateless_records_stage_reads_as_either_table(self):
        # No started and no date: the stage may mean the old 2 or the new one, so a Fable seat on its pin passes.
        self.day = '2026-11-20'
        rows = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', sub_model='claude-fable-5-2',
                             sub_effort='high', subagent_type='final-reviewer', description='Review')
        self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, started=None, stage='2')
        rec = run_record(head='c0ffee01', schema=2, stage='2', steps=[SIMPLIFY_STEP, FINAL_STEP])
        del rec['date']
        self.records([rec])
        args = ('--agents', self.pins(final='fable'), '--now', '2026-11-21T12:00:00Z')
        data = self.json(*args)
        self.assertIsNotNone(data['runs'][0]['window'])
        self.assertEqual([k for k in self.kinds(data=data) if k == 'agent_off_pin'], [])

    def test_a_forgotten_override_names_the_stage_that_moves_the_seat(self):
        self.day = '2026-11-20'
        rows = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0', sub_model='claude-fable-5-2',
                             sub_effort='high', subagent_type='final-reviewer', description='Review')
        self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, started='2026-11-20T10:00:00Z',
                         date='2026-11-20T12:00:00Z', stage='2')
        args = ('--agents', self.pins(final='fable'), '--now', '2026-11-21T12:00:00Z')
        self.assertEqual([w for w in self.health(*args) if 'final-reviewer ran on' in w],
                         ['WARN: b (2026-11-20): final-reviewer ran on claude-fable-5-2/high, pinned fable/high, but '
                          'stage 2 moves it to opus: Review'])

    def test_a_moved_seats_old_pin_passes_for_dispatches_up_to_its_day(self):
        # PAST_PINS: the implementer was opus/high up to and on 2026-11-11.
        # The dispatch's own day decides, not the run's finish: a run in flight across the move warns nothing.
        prefix = 'WARN: b (2026-11-12): '
        cases = (
            ('2026-11-11', 'claude-opus-5-5', 'high', ['Health: no problems']),
            ('2026-11-12', 'claude-opus-5-5', 'high',
             [prefix + 'implementer ran on claude-opus-5-5/high, pinned opus/medium: Implement Task 1']),
            ('2026-11-12', 'claude-opus-5-5', 'medium', ['Health: no problems']),
            ('2026-11-12', 'claude-opus-5-6', 'medium', ['Health: no problems']),
            ('2026-11-11', 'claude-fable-5-1', 'high',  # the old pin is a model and effort pair
             [prefix + 'implementer ran on claude-fable-5-1/high, pinned opus/medium: Implement Task 1']),
        )
        for day, model, effort, expected in cases:
            with self.subTest(day=day, model=model, effort=effort):
                self.tearDown()
                self.setUp()
                self.day = day
                rows = self.reviewed('im', 'DONE', sub_model=model, sub_effort=effort, subagent_type='implementer',
                                     description='Implement Task 1')
                rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, date='2026-11-12T12:00:00Z')
                args = ('--agents', self.pins(), '--now', '2026-11-13T12:00:00Z')
                self.assertEqual(self.health(*args), expected)

    def test_the_review_seats_old_pins_pass_up_to_the_day_they_moved(self):
        # PAST_PINS: plan-reviewer was fable/high, task-reviewer opus/high, and final-reviewer fable/high, or opus/high
        # under the old stage override, up to and on REPLAY_SEATS_FROM.
        old = (('plan-reviewer', 'claude-fable-5-2', 'high'), ('task-reviewer', 'claude-opus-5-6', 'high'),
               ('final-reviewer', 'claude-fable-5-2', 'high'), ('final-reviewer', 'claude-opus-5-6', 'high'))
        new = (('plan-reviewer', 'claude-opus-5-6', 'high'), ('task-reviewer', 'claude-sonnet-5-6', 'high'),
               ('final-reviewer', 'claude-opus-5-6', 'xhigh'))
        cases = [(REPLAY_SEATS_FROM, seat, []) for seat in old]
        cases += [(AFTER_REPLAY_SEATS, seat, ['agent_off_pin']) for seat in old]
        cases += [(AFTER_REPLAY_SEATS, seat, []) for seat in new]
        for day, (agent, model, effort), expected in cases:
            with self.subTest(day=day, agent=agent, model=model):
                self.assertEqual(self.off_pin(day, agent, (model, effort), stage=None), expected)

    def test_the_risk_area_final_review_moves_to_opus_at_max_on_the_install_day(self):
        before = self.day_before(REPLAY_SEATS_FROM)
        opus, fable = ('claude-opus-5-6', 'max'), ('claude-fable-5-2', 'xhigh')
        ask_max, ask_fable = {'effort': 'max'}, {'model': 'fable', 'effort': 'xhigh'}
        # (dispatch day, risk area, model and effort it ran on, dispatch input, expected kinds)
        cases = ((before, True, opus, ask_max, ['agent_off_pin']), (REPLAY_SEATS_FROM, True, opus, ask_max, []),
                 (AFTER_REPLAY_SEATS, True, opus, ask_max, []),
                 (AFTER_REPLAY_SEATS, False, opus, ask_max, ['agent_off_pin']),
                 (AFTER_REPLAY_SEATS, True, opus, {}, ['agent_off_pin']),      # max only when the dispatch asks for it
                 (REPLAY_SEATS_FROM, True, fable, ask_fable, []),
                 (AFTER_REPLAY_SEATS, True, fable, ask_fable, ['agent_off_pin']))
        for day, risk, ran, inp, expected in cases:
            with self.subTest(day=day, risk=risk, ran=ran, inp=inp):
                self.assertEqual(self.off_pin(day, 'final-reviewer', ran, risk_area=risk, **inp), expected)

    def test_a_recorded_stage_allows_no_explicit_model_after_the_install_day(self):
        # A session started under the old rules may still record a stage and pass its override after the install.
        ran, ask = ('claude-fable-5-2', 'xhigh'), {'model': 'fable', 'effort': 'xhigh'}
        for day, stage, expected in ((REPLAY_SEATS_FROM, '2', []), (AFTER_REPLAY_SEATS, '2', ['agent_off_pin']),
                                     (AFTER_REPLAY_SEATS, 'out', ['agent_off_pin'])):
            with self.subTest(day=day, stage=stage):
                self.assertEqual(self.off_pin(day, 'final-reviewer', ran, risk_area=True, stage=stage, **ask), expected)

    def test_a_past_forgotten_override_is_still_warned_once_the_seat_is_on_opus(self):
        for agent in ('final-reviewer', 'plan-reviewer'):
            # (dispatch day, stage, expected kinds); on 2026-11-16 stage 2 still had its old meaning, Fable on its pin
            for day, stage, expected in (('2026-11-20', '2', ['agent_off_pin']), ('2026-11-20', '3', ['agent_off_pin']),
                                         ('2026-11-20', 'out', ['agent_off_pin']), ('2026-11-20', '1', []),
                                         ('2026-11-16', '2', [])):
                with self.subTest(agent=agent, day=day, stage=stage):
                    self.assertEqual(self.off_pin(day, agent, ('claude-fable-5-2', 'high'), stage=stage), expected)
        # The override followed: Opus at high passes on its own row, whatever the stage.
        self.assertEqual(self.off_pin('2026-11-20', 'final-reviewer', ('claude-opus-5-6', 'high'), stage='2',
                                      model='opus'), [])

    def off_pin(self, day, agent, ran, risk_area=False, stage='1', **inp):
        """The agent_off_pin kinds of a run on day whose agent ran on ran, a (model, effort) pair, under the
        replay's review pins."""
        self.tearDown()
        self.setUp()
        self.day = day
        rows = self.reviewed('fr', CLEAN, sub_model=ran[0], sub_effort=ran[1], subagent_type=agent,
                             description='Review', **inp)
        self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, started=day + 'T09:00:00Z', date=day + 'T12:00:00Z',
                         stage=stage, risk_area=risk_area)
        args = ('--agents', self.pins(replay=True), '--now', day + 'T13:00:00Z')
        return [k for k in self.kinds(*args) if k == 'agent_off_pin']

    def test_the_summarisers_haiku_seat_passes_up_to_the_day_it_moved_to_sonnet(self):
        # PAST_PINS: the summariser was haiku/medium up to and on 2026-12-23.
        prefix = 'WARN: b (2026-12-24): '
        cases = (
            ('2026-12-23', 'claude-haiku-5-5', ['Health: no problems']),
            ('2026-12-24', 'claude-haiku-5-5',
             [prefix + 'summariser ran on claude-haiku-5-5/medium, pinned sonnet/medium: Summary']),
            ('2026-12-24', 'claude-sonnet-5-6', ['Health: no problems']),
        )
        for day, model, expected in cases:
            with self.subTest(day=day, model=model):
                self.tearDown()
                self.setUp()
                self.day = day
                rows = self.reviewed('su', 'Link: https://claude.ai/artifact/x', sub_model=model, sub_effort='medium',
                                     subagent_type='summariser', description='Summary')
                rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, date='2026-12-24T12:00:00Z')
                self.assertEqual(self.health('--agents', self.pins(), '--now', '2026-12-25T11:00:00Z'), expected)

    def test_the_escalated_seats_old_pins_pass_up_to_the_day_it_moved(self):
        # PAST_PINS: implementer-escalated was fable/high, or opus/high under the old stage override, up to and on
        # OPUS_SEATS_FROM.
        after = (datetime.date.fromisoformat(OPUS_SEATS_FROM) + datetime.timedelta(days=1)).isoformat()
        cases = ((OPUS_SEATS_FROM, 'claude-fable-5-2', 'high', []), (OPUS_SEATS_FROM, 'claude-opus-5-5', 'high', []),
                 (after, 'claude-fable-5-2', 'high', ['agent_off_pin']),
                 (after, 'claude-opus-5-6', 'high', ['agent_off_pin']), (after, 'claude-opus-5-6', 'xhigh', []))
        for day, model, effort, expected in cases:
            with self.subTest(day=day, model=model, effort=effort):
                self.tearDown()
                self.setUp()
                self.day = day
                rows = self.reviewed('im', 'DONE', sub_model=model, sub_effort=effort,
                                     subagent_type='implementer-escalated', description='Task 1 round 3')
                rows += self.agent('fr', subagent_type='final-reviewer', description='Final review')
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, started=day + 'T09:00:00Z',
                                 date=day + 'T12:00:00Z')
                args = ('--agents', self.pins(), '--now', day + 'T13:00:00Z')
                self.assertEqual([k for k in self.kinds(*args) if k == 'agent_off_pin'], expected)

    def test_a_risk_area_small_run_is_warned(self):
        self.final_run(path='small', risk_area=True)
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): risk area on the Small path'])
        self.assertEqual(self.kinds(), ['risk_area_small_path'])

    def wave_run(self, waves, with_check=True):
        """A clean Full run reviewing tasks 3 and 4 and, unless with_check is false, checking wave A, recording waves."""
        clean = {'critical': 0, 'important': 0, 'minor': 0}
        reviews = [('t3', 3, 'Review Task 3'), ('t4', 4, 'Review Task 4')]
        steps = [{'step': 'task_review', 'task': n, 'round': 0, 'counts': clean, 'findings': []} for _, n, _ in reviews]
        if with_check:
            reviews.append(('wa', None, 'Wave A check'))
            steps.append({'step': 'task_review', 'wave': 'A', 'round': 0, 'counts': clean, 'findings': []})
        rows = []
        for tid, _, description in reviews:
            rows += self.reviewed(tid, 'Findings: critical=0 important=0 minor=0', subagent_type='task-reviewer',
                                  description=description)
        self.final_run(rows, loads=('subagent-driven-development',), steps=steps, waves=waves)

    def test_a_wave_with_its_check_is_clean(self):
        self.wave_run([{'wave': 'A', 'tasks': [3, 4], 'conflicts': 0}])
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_wave_without_its_check_is_warned(self):
        self.wave_run([{'wave': 'A', 'tasks': [3, 4], 'conflicts': 0}], with_check=False)
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): wave A has no wave check step'])
        self.assertEqual(self.kinds(), ['wave_unchecked'])

    def test_malformed_waves_entries_are_dropped_or_read_as_absent(self):
        self.wave_run(['not a dict', {'tasks': [3]}, {'wave': 'B', 'tasks': 'x', 'conflicts': 'y'}], with_check=False)
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): wave B has no wave check step'])

    def test_archive_missing_or_started_differing_is_an_information_line(self):
        cases = (
            (None, ['b (2026-11-05): archive missing']),
            ('Ledger.\nStarted: 2026-11-05T11:00:00+01:00\nStarted: 2026-11-05T09:00:00Z\n', []),
            ('Started: 2026-11-05T09:00:00Z\n', ['b (2026-11-05): archive Started: differs']),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.tearDown()
                self.setUp()
                archive = os.path.join(self.root, 'archive', '2026-11-05-b.md')
                if text is not None:
                    self.write_lines(archive, [text.rstrip('\n')])
                self.final_run(loads=('subagent-driven-development',), archive=archive, fix_growth=None)
                self.assertEqual(self.run_report('--health').splitlines(), ['Health: no problems'] + expected)


    def final_run(self, dispatch_rows=None, loads=(), steps=(), **over):
        """A clean schema 2 Full run of steps, then a simplify and a final review, after dispatch_rows, loading loads."""
        self.schema2_run([*steps, SIMPLIFY_STEP, FINAL_STEP],
                         (dispatch_rows or []) + self.agent('fr', subagent_type='final-reviewer',
                                                            description='Final review'),
                         loads=loads, **over)

    def test_a_full_run_without_sdd_is_warned(self):
        self.final_run()
        self.assertEqual(self.health(),
                         ['WARN: b (2026-11-05): required skill subagent-driven-development did not run'])

    def test_a_plan_record_needs_brainstorming_and_writing_plans(self):
        started = '2026-11-05T10:00:00Z'
        self.session([self.startup(), self.loaded('brainstorming'), self.record_write('', started=started)],
                     project='proj')
        self.records([plan_record(started=started)])
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): required skill writing-plans did not run'])

    def test_a_paired_plan_record_needs_no_writing_plans_of_its_own(self):
        # its plan-writers load writing-plans, which their pin checks
        started = '2026-11-05T10:00:00Z'
        self.session([self.startup(), self.loaded('brainstorming'), self.record_write('', started=started)],
                     project='proj')
        self.records([dict(plan_record(started=started), schema=9, plan_pair=PAIR)])
        self.assertNotIn('required_skill_missing', self.kinds())

    def test_an_agent_without_its_pinned_skill_is_warned(self):
        prefix = 'WARN: b (2026-11-05): '
        skill = 'andrej-karpathy-skills:karpathy-guidelines'
        for loads, expected in (
                ('karpathy-guidelines', ['Health: no problems']),
                ('simplify', [prefix + f'final-reviewer ran without its skill {skill}: Final review'])):
            with self.subTest(loads=loads):
                self.tearDown()
                self.setUp()
                # An agent's preloaded skill: a command-message block, then the skill's text.
                rows = [user([{'type': 'text', 'text': f'<command-message>{skill}</command-message>'},
                              {'type': 'text', 'text': f'Base directory for this skill: /x/skills/{loads}\n\n# Skill'}],
                             ts=self.ts(), isMeta=True)]
                rows.append(asst('r-fr', content=[{'type': 'text', 'text': 'Findings: critical=0 important=0 minor=0 '
                                                                           'unneeded=0'}],
                                 model='claude-fable-5-1', ts=self.ts(), effort='high'))
                self.subagent('final-reviewer', rows, project='proj', aid='fr', tid='fr')
                self.final_run(loads=('subagent-driven-development',))
                self.assertEqual(self.health('--agents', self.pins(skills=True)), expected)
                self.assertEqual(self.kinds('--agents', self.pins(skills=True)),
                                 ['agent_skill_missing'] if expected[0].startswith('WARN') else [])

    def test_typed_grill_me_without_the_skill_is_warned_and_with_it_is_clean(self):
        warned = ["WARN: session sess-1.jsonl: typed 'grill-me' but grill-me never loaded"]
        for later, expected in (([], warned), (['grill-me'], ['Health: no problems'])):
            with self.subTest(later=later):
                self.tearDown()
                self.setUp()
                # a load before the trigger doesn't meet it
                rows = [self.startup(), self.loaded('grill-me'), user('Grill me on this design', ts=self.ts())]
                self.session(rows + [self.loaded(name) for name in later], project='proj')
                self.assertEqual(self.health(), expected)
                self.assertEqual(self.kinds(), ['typed_skill_not_loaded'] if expected == warned else [])

    def test_a_forks_copied_typed_trigger_warns_once_and_not_when_the_fork_loads_the_skill(self):
        # A fork copies its parent's trigger row, so the row warns once, on the first transcript by path when no run
        # holds it, and not when either transcript loads the skill after it.
        for later, fork in (((), 'sess-0'), ((), 'sess-2'), (('grill-me',), 'sess-0'), (('grill-me',), 'sess-2')):
            with self.subTest(later=later, fork=fork):
                self.tearDown()
                self.setUp()
                rows = [self.startup(), user('grill me', ts=self.ts()), asst('shared', ts=self.ts())]
                self.session(rows, project='proj')
                self.session(rows + [self.loaded(name) for name in later] + [asst('own', ts=self.ts())],
                             project='proj', sid=fork)
                first = min(fork, 'sess-1')
                self.assertEqual(self.health(), ['Health: no problems'] if later else
                                 [f"WARN: session {first}.jsonl: typed 'grill-me' but grill-me never loaded"])
                data = self.json()
                self.assertEqual(self.kinds(data=data), [] if later else ['typed_skill_not_loaded'])
                # the JSON's missing count is the health's unmet typed triggers: one for the row typed once
                self.assertEqual(data['totals']['skills']['grill-me']['missing'], 0 if later else 1)

    def test_a_session_with_no_run_and_no_startup_guidelines_is_warned(self):
        rows = self.agent('ps', subagent_type='plan-simplifier', description='Plan simplify')
        rows += self.agent('pr', subagent_type='plan-reviewer', description='Plan review')
        self.session(rows, project='proj')
        # the per-run check covers a session with a run, so it gets no second line
        self.session([self.simplify(), self.record_write('c0ffee01')], project='proj', sid='sess-2')
        self.records([run_record(head='c0ffee01')])
        self.assertEqual(self.health(), ['WARN: b (2026-11-05): startup guidelines missing from the session',
                                         'WARN: session sess-1.jsonl: startup guidelines missing'])

    def test_a_chat_only_session_this_week_without_startup_guidelines_is_warned(self):
        self.session([user('Hello', ts=self.ts())], project='proj')
        # last week's session, by its rows, is not: the app rewrites old transcripts' metadata rows, so a file's time
        # says nothing about when it ran
        self.session([user('Hello', ts='2026-10-30T10:00:00.000Z'), {'type': 'cost-state', 'sessionId': 's'}],
                     project='proj', sid='sess-2')
        self.assertEqual(self.health(), ['WARN: session sess-1.jsonl: startup guidelines missing'])

    def test_a_compaction_summary_quoting_grill_me_is_not_a_trigger(self):
        rows = [self.startup(), user('Grill me on this design', ts=self.ts()), self.loaded('grill-me'),
                user('Summary: the owner asked "grill me" on the design.', ts=self.ts(), isCompactSummary=True)]
        self.session(rows, project='proj')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_tool_result_quoting_the_skill_text_does_not_count_as_loaded(self):
        quoted = 'Base directory for this skill: /x/skills/subagent-driven-development\n\n# SDD'
        rows = [asst('m-rd', content=[tool_use('rd', 'Read', {'file_path': '/x/notes.md'})], ts=self.ts()),
                user([{'type': 'tool_result', 'tool_use_id': 'rd', 'content': quoted}], ts=self.ts()),
                {'type': 'attachment', 'timestamp': self.ts(),
                 'attachment': {'type': 'invoked_skills',
                                'skills': [{'name': 'subagent-driven-development', 'content': quoted}]}}]
        self.final_run(rows)
        self.assertEqual(self.health(),
                         ['WARN: b (2026-11-05): required skill subagent-driven-development did not run'])

    def test_the_startup_hooks_using_superpowers_block_counts_as_a_load(self):
        hook = startup_row(self.ts())
        hook['attachment']['stdout'] = ('<using-superpowers-session-start>rules</using-superpowers-session-start>\n'
                                        + STARTUP)
        self.session([hook, self.said(1000)], project='proj')
        self.assertEqual(self.json()['sessions'][0]['skills'],
                         [{'name': 'using-superpowers', 'time': hook['timestamp'], 'outcome': 'ran'}])

    def test_the_hooks_using_superpowers_block_alone_counts_as_a_load(self):
        hook = startup_row(self.ts())
        hook['attachment']['stdout'] = '<using-superpowers-session-start>rules</using-superpowers-session-start>\n'
        self.session([hook, self.said(1000)], project='proj')
        self.assertEqual([s['name'] for s in self.json()['sessions'][0]['skills']], ['using-superpowers'])

    def test_a_queued_prompt_quoting_the_startup_tags_is_not_a_load(self):
        queued = {'type': 'attachment', 'timestamp': self.ts(),
                  'attachment': {'type': 'queued_command', 'prompt': '<using-superpowers-session-start>' + STARTUP}}
        self.session([self.startup(), queued, self.said(1000)], project='proj')
        self.assertEqual(self.json()['sessions'][0]['skills'], [])

    def test_json_carries_waves_and_the_wave_check_as_written(self):
        waves = [{'wave': 'A', 'tasks': [3, 4], 'conflicts': 0}]
        self.wave_run(waves)
        run = self.json()['runs'][0]
        self.assertEqual(run['record']['waves'], waves)
        self.assertEqual([s['wave'] for s in run['steps']], [None, None, 'A', None, None])

    KIT_STEP = {'step': 'kit_review', 'task': 3, 'round': 0, 'agent': 'kit-reviewer', 'kit': 'standin',
                'counts': {'critical': 0, 'important': 1, 'minor': 0},
                'findings': [{'id': 'F1', 'severity': 'important', 'category': 'kit', 'label': 'one value per cell',
                              'validity': 'valid', 'summary': 's', 'outcome': 'fixed'}]}
    KITS = [{'name': 'standin', 'version': '0.1.0', 'tasks': [3], 'files': ['/k/standin/guidance.md']}]
    KIT_CHECKS = [{'kit': 'standin', 'task': 3, 'result': 'passed'}]

    def test_json_carries_a_runs_kits_checks_and_kit_steps(self):
        self.records([run_record(schema=6, categories=2, steps=[self.KIT_STEP], kits=self.KITS,
                                 kit_checks=self.KIT_CHECKS)])
        run = self.json()['runs'][0]
        self.assertEqual((run['kits'], run['kit_checks']), ([dict(self.KITS[0], stages=None)], self.KIT_CHECKS))
        step = run['steps'][0]
        self.assertEqual((step['step'], step['kit'], step['kits']), ('kit_review', 'standin', ['standin']))
        self.assertEqual((step['findings'][0]['label'], step['findings'][0]['category']),
                         ('one value per cell', 'kit'))

    KIT_RULES = '/Users/me/.claude/docs/kits.md'
    GUIDANCE = '/k/standin/guidance.md'

    def read(self, path):
        """A row whose Read call reads path."""
        return asst(f'read-{self.clock}', content=[tool_use(f'rd{self.clock}', 'Read', {'file_path': path})],
                    ts=self.ts())

    def kit_run(self, report='Findings: critical=0 important=1 minor=0', steps=None, description='Kit review: task 3',
                rows=(), reads=(KIT_RULES,), implementer=(GUIDANCE,), reviewer_reads=(), **over):
        """A schema 6 run with KITS and KIT_CHECKS (over replaces any record field) whose main transcript Reads reads,
        then launches a kit-reviewer kr reporting report whose transcript then Reads reviewer_reads, then rows, then
        an implementer im whose transcript Reads implementer (no im when None), with steps, else KIT_STEP tied to kr,
        and SIMPLIFY_STEP."""
        dispatched = [self.read(path) for path in reads]
        dispatched += self.reviewed('kr', report, subagent_type='kit-reviewer', description=description)
        if reviewer_reads:
            self.subagent('kit-reviewer', [self.read(path) for path in reviewer_reads], project='proj', aid='kr',
                          tid='kr')
        dispatched += list(rows)
        if implementer is not None:
            self.subagent('implementer', [self.read(path) for path in implementer] or [asst('im-0', ts=self.ts())],
                          project='proj', aid='im', tid='im')
            dispatched += self.agent('im', subagent_type='implementer', description='Implement task 3')
        steps = [dict(self.KIT_STEP, agent_id='kr')] if steps is None else steps
        record = dict(schema=6, categories=2, kits=self.KITS, kit_checks=self.KIT_CHECKS)
        record.update(over)
        self.schema2_run(steps + [SIMPLIFY_STEP], dispatched, **record)

    def test_a_kit_reviewer_dispatch_is_a_kit_review_step(self):
        self.kit_run('Findings: critical=0 important=1 minor=0')
        run = self.json()['runs'][0]
        dispatch = run['dispatches'][0]
        self.assertEqual((dispatch['kind'], dispatch['counts'], dispatch['step']),
                         ('kit_review', {'critical': 0, 'important': 1, 'minor': 0}, 0))
        self.assertIsNotNone(run['steps'][0]['time'])
        self.assertEqual([line for line in self.health() if line.startswith('WARN')], [])

    def test_a_kit_review_whose_counts_differ_is_warned(self):
        self.kit_run('Findings: critical=0 important=2 minor=0')
        warnings = self.json()['runs'][0]['warnings']
        self.assertEqual([w['kind'] for w in warnings], ['step_counts_differ'])
        self.assertIn('kit_review', warnings[0]['text'])
        self.assertEqual(warnings[0]['step']['step'], 'kit_review')

    def test_a_recheck_by_kit_reviewer_is_a_fix_check(self):
        for description, kind in (('Re-check kit findings: task 3', 'fix_check'), ('re-check kit findings', 'fix_check'),
                                  ('Recheck kit findings', 'fix_check'),
                                  ('Kit review: task 3 (re-check not needed)', 'kit_review')):
            with self.subTest(description=description):
                self.tearDown()
                self.setUp()
                self.kit_run('Verdicts: fixed=1 not_proportionate=0 open=0', description=description)
                self.assertEqual(self.json()['runs'][0]['dispatches'][0]['kind'], kind)
        self.tearDown()
        self.setUp()
        review = dict(self.KIT_STEP, agent_id='kr',
                      findings=[dict(self.KIT_STEP['findings'][0], verdicts=['fixed'])])
        check = {'step': 'fix_check', 'task': 3, 'round': 1, 'agent': 'kit-reviewer', 'kit': 'standin',
                 'agent_id': 'kc', 'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}
        recheck = self.reviewed('kc', 'Verdicts: fixed=1 not_proportionate=0 open=0', subagent_type='kit-reviewer',
                                description='Re-check kit findings: task 3')
        self.kit_run('Findings: critical=0 important=1 minor=0', steps=[review, check], rows=recheck,
                     implementer=None)
        self.assertEqual([line for line in self.health() if line.startswith('WARN')], [])
        run = self.json()['runs'][0]
        self.assertEqual([d['step'] for d in run['dispatches']], [0, 1])
        self.assertEqual((run['steps'][1]['step'], run['steps'][1]['kit']), ('fix_check', 'standin'))

    def test_a_kit_reviews_spend_is_its_own_phase(self):
        dispatched = self.reviewed('kr', 'Findings: critical=0 important=1 minor=0', u=usage(None, 30000, 0),
                                   subagent_type='kit-reviewer', description='Kit review: task 3')
        self.schema2_run([dict(self.KIT_STEP, agent_id='kr'), SIMPLIFY_STEP], dispatched, schema=6, categories=2,
                         kits=self.KITS, kit_checks=self.KIT_CHECKS)
        self.assertEqual(phase_inputs(self.json()['runs'][0])['kit_review'], 30000)

    def test_a_plan_writers_spend_is_plan_writing(self):
        dispatched = self.reviewed('pw', 'Plan written: /p/plan.md, 3 tasks', u=usage(None, 30000, 0),
                                   subagent_type='plan-writer', description='Write the plan')
        self.schema2_run([SIMPLIFY_STEP], dispatched)
        self.assertEqual(phase_inputs(self.json()['runs'][0])['plan_writing'], 30000)

    def test_a_simplifiers_spend_is_the_simplify_phase(self):
        # Rows in time order: a dispatch launched before the simplify call would count under the earlier phase.
        rows = [self.startup(), self.loaded('writing-plans'), self.simplify()]
        rows += self.reviewed('sa', CLEAN, u=usage(None, 30000, 0), subagent_type='simplifier',
                              description='Simplify: reuse angle')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', started='2026-11-05T10:00:00Z', steps=[SIMPLIFY_STEP])])
        phases = phase_inputs(self.json()['runs'][0])
        self.assertEqual(list(phases), ['simplify'])
        self.assertGreaterEqual(phases['simplify'], 30000)

    def kit_kinds(self):
        return [k for k in self.kinds() if k.startswith('kit_')]

    def test_a_kit_run_with_everything_in_place_is_clean(self):
        self.kit_run()
        self.assertEqual(self.health(), ['Health: no problems'])
        self.assertEqual(self.kinds(), [])

    def test_only_a_listed_stage_is_warned(self):
        design = dict(self.KITS[0], stages=['design'], tasks=[], files=[])
        none = dict(kit_checks=[], steps=[])
        cases = ((dict(self.KITS[0], stages=['design', 'review']), dict(kit_checks=[]), []),
                 (dict(self.KITS[0], stages=['design', 'checks']), dict(steps=[]), []),
                 (dict(self.KITS[0], stages=['design', 'review']), dict(steps=[]), ['kit_review_missing']),
                 (dict(self.KITS[0], stages=['checks']), none, ['kit_check_missing']),
                 (design, none, []),
                 ({k: v for k, v in design.items() if k != 'stages'}, none,
                  ['kit_review_missing', 'kit_check_missing']))
        for entry, over, kinds in cases:
            with self.subTest(entry=entry, over=over):
                self.tearDown()
                self.setUp()
                self.kit_run(schema=11, kits=[entry], **over)
                self.assertEqual(self.kit_kinds(), kinds)

    def test_one_kit_review_step_covers_each_kit_it_names(self):
        kits = self.KITS + [{'name': 'other', 'version': '1.0.0', 'tasks': [3], 'files': []}]
        checks = self.KIT_CHECKS + [{'kit': 'other', 'task': 3, 'result': 'passed'}]
        step = {k: v for k, v in self.KIT_STEP.items() if k != 'kit'}
        self.kit_run(schema=11, steps=[dict(step, kits=['standin', 'other'], agent_id='kr')], kits=kits,
                     kit_checks=checks)
        self.assertEqual(self.kit_kinds(), [])
        self.tearDown()
        self.setUp()
        self.kit_run(schema=11, steps=[dict(step, kits=['standin', 'ghost'], agent_id='kr')], kits=kits,
                     kit_checks=checks)
        self.assertEqual(self.kit_kinds(), ['kit_unrecorded', 'kit_review_missing'])
        health = self.health()
        self.assertIn('WARN: b (2026-11-05): kit ghost was reviewed but the record names no such kit', health)
        self.assertIn('WARN: b (2026-11-05): task 3 carries kit other but has no kit review step', health)
        self.tearDown()
        self.setUp()
        self.kit_run(schema=11, steps=[dict(step, agent_id='kr')], kits=self.KITS)
        self.assertEqual(self.kit_kinds(), ['kit_unrecorded', 'kit_review_missing'])

    def test_schema_11_stages_kits_and_finding_kits_reach_json(self):
        finding = dict(self.KIT_STEP['findings'][0], kit='other')
        base = {k: v for k, v in self.KIT_STEP.items() if k != 'kit'}
        steps = [dict(base, kits=['standin', 5, 'other'], findings=[finding]),
                 dict(self.KIT_STEP, kits='x'), dict(base, kits='x')]
        kits = [dict(self.KITS[0], stages=['design', 'nonsense', 3, 'review']), dict(self.KITS[0], stages='x')]
        self.records([run_record(schema=11, categories=2, steps=steps, kits=kits, kit_checks=self.KIT_CHECKS)])
        run = self.json()['runs'][0]
        self.assertEqual([(s['kit'], s['kits']) for s in run['steps']],
                         [(None, ['standin', 'other']), ('standin', ['standin']), (None, [])])
        self.assertEqual(run['steps'][0]['findings'][0]['kit'], 'other')
        self.assertEqual([k['stages'] for k in run['kits']], [['design', 'review'], None])

    def test_a_named_exemption_marks_no_task(self):
        plan = os.path.join(self.root, 'plan.md')
        with open(plan, 'w') as f:
            f.write('### Task 3: one\n\n**Kit:** standin\n**Kit:** other exempt: copy only\n\n'
                    '### Task 5: two\n\n**Kit:** standin [alpha]; tags: motion\n**Kit:** my-kit\n\n'
                    '### Task 7: three\n\n**Kit:** my-kit exempt: a typo\n**Kit:** exempt: a typo\n')
        self.schema2_run([SIMPLIFY_STEP], [], schema=11, categories=2, kits=[], plan=plan)
        texts = [w['text'] for w in self.json()['runs'][0]['warnings'] if w['kind'] == 'kit_unrecorded']
        self.assertEqual(texts, ['WARN: b (2026-11-05): the plan marks tasks 3, 5 with kit standin but the record '
                                 'names no such kit',
                                 'WARN: b (2026-11-05): the plan marks tasks 5 with kit my-kit but the record names '
                                 'no such kit'])

    def test_schema_prints_the_schema_11_fields(self):
        schema = json.loads(self.run_report('--schema'))
        self.assertIn('record format: 12', schema['schema'])
        for name in ('"kits"', '(schema 11)'):
            self.assertIn(name, schema['steps'])
        for name in ('"stages"', '"design"', '"checks"', '"review"', '(schema 11)'):
            self.assertIn(name, schema['kits'])

    def test_a_kit_task_without_its_review_step_is_warned(self):
        self.kit_run(steps=[], rows=())
        warnings = [w for w in self.json()['runs'][0]['warnings'] if w['kind'] == 'kit_review_missing']
        self.assertEqual([w['text'] for w in warnings],
                         ['WARN: b (2026-11-05): task 3 carries kit standin but has no kit review step'])
        self.assertEqual((warnings[0]['step']['step'], warnings[0]['step']['task']), ('kit_review', 3))

    def test_a_kit_task_without_its_check_is_warned(self):
        self.kit_run(kit_checks=[])
        self.assertEqual(self.kit_kinds(), ['kit_check_missing'])
        self.assertIn("WARN: b (2026-11-05): kit standin's checks did not run on task 3", self.health())

    def test_a_kit_task_left_unverified_is_warned(self):
        for result in ('couldnt_run', 'failed'):
            with self.subTest(result=result):
                self.tearDown()
                self.setUp()
                self.kit_run(kit_checks=[dict(self.KIT_CHECKS[0], result=result)])
                self.assertEqual(self.kit_kinds(), ['kit_unverified'])
                self.assertIn(f"WARN: b (2026-11-05): kit standin's checks ended {result} on task 3", self.health())

    def test_a_kit_run_that_never_read_the_rules_is_warned(self):
        self.kit_run(reads=())
        self.assertEqual(self.kit_kinds(), ['kit_rules_unread'])
        self.tearDown()
        self.setUp()
        self.kit_run(reads=(), implementer=(self.GUIDANCE, self.KIT_RULES))
        self.assertEqual(self.kit_kinds(), ['kit_rules_unread'])
        self.assertIn('WARN: b (2026-11-05): a kit ran but the kits rules file was never read', self.health())

    def test_a_kit_file_no_implementer_read_is_warned(self):
        self.kit_run(implementer=(), reviewer_reads=(self.GUIDANCE,))
        warnings = [w for w in self.json()['runs'][0]['warnings'] if w['kind'].startswith('kit_')]
        self.assertEqual([(w['kind'], w['text'], w['agent']) for w in warnings],
                         [('kit_file_unread', "WARN: b (2026-11-05): kit standin's file guidance.md was read by no "
                                              'implementer', 'implementer')])

    def shell(self, command):
        """A row whose Bash call runs command."""
        return asst(f'sh-{self.clock}', content=[tool_use(f'sh{self.clock}', 'Bash', {'command': command})],
                    ts=self.ts())

    def test_kit_files_read_through_bash_count_as_read(self):
        guidance = os.path.join(os.path.expanduser('~'), '.claude', 'kits', 'standin', 'guidance.md')
        kits = [dict(self.KITS[0], files=[guidance, self.GUIDANCE])]
        rows = [self.shell('cat ~/.claude/docs/kits.md'), self.shell('head -200 ~/.claude/kits/standin/guidance.md'),
                self.shell(f'cat "{self.GUIDANCE}" | head')]
        self.kit_run(reads=(), rows=rows, implementer=None, kits=kits)
        self.assertEqual(self.kit_kinds(), [])

    def test_an_implementer_reading_a_kit_file_through_bash_counts(self):
        self.subagent('implementer', [self.shell(f'cat {self.GUIDANCE}')], project='proj', aid='im', tid='im')
        self.kit_run(implementer=None, rows=self.agent('im', subagent_type='implementer', description='Implement'))
        self.assertEqual(self.kit_kinds(), [])

    def test_a_bash_command_naming_no_kit_file_leaves_the_warnings(self):
        self.subagent('implementer', [self.shell('cat /k/standin/other.md')], project='proj', aid='im', tid='im')
        rows = [self.shell('cat ~/.claude/docs/kits.md.bak; ls /k/standin')]
        rows += self.agent('im', subagent_type='implementer', description='Implement')
        self.kit_run(reads=(), implementer=None, rows=rows)
        self.assertEqual(self.kit_kinds(), ['kit_rules_unread', 'kit_file_unread'])

    def test_home_written_as_a_variable_counts(self):
        guidance = os.path.join(os.path.expanduser('~'), '.claude', 'kits', 'standin', 'guidance.md')
        kits = [dict(self.KITS[0], files=[guidance])]
        for command in ('cd /x && cat "$HOME/.claude/kits/standin/guidance.md"',
                        'cat ${HOME}/.claude/kits/standin/guidance.md'):
            with self.subTest(command=command):
                self.tearDown()
                self.setUp()
                self.kit_run(reads=(), implementer=(), kits=kits,
                             rows=[self.shell('cat "$HOME/.claude/docs/kits.md"'), self.shell(command)])
                self.assertEqual(self.kit_kinds(), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows only: Git Bash /c/ paths and backslash paths name native files')
    def test_a_git_bash_kit_read_counts_on_windows(self):
        kits = [dict(self.KITS[0], files=['C:\\Users\\me\\.claude\\kits\\standin\\guidance.md'])]
        rows = [self.read('C:\\Users\\me\\.claude\\docs\\kits.md'),
                self.shell('cat /c/Users/me/.claude/kits/standin/guidance.md')]
        self.kit_run(reads=(), implementer=(), rows=rows, kits=kits)
        self.assertEqual(self.kit_kinds(), [])

    def test_a_bash_command_that_reads_no_file_counts_for_nothing(self):
        guidance = os.path.join(os.path.expanduser('~'), '.claude', 'kits', 'standin', 'guidance.md')
        kits = [dict(self.KITS[0], files=[guidance])]
        rows = [self.shell('ls ~/.claude/kits/standin/guidance.md ~/.claude/docs/kits.md'),
                self.shell('git add ~/.claude/kits/standin/guidance.md')]
        self.kit_run(reads=(), implementer=(), rows=rows, kits=kits)
        self.assertEqual(self.kit_kinds(), ['kit_rules_unread', 'kit_file_unread'])

    def test_the_record_write_naming_the_kit_files_is_no_read(self):
        record = json.dumps({'kits': self.KITS})
        for command in (f"echo '{record}' >> \"$HOME/.claude/workflow-log.jsonl\"",
                        f"cat >> ~/.claude/workflow-log.jsonl <<'EOF'\n{record}\nEOF"):
            with self.subTest(command=command):
                self.tearDown()
                self.setUp()
                self.kit_run(implementer=(), rows=[self.shell(command)])
                self.assertEqual(self.kit_kinds(), ['kit_file_unread'])

    def test_the_rules_read_before_the_run_started_counts(self):
        early = asst('read-early', content=[tool_use('rd-early', 'Read', {'file_path': self.KIT_RULES})],
                     ts='2026-11-05T09:59:58.000Z')
        self.kit_run(reads=(), rows=[early])
        self.assertEqual(self.kit_kinds(), [])

    def test_every_command_of_a_bash_call_reads_its_files(self):
        home = os.path.expanduser('~')
        kit = os.path.join(home, '.claude', 'kits', 'standin')
        kits = [dict(self.KITS[0], files=[os.path.join(kit, name) for name in ('kit.json', 'design.md',
                                                                                'guidance.md')])]
        rows = [self.shell('date -u +%FT%TZ; cat ~/.claude/docs/kits.md; echo ----; ls ~/.claude/kits'),
                self.shell('cd ~/.claude/kits/standin; cat kit.json; echo ----; cat design.md; echo ----; '
                           'cat guidance.md')]
        self.kit_run(reads=(), implementer=(), rows=rows, kits=kits)
        self.assertEqual(self.kit_kinds(), [])

    def test_a_for_loop_reads_each_of_its_words(self):
        home = os.path.expanduser('~')
        kit = os.path.join(home, '.claude', 'kits', 'standin')
        kits = [dict(self.KITS[0], files=[os.path.join(kit, name) for name in ('kit.json', 'design.md',
                                                                                'guidance.md')])]
        rows = [self.shell('cat ~/.claude/docs/kits.md'),
                self.shell('cd ~/.claude/kits/standin; for f in kit.json design.md; do echo "== $f"; cat $f; done'),
                self.shell('for g in ~/.claude/kits/standin/guidance.md; do cat "${g}"; done')]
        self.kit_run(reads=(), implementer=(), rows=rows, kits=kits)
        self.assertEqual(self.kit_kinds(), [])

    def test_a_relative_path_resolves_against_the_last_cd_before_it(self):
        home = os.path.expanduser('~')
        files = ['/a/x.md', os.path.join(home, 'y.md'), '/abs.md', 'rel.md']
        rows = [self.shell('cd /a && cat x.md | head; cd ${HOME}/b || cat ../y.md && cat /abs.md'),
                self.shell('cat rel.md')]
        self.kit_run(implementer=(), rows=rows, kits=[dict(self.KITS[0], files=files)])
        self.assertEqual(self.kit_kinds(), [])
        self.tearDown()
        self.setUp()
        self.kit_run(implementer=(), rows=[self.shell('cat x.md; cd /b; cat y.md')],
                     kits=[dict(self.KITS[0], files=['/b/x.md', '/y.md'])])
        self.assertEqual(self.kit_kinds(), ['kit_file_unread', 'kit_file_unread'])

    def test_a_redirect_or_heredoc_body_is_no_read(self):
        rows = [self.shell('cd /a; echo hi > out.md; sed -n 1p < in.md; cat >> log.md <<EOF\ncat body.md\nEOF')]
        files = ['/a/out.md', '/a/in.md', '/a/body.md', '/a/log.md']
        self.kit_run(implementer=(), rows=rows, kits=[dict(self.KITS[0], files=files)])
        self.assertEqual(self.kit_kinds(), ['kit_file_unread'] * 4)

    def test_a_kit_review_with_no_task_covers_every_kit_task(self):
        kits = [dict(self.KITS[0], tasks=[3, 4])]
        checks = [{'kit': 'standin', 'task': t, 'result': 'couldnt_run'} for t in (3, 4)]
        step = {k: v for k, v in self.KIT_STEP.items() if k != 'task'}
        self.kit_run(steps=[dict(step, agent_id='kr')], path='full', kits=kits, kit_checks=checks,
                     description='Kit review: catch-up')
        self.assertNotIn('kit_review_missing', self.kinds())

    def test_no_implementer_transcript_means_no_unread_warning(self):
        self.kit_run(implementer=None, rows=self.agent('im', subagent_type='implementer', description='Implement'))
        self.assertNotIn('kit_file_unread', self.kinds())

    def test_a_small_run_with_a_kit_matches_by_kit_alone(self):
        kits = [dict(self.KITS[0], tasks=[])]
        step = {k: v for k, v in self.KIT_STEP.items() if k != 'task'}
        small = dict(path='small', kits=kits, kit_checks=[{'kit': 'standin', 'result': 'passed'}],
                     reads=(self.KIT_RULES, self.GUIDANCE), implementer=None)
        self.kit_run(steps=[dict(step, agent_id='kr')], **small)
        self.assertEqual(self.kit_kinds(), [])
        self.tearDown()
        self.setUp()
        self.kit_run(steps=[], **small)
        self.assertEqual(self.kit_kinds(), ['kit_review_missing'])
        self.assertIn('WARN: b (2026-11-05): kit standin has no kit review step', self.health())

    def test_a_small_runs_kit_recheck_after_the_final_review_is_a_final_fix_check(self):
        kits = [dict(self.KITS[0], tasks=[])]
        review = dict({k: v for k, v in self.KIT_STEP.items() if k != 'task'}, agent_id='kr',
                      findings=[dict(self.KIT_STEP['findings'][0], verdicts=['fixed'])])
        final = dict(FINAL_STEP, agent_id='fr', strengths=[{'category': 'tests', 'summary': 's'}])
        recheck = {'step': 'final_fix_check', 'agent': 'kit-reviewer', 'kit': 'standin', 'agent_id': 'kc',
                   'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}
        rows = self.reviewed('fr', CLEAN, subagent_type='final-reviewer', description='Final review')
        rows += self.reviewed('kc', 'Verdicts: fixed=1 not_proportionate=0 open=0', subagent_type='kit-reviewer',
                              description='Re-check kit findings')
        self.kit_run(steps=[review, final, recheck], rows=rows, path='small', kits=kits, implementer=None,
                     kit_checks=[{'kit': 'standin', 'result': 'passed'}], reads=(self.KIT_RULES, self.GUIDANCE))
        self.assertEqual([line for line in self.health() if line.startswith('WARN')], [])
        run = self.json()['runs'][0]
        self.assertEqual([(d['kind'], d['step']) for d in run['dispatches']],
                         [('kit_review', 0), ('final_review', 1), ('final_fix_check', 2)])
        self.assertEqual(run['steps'][2]['kit'], 'standin')

    def plan_file(self):
        plan = os.path.join(self.root, 'plan.md')
        with open(plan, 'w') as f:
            f.write('# Plan\n\n### Task 3: one\n\n**Kit:** standin\n\n### Task 4: two\n\n**Kit:** exempt: a typo\n\n'
                    '### Task 5: three\n\n**Files:**\n**Kit:** standin [alpha]; tags: motion\n\n## After\n\n'
                    '**Kit:** other\n')
        return plan

    def test_a_plan_with_kit_tasks_the_record_does_not_name_is_warned(self):
        plan = self.plan_file()
        self.schema2_run([SIMPLIFY_STEP], [], schema=6, categories=2, kits=[], plan=plan)
        warnings = [w for w in self.json()['runs'][0]['warnings'] if w['kind'].startswith('kit_')]
        self.assertEqual([(w['kind'], w['text']) for w in warnings],
                         [('kit_unrecorded', 'WARN: b (2026-11-05): the plan marks tasks 3, 5 with kit standin but '
                                             'the record names no such kit')])
        cases = (('recorded', dict(kits=self.KITS, plan=plan)), ('missing file', dict(kits=[], plan=plan + '.gone')),
                 ('no plan', dict(kits=[])))
        for name, over in cases:
            with self.subTest(case=name):
                self.tearDown()
                self.setUp()
                self.schema2_run([SIMPLIFY_STEP], [], schema=6, categories=2, **over)
                self.assertNotIn('kit_unrecorded', self.kinds())

    def test_a_plan_record_of_a_kit_plan_gets_no_kit_warning(self):
        plan = self.plan_file()
        self.schema2_run([SIMPLIFY_STEP], [], schema=6, categories=2, path='plan', kits=[], plan=plan)
        self.assertEqual(self.kit_kinds(), [])

    def test_a_relative_plan_is_read_from_the_project(self):
        self.plan_file()
        self.schema2_run([SIMPLIFY_STEP], [], schema=6, categories=2, kits=[], plan='plan.md', project=self.root)
        self.assertEqual(self.kit_kinds(), ['kit_unrecorded'])

    def test_a_kit_review_step_for_an_unrecorded_kit_is_warned(self):
        self.kit_run(kits=[])
        self.assertEqual(self.kit_kinds(), ['kit_unrecorded'])
        self.assertIn('WARN: b (2026-11-05): kit standin was reviewed but the record names no such kit', self.health())

    def test_runs_without_kits_get_no_kit_warning(self):
        self.schema2_run([SIMPLIFY_STEP], [], schema=5, categories=2, kits=self.KITS, kit_checks=[])
        self.assertEqual(self.kit_kinds(), [])
        self.tearDown()
        self.setUp()
        self.schema2_run([SIMPLIFY_STEP], [], schema=6, categories=2, kits=[])
        self.assertEqual(self.kit_kinds(), [])

    def test_malformed_kits_and_kit_checks_are_dropped_or_read_as_absent(self):
        kits = [3, {'version': '1'}, {'name': 'k', 'tasks': [1, True, 'x'], 'files': ['/f', 4]}]
        checks = ['x', {'kit': 'k', 'result': 'nonsense'}, {'kit': 'k', 'result': 'couldnt_run', 'task': 'x'}]
        self.records([run_record(schema=6, steps=[], kits=kits, kit_checks=checks),
                      run_record(branch='odd', schema=6, steps=[], kits='x', kit_checks=5)])
        runs = {r['record']['branch']: r for r in self.json()['runs']}
        self.assertEqual(runs['b']['kits'], [{'name': 'k', 'version': None, 'tasks': [1], 'files': ['/f'],
                                              'stages': None}])
        self.assertEqual(runs['b']['kit_checks'], [{'kit': 'k', 'task': None, 'result': 'couldnt_run'}])
        self.assertEqual((runs['odd']['kits'], runs['odd']['kit_checks']), ([], []))

    def test_a_record_before_schema_6_has_no_kits(self):
        steps = [{'step': 'task_review', 'task': 1, 'round': 0, 'counts': {}, 'findings': [{'id': 'F1'}]}]
        self.records([run_record(schema=5, categories=1, steps=steps)])
        run = self.json()['runs'][0]
        self.assertEqual((run['kits'], run['kit_checks']), ([], []))
        self.assertEqual([s['kit'] for s in run['steps']], [None])
        self.assertIsNone(run['steps'][0]['findings'][0]['label'])

    def test_schema_prints_the_kit_fields_and_the_reported_severity(self):
        schema = json.loads(self.run_report('--schema'))
        self.assertIn('kits', schema)
        self.assertIn('kit_checks', schema)
        for name in ('"kit_review"', '"kit"', '"label"', 'kit_review critical, important, minor',
                     '"reported_severity"', '(schema 7)'):
            self.assertIn(name, schema['steps'])

    def test_schema_10_steps_findings_and_kit_check_runs_reach_json(self):
        steps = [{'step': 'implement', 'task': 1, 'round': 0, 'rounds': [0, 1], 'agent': 'implementer',
                  'agent_id': 'im1', 'counts': {}, 'findings': []},
                 {'step': 'fix_check', 'task': 1, 'round': 3, 'stop': True, 'counts': {}, 'findings': []},
                 {'step': 'final_review', 'round': 0, 'counts': {}, 'findings': [
                     {'id': 'F1', 'outcome': 'deferred', 'went': {'issue': 'o/r#90'}},
                     {'id': 'F2', 'outcome': 'to_owner', 'went': {'session': 'local_abc'}, 'decision': 'kept'}]}]
        runs = [{'kit': 'ui', 'task': 1, 'attempt': 1, 'result': 'failed'},
                {'kit': 'ui', 'task': 1, 'attempt': 2, 'result': 'passed'}]
        self.records([run_record(schema=10, stops=1, steps=steps, kit_check_runs=runs)])
        run = self.json()['runs'][0]
        self.assertEqual([(s['step'], s['rounds'], s['stop']) for s in run['steps']],
                         [('implement', [0, 1], False), ('fix_check', None, True), ('final_review', None, False)])
        f1, f2 = run['steps'][2]['findings']
        self.assertEqual((f1['went'], f1['decision']), ({'issue': 'o/r#90'}, None))
        self.assertEqual((f2['went']['session'], f2['decision']), ('local_abc', 'kept'))
        self.assertEqual([(c['attempt'], c['result'], c['base_also']) for c in run['kit_check_runs']],
                         [(1, 'failed', False), (2, 'passed', False)])

    def test_malformed_schema_10_values_read_as_absent(self):
        steps = [{'step': 'implement', 'task': 1, 'round': 0, 'rounds': [0, True, 'x', 2], 'stop': 1,
                  'counts': {}, 'findings': []},
                 {'step': 'final_review', 'counts': {}, 'findings': [
                     {'id': 'F1', 'went': {'issue': 5}}, {'id': 'F2', 'went': {'issue': 'a#1', 'session': 's'}},
                     {'id': 'F3', 'went': 'a#1', 'decision': 'maybe'}]}]
        runs = ['x', {'kit': 'ui', 'attempt': 0, 'result': 'passed'},
                {'kit': 'ui', 'attempt': True, 'result': 'passed'}, {'kit': 'ui', 'attempt': 1, 'result': 'nonsense'},
                {'kit': 'ui', 'attempt': 1, 'result': 'passed', 'base_also': 1}]
        self.records([run_record(schema=10, steps=steps, kit_check_runs=runs),
                      run_record(branch='odd', schema=10, steps=[], kit_check_runs=5)])
        by = {r['record']['branch']: r for r in self.json()['runs']}
        self.assertEqual((by['b']['steps'][0]['rounds'], by['b']['steps'][0]['stop']), ([0, 2], False))
        self.assertEqual([(f['went'], f['decision']) for f in by['b']['steps'][1]['findings']], [(None, None)] * 3)
        self.assertEqual(by['b']['kit_check_runs'],
                         [{'kit': 'ui', 'task': None, 'attempt': 1, 'result': 'passed', 'base_also': False}])
        self.assertEqual(by['odd']['kit_check_runs'], [])

    def test_schema_prints_the_schema_10_fields(self):
        schema = json.loads(self.run_report('--schema'))
        self.assertIn('kit_check_runs', schema)
        self.assertIn('record format: 12', schema['schema'])
        for name in ('"implement"', '"rounds"', '"stop"', '"went"', '"decision"', '(schema 10)'):
            self.assertIn(name, schema['steps'])

    def test_a_runs_cleaned_waves_reach_json_and_the_page(self):
        self.records([run_record(schema=2, steps=[], waves=[{'wave': 'A', 'tasks': [3, 4], 'conflicts': 1},
                                                            {'wave': 'B', 'tasks': 'x'}, 'not a dict'])])
        run = self.json()['runs'][0]
        self.assertEqual(run['waves'], [{'wave': 'A', 'tasks': [3, 4], 'conflicts': 1},
                                        {'wave': 'B', 'tasks': [], 'conflicts': 0}])
        html = self.html()
        self.assertIn('waves=2', html)
        self.assertIn('<tr><th>wave</th><th>tasks</th><th>conflicts</th></tr>\n<tr><td>A</td><td>3 4</td><td>1</td></tr>'
                      '\n<tr><td>B</td><td></td><td>0</td></tr>', html)

    def test_html_labels_the_wave_check_step(self):
        self.wave_run([{'wave': 'A', 'tasks': [3, 4], 'conflicts': 0}])
        self.assertIn('<td>wave A</td>', self.html())

    def test_offers_are_cleaned_and_reach_json(self):
        offers = [{'skill': 'grill-me', 'outcome': 'accepted'}, {'skill': 'some-skill', 'outcome': 'not_offered'},
                  {'skill': 3, 'outcome': 'accepted'}, {'skill': 'x', 'outcome': 'maybe'}, 'junk']
        self.records([dict(plan_record(), schema=3, offers=offers)])
        self.assertEqual(self.json()['runs'][0]['offers'],
                         [{'skill': 'grill-me', 'outcome': 'accepted', 'reason': None},
                          {'skill': 'some-skill', 'outcome': 'not_offered', 'reason': None}])

    def test_offer_totals_and_page_rows(self):
        self.records([dict(plan_record(), schema=3, offers=[{'skill': 'grill-me', 'outcome': 'accepted'}]),
                      dict(plan_record(), schema=3, offers=[{'skill': 'grill-me', 'outcome': 'skipped'},
                                                            {'skill': 'some-skill', 'outcome': 'updated'}])])
        self.assertEqual(self.json()['totals']['offers'],
                         {'grill-me': {'offered': 2, 'accepted': 1, 'skipped': 1, 'not_offered': 0, 'updated': 0},
                          'some-skill': {'offered': 0, 'accepted': 0, 'skipped': 0, 'not_offered': 0, 'updated': 1}})
        html = self.html()
        self.assertIn('<td>offer grill-me</td><td>2</td>', html)
        self.assertIn('offers=grill-me:skipped some-skill:updated', html)

    def test_a_schema_3_plan_record_missing_a_required_offer_is_warned(self):
        started = '2026-11-05T10:00:00Z'
        offers = [{'skill': 'some-skill', 'outcome': 'accepted'}]
        for schema, rec in ((3, dict(plan_record(started=started), schema=3, offers=offers)),
                            (2, plan_record(started=started))):
            with self.subTest(schema=schema):
                self.tearDown()
                self.setUp()
                self.session([self.startup(), self.loaded('brainstorming'), self.loaded('writing-plans'),
                              self.record_write('', started=started)], project='proj')
                self.records([rec])
                warns = [line for line in self.health() if 'offer' in line]
                if schema == 3:
                    self.assertIn('WARN: b (2026-11-05): no grill-me offer recorded', warns)
                    self.assertIn('offer_not_recorded', self.kinds())
                else:
                    self.assertEqual(warns, [])
                    self.assertNotIn('offer_not_recorded', self.kinds())

    def test_json_keeps_old_and_new_records_and_fills_what_each_has(self):
        old = run_record(branch='old', head='dead0001',
                         final_findings={'critical': 0, 'important': 0, 'minor': 2, 'unneeded': 0},
                         simplify={'ran': 'agents', 'applied': 3, 'skipped': 1})
        self.records([old])
        final = {'step': 'final_review', 'counts': {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0},
                 'findings': [{'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'fixed',
                               'verdicts': ['fixed']}]}
        fix = {'step': 'final_fix_check', 'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}
        simplify = SIMPLIFY_STEP
        # a row before started is outside the window
        early = asst('early', model='claude-haiku-4-5', ts='2026-11-05T09:00:00.000Z')
        rows = [early] + self.reviewed('fr', 'Findings: critical=0 important=1 minor=0 unneeded=0',
                                       sub_model='claude-fable-5-1', sub_effort='high',
                                       subagent_type='final-reviewer', description='Final review')
        rows += self.reviewed('fc', 'Verdicts: fixed=1 not_proportionate=0 open=0', sub_model='claude-sonnet-5-5',
                              sub_effort='medium', subagent_type='fix-checker', description='Fix-check final findings')
        self.schema2_run([simplify, final, fix], rows,
                         final_findings={'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0})
        data = self.json()
        first, second = data['runs']
        self.assertEqual((first['schema'], first['record'], first['window'], first['minutes']), (1, old, None, None))
        self.assertEqual(first['warns'], ['WARN: old (2026-11-05): no session transcript found'])
        self.assertIsNone(first['dispatches'])
        self.assertIsNone(first['phases'])
        self.assertIsNone(first['context'])
        transcript = os.path.join(self.projects, 'proj', 'sess-1.jsonl')
        self.assertEqual(second['schema'], 2)
        self.assertEqual(second['window'], {'transcript': transcript, 'start': '2026-11-05T10:00:00.000Z',
                                            'end': '2026-11-05T10:00:10.000Z'})
        self.assertEqual(second['minutes'], 120.0)
        self.assertEqual(second['warns'], [])
        self.assertEqual(sorted(second['models']), ['claude-fable-5-1', 'claude-opus-5-5', 'claude-sonnet-5-5'])
        self.assertEqual(second['main'], {'model': 'claude-opus-5-5', 'effort': None})
        self.assertEqual([{k: d[k] for k in ('kind', 'agent', 'description', 'requested_model', 'model', 'effort',
                                             'skills', 'counts')} for d in second['dispatches']], [
            {'kind': 'final_review', 'agent': 'final-reviewer', 'description': 'Final review', 'requested_model': None,
             'model': 'claude-fable-5-1', 'effort': 'high', 'skills': [],
             'counts': {'critical': 0, 'important': 1, 'minor': 0, 'unneeded': 0}},
            {'kind': 'final_fix_check', 'agent': 'fix-checker', 'description': 'Fix-check final findings',
             'requested_model': None, 'model': 'claude-sonnet-5-5', 'effort': 'medium', 'skills': [],
             'counts': {'fixed': 1, 'not_proportionate': 0, 'open': 0}}])
        board = data['totals']['scoreboard']
        final_row = board['final_review']
        self.assertAlmostEqual(final_row.pop('cost'), 0.0006)  # 10 input and 10 output tokens on Fable 5.1
        self.assertEqual(final_row, {'ran': 2, 'found': 2,
                                     'counts': {'critical': 0, 'important': 1, 'minor': 2, 'unneeded': 0},
                                     'outcomes': {'fixed': 1},
                                     'tokens': {'input': 10, 'output': 10, 'cache_read': 0, 'cache_write': 0},
                                     'fable_pct': None, 'all_pct': None,
                                     'pct_by_account': [{'account': None, 'fable_pct': None, 'all_pct': None}], 'pct_unknown': 1})
        self.assertEqual({k: board['simplify'][k] for k in ('ran', 'found', 'counts', 'outcomes')},
                         {'ran': 2, 'found': 1, 'counts': {'applied': 3, 'skipped': 1}, 'outcomes': {}})
        self.assertEqual(board['plan_review']['ran'], 0)
        self.assertEqual(board['startup'], {'with': 1, 'without': 0})
        self.assertEqual(board['stop_rule'], {'stops': 0})
        self.assertEqual(data['totals']['models']['agents']['final-reviewer'],
                         {'requested': {'-/-': 1}, 'actual': {'claude-fable-5-1/high': 1}, 'mismatches': 0})
        self.assertEqual(data['totals']['models']['main']['full'],
                         {'recommended': {'1': 'opus/medium', '2': 'opus/medium', '3': 'opus/medium',
                                          'out': 'opus/medium'},
                          'actual': {'claude-opus-5-5/-': 1}, 'differs': 0})
        self.assertEqual(data['totals']['health'],
                         {'warns': ['WARN: old (2026-11-05): no session transcript found'],
                          'warnings': [{'text': 'WARN: old (2026-11-05): no session transcript found',
                                        'kind': 'no_transcript',
                                        'run': {'date': '2026-11-05T12:00:00Z', 'project': '/p', 'branch': 'old'},
                                        'session': None, 'step': None, 'skill': None, 'agent': None}],
                          'info': ['Git evidence unavailable for 2 runs']})

    def test_json_prices_the_5_6_models(self):
        self.session([asst('o', model='claude-opus-5-6', u=usage(None, 1000000, 0), ts=self.ts()),
                      asst('s', model='claude-sonnet-5-6-20261221', u=usage(None, 1000000, 0), ts=self.ts())],
                     project='proj')
        data = self.json()
        models = data['sessions'][0]['models']
        self.assertEqual((models['claude-opus-5-6']['cost'], models['claude-sonnet-5-6-20261221']['cost']), (4.0, 2.0))
        self.assertEqual(self.kinds(data=data).count('unpriced_model'), 0)

    def test_json_prices_a_long_haiku_5_5_prompt_at_its_higher_tier(self):
        # The prompt counts input, cache reads and cache writes: 100,000 is the base tier, 100,001 the higher one.
        short = usage(None, 40000, 1000000, cache_write=30000, cache_read=30000)
        long_ = usage(None, 40001, 1000000, cache_write=30000, cache_read=30000)
        self.session([asst('a', model='claude-haiku-5-5', u=short, ts=self.ts()),
                      asst('b', model='claude-haiku-5-5-20261201', u=long_, ts=self.ts())], project='proj')
        models = self.json()['sessions'][0]['models']
        base = (40000 * 0.1 + 30000 * 0.125 + 30000 * 0.01) / 1e6 + 0.5
        high = (40001 * 0.5 + 30000 * 0.625 + 30000 * 0.05) / 1e6 + 2.5
        self.assertAlmostEqual(models['claude-haiku-5-5']['cost'], base)
        self.assertAlmostEqual(models['claude-haiku-5-5-20261201']['cost'], high)

    def test_the_long_prompt_tier_keeps_cache_lifetimes_and_only_its_model(self):
        split = {'ephemeral_5m_input_tokens': 50000, 'ephemeral_1h_input_tokens': 50001}
        u = dict(usage(None, 0, 0, cache_write=100001), cache_creation=split)
        self.assertAlmostEqual(REPORTER.kind_costs(u, 'claude-haiku-5-5')['cache_write'],
                               (50000 * 0.625 + 50001 * 1.0) / 1e6)
        self.assertAlmostEqual(REPORTER.cost(usage(None, 100001, 0), 'claude-haiku-4-5'), 0.100001)

    def test_json_prices_date_suffixed_ids_and_leaves_unknown_models_unpriced(self):
        self.session([asst('h', model='claude-haiku-4-5-20251001', u=usage(None, 1000000, 0), ts=self.ts()),
                      asst('u', model='claude-unknown-1', ts=self.ts())], project='proj')
        data = self.json()
        self.assertEqual(data['runs'], [])
        file = os.path.join(self.projects, 'proj', 'sess-1.jsonl')
        self.assertEqual(data['sessions'], [{
            'file': file, 'start': '2026-11-05T10:00:01.000Z', 'end': '2026-11-05T10:00:02.000Z', 'project': None,
            'replay': False, 'commands': [], 'skills': [], 'typed': [],
            'models': {'claude-haiku-4-5-20251001': {'input': 1000000, 'output': 0, 'cache_read': 0, 'cache_write': 0,
                                                     'cost': 1.0, 'fable_pct': 0.0, 'all_pct': None,
                                                     'pct_by_account': [{'account': None, 'fable_pct': 0.0, 'all_pct': None}]},
                       'claude-unknown-1': {'input': 10, 'output': 10, 'cache_read': 0, 'cache_write': 0,
                                            'cost': None, 'fable_pct': None, 'all_pct': None,
                                            'pct_by_account': [{'account': None, 'fable_pct': None, 'all_pct': None}]}},
            'accounts': [None],
            'phases': [{'name': 'unattributed',
                        'advisor': {'calls': 0, 'cost': 0.0, 'fable_pct': 0.0, 'all_pct': 0.0,
                                    'pct_by_account': []}, 'models': {
                'claude-haiku-4-5-20251001': {'input': 1000000, 'output': 0, 'cache_read': 0, 'cache_write': 0,
                                              'cost': 1.0,
                                              'cost_by_kind': {'input': 1.0, 'output': 0.0, 'cache_read': 0.0,
                                                               'cache_write': 0.0}, 'fable_pct': 0.0, 'all_pct': None,
                                              'pct_by_account': [{'account': None, 'fable_pct': 0.0, 'all_pct': None}]},
                'claude-unknown-1': {'input': 10, 'output': 10, 'cache_read': 0, 'cache_write': 0, 'cost': None,
                                     'cost_by_kind': None, 'fable_pct': None, 'all_pct': None,
                                     'pct_by_account': [{'account': None, 'fable_pct': None, 'all_pct': None}]}},
                        'fable_pct': None, 'all_pct': None, 'pct_by_account': [{'account': None, 'fable_pct': None, 'all_pct': None}]}],
            'efforts': {}, 'startup': False,
            'advisor': {'calls': 0, 'cost': 0.0, 'fable_pct': 0.0, 'all_pct': 0.0, 'pct_by_account': [], 'tokens': {'input': 0, 'output': 0, 'cache_read': 0, 'cache_write': 0},
                        'by_role': {}, 'failed': {}, 'weeks': []},
            'notes': {'notes': 0, 'changed': 0, 'missing': 0}, 'refusals': {},
            'context': {'calls': 2, 'tokens': 1000010, 'median_tokens': 500005.0, 'max_tokens': 1000000,
                        'over_cap': True, 'calls_over_cap': 1, 'handoff': None, 'handoff_to': None,
                        'by_group': [{'group': 'other', 'calls': 2, 'tokens': 1000010, 'median_tokens': 500005.0,
                                      'max_tokens': 1000000, 'over_cap': True, 'calls_over_cap': 1}]},
            'tool_results': {'read': 0, 'edit': 0, 'run': 0, 'bash_other': 0, 'agent': 0, 'mcp': 0, 'other': 0},
            'sweeps': {'inline': 0, 'delegated': 0}, 'sweep_list': [],
            'warns': ['WARN: session sess-1.jsonl: startup guidelines missing'],
            'warnings': [{'text': 'WARN: session sess-1.jsonl: startup guidelines missing', 'kind': 'startup_missing',
                          'run': None, 'session': file, 'step': None, 'skill': None, 'agent': None}],
            'title': None, 'key': key(file), 'started_by': None, 'goal': None, 'spec': None, 'fable_pct': None,
            'all_pct': None, 'pct_by_account': [{'account': None, 'fable_pct': None, 'all_pct': None}]}])
        self.assertEqual(data['totals']['scoreboard']['startup'], {'with': 0, 'without': 1})

    def test_a_model_without_a_price_is_warned_once_under_its_stripped_id(self):
        self.session([self.startup(), asst('f', model='claude-fable-5-2', ts=self.ts()),
                      asst('h', model='claude-haiku-4-5-20251001', ts=self.ts()),
                      asst('z', model='claude-zeta-9', ts=self.ts()),
                      asst('zd', model='claude-zeta-9-20260101', ts=self.ts()),
                      asst('s', model='<synthetic>', u=usage(None, 0, 0), ts=self.ts()),
                      asst('a', iterations=[executor(), dict(ADVISOR, model='claude-omega-1')], ts=self.ts()),
                      asst('e', model='', ts=self.ts())])
        self.assertEqual([w for w in self.health() if 'has no price' in w],
                         ['WARN: claude-omega-1 has no price in PRICES; its cost shows as null',
                          'WARN: claude-zeta-9 has no price in PRICES; its cost shows as null'])
        self.assertEqual(self.kinds().count('unpriced_model'), 2)
        self.assertEqual([(w['run'], w['session']) for w in self.json()['totals']['health']['warnings']
                          if w['kind'] == 'unpriced_model'], [(None, None)] * 2)
        self.assertIn('has no price in PRICES', self.run_report('--brief').splitlines()[-1])

    def test_each_stage_table_day_is_its_changes_row(self):
        changes = self.json()['changes']
        for ref, day in (('claude-workflow#57', STAGES_BY_PACE_FROM), ('claude-workflow#67', PLAN_EFFORT_FROM),
                         ('claude-workflow#72', LEAN_START_FROM), ('claude-workflow#115', OPUS_SEATS_FROM),
                         ('claude-workflow#116', REPLAY_SEATS_FROM)):
            with self.subTest(ref=ref):
                self.assertEqual([r['date'] for r in changes if r['ref'] == ref], [day])

    def staged_run(self, started, path, stage, model, branch='b', effort=None):
        """A run record of path and stage started at started (YYYY-MM-DDTHH:MM:SSZ) and dated the day after, whose
        main session runs on model, at effort when given, in its window."""
        self.day = started[:10]
        self.clock = 0
        date = (datetime.date.fromisoformat(self.day) + datetime.timedelta(days=1)).isoformat() + 'T12:00:00Z'
        head = f'{branch}{stage}'.encode().hex()[:8]
        self.session([self.startup(), asst('m-' + head, model=model, ts=self.ts(), effort=effort),
                      self.record_write(head, started=started, date=date)], project='proj', sid=branch)
        fields = dict(stage=stage, started=started, date=date, branch=branch, head=head)
        rec = plan_record(**fields) if path == 'plan' else run_record(path=path, **fields)
        return rec, date

    def test_a_main_session_on_fable_where_its_stage_calls_for_opus_is_warned(self):
        # (started, path, stage, main model, expected kinds)
        cases = (
            ('2026-11-20T10:00:00Z', 'plan', '2', 'claude-fable-5-2', ['stage_model_differs']),
            ('2026-11-20T10:00:00Z', 'plan', '1', 'claude-fable-5-2', []),
            ('2026-11-20T10:00:00Z', 'full', '1', 'claude-fable-5-2', []),    # stage 1 never warns
            ('2026-11-20T10:00:00Z', 'small', '1', 'claude-fable-5-2', []),   # owner's choice
            ('2026-11-20T10:00:00Z', 'small', '3', 'claude-fable-5-2', ['stage_model_differs']),
            ('2026-11-20T10:00:00Z', 'plan', '2', 'claude-opus-5-5', []),
            ('2026-11-20T10:00:00Z', 'plan', None, 'claude-fable-5-2', []),   # no stage: no cell
            ('2026-11-17T10:00:00Z', 'plan', '2', 'claude-fable-5-2', []),    # install day: the old table allowed it
            ('2026-11-17T10:00:00Z', 'small', '2', 'claude-fable-5-2', ['stage_model_differs']),  # both say opus
            ('2026-11-16T10:00:00Z', 'small', '2', 'claude-fable-5-2', []),   # read before the change
            ('2026-11-20T10:00:00Z', 'full', '2', 'claude-fable-5-2', ['stage_model_differs']),
        )
        for started, path, stage, model, expected in cases:
            with self.subTest(started=started, path=path, stage=stage, model=model):
                self.tearDown()
                self.setUp()
                rec, date = self.staged_run(started, path, stage, model)
                self.records([rec])
                now = ('--now', '2026-11-22T00:00:00Z')
                self.assertEqual([k for k in self.kinds(*now) if k == 'stage_model_differs'], expected)
                text = (f'WARN: b ({date[:10]}): main session ran on claude-fable-5-2 in stage {stage}, which calls '
                        f'for opus on the {path} path')
                self.assertEqual([w for w in self.health(*now) if 'main session ran on' in w],
                                 [text] if expected else [])

    def test_a_qualifying_run_with_no_main_row_in_its_window_is_not_warned(self):
        self.day = '2026-11-20'
        date = '2026-11-21T12:00:00Z'
        self.session([self.startup(), self.record_write('abcd0001', started='2026-11-20T10:00:00Z', date=date)],
                     project='proj')
        self.records([plan_record(stage='2', started='2026-11-20T10:00:00Z', date=date, head='abcd0001')])
        data = self.json('--now', '2026-11-22T00:00:00Z')
        self.assertIsNotNone(data['runs'][0]['window'])
        self.assertNotIn('stage_model_differs', self.kinds(data=data))

    def test_a_main_session_differs_only_from_every_table_its_day_reads(self):
        # (started, main model, what it adds to plan's differs)
        cases = (('2026-11-16T10:00:00Z', 'claude-fable-5-2', 0), ('2026-11-20T10:00:00Z', 'claude-fable-5-2', 1),
                 ('2026-11-17T10:00:00Z', 'claude-opus-5-5', 0))  # on the install day it differs from one table only
        for started, model, differs in cases:
            with self.subTest(started=started, model=model):
                self.tearDown()
                self.setUp()
                rec, _ = self.staged_run(started, 'plan', '2', model)
                self.records([rec])
                data = self.json('--now', '2026-11-22T00:00:00Z')
                self.assertEqual(data['totals']['models']['main']['plan']['differs'], differs)

    def test_a_plan_session_differs_on_effort_only_after_the_effort_day(self):
        day = datetime.date.fromisoformat(PLAN_EFFORT_FROM)
        before, after = ((day + datetime.timedelta(days=n)).isoformat() + 'T10:00:00Z' for n in (-1, 1))
        on = PLAN_EFFORT_FROM + 'T10:00:00Z'
        # (started, stage, main model, main effort, what it adds to plan's differs)
        cases = ((after, '1', 'claude-fable-5-2', 'xhigh', 1), (after, '1', 'claude-fable-5-2', 'medium', 0),
                 (after, '1', 'claude-fable-5-2', None, 0),     # an effort the transcript does not show never differs
                 (after, '2', 'claude-opus-5-5', 'xhigh', 1),
                 (on, '1', 'claude-fable-5-2', 'xhigh', 0),     # the install day: the table before named no effort
                 (before, '1', 'claude-fable-5-2', 'xhigh', 0))
        for started, stage, model, effort, differs in cases:
            with self.subTest(started=started, stage=stage, effort=effort):
                self.tearDown()
                self.setUp()
                rec, _ = self.staged_run(started, 'plan', stage, model, effort=effort)
                self.records([rec])
                data = self.json('--now', (day + datetime.timedelta(days=5)).isoformat() + 'T00:00:00Z')
                self.assertEqual(data['totals']['models']['main']['plan']['differs'], differs)

    def test_the_stage_1_plan_seat_moves_to_opus_on_the_install_day(self):
        day = datetime.date.fromisoformat(OPUS_SEATS_FROM)
        before, on, after = ((day + datetime.timedelta(days=n)).isoformat() + 'T10:00:00Z' for n in (-1, 0, 1))
        # (started, main model, what it adds to plan's differs)
        cases = ((before, 'claude-fable-5-2', 0), (before, 'claude-opus-5-6', 1),
                 (on, 'claude-fable-5-2', 0), (on, 'claude-opus-5-6', 0),
                 (after, 'claude-fable-5-2', 1), (after, 'claude-opus-5-6', 0))
        for started, model, differs in cases:
            with self.subTest(started=started, model=model):
                self.tearDown()
                self.setUp()
                rec, _ = self.staged_run(started, 'plan', '1', model, effort='medium')
                self.records([rec])
                data = self.json('--now', (day + datetime.timedelta(days=3)).isoformat() + 'T00:00:00Z')
                self.assertEqual(data['totals']['models']['main']['plan']['differs'], differs)
                self.assertNotIn('stage_model_differs', self.kinds(data=data))

    def test_a_run_with_no_stage_differs_from_opus_at_medium_after_the_install_day(self):
        on, after = REPLAY_SEATS_FROM + 'T10:00:00Z', AFTER_REPLAY_SEATS + 'T10:00:00Z'
        # (started, path, main model, main effort, what it adds to the path's differs)
        cases = ((after, 'small', 'claude-fable-5-2', 'medium', 1), (after, 'small', 'claude-opus-5-6', 'high', 1),
                 (after, 'small', 'claude-opus-5-6', 'medium', 0),
                 (on, 'small', 'claude-fable-5-2', 'medium', 0),      # the table before left stage 1 to the owner
                 ('2026-11-26T10:00:00Z', 'plan', 'claude-fable-5-2', 'xhigh', 0))   # no stage then: no cell
        for started, path, model, effort, differs in cases:
            with self.subTest(started=started, path=path, model=model, effort=effort):
                self.tearDown()
                self.setUp()
                rec, date = self.staged_run(started, path, None, model, effort=effort)
                self.records([rec])
                data = self.json('--now', date)
                self.assertEqual(sum(data['totals']['models']['main'][path]['actual'].values()), 1)
                self.assertEqual(data['totals']['models']['main'][path]['differs'], differs)
                self.assertNotIn('stage_model_differs', self.kinds(data=data))

    def test_a_plan_run_with_no_day_does_not_differ_on_effort_alone(self):
        # Built by hand, not with staged_run: the record has no started and an unreadable date, so only its head,
        # in the write row's command, ties it to its session.
        self.day = '2026-11-25'
        self.clock = 0
        head = 'abcd0067'
        self.session([self.startup(), asst('m-' + head, model='claude-fable-5-2', ts=self.ts(), effort='xhigh'),
                      self.record_write(head)], project='proj')
        rec = {k: v for k, v in plan_record(stage='1').items() if k != 'started'}
        self.records([dict(rec, date='not a date', head=head)])
        data = self.json('--now', '2026-11-28T00:00:00Z')
        self.assertIsNotNone(data['runs'][0]['window'])   # tied: an untied run is skipped and proves nothing
        self.assertEqual(data['totals']['models']['main']['plan']['actual'], {'claude-fable-5-2/xhigh': 1})
        self.assertEqual(data['totals']['models']['main']['plan']['differs'], 0)

    def test_json_phase_costs_split_by_kind_and_cache_lifetime(self):
        u = {'input_tokens': 1000000, 'output_tokens': 1000000, 'cache_read_input_tokens': 1000000,
             'cache_creation_input_tokens': 2000000,
             'cache_creation': {'ephemeral_5m_input_tokens': 1000000, 'ephemeral_1h_input_tokens': 1000000}}
        self.session([asst('m', model='claude-fable-5-1', u=u, ts=self.ts())], project='proj')
        session = self.json()['sessions'][0]
        [phase] = session['phases']
        entry = phase['models']['claude-fable-5-1']
        self.assertEqual(phase['name'], 'unattributed')
        for kind, dollars in {'input': 10.0, 'output': 50.0, 'cache_read': 0.25, 'cache_write': 32.5}.items():
            self.assertAlmostEqual(entry['cost_by_kind'][kind], dollars)
        self.assertAlmostEqual(entry['cost'], 92.75)
        self.assertAlmostEqual(session['models']['claude-fable-5-1']['cost'], 92.75)

    def test_json_phases_place_a_full_run(self):
        rows = [self.startup(), self.loaded('subagent-driven-development'), self.said(1000)]
        rows += self.reviewed('im1', 'ok', u=usage(None, 20000, 0), subagent_type='implementer',
                              description='Implement Task 1')
        rows += self.reviewed('tr1', 'ok', u=usage(None, 30000, 0), subagent_type='task-reviewer',
                              description='Review Task 1')
        rows += self.reviewed('fc1', 'ok', u=usage(None, 40000, 0), subagent_type='fix-checker',
                              description='Fix-check Task 1')
        rows += self.reviewed('ex1', 'ok', u=usage(None, 50000, 0), subagent_type='Explore',
                              description='Find the callers')
        rows += [self.simplify(), asst('adv', iterations=[executor(2000, 0), ADVISOR], ts=self.ts())]
        rows += self.agent('fx', error=NOT_FOUND, subagent_type='final-reviewer', description='Final review')
        rows += self.reviewed('sa1', 'ok', u=usage(None, 60000, 0), subagent_type='general-purpose', model='opus',
                              description='Reuse pass')
        rows += self.reviewed('fr', 'ok', u=usage(None, 70000, 0), subagent_type='final-reviewer',
                              description='Final review')
        rows += [self.said(3000)]
        rows += self.reviewed('im2', 'ok', u=usage(None, 80000, 0), subagent_type='implementer',
                              description='Fix the final findings')
        rows += self.reviewed('fc2', 'ok', u=usage(None, 90000, 0), subagent_type='fix-checker',
                              description='Fix-check final findings')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'))
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', started='2026-11-05T10:00:00Z')])
        run = self.json()['runs'][0]
        self.assertEqual(phase_inputs(run), {
            'implement': 100000, 'task_review': 30000, 'fix_check': 40000,
            'simplify': 62030,  # the simplify call, the advisor's message, the errored and the launched dispatch's
            'final_review': 70000, 'final_fix_check': 90000,
            'coordination': 54080})  # 1000 + 3000 + Explore's 50000 + seven launches and the record write
        simplify = next(p for p in run['phases'] if p['name'] == 'simplify')
        self.assertEqual(simplify['advisor']['calls'], 1)
        self.assertAlmostEqual(simplify['advisor']['cost'], 0.78)
        final = next(p for p in run['phases'] if p['name'] == 'final_review')['models']['claude-opus-5-5']
        self.assertAlmostEqual(final['cost_by_kind']['input'], 0.28)

    def test_json_phases_place_a_plan_run(self):
        rows = [self.startup(), self.said(1000), self.loaded('brainstorming')]
        rows += self.reviewed('ex', 'ok', u=usage(None, 2000, 0), subagent_type='Explore', description='Read the code')
        rows += [self.said(3000), self.loaded('writing-plans'), self.said(4000)]
        rows += self.reviewed('ps', 'ok', u=usage(None, 5000, 0), subagent_type='plan-simplifier',
                              description='Plan simplify')
        rows += self.reviewed('pr', 'ok', u=usage(None, 6000, 0), subagent_type='plan-reviewer',
                              description='Plan review')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'))
        self.session(rows, project='proj')
        self.records([plan_record(started='2026-11-05T10:00:00Z')])
        self.assertEqual(phase_inputs(self.json()['runs'][0]),
                         {'design': 6010, 'plan_writing': 4030, 'plan_simplify': 5000, 'plan_review': 6000})

    def test_json_phases_follow_the_loads_of_a_full_run_that_designed_itself(self):
        rows = [self.startup(), self.loaded('brainstorming'), self.said(1000), self.loaded('writing-plans'),
                self.said(2000), self.loaded('subagent-driven-development'), self.said(3000),
                self.record_write('c0ffee01', started='2026-11-05T10:00:00Z')]
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', started='2026-11-05T10:00:00Z')])
        self.assertEqual(phase_inputs(self.json()['runs'][0]),
                         {'design': 1000, 'plan_writing': 2000, 'coordination': 3010})

    def test_json_phases_place_a_small_run(self):
        rows = [self.startup(), self.said(1000), self.loaded('brainstorming'), self.said(2000),
                self.loaded('test-driven-development'), self.said(3000), self.simplify(), self.said(4000)]
        rows += self.reviewed('fr', 'ok', u=usage(None, 5000, 0), subagent_type='final-reviewer',
                              description='Final review')
        rows += [self.said(6000)]
        rows += self.reviewed('fc', 'ok', u=usage(None, 7000, 0), subagent_type='fix-checker',
                              description='Fix-check final findings')
        rows.append(self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'))
        self.session(rows, project='proj')
        self.records([run_record(path='small', head='c0ffee01', started='2026-11-05T10:00:00Z')])
        self.assertEqual(phase_inputs(self.json()['runs'][0]), {
            'design': 2000, 'implement': 10030, 'simplify': 4010, 'final_review': 5000, 'final_fix_check': 7000})

    def test_json_phases_place_a_session_with_no_run(self):
        no_time = asst('no-time', u=usage(None, 8000, 0))
        del no_time['timestamp']
        rows = [self.said(1000), self.loaded('brainstorming'),
                asst('adv', iterations=[executor(100, 0), ADVISOR], ts=self.ts())]
        rows += self.reviewed('ex', 'ok', u=usage(None, 3000, 0), subagent_type='Explore', description='Read the code')
        rows += [self.said(2000), self.loaded('writing-plans'), self.said(4000),
                 asst('u', model='claude-unknown-1', u=usage(None, 9000, 0), ts=self.ts()),
                 self.loaded('subagent-driven-development')]
        rows += self.reviewed('im', 'ok', u=usage(None, 5000, 0), subagent_type='general-purpose', model='opus',
                              description='Implement Task 1')
        rows += [self.said(6000), no_time]
        self.session(rows, project='proj')
        # a subagent transcript no dispatch of the session launched
        self.subagent('general-purpose', [asst('wf', u=usage(None, 7000, 0), ts=self.ts())], project='proj',
                      aid='wf', tid='nowhere')
        session = self.json()['sessions'][0]
        self.assertEqual(phase_inputs(session), {'design': 5110, 'plan_writing': 13000, 'implement': 5000,
                                                 'coordination': 6010, 'unattributed': 16000})
        self.assertEqual(session['advisor']['calls'], 1)
        self.assertAlmostEqual(session['advisor']['cost'], 0.78)
        writing = next(p for p in session['phases'] if p['name'] == 'plan_writing')
        self.assertEqual(writing['models']['claude-unknown-1'], {'input': 9000, 'output': 0, 'cache_read': 0,
                                                                 'cache_write': 0, 'cost': None,
                                                                 'cost_by_kind': None, 'fable_pct': None,
                                                                 'all_pct': None,
                                                                 'pct_by_account': [{'account': None, 'fable_pct': None,
                                                                                     'all_pct': None}]})

    def test_json_phases_start_at_the_window_and_simplify_runs_to_its_end(self):
        rows = [self.startup(), self.loaded('writing-plans'), self.said(1000)]  # before the run's start
        started = '2026-11-05T10:00:03.500Z'
        rows += [self.said(2000), user('<command-name>/simplify</command-name>', ts=self.ts()), self.said(3000),
                 self.record_write('c0ffee01', started=started)]
        self.assertGreater(rows[3]['timestamp'], started)
        self.session(rows, project='proj')
        self.records([run_record(path='small', head='c0ffee01', started=started)])
        self.assertEqual(phase_inputs(self.json()['runs'][0]), {'implement': 2000, 'simplify': 3010})

    def test_json_a_runs_simplify_span_ends_with_its_window_in_its_sessions_rows(self):
        rows = [self.startup(), self.loaded('writing-plans'), self.said(1000)]  # before the run's start
        started = '2026-11-05T10:00:03.500Z'
        rows += [self.said(2000), user('<command-name>/simplify</command-name>', ts=self.ts()), self.said(3000),
                 self.record_write('c0ffee01', started=started), self.said(4000)]  # the last after the run's end
        self.session(rows, project='proj')
        self.records([run_record(path='small', head='c0ffee01', started=started)])
        data = self.json()
        self.assertEqual(phase_inputs(data['runs'][0]), {'implement': 2000, 'simplify': 3010})
        self.assertEqual(phase_inputs(data['sessions'][0]), {'plan_writing': 5000})

    def test_json_phases_of_an_unknown_path_start_unattributed(self):
        self.session([self.startup(), self.said(1000), self.record_write('c0ffee01', started='2026-11-05T10:00:00Z')],
                     project='proj')
        self.records([run_record(path='medium', head='c0ffee01', started='2026-11-05T10:00:00Z')])
        self.assertEqual(phase_inputs(self.json()['runs'][0]), {'unattributed': 1010})

    def test_json_a_split_message_takes_the_phase_of_its_fullest_row(self):
        self.session([asst('same', u=usage(None, 500, 1), ts=self.ts()), self.loaded('brainstorming'),
                      asst('same', u=usage(None, 500, 2000), ts=self.ts())], project='proj')
        [phase] = self.json()['sessions'][0]['phases']
        self.assertEqual((phase['name'], phase['models']['claude-opus-5-5']['output']), ('design', 2000))

    def test_json_units_carry_context_per_main_call(self):
        full = {'input_tokens': 100, 'cache_read_input_tokens': 199_900, 'cache_creation_input_tokens': 0,
                'output_tokens': 10}
        self.session([asst('m1', u=full, ts='2026-11-05T10:00:01.000Z'),
                      asst('m2', u={'input_tokens': 50, 'output_tokens': 5}, ts='2026-11-05T10:00:02.000Z')],
                     project='proj')
        self.subagent('implementer', [asst('s1', u=full, ts='2026-11-05T10:00:03.000Z')], project='proj')
        [session] = self.json()['sessions']
        self.assertEqual(session['context'], {'calls': 2, 'tokens': 200_050, 'median_tokens': 100_025.0,
                                              'max_tokens': 200_000, 'over_cap': False, 'calls_over_cap': 0,
                                              'handoff': None, 'handoff_to': None,
                                              'by_group': [{'group': 'other', 'calls': 2, 'tokens': 200_050,
                                                            'median_tokens': 100_025.0, 'max_tokens': 200_000,
                                                            'over_cap': False, 'calls_over_cap': 0}]})

    def test_json_context_counts_calls_past_the_cap_until_a_handoff_or_compaction(self):
        rows = [asst('m1', u=OVER_CAP, ts='2026-11-05T10:00:01.000Z'), asst('m2', u=OVER_CAP, ts='2026-11-05T10:00:02.000Z'),
                asst('m3', [tool_use('h1', 'mcp__ccd_session__start_session',
                                     {'prompt': 'Handoff 1: go', 'background': 'x' * 80})],
                     u=OVER_CAP, ts='2026-11-05T10:00:03.000Z'),
                user([{'type': 'tool_result', 'tool_use_id': 'h1', 'content': '(session_id: local_cccc, name: n)'}],
                     ts='2026-11-05T10:00:04.000Z'),
                asst('m4', u=OVER_CAP, ts='2026-11-05T10:00:05.000Z')]
        self.session(rows, sid='aaaa')
        self.session([asst('c1', u=OVER_CAP, ts='2026-11-05T11:00:01.000Z'),
                      user('summary', ts='2026-11-05T11:00:02.000Z', isCompactSummary=True),
                      asst('c2', u=OVER_CAP, ts='2026-11-05T11:00:03.000Z')], sid='dddd')
        by_file = {os.path.basename(s['file']): s['context'] for s in self.json()['sessions']}
        # m3 is the call at the handoff's time, so m2 and m3 are past the cap; m4 after the handoff is not
        self.assertEqual((by_file['aaaa.jsonl']['calls_over_cap'], by_file['aaaa.jsonl']['handoff']),
                         (2, '2026-11-05T10:00:03.000Z'))
        self.assertEqual((by_file['dddd.jsonl']['calls_over_cap'], by_file['dddd.jsonl']['handoff']), (0, None))

    def test_json_context_takes_a_handoff_made_by_the_first_call_over_the_cap(self):
        self.session([asst('m1', ts='2026-11-05T10:00:01.000Z'),
                      asst('m2', [tool_use('h1', 'mcp__ccd_session__start_session',
                                           {'prompt': 'Handoff 1: go', 'background': 'x' * 80})],
                           u=OVER_CAP, ts='2026-11-05T10:00:02.000Z'),
                      user([{'type': 'tool_result', 'tool_use_id': 'h1',
                             'content': '(session_id: local_cccc, name: n)'}], ts='2026-11-05T10:00:03.000Z'),
                      asst('m3', u=OVER_CAP, ts='2026-11-05T10:00:04.000Z')])
        [session] = self.json()['sessions']
        self.assertEqual((session['context']['calls_over_cap'], session['context']['handoff']),
                         (0, '2026-11-05T10:00:02.000Z'))

    def test_json_a_started_session_names_its_starter(self):
        # the call's result is a proposal card with no session id: the brief alone ties it ("whatever its result")
        self.session(self.handoff('Build the thing, in full detail', result='Proposed task_id: t1'),
                     project='proj', sid='aaaa')
        self.session([self.briefed('Build the thing, in full detail'), asst('b1', ts=self.ts())],
                     project='proj', sid='bbbb')
        by = self.by_file('started_by')
        self.assertEqual(by, {'aaaa.jsonl': None,
                              'bbbb.jsonl': {'key': key(os.path.join(self.projects, 'proj', 'aaaa.jsonl')),
                                             'how': 'started'}})

    def test_json_a_handoff_successor_is_started_by_handoff(self):
        self.session(self.handoff(), project='proj', sid='aaaa')
        self.session([self.briefed(), asst('b1', ts=self.ts())], project='proj', sid='bbbb')
        by = self.by_file('started_by')
        self.assertEqual(by['bbbb.jsonl'], {'key': key(os.path.join(self.projects, 'proj', 'aaaa.jsonl')),
                                            'how': 'handoff'})

    def test_json_a_forks_copied_start_call_starts_nothing(self):
        # the fork 0000 sorts before its parent zzzz, so "first found by path" alone would pick the fork's copied call
        parent = self.handoff('Build the thing, in full detail', sid='zzzz')
        self.session(parent, project='proj', sid='zzzz')
        own = user('Fork here', ts=self.ts(), sessionId='0000')
        self.session(parent + [own, asst('f1', ts=self.ts())], project='proj', sid='0000')
        self.session([self.briefed('Build the thing, in full detail'), asst('b1', ts=self.ts())],
                     project='proj', sid='bbbb')
        by = self.by_file('started_by')
        self.assertEqual(by['bbbb.jsonl'], {'key': key(os.path.join(self.projects, 'proj', 'zzzz.jsonl')),
                                            'how': 'started'})

    def test_json_a_forks_copied_handoff_call_hands_off_nothing(self):
        # the fork 0000 sorts before its parent zzzz and holds zzzz's over-cap handoff call, copied with zzzz's id
        parent = [asst('m1', [tool_use('h1', 'mcp__ccd_session__start_session', {'prompt': 'Handoff 1: go'})],
                       u=OVER_CAP, ts='2026-11-05T10:00:01.000Z'),
                  user([{'type': 'tool_result', 'tool_use_id': 'h1', 'content': '(session_id: local_cccc, name: n)'}],
                       ts='2026-11-05T10:00:02.000Z')]
        for row in parent:
            row['sessionId'] = 'zzzz'
        self.session(parent, project='proj', sid='zzzz')
        own = asst('f1', u=OVER_CAP, ts='2026-11-05T10:00:03.000Z')
        own['sessionId'] = '0000'
        self.session(parent + [own], project='proj', sid='0000')
        self.session([self.briefed(), asst('b1', ts=self.ts())], project='proj', sid='bbbb')
        by = {os.path.basename(s['file']): s for s in self.json()['sessions']}
        # the copied call still counts for the fork's cap, but ties no successor through the fork
        self.assertEqual(by['0000.jsonl']['context']['handoff'], '2026-11-05T10:00:01.000Z')
        self.assertIsNone(by['0000.jsonl']['context']['handoff_to'])
        self.assertEqual(by['bbbb.jsonl']['started_by'],
                         {'key': key(os.path.join(self.projects, 'proj', 'zzzz.jsonl')), 'how': 'handoff'})

    def test_json_a_session_started_as_a_fork_names_its_starter(self):
        parent = [user('Start here', ts=self.ts(), sessionId='aaaa')] + self.handoff('Fork off and do it', sid='aaaa')
        self.session(parent, project='proj', sid='aaaa')
        own = dict(self.briefed('Fork off and do it'), sessionId='dddd')
        self.session(parent + [own, asst('d1', ts=self.ts())], project='proj', sid='dddd')
        by = self.by_file('started_by')
        self.assertEqual(by['dddd.jsonl'], {'key': key(os.path.join(self.projects, 'proj', 'aaaa.jsonl')),
                                            'how': 'started'})

    def test_json_context_names_the_session_handed_off_to(self):
        self.session([asst('m1', ts='2026-11-05T10:00:01.000Z'),
                      asst('m2', [tool_use('h1', 'mcp__ccd_session__start_session',
                                           {'prompt': 'Handoff 1: go', 'background': 'x' * 80})],
                           u=OVER_CAP, ts='2026-11-05T10:00:02.000Z'),
                      user([{'type': 'tool_result', 'tool_use_id': 'h1',
                             'content': '(session_id: local_cccc, name: n)'}], ts='2026-11-05T10:00:03.000Z'),
                      asst('m3', u=OVER_CAP, ts='2026-11-05T10:00:04.000Z')], sid='aaaa')
        self.session([user('Task (from the session that started this one):\nHandoff 1: go',
                           ts='2026-11-05T10:00:05.000Z'),
                      asst('s1', ts='2026-11-05T10:00:06.000Z')], sid='bbbb')
        by = self.by_file('context')
        self.assertEqual(by['aaaa.jsonl']['handoff_to'],
                         key(os.path.join(self.projects, '-Users-me-Work-proj', 'bbbb.jsonl')))
        self.assertIsNone(by['bbbb.jsonl']['handoff_to'])

    def says(self, text):
        """An assistant row whose text is text."""
        return asst(f'says-{self.clock}', [{'type': 'text', 'text': text}], ts=self.ts())

    def writes(self, path):
        """An assistant row whose Write call writes path."""
        return asst(f'writes-{self.clock}', [tool_use(f'wr{self.clock}', 'Write', {'file_path': path, 'content': 'x'})],
                    ts=self.ts())

    def by_file(self, name):
        """The --json sessions' name field, by transcript file name."""
        return {os.path.basename(s['file']): s[name] for s in self.json()['sessions']}

    def ledger_write(self, label='Handoff 1', path=None):
        """A Bash row that appends the ledger line `- label:` to path."""
        path = path or os.path.join(self.root, 'archive', 'run.md')
        cmd = f"echo '- {label}: 11:00, 320K, next: task 4' >> '{path}'"
        return asst(f'w{self.clock}', [tool_use(f'w{self.clock}', 'Bash', {'command': cmd})], ts=self.ts())

    def test_json_a_ledger_handoff_successor_is_started_by_handoff(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        self.session([asst('a1', ts=self.ts()), self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go on\nLedger: {ledger}', ts=self.ts()), asst('b1', ts=self.ts())],
                     project='proj', sid='bbbb')
        self.assertEqual(self.by_file('started_by')['bbbb.jsonl'],
                         {'key': key(os.path.join(self.projects, 'proj', 'aaaa.jsonl')), 'how': 'handoff'})

    def test_a_home_relative_ledger_in_the_brief_ties(self):
        home = os.path.join(self.root, 'home')
        ledger = os.path.join(home, '.claude', 'workflow-archive', 'run.md')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user('Handoff 1: go on\nLedger: ~/.claude/workflow-archive/run.md', ts=self.ts())],
                     project='proj', sid='bbbb')
        data = json.loads(self.run_report('--json', env=dict(CLEAN_ENV, HOME=home, USERPROFILE=home)))
        by = {os.path.basename(s['file']): s['started_by'] for s in data['sessions']}
        self.assertEqual(by['bbbb.jsonl']['how'], 'handoff')

    def test_a_home_relative_ledger_in_backticks_ties(self):
        home = os.path.join(self.root, 'home')
        ledger = os.path.join(home, '.claude', 'workflow-archive', 'run.md')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user('Handoff 1: go on\n- Ledger: `~/.claude/workflow-archive/run.md`', ts=self.ts())],
                     project='proj', sid='bbbb')
        data = json.loads(self.run_report('--json', env=dict(CLEAN_ENV, HOME=home, USERPROFILE=home)))
        by = {os.path.basename(s['file']): s['started_by'] for s in data['sessions']}
        self.assertEqual(by['bbbb.jsonl']['how'], 'handoff')

    def test_a_relative_ledger_in_the_brief_ties_a_relative_write_and_an_absolute_edit(self):
        relative = '.superpowers/sdd/run/progress.md'
        self.session([self.ledger_write(path=relative)], project='proj', sid='aaaa')
        edit = asst('e', [tool_use('e', 'Edit', {'file_path': os.path.join(self.root, 'wt', relative),
                                                  'old_string': 'Open: x', 'new_string': 'Open: x\n- Handoff 2: 12:00'})],
                    ts=self.ts())
        self.session([edit], project='proj', sid='cccc')
        self.session([user(f'Handoff 1: go on\nLedger (SDD): `{relative}`', ts=self.ts())], project='proj', sid='bbbb')
        self.session([user(f'Handoff 2: go on\nLedger: `{relative}`', ts=self.ts())], project='proj', sid='dddd')
        by = self.by_file('started_by')
        self.assertEqual(by['bbbb.jsonl'], {'key': key(os.path.join(self.projects, 'proj', 'aaaa.jsonl')),
                                            'how': 'handoff'})
        self.assertEqual(by['dddd.jsonl'], {'key': key(os.path.join(self.projects, 'proj', 'cccc.jsonl')),
                                            'how': 'handoff'})

    def test_a_ledger_path_with_spaces_ties(self):
        ledger = os.path.join(self.root, 'work archive', 'run.md')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go on\nLedger: {ledger}', ts=self.ts())], project='proj', sid='bbbb')
        self.assertEqual(self.by_file('started_by')['bbbb.jsonl']['how'], 'handoff')

    def test_an_edit_that_keeps_an_old_handoff_line_is_no_ledger_handoff(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        keep = asst('e', [tool_use('e', 'Edit', {'file_path': ledger, 'old_string': '- Handoff 1: 11:00\nOpen: x',
                                                  'new_string': '- Handoff 1: 11:00\nOpen: y'})], ts=self.ts())
        self.session([keep], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go on\nLedger: {ledger}', ts=self.ts())], project='proj', sid='bbbb')
        self.assertIsNone(self.by_file('started_by')['bbbb.jsonl'])

    def test_a_ledger_grep_is_no_ledger_handoff(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        grep = asst('g', [tool_use('g', 'Bash', {'command': f"grep -n 'Handoff 1:' '{ledger}' 2>/dev/null"})],
                    ts=self.ts())
        self.session([grep], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go on\nLedger: {ledger}', ts=self.ts())], project='proj', sid='bbbb')
        self.assertIsNone(self.by_file('started_by')['bbbb.jsonl'])

    def test_a_ledger_after_another_path_on_its_brief_line_ties(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go on\nWorktree {self.root}/wt, ledger {ledger}', ts=self.ts())],
                     project='proj', sid='bbbb')
        self.assertEqual(self.by_file('started_by')['bbbb.jsonl']['how'], 'handoff')

    def test_a_ledger_handoff_successors_brief_goal_is_its_goal(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([user(f'Handoff 1: go on\nGoal: reporting\nLedger: {ledger}', ts=self.ts())],
                     project='proj', sid='bbbb')
        self.assertEqual(self.by_file('goal')['bbbb.jsonl'], 'reporting')

    def test_a_brief_naming_another_ledger_ties_nothing(self):
        self.session([self.ledger_write()], project='proj', sid='aaaa')
        self.session([user('Handoff 1: go on\nLedger: /elsewhere/run.md', ts=self.ts())], project='proj', sid='bbbb')
        self.assertIsNone(self.by_file('started_by')['bbbb.jsonl'])

    def test_the_latest_ledger_write_before_the_successor_wins(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='aaaa')
        self.session([self.ledger_write(path=ledger)], project='proj', sid='cccc')
        self.session([user(f'Handoff 1: go\nLedger: {ledger}', ts=self.ts())], project='proj', sid='bbbb')
        self.assertEqual(self.by_file('started_by')['bbbb.jsonl']['key'],
                         key(os.path.join(self.projects, 'proj', 'cccc.jsonl')))

    def test_a_ledger_write_then_a_start_session_still_names_its_successor(self):
        ledger = os.path.join(self.root, 'archive', 'run.md')
        over = asst('big', ts=self.ts(), u=OVER_CAP)
        self.session([over, self.ledger_write(path=ledger), *self.handoff(f'Handoff 1: go\nLedger: {ledger}')],
                     project='proj', sid='aaaa')
        self.session([self.briefed(f'Handoff 1: go\nLedger: {ledger}'), asst('b1', ts=self.ts())],
                     project='proj', sid='bbbb')
        s = next(s for s in self.json()['sessions'] if s['file'].endswith('aaaa.jsonl'))
        self.assertEqual(s['context']['handoff_to'], key(os.path.join(self.projects, 'proj', 'bbbb.jsonl')))

    def test_json_a_sessions_goal_is_its_last_goal_line(self):
        self.session([self.says('Path: Full\nGoal: ui-slice'), self.says('Now:\nGoal: Brand'),
                      self.says('The rule says to state Goal: <name>\nGoal: <name>')], project='proj')
        self.assertEqual(self.by_file('goal'), {'sess-1.jsonl': 'Brand'})

    def test_json_a_briefs_goal_line_is_the_started_sessions_goal(self):
        self.session(self.handoff('Build the thing.\nGoal: ui-slice', result='Proposed task_id: t1'),
                     project='proj', sid='aaaa')
        self.session([self.briefed('Build the thing.\nGoal: ui-slice'), self.says('On it.')],
                     project='proj', sid='bbbb')
        self.assertEqual(self.by_file('goal'), {'aaaa.jsonl': None, 'bbbb.jsonl': 'ui-slice'})

    def test_json_an_unstarted_sessions_first_user_rows_goal_line_is_no_goal(self):
        self.session([user('Task:\nBuild the thing.\nGoal: ui-slice', ts=self.ts()), self.says('On it.')],
                     project='proj')
        self.assertEqual(self.by_file('goal'), {'sess-1.jsonl': None})

    def test_json_a_later_user_rows_goal_line_is_no_goal(self):
        skill = 'Base directory for this skill: /x/skills/writing-plans\n\n**Goal:** one line\nGoal: x'
        self.session([user('build it', ts=self.ts()), self.says('ok'),
                      user([{'type': 'text', 'text': skill}], ts=self.ts(), isMeta=True)], project='proj')
        self.assertEqual(self.by_file('goal'), {'sess-1.jsonl': None})

    def test_a_forks_copied_goal_lines_are_not_its_own(self):
        parent = self.says('Goal: A')
        parent['sessionId'] = 'par'
        self.session([parent], project='proj', sid='par')
        own = user('Task:\nDo B now.\nGoal: B', ts=self.ts(), sessionId='frk')
        self.session([parent, own, self.says('ok')], project='proj', sid='frk')
        # no start_session call started frk, so its first own user row's goal line is no goal either
        self.assertEqual(self.by_file('goal'), {'par.jsonl': 'A', 'frk.jsonl': None})
        self.assertEqual(self.run_report('--goals').splitlines(), [f'A\tlast {self.day}\t1 sessions\t0 records'])

    def test_json_a_bold_plan_header_goal_is_no_goal(self):
        self.session([self.says('Goal: ui-slice'), self.says('# Plan\n\n**Goal:** Records carry facts')],
                     project='proj')
        self.assertEqual(self.by_file('goal'), {'sess-1.jsonl': 'ui-slice'})

    def test_json_goal_none_is_stated_and_takes_no_record_goal(self):
        self.session([self.says('Path: Small\nGoal: none'), self.record_write('c0ffee01')], project='proj')
        self.records([run_record(head='c0ffee01', schema=8, goal='ui-slice')])
        data = self.json()
        self.assertEqual(data['runs'][0]['goal'], 'ui-slice')
        self.assertIsNone(data['sessions'][0]['goal'])

    def test_json_a_session_without_a_goal_line_takes_its_newest_held_records_goal(self):
        self.session([self.says('ok'), self.record_write('aaaa1111'), self.record_write('bbbb2222', base='aaaa1111')],
                     project='proj', sid='s1')
        self.session([self.says('ok'), self.record_write('cccc3333'), self.record_write('dddd4444', base='cccc3333')],
                     project='proj', sid='s2')
        self.records([run_record(head='aaaa1111', schema=8, goal='A', date='2026-11-05T11:00:00Z'),
                      run_record(head='bbbb2222', schema=8, goal='B', date='2026-11-05T12:00:00Z'),
                      run_record(head='cccc3333', schema=8, goal='A', date='2026-11-05T11:00:00Z'),
                      run_record(head='dddd4444', schema=8, goal=None, date='2026-11-05T12:00:00Z')])
        self.assertEqual(self.by_file('goal'), {'s1.jsonl': 'B', 's2.jsonl': None})

    SPEC = {'project': '/p', 'path': 'docs/superpowers/specs/s.md'}

    def test_json_a_session_takes_the_spec_of_the_newest_record_it_holds(self):
        self.session([self.says('ok')] + self.handoff(), project='proj', sid='aaaa')
        self.session([self.briefed(), self.record_write('aaaa1111'), self.record_write('bbbb2222', base='aaaa1111')],
                     project='proj', sid='bbbb')
        self.session([self.says('unrelated')], project='proj', sid='cccc')
        other = {'project': '/p', 'path': 'docs/superpowers/specs/old.md'}
        self.records([run_record(head='aaaa1111', schema=8, spec=other, date='2026-11-05T11:00:00Z'),
                      run_record(head='bbbb2222', schema=8, spec=self.SPEC, date='2026-11-05T12:00:00Z')])
        self.assertEqual(self.by_file('spec'), {'aaaa.jsonl': self.SPEC, 'bbbb.jsonl': self.SPEC, 'cccc.jsonl': None})

    def test_json_a_session_that_wrote_a_spec_in_a_worktree_takes_it(self):
        self.session([self.writes('/p/.claude/worktrees/w/docs/superpowers/specs/s.md'),
                      self.writes('/p/.claude/worktrees/w/docs/superpowers/plans/pl.md'),
                      self.writes('/p/.claude/worktrees/w/docs/superpowers/specs/other.md')], project='proj', sid='ww')
        self.session([self.says('ok'), self.record_write('c0ffee01')], project='proj', sid='rr')
        self.records([run_record(head='c0ffee01', schema=8, spec=self.SPEC)])
        self.assertEqual(self.by_file('spec'), {'ww.jsonl': self.SPEC, 'rr.jsonl': self.SPEC})

    @unittest.skipUnless(os.name == 'nt', 'Windows only: a backslash is a path separator')
    def test_a_backslash_spec_write_ties_the_session_spec(self):
        spec = {'project': 'C:/Users/me/proj', 'path': 'docs/superpowers/specs/x-design.md'}
        self.session([self.writes('C:\\Users\\me\\proj\\docs\\superpowers\\specs\\x-design.md')], project='proj',
                     sid='ww')
        self.session([self.says('ok'), self.record_write('c0ffee01')], project='proj', sid='rr')
        self.records([run_record(head='c0ffee01', schema=8, spec=spec)])
        self.assertEqual(self.by_file('spec'), {'ww.jsonl': spec, 'rr.jsonl': spec})

    def test_json_a_started_session_takes_its_starters_spec(self):
        self.session(self.handoff('Build B, in full', result='Proposed task_id: t1') + [self.record_write('c0ffee01')],
                     project='proj', sid='aaaa')
        self.session([self.briefed('Build B, in full')] + self.handoff('Build C, in full', result='Proposed'),
                     project='proj', sid='bbbb')
        self.session([self.briefed('Build C, in full'), self.says('ok')], project='proj', sid='cccc')
        # xxxx and yyyy each started the other
        self.session([self.briefed('Cycle to xxxx')] + self.handoff('Cycle to yyyy', result='Proposed'),
                     project='proj', sid='xxxx')
        self.session([self.briefed('Cycle to yyyy')] + self.handoff('Cycle to xxxx', result='Proposed'),
                     project='proj', sid='yyyy')
        self.records([run_record(head='c0ffee01', schema=8, spec=self.SPEC)])
        self.assertEqual(self.by_file('spec'), {'aaaa.jsonl': self.SPEC, 'bbbb.jsonl': self.SPEC,
                                                'cccc.jsonl': self.SPEC, 'xxxx.jsonl': None, 'yyyy.jsonl': None})

    def test_goals_lists_known_goals_newest_first(self):
        self.assertEqual(self.run_report('--goals'), 'Goals: none\n')
        self.session([self.says('Goal: none'), asst('a', [{'type': 'text', 'text': 'Goal: A'}],
                                                     ts='2026-11-06T10:00:00.000Z')], project='proj')
        self.records([run_record(schema=8, goal='A', date='2026-11-04T12:00:00Z'),
                      run_record(schema=8, goal='B', date='2026-11-05T12:00:00Z'),
                      run_record(schema=8, goal=None, date='2026-11-06T12:00:00Z')])
        self.assertEqual(self.run_report('--goals').splitlines(),
                         ['A\tlast 2026-11-06\t1 sessions\t1 records', 'B\tlast 2026-11-05\t0 sessions\t1 records'])

    def test_goals_cleans_junk_goal_names(self):
        self.session([self.says('Goal: standup-insights'), self.says("Goal: to be confirmed once I've read the list.")],
                     project='proj', sid='s1')
        self.session([self.says('Goal: `standup-insights`')], project='proj', sid='s2')
        self.session([self.says('Goal: mentoring-groups (it would also feed your standup tracking)')],
                     project='proj', sid='s3')
        self.session([self.says('Goal: none (neither the brief nor the ledger names a goal)')], project='proj', sid='s4')
        self.records([run_record(schema=8, goal=' `mentoring-groups` ', date='2026-11-04T12:00:00Z'),
                      run_record(schema=8, goal='none (stated)', date='2026-11-04T12:00:00Z'),
                      run_record(schema=8, goal='to be confirmed once I have read it.', date='2026-11-04T12:00:00Z')])
        self.assertEqual(self.run_report('--goals').splitlines(),
                         [f'mentoring-groups\tlast {self.day}\t1 sessions\t1 records',
                          f'standup-insights\tlast {self.day}\t2 sessions\t0 records'])
        self.assertEqual(self.by_file('goal'), {'s1.jsonl': 'standup-insights', 's2.jsonl': 'standup-insights',
                                                's3.jsonl': 'mentoring-groups', 's4.jsonl': None})

    def test_goal_lines_clean_the_remark_before_the_backticks_and_read_a_none_sentence_as_none(self):
        self.assertEqual(REPORTER.goal_lines('Goal: `x` (remark)\nGoal: `<name>`\nGoal: none, nothing fits here.'),
                         ['x', None])
        self.assertIsNone(REPORTER.goal_name('<name>'))

    def test_a_goal_name_is_one_slug(self):
        self.assertEqual([REPORTER.goal_name(v) for v in ('standup-insights.', 'TBD!', '`mentoring-groups (remark)`',
                                                          'nonesuch', 'none-of-these', 'snake_case_2')],
                         ['standup-insights', 'TBD', 'mentoring-groups', 'nonesuch', 'none-of-these', 'snake_case_2'])
        self.assertEqual([REPORTER.goal_name(v) for v in ('to be decided', 'multi account usage', '**bold-name**',
                                                          '"quoted-name"', 'standup-insights, as before',
                                                          'x (a) (b)', 'a/b', '-', '__')], [None] * 9)

    def test_json_context_ignores_a_subagents_compaction(self):
        sub = [asst('sub', ts='2026-11-05T09:30:03.000Z'),
               user('summary', ts='2026-11-05T09:30:04.000Z', isCompactSummary=True)]

        def main(p):
            return [asst(p + '1', u=OVER_CAP, ts='2026-11-05T09:30:01.000Z'),
                    asst(p + '2', u=OVER_CAP, ts='2026-11-05T09:30:02.000Z'),
                    asst(p + '3', u=OVER_CAP, ts='2026-11-05T09:30:05.000Z')]
        # the same transcripts once as a session and once in a run's window, with their own message ids
        self.session(main('p'), project='proj')
        self.subagent('implementer', sub, project='proj')
        self.session(main('r') + [self.record_write('c0ffee01', started='2026-11-05T09:00:00Z')], project='run')
        self.subagent('implementer', sub, project='run')
        self.records([run_record(head='c0ffee01', started='2026-11-05T09:00:00Z')])
        data = self.json()
        [run] = data['runs']
        session = next(s for s in data['sessions'] if s['file'] == os.path.join(self.projects, 'proj', 'sess-1.jsonl'))
        # the run's record-writing row is one more call past the cap
        self.assertEqual((run['context']['calls_over_cap'], session['context']['calls_over_cap']), (3, 2))
        self.assertEqual([(g['group'], g['calls_over_cap']) for g in run['context']['by_group']], [('other', 3)])

    def test_json_units_carry_tool_result_chars_by_class(self):
        def call(tid, name, inp, ts):
            return asst(tid, [tool_use(tid, name, inp)], ts=ts)

        def result(tid, content, ts):
            return user([{'type': 'tool_result', 'tool_use_id': tid, 'content': content}], ts=ts)
        rows = [call('r1', 'Read', {'file_path': '/a'}, '2026-11-05T10:00:01.000Z'),
                result('r1', 'seven c', '2026-11-05T10:00:02.000Z'),
                call('b1', 'Bash', {'command': 'cd /x && cat y'}, '2026-11-05T10:00:03.000Z'),
                result('b1', [{'type': 'text', 'text': 'abc'}], '2026-11-05T10:00:04.000Z'),
                call('b2', 'Bash', {'command': 'git log -1'}, '2026-11-05T10:00:05.000Z'),
                result('b2', 'xx', '2026-11-05T10:00:06.000Z'),
                call('b5', 'Bash', {'command': 'cd /x && grep -n a f'}, '2026-11-05T10:00:06.100Z'),
                result('b5', 'ggg', '2026-11-05T10:00:06.200Z'),
                call('b6', 'Bash', {'command': 'git log'}, '2026-11-05T10:00:06.300Z'),
                result('b6', 'hhhhh', '2026-11-05T10:00:06.400Z'),
                call('b7', 'Bash', {'command': 'cat /a'}, '2026-11-05T10:00:06.500Z'),
                result('b7', 'iiiiiiii', '2026-11-05T10:00:06.600Z'),
                call('b3', 'Bash', {'command': 'git commit -m x'}, '2026-11-05T10:00:07.000Z'),
                result('b3', 'y', '2026-11-05T10:00:08.000Z'),
                call('b4', 'Bash', {'command': '/usr/bin/python3 -I t.py'}, '2026-11-05T10:00:09.000Z'),
                result('b4', 'zzzz', '2026-11-05T10:00:10.000Z'),
                call('w1', 'mcp__ccd_turn__wrap_up', {'recap': 'r'}, '2026-11-05T10:00:11.000Z'),
                result('w1', 'ok', '2026-11-05T10:00:12.000Z'),
                result('nope', 'orphan', '2026-11-05T10:00:13.000Z')]
        self.session(rows, project='proj')
        [session] = self.json()['sessions']
        # read is the Read, the cat after cd, the prefixed git log, grep after cd and a prefix, the git log after a
        # longer prefix and the prefixed read; other is the orphan result
        self.assertEqual(session['tool_results'],
                         {'read': 28, 'bash_other': 1, 'run': 4, 'agent': 0, 'edit': 0, 'mcp': 2, 'other': 6})

    def test_json_sweeps_count_inline_runs_of_reads_and_delegated_lookups(self):
        def read(i):
            return asst(f'r{i}', [tool_use(f'r{i}', 'Read', {'file_path': f'/f{i}'})],
                        ts=f'2026-11-05T10:00:{i:02d}.000Z')
        edit_read = asst('e1', [tool_use('e1', 'Edit', {'file_path': '/f2'})], ts='2026-11-05T10:00:20.000Z')
        edit_other = asst('e2', [tool_use('e2', 'Edit', {'file_path': '/other'})], ts='2026-11-05T10:00:40.000Z')
        sweep = asst('a1', [tool_use('a1', 'Agent', {'subagent_type': 'sweeper', 'prompt': 'find x',
                                                     'description': 'Find x'})],
                     ts='2026-11-05T10:00:50.000Z')
        launched = user([{'type': 'tool_result', 'tool_use_id': 'a1', 'content': 'found'}], ts='2026-11-05T10:00:50.500Z')
        notebook = [asst(f'n{i}', [tool_use(f'n{i}', 'Read', {'file_path': '/n.ipynb'})],
                         ts=f'2026-11-05T10:00:{50 + i:02d}.000Z') for i in range(1, 6)]
        notebook_edit = asst('ne', [tool_use('ne', 'NotebookEdit', {'notebook_path': '/n.ipynb'})],
                             ts='2026-11-05T10:00:56.000Z')
        # five reads then an edit of one of them, five reads then an edit of another file, four reads then a sweeper,
        # five reads of a notebook then an edit of it
        self.session([read(i) for i in range(1, 6)] + [edit_read] + [read(i) for i in range(21, 26)] + [edit_other]
                     + [read(i) for i in range(41, 45)] + [sweep, launched] + notebook + [notebook_edit], project='proj')
        [session] = self.json()['sessions']
        self.assertEqual(session['sweeps'], {'inline': 1, 'delegated': 1})
        # the run ended by an edit of one of its files and the notebook run are in neither the counts nor the list
        self.assertEqual(session['sweep_list'], [
            {'kind': 'inline', 'time': '2026-11-05T10:00:21.000Z', 'files': ['/f21', '/f22', '/f23', '/f24', '/f25']},
            {'kind': 'delegated', 'time': sweep['timestamp'], 'agent_id': None, 'description': 'Find x'}])

    def test_json_a_sweep_list_is_in_time_order(self):
        sweep = asst('a1', [tool_use('a1', 'Agent', {'subagent_type': 'sweeper', 'prompt': 'find x',
                                                     'description': 'Find x'})],
                     ts='2026-11-05T10:00:01.000Z')
        launched = user([{'type': 'tool_result', 'tool_use_id': 'a1', 'content': 'found'}], ts='2026-11-05T10:00:01.500Z')
        reads = [asst(f'r{i}', [tool_use(f'r{i}', 'Read', {'file_path': f'/f{i}'})], ts=f'2026-11-05T10:00:{10 + i}.000Z')
                 for i in range(1, 6)]
        self.session([sweep, launched] + reads, project='proj')
        [session] = self.json()['sessions']
        self.assertEqual([s['kind'] for s in session['sweep_list']], ['delegated', 'inline'])

    def test_json_a_runs_sweep_list_holds_its_delegated_sweep(self):
        rows = self.reviewed('sw', 'found', subagent_type='sweeper', description='Find y')
        self.schema2_run([SIMPLIFY_STEP], rows)
        self.records([run_record(head='nowhere', branch='lost', schema=2)])
        run, lost = self.json()['runs']
        [dispatch] = run['dispatches']
        self.assertEqual(run['sweep_list'],
                         [{'kind': 'delegated', 'time': rows[0]['timestamp'], 'agent_id': 'sw', 'description': 'Find y'}])
        self.assertEqual(run['sweep_list'][0]['agent_id'], dispatch['id'])
        self.assertEqual(run['sweeps'], {'inline': 0, 'delegated': 1})
        self.assertIsNone(lost['sweep_list'])

    def test_json_a_sweeper_that_never_launched_is_no_delegated_sweep(self):
        rows = self.agent('sw1', error="Agent type 'sweeper' not found. Available agents: general-purpose",
                          subagent_type='sweeper', description='Sweep')
        rows += self.agent('sw2', subagent_type='sweeper', description='Sweep')
        self.session(rows, project='proj')
        [session] = self.json()['sessions']
        self.assertEqual(session['sweeps'], {'inline': 0, 'delegated': 1})

    def test_json_context_takes_a_messages_largest_iteration(self):
        # an advisor consult mid-message: two executor samplings over the same prefix, each under the cap
        self.session([asst('m1', iterations=[executor(200_000, 1), ADVISOR, executor(250_000, 1)])], project='proj')
        context = self.json()['sessions'][0]['context']
        self.assertEqual((context['tokens'], context['max_tokens'], context['over_cap']), (250_000, 250_000, False))

    def copied_transcript(self):
        """A transcript and its copy, each with five reads and their results, then 52 calls past the cap; the copy goes
        on with one call of its own."""
        rows = []
        for i in range(1, 6):
            rows += [asst(f'r{i}', [tool_use(f'r{i}', 'Read', {'file_path': f'/f{i}'})], ts=f'2026-11-05T10:00:{i:02d}.000Z'),
                     user([{'type': 'tool_result', 'tool_use_id': f'r{i}', 'content': 'abcd'}],
                          ts=f'2026-11-05T10:00:{i:02d}.500Z')]
        rows += [asst(f'p{i}', u=OVER_CAP, ts=f'2026-11-05T11:{i // 60:02d}:{i % 60:02d}.000Z') for i in range(52)]
        self.session(rows, sid='a-orig')
        self.session(rows + [asst('fork', ts='2026-11-05T12:00:00.000Z')], sid='b-copy')

    def test_json_a_copied_transcript_counts_its_tool_results_and_sweeps_once(self):
        self.copied_transcript()
        [week] = self.json()['totals']['context']
        self.assertEqual((week['calls'], week['tool_results']['read'], week['sweeps']['inline']), (58, 20, 1))

    def test_health_counts_a_copied_transcript_once(self):
        self.copied_transcript()
        out = self.run_report('--health', '--now', '2026-11-06T00:00:00Z')
        self.assertEqual(out.splitlines()[-2:], ['inline sweeps: 1', 'over the cap without a handoff: 1 transcripts'])

    def test_totals_context_rows_sum_units_by_week(self):
        small = {'input_tokens': 100, 'output_tokens': 1}
        self.session([asst('a', u=small, ts='2026-11-05T10:00:01.000Z'),
                      asst('b', u=OVER_CAP, ts='2026-11-05T10:00:02.000Z')], sid='w1')
        self.session([asst('c', u=small, ts='2026-11-09T10:00:01.000Z')], sid='w2')
        rows = self.json('--now', '2026-11-10T00:00:00Z')['totals']['context']  # the default NOW, 2026-11-07, would drop w2
        self.assertEqual([(r['week'], r['calls'], r['tokens'], r['max_tokens'], r['units_over_cap']) for r in rows],
                         [('2026-11-01', 2, 300_101, 300_001, 1), ('2026-11-08', 1, 100, 100, 0)])
        self.assertEqual(rows[0]['sweeps'], {'inline': 0, 'delegated': 0})

    def test_html_shows_the_context_totals(self):
        self.session([asst('a', u={'input_tokens': 100, 'output_tokens': 1}, ts='2026-10-30T10:00:01.000Z')], sid='w1')
        self.session([asst('b', u=OVER_CAP, ts='2026-11-05T10:00:02.000Z')], sid='w2')
        html = self.html()
        for fact, value in (('context calls', 2), ('context tokens', 300_101), ('context max tokens', 300_001),
                            ('units over the cap', 1), ('tool-result characters: read', 0), ('inline sweeps', 0)):
            self.assertIn(f'<tr><td>{fact}</td><td>{value}</td></tr>', html)

    def test_health_information_lines_count_sweeps_and_transcripts_over_the_cap(self):
        reads = [asst(f'r{i}', [tool_use(f'r{i}', 'Read', {'file_path': f'/f{i}'})], ts=f'2026-11-05T10:00:{i:02d}.000Z')
                 for i in range(1, 6)]
        past = [asst(f'p{i}', u=OVER_CAP, ts=f'2026-11-05T11:{i // 60:02d}:{i % 60:02d}.000Z') for i in range(52)]
        self.session(reads + past, sid='busy')
        out = self.run_report('--health', '--now', '2026-11-06T00:00:00Z')
        self.assertEqual(out.splitlines()[-2:], ['inline sweeps: 1', 'over the cap without a handoff: 1 transcripts'])

    CAP_NOW = ('--now', '2026-11-13T00:00:00Z')  # after CAP_OFFER_FROM's rows

    def context(self, tokens, *blocks, model='claude-opus-5-5', day=CAP_OFFER_FROM):
        """A main-session message by model of tokens input tokens on day, holding the tool calls blocks."""
        self.day = day
        return asst(f'c-{self.clock}', list(blocks) or None, model=model, u=usage(None, tokens, 0), ts=self.ts())

    def offer(self, label='Yes, hand off', ask='Hand off now?', labels=None):
        """A wrap-up call whose ask is ask and whose action labels are labels, else label alone."""
        return tool_use(f'o{self.clock}', 'mcp__ccd_turn__wrap_up', {'ask': ask, 'actions': [{'label': l} for l in labels or [label]]})

    def turn_end(self, errors=()):
        """A turn end's stop_hook_summary row, its hookErrors errors."""
        return {'type': 'system', 'subtype': 'stop_hook_summary', 'timestamp': self.ts(), 'hookCount': 1,
                'hookInfos': [{'command': 'callback'}], 'hookErrors': list(errors), 'hookAdditionalContext': [],
                'preventedContinuation': False, 'stopReason': '', 'level': 'suggestion'}

    def stop_hook_error(self, kind, text):
        """The attachment row a Stop hook's error of kind writes just before the turn end's summary, then that summary."""
        return [{'type': 'attachment', 'timestamp': self.ts(),
                 'attachment': {'type': kind, 'hookName': 'Stop', 'toolUseID': 'tu', 'hookEvent': 'Stop',
                                'blockingError': {'blockingError': text, 'command': '/x/hold.py'}}},
                self.turn_end([text])]

    def held_end(self):
        """A turn end the Stop hook held."""
        return self.stop_hook_error('hook_blocking_error', 'HOLD: offer the handoff')

    def cap_warns(self, out=None):
        """The no-offer warning lines of --health at CAP_NOW, or of out."""
        out = self.run_report('--health', *self.CAP_NOW) if out is None else out
        return [line for line in out.splitlines() if 'no handoff offer' in line]

    def slips(self, n, k, name='sess-1.jsonl'):
        return [f'WARN: session {name}: turn ends past the context cap with no handoff offer: {n} (largest {k}K)']

    def two_slips(self):
        return [self.context(310_000), self.turn_end(), self.context(377_000), self.turn_end()]

    def test_no_slip_under_the_cap(self):
        self.session([self.context(299_999), self.turn_end()])
        self.assertEqual(self.cap_warns(), [])

    def test_a_session_that_ends_turns_past_the_cap_with_no_offer_warns(self):
        self.session(self.two_slips())
        self.assertEqual(self.cap_warns(), self.slips(2, 377))

    def test_an_offer_moves_the_threshold_by_the_step(self):
        self.session([self.context(310_000, self.offer()), self.turn_end(), self.context(359_000), self.turn_end(),
                      self.context(361_000), self.turn_end()])
        self.assertEqual(self.cap_warns(), self.slips(1, 361))

    def test_an_offer_under_the_cap_keeps_the_cap(self):
        self.session([self.context(200_000, self.offer()), self.context(301_000), self.turn_end()])
        self.assertEqual(self.cap_warns(), self.slips(1, 301))

    def test_an_offer_in_a_question_dialog_is_no_slip(self):
        ask = tool_use('q1', 'AskUserQuestion', {'questions': [{'question': 'Next?', 'options': [{'label': 'Handoff now'}]}]})
        self.session([self.context(310_000, ask), self.turn_end()])
        self.assertEqual(self.cap_warns(), [])

    def test_a_compact_button_is_an_offer(self):
        self.session([self.context(460_000, self.offer('Compact')), self.turn_end()])
        self.assertEqual(self.cap_warns(), [])

    def test_a_question_mentioning_a_handoff_is_no_offer(self):
        payment = self.offer(ask='Automate the payment hand-off too?', labels=['Yes', 'No'])
        self.session([self.context(310_000, payment), self.turn_end()])
        self.assertEqual(self.cap_warns(), self.slips(1, 310))

    def test_a_started_handoff_counts_as_an_offer(self):
        self.day = CAP_OFFER_FROM
        started = self.handoff()
        started[0]['message']['usage'] = usage(None, 310_000, 0)
        self.session(started + [self.turn_end()])
        self.assertEqual(self.cap_warns(), [])

    def test_a_ledger_handoff_write_counts_as_an_offer(self):
        self.day = CAP_OFFER_FROM
        write = asst('w', [tool_use('w', 'Bash', {'command': "echo 'Handoff 2: x' >> /tmp/run.md"})], ts=self.ts(),
                     u=usage(None, 310_000, 0))
        self.session([write, self.turn_end()])
        self.assertEqual(self.cap_warns(), [])

    def test_a_forks_copied_handoff_raises_its_threshold(self):
        self.day = CAP_OFFER_FROM
        parent = self.handoff(sid='zzzz') + [dict(self.turn_end(), sessionId='zzzz')]
        parent[0]['message']['usage'] = usage(None, 310_000, 0)
        self.session(parent, sid='zzzz')
        self.session(parent + [user('Fork here', ts=self.ts(), sessionId='0000')], sid='0000')
        self.assertEqual(self.cap_warns(), [])

    def test_a_compaction_resets_the_threshold(self):
        self.session([self.context(310_000, self.offer()), user('summary', ts=self.ts(), isCompactSummary=True),
                      self.context(120_000), self.turn_end(), self.context(305_000), self.turn_end()])
        self.assertEqual(self.cap_warns(), self.slips(1, 305))

    def test_a_held_turn_end_is_no_slip(self):
        self.session([self.context(310_000), *self.held_end(), self.context(310_000, self.offer()),
                      self.turn_end()])
        self.assertEqual(self.cap_warns(), [])

    def test_a_failed_stop_hook_is_no_hold(self):
        self.session([self.context(310_000),
                      *self.stop_hook_error('hook_non_blocking_error', 'Hook script appears to be missing')])
        self.assertEqual(self.cap_warns(), self.slips(1, 310))

    def test_turn_ends_before_the_install_day_are_no_slips(self):
        rows = [self.context(310_000), self.turn_end()]
        before = self.day_before(CAP_OFFER_FROM)
        self.session([dict(row, timestamp=before + row['timestamp'][10:]) for row in rows])
        self.assertEqual(self.cap_warns(), [])

    def test_a_slip_before_the_week_does_not_warn_again(self):
        def on(day, rows):
            return [dict(row, timestamp=day + row['timestamp'][10:]) for row in rows]
        last_week = on('2026-11-14', [self.context(310_000), self.turn_end(), self.context(310_000, self.offer()),
                                      self.turn_end()])
        self.session(last_week + on('2026-11-15', [self.context(320_000), self.turn_end()]))
        self.assertEqual(self.cap_warns(self.run_report('--health', '--now', '2026-11-16T00:00:00Z')), [])

    def test_a_forked_copy_of_a_slip_warns_once(self):
        rows = [self.context(310_000), self.turn_end()]
        self.session(rows, sid='a-orig')
        self.session(rows, sid='b-copy')
        self.assertEqual(self.cap_warns(), self.slips(1, 310, 'a-orig.jsonl'))

    def test_the_no_offer_warning_is_in_json(self):
        self.session(self.two_slips())
        data = self.json(*self.CAP_NOW)
        cap = [w for w in data['totals']['health']['warnings'] if w['kind'] == 'cap_no_offer']
        self.assertEqual([w['session'] for w in cap], [os.path.join(self.projects, '-Users-me-Work-proj', 'sess-1.jsonl')])

    def test_a_slip_inside_a_run_warns_on_its_session(self):
        self.session(self.two_slips() + [self.record_write('c0ffee01', started='2026-11-12T09:00:00Z')], project='proj')
        self.records([run_record(head='c0ffee01', started='2026-11-12T09:00:00Z', date='2026-11-12T12:00:00Z')])
        self.assertEqual(self.cap_warns(), self.slips(2, 377))
        data = self.json(*self.CAP_NOW)
        self.assertEqual(len(data['runs']), 1)
        cap = [w for w in data['totals']['health']['warnings'] if w['kind'] == 'cap_no_offer']
        self.assertEqual([(w['session'], w['run']) for w in cap],
                         [(os.path.join(self.projects, 'proj', 'sess-1.jsonl'), None)])

    def test_the_no_offer_warning_is_the_same_with_no_cache(self):
        self.session([self.context(310_000), *self.held_end(), self.context(310_000, self.offer()),
                      self.turn_end(), self.context(370_000), self.turn_end()])
        outputs = [self.run_report('--health', *self.CAP_NOW), self.run_report('--health', *self.CAP_NOW),
                   self.run_report('--health', '--no-cache', *self.CAP_NOW)]
        self.assertEqual(outputs[1:], outputs[:1] * 2)
        self.assertEqual(self.cap_warns(outputs[0]), self.slips(1, 370))

    def test_a_context_with_no_timestamp_is_no_crash(self):
        late = asst('no-time', u=usage(None, 5, 0))
        del late['timestamp']
        self.session(self.two_slips() + [late])
        self.assertEqual(self.cap_warns(), self.slips(2, 377))

    FABLE = 'claude-fable-5-2'
    OPUS = 'claude-opus-5-5'

    @staticmethod
    def day_before(day):
        return (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat()

    def test_cap_at_is_500k_on_fable_from_its_install_day(self):
        day = FABLE_CAP_FROM
        self.assertEqual(REPORTER.cap_at(self.FABLE, day + 'T00:00:00Z'), 500_000)
        self.assertEqual(REPORTER.cap_at(self.FABLE, self.day_before(day) + 'T23:59:59Z'), 300_000)
        self.assertEqual(REPORTER.cap_at(self.OPUS, day + 'T00:00:00Z'), 300_000)
        self.assertEqual(REPORTER.cap_at('', day + 'T00:00:00Z'), 300_000)
        self.assertEqual(REPORTER.cap_at('<synthetic>', day + 'T00:00:00Z'), 300_000)
        self.assertEqual(REPORTER.cap_at(self.FABLE, None), 300_000)

    def fable_slips(self, *calls, day=None):
        """cap_slips over calls, each (model, tokens) for a context or a bare event kind, timed in order on day
        (FABLE_CAP_FROM by default), then one turn end."""
        day = day or FABLE_CAP_FROM
        contexts, events = [], []
        for i, call in enumerate(calls + ('turn_end',), 1):
            t = f'{day}T10:00:{i:02d}.000Z'
            if isinstance(call, tuple):
                contexts.append((t, call[1], call[0]))
            else:
                events.append((t, call, False))
        return REPORTER.cap_slips(contexts, events)

    def test_cap_slips_judge_each_call_by_its_own_models_cap(self):
        self.assertEqual(len(self.fable_slips((self.FABLE, 500_001))), 1)
        self.assertEqual(self.fable_slips((self.OPUS, 350_000), (self.FABLE, 350_000)), [])
        self.assertEqual(len(self.fable_slips((self.FABLE, 400_000), (self.OPUS, 400_000))), 1)
        before = self.day_before(FABLE_CAP_FROM)
        self.assertEqual(len(self.fable_slips((self.FABLE, 350_000), day=before)), 1)

    def test_cap_slips_an_offer_raises_the_floor_over_the_fable_cap(self):
        self.assertEqual(self.fable_slips((self.OPUS, 480_000), 'offer', (self.FABLE, 520_000)), [])
        self.assertEqual(len(self.fable_slips((self.OPUS, 480_000), 'offer', (self.FABLE, 531_000))), 1)

    def test_cap_slips_a_compaction_drops_the_floor_to_the_fable_cap(self):
        self.assertEqual(self.fable_slips((self.FABLE, 600_000), 'offer', 'compact', (self.FABLE, 450_000)), [])
        self.assertEqual(len(self.fable_slips((self.FABLE, 600_000), 'offer', 'compact', (self.FABLE, 500_001))), 1)

    def test_context_facts_judge_each_call_by_its_own_models_cap(self):
        day = FABLE_CAP_FROM
        def over(model, on):
            return REPORTER.context_facts([(f'{on}T10:00:0{i}.000Z', 400_000, model) for i in (1, 2)], [])['over_cap']
        self.assertEqual((over(self.FABLE, day), over(self.OPUS, day), over(self.FABLE, self.day_before(day))),
                         (False, True, True))

    def test_calls_over_cap_skip_a_call_under_its_raised_cap(self):
        def facts(*calls, **on):
            found = self.facts(*calls, **on)
            return found['over_cap'], found['calls_over_cap']
        F, O = self.FABLE, self.OPUS
        self.assertEqual(facts((F, 400), (O, 400)), (True, 0))
        self.assertEqual(facts((O, 310), (F, 320), (F, 320), (F, 320)), (True, 0))
        self.assertEqual(facts((O, 310), (F, 320), (O, 330)), (True, 1))
        # before the install day every call keeps the default cap and counts as before
        self.assertEqual(facts((F, 310), (F, 320), (F, 330), on=self.day_before(FABLE_CAP_FROM)), (True, 2))

    def facts(self, *calls, on=FABLE_CAP_FROM):
        """context_facts for calls, (model, thousands of tokens) each, on day on."""
        return REPORTER.context_facts([(f'{on}T10:00:0{i}.000Z', n * 1000, model)
                                       for i, (model, n) in enumerate(calls, 1)], [])

    def test_cap_group_is_fable_only_on_fable(self):
        self.assertEqual([REPORTER.cap_group(m) for m in (self.FABLE, self.OPUS, None, 3)],
                         ['fable', 'other', 'other', 'other'])

    def test_by_group_splits_the_calls_and_adds_up(self):
        F, O = self.FABLE, self.OPUS
        found = self.facts((O, 310), (F, 400), (O, 100), (F, 200))
        self.assertEqual(found['by_group'], [
            {'group': 'fable', 'calls': 2, 'tokens': 600_000, 'median_tokens': 300_000, 'max_tokens': 400_000,
             'over_cap': False, 'calls_over_cap': 0},
            {'group': 'other', 'calls': 2, 'tokens': 410_000, 'median_tokens': 205_000, 'max_tokens': 310_000,
             'over_cap': True, 'calls_over_cap': 1}])
        self.assertEqual(sum(g['calls_over_cap'] for g in found['by_group']), found['calls_over_cap'])

    def test_by_group_holds_only_groups_with_calls(self):
        self.assertEqual([g['group'] for g in self.facts((self.OPUS, 100), (None, 100))['by_group']], ['other'])
        self.assertEqual([g['group'] for g in self.facts((self.FABLE, 100))['by_group']], ['fable'])

    def test_by_group_counts_a_call_after_another_groups_overrun(self):
        before = self.day_before(FABLE_CAP_FROM)
        fable, other = self.facts((self.OPUS, 310), (self.FABLE, 200), on=before)['by_group']
        self.assertEqual((fable['over_cap'], fable['calls_over_cap'], other['calls_over_cap']), (False, 1, 0))
        [fable] = self.facts((self.FABLE, 310), on=before)['by_group']  # judged at 300K before its cap
        self.assertTrue(fable['over_cap'])

    def test_json_context_carries_by_group_for_a_session(self):
        self.session([self.context(400_000, model=self.FABLE, day=FABLE_CAP_FROM),
                       self.context(100_000, day=FABLE_CAP_FROM), self.turn_end()])
        [session] = self.json('--now', '2026-12-04T00:00:00Z')['sessions']
        self.assertEqual([(g['group'], g['calls'], g['max_tokens']) for g in session['context']['by_group']],
                         [('fable', 1, 400_000), ('other', 1, 100_000)])

    def test_context_caps_agree_with_cap_at(self):
        caps = REPORTER.context_caps()
        self.assertEqual([(c['group'], c['from']) for c in caps],
                         [('fable', None), ('fable', FABLE_CAP_FROM), ('other', None)])
        for model in (self.FABLE, self.OPUS, None):
            group = REPORTER.cap_group(model)
            for day in (self.day_before(FABLE_CAP_FROM), FABLE_CAP_FROM, '2027-01-01'):
                [tokens] = [c['tokens'] for c in caps if c['group'] == group and (c['from'] or '') <= day][-1:]
                self.assertEqual(tokens, REPORTER.cap_at(model, day + 'T12:00:00Z'), (model, day))

    def test_weekly_context_rows_split_by_group(self):
        day = FABLE_CAP_FROM
        self.session([self.context(600_000, model=self.FABLE, day=day), self.context(400_000, day=day)], sid='both')
        self.session([self.context(100_000, day=day)], sid='opus')
        out = self.json('--now', '2026-12-04T00:00:00Z')
        self.assertEqual(out['totals']['context_caps'], REPORTER.context_caps())
        [row] = out['totals']['context']
        self.assertEqual(row['units_over_cap'], 1)
        self.assertEqual([(g['group'], g['calls'], g['units_over_cap']) for g in row['by_group']],
                         [('fable', 1, 1), ('other', 2, 1)])
        self.assertEqual(sum(g['calls'] for g in row['by_group']), row['calls'])
        self.assertEqual(sum(g['tokens'] for g in row['by_group']), row['tokens'])
        self.assertEqual(max(g['max_tokens'] for g in row['by_group']), row['max_tokens'])

    def fable_session(self, model, day):
        """A main session of two 400K calls by model and a turn end, on day; its --health cap warnings and its
        --json context's over_cap."""
        self.session([self.context(400_000, model=model, day=day), self.context(400_000, model=model, day=day),
                      self.turn_end()])
        now = ('--now', (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat() + 'T00:00:00Z')
        [session] = self.json(*now)['sessions']
        return self.cap_warns(self.run_report('--health', *now)), session['context']['over_cap']

    def test_a_fable_session_at_400k_is_under_its_cap(self):
        self.assertEqual(self.fable_session(self.FABLE, FABLE_CAP_FROM), ([], False))

    def test_an_opus_session_at_400k_is_over_its_cap(self):
        self.assertEqual(self.fable_session(self.OPUS, FABLE_CAP_FROM), (self.slips(1, 400), True))

    def test_a_fable_session_before_the_fable_cap_is_over_the_old_cap(self):
        self.assertEqual(self.fable_session(self.FABLE, self.day_before(FABLE_CAP_FROM)),
                         (self.slips(1, 400), True))

    def test_health_and_brief_default_to_the_last_seven_days(self):
        self.records([run_record(branch='old-branch', date='2026-10-20T12:00:00Z',
                                 simplify={'ran': 'no', 'applied': 0, 'skipped': 0}),
                      run_record(branch='new-branch', date='2026-11-05T12:00:00Z',
                                 simplify={'ran': 'no', 'applied': 0, 'skipped': 0})])
        now = '2026-11-06T00:00:00Z'
        self.assertNotIn('old-branch', self.run_report('--health', '--now', now))
        self.assertIn('new-branch', self.run_report('--health', '--now', now))
        self.assertIn('old-branch', self.run_report('--health', '--now', now, '--since', '2026-10-01'))
        self.assertIn('old-branch', json.dumps(self.json('--now', now)))

    def test_json_weeks_rows(self):
        rows = [self.startup(), asst('big', u=usage(None, 1000000, 0), ts=self.ts()),
                self.record_write('c0ffee01', started='2026-11-05T10:00:00Z')]
        self.session(rows, project='proj')
        # Points count only from records with both ends as numbers: last week's has none, this week's last has one.
        last_week = run_record(date='2026-10-30T12:00:00Z', started='2026-10-30T11:00:00Z', tasks=2, fix_rounds=1,
                               stops=1, final_findings={'critical': 1, 'important': 0, 'minor': 0, 'unneeded': 0},
                               all_end='20')
        del last_week['fable_end']
        half = run_record(head='h4', date='2026-11-06T13:00:00Z', fable_start=40, fable_end='41', all_start=32,
                          all_end=33)
        del half['all_start']
        self.records([
            last_week,
            run_record(head='c0ffee01', path='small', started='2026-11-05T10:00:00Z', tasks=3, fable_start=20,
                       fable_end=35, all_start=20, all_end=30),
            run_record(head='h3', date='2026-11-06T12:00:00Z', path='small', started='2026-11-06T11:30:00Z',
                       fable_start=35, fable_end=40, all_start=30, all_end=32,
                       final_findings={'critical': 0, 'important': 0, 'minor': 2, 'unneeded': 0}),
            half,
        ])
        data = self.json()
        # last week's run has no window, so its cost is unknown, not 0
        weeks = data['totals']['weeks']
        self.assertAlmostEqual(weeks[1].pop('cost'), 4.00024)  # 1M input tokens and the record write's row on Opus
        self.assertEqual(weeks, [
            {'week': '2026-10-25', 'runs': {'full': 1}, 'tasks': 2,
             'findings': {'critical': 1, 'important': 0, 'minor': 0, 'unneeded': 0}, 'fix_rounds': 1, 'stops': 1,
             'fable_points': None, 'all_points': None, 'points_by_account': [], 'cost': None, 'minutes_per_run': 60.0,
             'later_fixes': 0, 'fable_pct': None, 'all_pct': None, 'pct_by_account': [], 'pct_unknown': 1},
            {'week': '2026-11-01', 'runs': {'full': 1, 'small': 2}, 'tasks': 5,
             'findings': {'critical': 0, 'important': 0, 'minor': 2, 'unneeded': 0}, 'fix_rounds': 0, 'stops': 0,
             'fable_points': 20, 'all_points': 12,
             'points_by_account': [{'account': None, 'fable_points': 20, 'all_points': 12}],
             'minutes_per_run': 75.0, 'later_fixes': 0,
             'fable_pct': 0.0, 'all_pct': None,
             'pct_by_account': [{'account': None, 'fable_pct': 0.0, 'all_pct': None}], 'pct_unknown': 3},
        ])
        # a schema 1 run's window has no required-skill check, so its missing skills are unknown
        self.assertIsNotNone(data['runs'][1]['window'])
        self.assertIsNone(data['runs'][1]['missing_skills'])

    def test_json_skill_outcomes(self):
        plan_started, full_started = '2026-11-05T10:00:00Z', '2026-11-05T10:00:20Z'
        brainstorming, writing_plans = self.loaded('brainstorming'), self.loaded('writing-plans')
        spec = asst('m-wr', content=[tool_use('wr', 'Write', {'file_path': '/r/docs/superpowers/specs/x.md',
                                                              'content': 'c'})], ts=self.ts())
        rows = [self.startup(), brainstorming, spec, writing_plans, self.record_write('', started=plan_started)]
        self.clock = 20
        sdd, tdd, simplify = (self.loaded(name) for name in
                              ('subagent-driven-development', 'test-driven-development', 'simplify'))
        rows += [sdd, tdd, simplify, user('Grill me on this', ts=self.ts()),
                 self.record_write('f00d0001', started=full_started)]
        self.session(rows, project='proj')
        self.records([plan_record(started=plan_started),
                      run_record(head='f00d0001', schema=2, started=full_started, steps=[],
                                 simplify={'ran': 'agents', 'applied': 2, 'skipped': 1},
                                 failing_test=[{'task': 1, 'result': 'passed'}])])
        data = self.json()
        plan, full = data['runs']
        self.assertEqual(plan['skills'], [
            {'name': 'brainstorming', 'time': brainstorming['timestamp'], 'outcome': '/r/docs/superpowers/specs/x.md',
             'step': None},
            {'name': 'writing-plans', 'time': writing_plans['timestamp'], 'outcome': None, 'step': None}])
        self.assertEqual(full['skills'], [
            {'name': 'subagent-driven-development', 'time': sdd['timestamp'], 'outcome': True, 'step': None},
            {'name': 'test-driven-development', 'time': tdd['timestamp'], 'outcome': [{'task': 1, 'result': 'passed'}],
             'step': None},
            {'name': 'simplify', 'time': simplify['timestamp'], 'outcome': {'applied': 2, 'skipped': 1}, 'step': None}])
        skills = data['totals']['skills']
        self.assertEqual(skills['brainstorming'],
                         {'runs': 1, 'last': brainstorming['timestamp'], 'outcomes': {'spec': 1}, 'missing': 0})
        self.assertEqual(skills['writing-plans'],
                         {'runs': 1, 'last': writing_plans['timestamp'], 'outcomes': {'none': 1}, 'missing': 0})
        self.assertEqual(skills['grill-me'], {'runs': 0, 'last': None, 'outcomes': {}, 'missing': 1})

    def test_json_survives_a_malformed_stage_and_counts_the_runs_refusals(self):
        reason = 'No simplify since the last final review in this session\'s transcript.'
        rows = [self.startup()] + self.agent('fr', error=reason, subagent_type='final-reviewer',
                                             description='Final review')
        self.session(rows + [self.record_write('c0ffee01')], project='proj')
        self.records([run_record(head='c0ffee01', stage=['2'])])
        data = self.json()
        self.assertEqual(data['runs'][0]['refusals'], {'no_simplify': 1})
        self.assertEqual(data['totals']['models']['main']['full']['actual'], {'claude-opus-5-5/-': 1})

    def test_a_schema_2_records_malformed_stage_reads_as_absent(self):
        for stage in (['2'], {'2': 1}):
            with self.subTest(stage=stage):
                self.tearDown()
                self.setUp()
                rows = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                                     subagent_type='final-reviewer', description='Final review')
                self.schema2_run([SIMPLIFY_STEP, FINAL_STEP], rows, stage=stage)
                args = ('--agents', self.pins())
                self.assertEqual(len(self.json(*args)['runs']), 1)
                self.assertEqual(self.health(*args), ['Health: no problems'])

    def test_json_runs_are_oldest_first(self):
        undated = run_record(branch='undated')
        del undated['date']
        self.records([run_record(branch='later', date='2026-11-06T12:00:00Z'), undated,
                      run_record(branch='first', date='2026-11-05T12:00:00+01:00'),
                      run_record(branch='second', date='2026-11-05T11:00:00Z')])
        self.assertEqual([run['record']['branch'] for run in self.json()['runs']],
                         ['first', 'second', 'later', 'undated'])

    def test_json_advisor_and_rule_rows(self):
        advisor_30 = dict(ADVISOR, input_tokens=3000000, output_tokens=0)  # $30 at Fable 5.1's input price
        reason = 'No simplify since the last final review in this session\'s transcript.'
        rows = [self.startup(), asst('m_adv', iterations=[executor(), advisor_30], ts=self.ts()),
                asst('m_fable', model='claude-fable-5-1', u=usage([executor(input_tokens=7000000, output_tokens=0)]),
                     ts=self.ts())]
        self.session(rows + self.agent('fr', error=reason, subagent_type='final-reviewer', description='Final review'),
                     project='proj')
        ruled = {'step': 'task_review', 'task': 1, 'round': 0, 'counts': {'critical': 0, 'important': 1, 'minor': 0},
                 'findings': [{'id': 'F1', 'severity': 'important', 'summary': 's', 'outcome': 'ruled', 'reason': 'r'}]}
        third = {'step': 'fix_check', 'task': 1, 'round': 3, 'counts': {'fixed': 0, 'not_proportionate': 0, 'open': 1}}
        self.records([run_record(schema=2, stops=2, steps=[ruled, third]), run_record(stops=1)])
        totals = self.json()['totals']
        self.assertEqual(totals['advisor'], {
            'calls': 1, 'tokens': {'input': 3000000, 'output': 0, 'cache_read': 0, 'cache_write': 0}, 'cost': 30.0,
            'by_role': {'main': {'calls': 1, 'flagged': False}}, 'failed': {}, 'notes': 0, 'changed': 0, 'missing': 1,
            'weeks': [{'week': '2026-11-01', 'advisor': 30.0, 'fable': 70.0, 'share': 30.0, 'stop': True}],
            'trial': 'runs 2'})
        board = totals['scoreboard']
        self.assertEqual(board['advisor'], {'calls': 1, 'notes': 0, 'changed': 0, 'cost': 30.0, 'share': 30.0})
        self.assertEqual(board['dispatch_guard'], {'no_simplify': 1})
        self.assertEqual(board['fix_round_cap'], {'runs': 1, 'ruled': 1})
        self.assertEqual(board['stop_rule'], {'stops': 3})
        self.assertEqual(board['task_review']['outcomes'], {'ruled': 1})

    def test_the_fix_round_cap_leaves_out_a_round_3_implement_step(self):
        implement = {'step': 'implement', 'task': 1, 'round': 3, 'rounds': [3], 'counts': {}, 'findings': []}
        self.records([run_record(schema=10, steps=[implement])])
        self.assertEqual(self.json()['totals']['scoreboard']['fix_round_cap'], {'runs': 0, 'ruled': 0})

    def test_a_malformed_archive_path_reads_as_missing(self):
        self.final_run(loads=('subagent-driven-development',), archive='/p/a\u0000b.md', fix_growth=None)
        self.assertEqual(self.run_report('--health').splitlines(),
                         ['Health: no problems', 'b (2026-11-05): archive missing'])
        self.assertEqual(len(self.json()['runs']), 1)
        page = os.path.join(self.root, 'page.html')
        self.assertIn('Wrote ' + page, self.run_report('--html', page))

    def test_an_injected_row_quoting_grill_me_is_not_a_trigger(self):
        rows = [self.startup(), user('please build it', ts=self.ts(), origin={'kind': 'human'}),
                user('The owner said grill me.', ts=self.ts(), origin={'kind': 'task-notification'})]
        self.session(rows, project='proj')
        self.assertEqual(self.health(), ['Health: no problems'])

    def test_a_simplify_that_found_nothing_reads_none(self):
        self.final_run(loads=('subagent-driven-development', 'simplify'))
        self.assertEqual(self.json()['totals']['skills']['simplify']['outcomes'], {'none': 1})

    def cache_fixture(self):
        """A covered kit run, its record of schema 8 with a headline, spec and goal, with a reviewed final review, a
        goal line and a start_session call, the session it started, and a second session with an advisor iteration, a
        hook decision, a typed trigger and an inline sweep, with usage readings for the estimates."""
        self.calibrate()
        rows = self.reviewed('fr', 'Findings: critical=0 important=0 minor=0 unneeded=0',
                             sub_model='claude-fable-5-1', sub_effort='high', subagent_type='final-reviewer',
                             description='Final review')
        rows += [self.says('Path: Full\nGoal: ui-slice')] + self.handoff('Build the next slice, in full')
        self.kit_run(steps=[dict(self.KIT_STEP, agent_id='kr'), {'step': 'final_review', 'counts': {}, 'findings': []}],
                     rows=rows, schema=8, headline='Kits get checked', spec=self.SPEC, goal='ui-slice')
        self.session([self.briefed('Build the next slice, in full'), self.says('ok')], project='proj', sid='sess-3')
        self.session([asst('adv', iterations=[executor(), ADVISOR], ts=self.ts()),
                      hook_row('guard-main-commit.py', decision('ask', 'commit on main'), ts=self.ts()),
                      user('grill me', ts=self.ts())] + [self.read(f'/s{i}') for i in range(5)],
                     project='proj', sid='sess-2')

    def outputs(self, *cache):
        data = self.json(*cache)
        data.pop('generated')
        return (data, self.run_report('--health', *cache), self.run_report('--brief', *cache),
                self.run_report('--goals', *cache))

    def test_the_cache_never_changes_the_report(self):
        self.cache_fixture()
        plain = self.outputs('--no-cache')
        self.assertTrue(any(s['sweep_list'] for s in plain[0]['sessions']))
        self.assertFalse(os.path.exists(os.path.join(self.root, 'cache')))
        self.assertEqual(self.outputs(), plain)  # cold
        self.assertEqual(self.outputs(), plain)  # warm
        self.assertTrue(os.listdir(os.path.join(self.root, 'cache', 'transcripts')))

    @unittest.skipIf(os.name == 'nt', 'POSIX only: Windows keeps no mode bits on a folder')
    def test_the_cache_folder_is_private(self):
        self.cache_fixture()
        self.json()
        self.assertEqual(os.stat(os.path.join(self.root, 'cache')).st_mode & 0o777, 0o700)

    def test_a_grown_transcript_is_read_again(self):
        self.cache_fixture()
        self.json()
        self.write_lines(os.path.join(self.projects, 'proj', 'sess-2.jsonl'),
                         [asst('late', model='claude-sonnet-5-5', ts=self.ts())])
        session = next(s for s in self.json()['sessions'] if s['file'].endswith('sess-2.jsonl'))
        self.assertIn('claude-sonnet-5-5', session['models'])

    def test_a_corrupt_or_old_cache_entry_is_read_again(self):
        self.cache_fixture()
        plain = self.outputs('--no-cache')
        self.outputs()
        entries = glob.glob(os.path.join(self.root, 'cache', 'transcripts', '*.json'))
        for i, entry in enumerate(entries):
            with open(entry) as f:
                stored = json.load(f)
            with open(entry, 'w') as f:
                f.write('not json' if i % 2 else json.dumps(dict(stored, version=0, value=None)))
        self.assertEqual(self.outputs(), plain)
        for entry in entries:
            with open(entry) as f:
                self.assertNotEqual(json.load(f)['version'], 0)

    def test_an_unusable_cache_folder_changes_nothing(self):
        self.cache_fixture()
        blocked = os.path.join(self.root, 'a file')
        with open(blocked, 'w') as f:
            f.write('x')
        self.assertEqual(self.outputs('--cache', blocked), self.outputs('--no-cache'))

    def test_a_deeply_nested_row_reads_the_same_from_the_cache(self):
        self.cache_fixture()
        # Rows nested near the recursion limit: some parse, yet sit too deep once wrapped in a cache entry.
        rows = [json.dumps(asst(f'deep{d}', ts=self.ts(), u=dict(usage(), x='DEEP')))
                .replace('"DEEP"', '[' * d + ']' * d) for d in range(950, 1000)]
        self.session(rows, project='proj', sid='sess-2')
        plain = self.outputs('--no-cache')
        self.assertEqual(self.outputs(), plain)  # cold
        self.assertEqual(self.outputs(), plain)  # warm

    def partition_fixture(self):
        """One transcript with a run window between rows outside it, and one with no run; each holds an advisor
        iteration, a typed trigger and a refusal, one refusal inside a subagent transcript."""
        refusal = 'No simplify since the last final review in this session\'s transcript.'
        early = [self.startup(), asst('early', model='claude-haiku-4-5', iterations=[executor(), ADVISOR], ts=self.ts())]
        early += self.agent('ref1', error=refusal, subagent_type='final-reviewer', description='Final review')
        self.clock = 30
        inside = [asst('in', iterations=[executor(), ADVISOR], ts=self.ts()), user('grill me', ts=self.ts())]
        inside.append(self.record_write('c0ffee01', started='2026-11-05T10:00:20Z'))
        after = [asst('after', model='claude-sonnet-5-5', ts=self.ts())]
        self.session(early + inside + after, project='proj')
        self.subagent('implementer', [asst('nested', ts=self.ts())] + self.agent('ref2', error=refusal,
                      subagent_type='final-reviewer', description='Final review'), project='proj', aid='i1', tid='ti1')
        self.session([asst('other', iterations=[executor(), ADVISOR], ts=self.ts()), user('grill me', ts=self.ts())],
                     project='proj', sid='sess-2')
        self.records([run_record(head='c0ffee01', schema=2, started='2026-11-05T10:00:20Z', steps=[])])
        return self.json()

    def units(self, data):
        return [u for u in data['runs'] + data['sessions'] if u['advisor'] is not None]

    def test_rows_outside_run_windows_form_the_transcripts_session(self):
        data = self.partition_fixture()
        run = data['runs'][0]
        covered = next(s for s in data['sessions'] if s['file'] == run['window']['transcript'])
        self.assertEqual(set(run['models']), {'claude-opus-5-5'})  # the advisor's executor row and the record write
        self.assertTrue({'claude-haiku-4-5', 'claude-sonnet-5-5'} <= set(covered['models']))
        self.assertEqual([t['skill'] for t in run['typed']], ['grill-me'])
        self.assertEqual(covered['typed'], [])
        self.assertEqual(run['refusals'], {})
        self.assertEqual(covered['refusals'], {'no_simplify': 2})  # one in the main transcript, one in its subagent

    def test_a_session_holding_a_run_keeps_its_whole_transcripts_facts(self):
        data = self.partition_fixture()
        run = data['runs'][0]
        covered = next(s for s in data['sessions'] if s['file'] == run['window']['transcript'])
        self.assertLess(covered['start'], run['window']['start'])
        self.assertGreater(covered['end'], run['window']['end'])
        self.assertFalse({'start', 'end', 'project', 'commands'} & set(run))

    def test_commands_typed_inside_a_run_window_stay_on_its_session(self):
        rows = [self.startup(), user('<command-name>/demo-skill</command-name>', ts=self.ts()),
                self.record_write('c0ffee01', started='2026-11-05T10:00:00Z'), asst('after', ts=self.ts())]
        self.session(rows, project='proj')
        self.records([run_record(head='c0ffee01', schema=2, started='2026-11-05T10:00:00Z', steps=[])])
        data = self.json()
        self.assertEqual(data['sessions'][0]['commands'], [{'name': 'demo-skill', 'time': rows[1]['timestamp']}])
        self.assertLess(data['runs'][0]['window']['start'], rows[1]['timestamp'])

    def test_the_advisor_totals_are_the_sums_over_the_units(self):
        data = self.partition_fixture()
        totals, units = data['totals']['advisor'], self.units(data)
        self.assertEqual(totals['calls'], sum(u['advisor']['calls'] for u in units))
        self.assertEqual(totals['calls'], 3)
        self.assertEqual(totals['cost'], sum(u['advisor']['cost'] for u in units))
        self.assertEqual(totals['missing'], sum(u['notes']['missing'] for u in units))
        self.assertEqual([w['advisor'] for w in totals['weeks']],
                         [sum(x['advisor'] for u in units for x in u['advisor']['weeks'] if x['week'] == w['week'])
                          for w in totals['weeks']])

    def test_the_rule_totals_are_the_sums_over_the_units(self):
        data = self.partition_fixture()
        board, units = data['totals']['scoreboard'], self.units(data)
        self.assertEqual(board['dispatch_guard'], {'no_simplify': 2})
        self.assertEqual(board['startup'], {'with': sum(s['startup'] for s in data['sessions']),
                                            'without': sum(not s['startup'] for s in data['sessions'])})
        self.assertEqual(data['totals']['skills']['grill-me']['missing'],
                         sum(not t['met'] for u in units for t in u['typed'] if t['skill'] == 'grill-me'))
        self.assertEqual(data['totals']['skills']['grill-me']['missing'], 2)

    def test_every_warning_belongs_to_one_unit(self):
        data = self.partition_fixture()
        owned = [w for u in data['runs'] + data['sessions'] for w in u['warns']]
        self.assertEqual(sorted(owned), sorted(data['totals']['health']['warns']))
        unavailable = sum(r['git_evidence'] is False for r in data['runs'])
        self.assertIn(f'Git evidence unavailable for {unavailable} runs', data['totals']['health']['info'])

    def test_overlapping_windows_and_shared_messages_count_once(self):
        rows = [self.startup(), asst('dup', ts=self.ts()), self.record_write('aaaa1111', started='2026-11-05T10:00:00Z')]
        self.session(rows, project='proj')
        self.session([asst('dup', ts=self.ts())], project='proj', sid='sess-2')
        self.records([run_record(head='aaaa1111', schema=2, started='2026-11-05T10:00:00Z', steps=[]),
                      run_record(head='aaaa1111', branch='twin', schema=2, started='2026-11-05T10:00:00Z', steps=[])])
        data = self.json()
        first, twin = data['runs']
        self.assertEqual(first['models']['claude-opus-5-5']['output'], 20)  # the shared message and the record write
        self.assertEqual(twin['models'], {})
        other = next(s for s in data['sessions'] if s['file'].endswith('sess-2.jsonl'))
        self.assertEqual(other['models'], {})  # its copy of the shared message counted in the run
        self.assertEqual(sum(m['output'] for u in self.units(data) for m in u['models'].values()), 20)

    def test_a_forked_sessions_copied_events_count_once(self):
        # A fork copies its parent's rows, timestamps included; the parent's session is read first and keeps them.
        shared = [self.startup(), self.loaded('systematic-debugging'), user('grill me', ts=self.ts()),
                  user('<command-name>/demo-skill</command-name>', ts=self.ts()), asst('shared', ts=self.ts())]
        self.session(shared, project='proj')
        self.session(shared + [self.loaded('grill-me'), asst('own', ts=self.ts())], project='proj', sid='sess-2')
        plain = self.outputs('--no-cache')
        data = plain[0]
        parent, fork = (next(s for s in data['sessions'] if s['file'].endswith(name))
                        for name in ('sess-1.jsonl', 'sess-2.jsonl'))
        self.assertEqual([s['name'] for s in parent['skills']], ['systematic-debugging'])
        self.assertEqual([s['name'] for s in fork['skills']], ['grill-me'])
        # The parent's copy of the trigger is met by the fork's later load: the row was typed once.
        self.assertEqual([(t['skill'], t['met']) for t in parent['typed']], [('grill-me', True)])
        self.assertEqual(fork['typed'], [])
        self.assertEqual([c['name'] for c in parent['commands']], ['demo-skill'])
        self.assertEqual(fork['commands'], [])
        self.assertEqual({name: (row['runs'], row['missing']) for name, row in data['totals']['skills'].items()},
                         {'systematic-debugging': (1, 0), 'grill-me': (1, 0)})
        self.assertEqual(self.outputs(), plain)

    def test_a_forked_sessions_copied_events_count_in_the_parents_run(self):
        rows = [self.startup(), self.loaded('systematic-debugging'), user('grill me', ts=self.ts()),
                user('<command-name>/demo-skill</command-name>', ts=self.ts()),
                self.record_write('c0ffee01', started='2026-11-05T10:00:00Z')]
        self.session(rows, project='proj')
        self.session(rows + [asst('own', ts=self.ts())], project='proj', sid='sess-2')
        self.records([run_record(head='c0ffee01', schema=2, started='2026-11-05T10:00:00Z', steps=[])])
        data = self.json()
        run = data['runs'][0]
        parent, fork = (next(s for s in data['sessions'] if s['file'].endswith(name))
                        for name in ('sess-1.jsonl', 'sess-2.jsonl'))
        self.assertTrue(run['window']['transcript'].endswith('sess-1.jsonl'))
        self.assertEqual([s['name'] for s in run['skills']], ['systematic-debugging'])
        self.assertEqual([(t['skill'], t['met']) for t in run['typed']], [('grill-me', False)])
        self.assertEqual([c['name'] for c in parent['commands']], ['demo-skill'])  # the transcript's, as ever
        self.assertEqual((fork['skills'], fork['typed'], fork['commands']), ([], [], []))
        # the unmet trigger the run owns warns once, on the run's transcript, and the totals count it once
        typed = [w for w in data['totals']['health']['warnings'] if w['kind'] == 'typed_skill_not_loaded']
        self.assertEqual([os.path.basename(w['session']) for w in typed], ['sess-1.jsonl'])
        self.assertEqual(data['totals']['skills']['grill-me']['missing'], 1)

    def test_a_forks_copied_typed_trigger_warns_on_the_transcript_whose_run_holds_it(self):
        # The fork sorts before its parent by path, but the parent's run span holds the trigger row, so the warning
        # names the parent, and the missing total still counts the row once.
        shared = [self.startup(), user('grill me', ts=self.ts())]
        self.session(shared + [self.record_write('c0ffee01', started='2026-11-05T10:00:00Z')], project='proj')
        self.session(shared + [asst('own', ts=self.ts())], project='proj', sid='sess-0')
        self.records([run_record(head='c0ffee01', schema=2, started='2026-11-05T10:00:00Z', steps=[])])
        data = self.json()
        self.assertTrue(data['runs'][0]['window']['transcript'].endswith('sess-1.jsonl'))
        typed = [w for w in data['totals']['health']['warnings'] if w['kind'] == 'typed_skill_not_loaded']
        self.assertEqual([os.path.basename(w['session']) for w in typed], ['sess-1.jsonl'])
        self.assertEqual(data['totals']['skills']['grill-me']['missing'], 1)

    def test_a_fork_sorting_before_its_parent_keeps_the_copied_events(self):
        shared = [self.startup(), self.loaded('systematic-debugging'), user('grill me', ts=self.ts()),
                  user('<command-name>/demo-skill</command-name>', ts=self.ts()), asst('shared', ts=self.ts())]
        self.session(shared, project='proj')
        self.session(shared + [asst('own', ts=self.ts())], project='proj', sid='sess-0')
        data = self.json()
        fork, parent = (next(s for s in data['sessions'] if s['file'].endswith(name))
                        for name in ('sess-0.jsonl', 'sess-1.jsonl'))
        self.assertEqual([s['name'] for s in fork['skills']], ['systematic-debugging'])
        self.assertEqual([t['skill'] for t in fork['typed']], ['grill-me'])
        self.assertEqual([c['name'] for c in fork['commands']], ['demo-skill'])
        self.assertEqual((parent['skills'], parent['typed'], parent['commands']), ([], [], []))

    def test_a_skipped_transcripts_typed_trigger_counts_in_its_fork(self):
        # The parent has no assistant row, and its trigger is older than this week, so it is no unit and warns nothing.
        trigger = user('grill me', ts='2026-10-30T09:00:00.000Z')
        self.session([trigger], project='proj')
        self.session([trigger, self.loaded('grill-me'), asst('own', ts=self.ts())], project='proj', sid='sess-2')
        data = self.json()
        self.assertEqual([os.path.basename(s['file']) for s in data['sessions']], ['sess-2.jsonl'])
        self.assertEqual(data['sessions'][0]['typed'],
                         [{'skill': 'grill-me', 'time': trigger['timestamp'], 'met': True}])
        self.assertEqual(data['totals']['skills']['grill-me']['missing'], 0)

    def test_a_message_split_across_a_window_end_counts_once_from_its_fullest_row(self):
        rows = [self.startup(), asst('M', u=usage(None, 10, 5), ts=self.ts()),
                self.record_write('aaaa1111', started='2026-11-05T10:00:00Z'), asst('M', u=usage(None, 10, 50), ts=self.ts())]
        self.session(rows, project='proj')
        self.records([run_record(head='aaaa1111', schema=2, started='2026-11-05T10:00:00Z', steps=[])])
        data = self.json()
        run, session = data['runs'][0], data['sessions'][0]
        self.assertEqual(run['models']['claude-opus-5-5']['output'], 10)  # the record write only
        self.assertEqual(session['models']['claude-opus-5-5']['output'], 50)  # the message's fullest row, after the end

    def split_across_a_cut(self, day, cut, *args):
        """Messages M, O (rows in the run window) and N, P (rows before it) each split with a row past the cut; O's and
        P's fullest rows are inside the range, M's and N's past the cut."""
        def at(clock, mid, output):
            return asst(mid, u=usage(None, 10, output), ts=f'{day}T00:00:{clock:02d}.000Z')
        inside = [at(1, 'N', 5), at(1, 'P', 50), at(3, 'M', 5), at(3, 'O', 50)]
        past = [asst(mid, u=usage(None, 10, output), ts=cut) for mid, output in (('M', 50), ('N', 50), ('O', 5), ('P', 5))]
        rows = inside + [dict(self.record_write('aaaa1111', started=f'{day}T00:00:02Z'), timestamp=f'{day}T00:00:05.000Z')]
        self.session(past + rows if cut < day else rows + past, project='proj')
        self.records([run_record(head='aaaa1111', date=f'{day}T00:00:05Z', schema=2, started=f'{day}T00:00:02Z',
                                 steps=[])])
        data = self.json(*args)
        run, session = data['runs'][0], data['sessions'][0]
        # Each message counts once, from its fullest row, in the unit holding it; M and N count nowhere.
        self.assertEqual(run['models']['claude-opus-5-5']['output'], 60)  # O's fullest row and the record write
        self.assertEqual(session['models']['claude-opus-5-5']['output'], 50)  # P's fullest row
        self.assertEqual(sum(m['output'] for u in (run, session) for m in u['models'].values()), 110)

    def test_a_message_split_across_a_past_now_counts_from_its_fullest_row_or_nowhere(self):
        self.split_across_a_cut('2026-11-05', '2026-11-05T00:00:07.000Z', '--now', '2026-11-05T00:00:06Z')

    def test_a_message_split_across_since_counts_from_its_fullest_row_or_nowhere(self):
        self.split_across_a_cut('2026-11-05', '2026-11-04T23:59:59.500Z', '--since', '2026-11-05')

    def test_rows_in_the_window_of_a_run_before_since_belong_to_the_session(self):
        rows = [self.startup(), asst('in', model='claude-sonnet-5-5', ts=self.ts()), user('grill me', ts=self.ts()),
                self.record_write('aaaa1111', started='2026-11-05T10:00:00Z')]
        self.session(rows, project='proj')
        self.records([run_record(head='aaaa1111', date='2026-11-04T12:00:00Z', schema=2,
                                 started='2026-11-05T10:00:00Z', steps=[])])
        data = self.json('--since', '2026-11-05')
        self.assertEqual(data['runs'], [])
        session = data['sessions'][0]
        self.assertIn('claude-sonnet-5-5', session['models'])
        self.assertEqual([t['skill'] for t in session['typed']], ['grill-me'])

    def changed(self, cursor):
        return self.json('--changed-since', cursor)

    def test_units_carry_the_dashboards_keys(self):
        self.partition_fixture()
        undated = run_record(head='nowhere', branch='undated')
        del undated['date']
        self.records([undated])
        data = self.json()
        run = data['runs'][0]
        rec = run['record']
        self.assertEqual(run['key'], key(f"{rec['date']}|{rec['project']}|{rec['branch']}"))
        self.assertEqual([r['key'] for r in data['runs'] if r['record']['branch'] == 'undated'],
                         [key('|/p|undated')])
        self.assertTrue(all(s['key'] == key(s['file']) for s in data['sessions']))

    def test_plain_json_leaves_no_state_and_changed_since_bootstraps_from_nothing(self):
        full = self.partition_fixture()
        self.json()
        self.assertFalse(os.path.exists(os.path.join(self.root, 'cache', 'state.json')))
        first = self.changed('0')
        self.assertRegex(first['cursor'], r'^[0-9a-f]{16}:1$')
        self.assertEqual(first['removed'], {'runs': [], 'sessions': []})
        for data in (first, full):
            data.pop('generated')
        self.assertEqual({k: v for k, v in first.items() if k not in ('cursor', 'removed')}, full)
        second = self.changed(first['cursor'])
        self.assertEqual((second['runs'], second['sessions']), ([], []))
        self.assertEqual(second['cursor'], first['cursor'][:-1] + '2')

    def test_changed_since_exports_what_changed_and_what_was_removed(self):
        self.partition_fixture()
        cursor = self.changed('0')['cursor']
        other = os.path.join(self.projects, 'proj', 'sess-2.jsonl')
        self.write_lines(other, [asst('more', ts=self.ts())])
        grown = self.changed(cursor)
        self.assertEqual(([r['key'] for r in grown['runs']], [s['file'] for s in grown['sessions']]), ([], [other]))
        os.remove(other)
        gone = self.changed(grown['cursor'])
        self.assertEqual(gone['removed']['sessions'], [key(other)])
        self.assertEqual(self.changed(gone['cursor'])['removed'], {'runs': [], 'sessions': []})

    def test_an_unknown_cursor_or_a_lost_state_exports_everything(self):
        full = self.partition_fixture()
        cursor = self.changed('0')['cursor']
        count = len(full['runs']) + len(full['sessions'])
        for bad in ('x', '0123456789abcdef:1', cursor.split(':')[0] + ':99'):
            out = self.changed(bad)
            self.assertEqual((len(out['runs']) + len(out['sessions']), out['removed']), (count, {'runs': [], 'sessions': []}))
        with open(os.path.join(self.root, 'cache', 'state.json'), 'w') as f:
            f.write('broken')
        out = self.changed(cursor)
        self.assertEqual(len(out['runs']) + len(out['sessions']), count)
        self.assertNotEqual(out['cursor'].split(':')[0], cursor.split(':')[0])

    def test_a_unit_removed_then_restored_unchanged_is_exported_again(self):
        self.partition_fixture()
        cursor = self.changed('0')['cursor']
        other = os.path.join(self.projects, 'proj', 'sess-2.jsonl')
        os.rename(other, other + '.away')
        gone = self.changed(cursor)
        self.assertEqual(gone['removed']['sessions'], [key(other)])
        os.rename(other + '.away', other)
        back = self.changed(gone['cursor'])
        self.assertEqual(([r['key'] for r in back['runs']], [s['file'] for s in back['sessions']]), ([], [other]))
        self.assertEqual(back['removed'], {'runs': [], 'sessions': []})

    def test_a_malformed_state_gives_a_new_id_and_a_full_export(self):
        full = self.partition_fixture()
        count = len(full['runs']) + len(full['sessions'])
        unit = {'kind': 'run', 'hash': 'h', 'changed': 1, 'seen': 1}
        for units, sequence in (({}, -1), ({'k': 'x'}, 1), ({'k': dict(unit, seen=True)}, 1),
                                ({'k': dict(unit, kind=None)}, 1), ({'k': dict(unit, changed=2)}, 1)):
            with open(os.path.join(self.root, 'cache', 'state.json'), 'w') as f:
                json.dump({'version': 1, 'id': 'abc', 'sequence': sequence, 'units': units}, f)
            out = self.changed('abc:0')
            self.assertEqual((len(out['runs']) + len(out['sessions']), out['cursor'].split(':')[0] != 'abc'),
                             (count, True), (units, sequence))

    def test_units_sharing_a_key_change_together(self):
        self.partition_fixture()
        self.records([run_record(head='nowhere')])  # shares the fixture run's date, project and branch
        cursor = self.changed('0')['cursor']
        self.records([run_record(head='nowhere3', branch='other')])
        out = self.changed(cursor)
        self.assertEqual([r['record']['branch'] for r in out['runs']], ['other'])
        self.write_lines(os.path.join(self.projects, 'proj', 'sess-1.jsonl'),
                         [{'type': 'custom-title', 'customTitle': 'Renamed', 'sessionId': 's'}])
        out = self.changed(out['cursor'])
        self.assertEqual([r['record']['branch'] for r in out['runs']], ['b', 'b'])

    def test_changed_since_prunes_only_its_own_entries_of_deleted_transcripts(self):
        self.session([asst('a', ts=self.ts())], project='proj')
        self.session([asst('b', ts=self.ts())], project='proj', sid='sess-2')
        folder, sibling = os.path.join(self.root, 'cache [1]'), os.path.join(self.root, 'cache 1', 'transcripts')
        os.makedirs(sibling)
        stranger = os.path.join(sibling, 'someone-elses.json')
        with open(stranger, 'w') as f:
            json.dump({'path': os.path.join(self.root, 'nowhere.jsonl')}, f)
        cursor = self.json('--changed-since', '0', '--cache', folder)['cursor']
        gone = os.path.join(self.projects, 'proj', 'sess-2.jsonl')
        os.remove(gone)
        self.json('--changed-since', cursor, '--cache', folder)
        paths = set()
        for entry in glob.glob(os.path.join(glob.escape(folder), 'transcripts', '*.json')):
            with open(entry) as f:
                paths.add(json.load(f)['path'])
        self.assertNotIn(gone, paths)
        self.assertIn(os.path.join(self.projects, 'proj', 'sess-1.jsonl'), paths)
        self.assertTrue(os.path.exists(stranger))

    def test_changed_since_refuses_since_no_cache_and_other_modes(self):
        for args in (('--json', '--changed-since', '0', '--since', '2026-11-01'),
                     ('--json', '--changed-since', '0', '--no-cache'), ('--health', '--changed-since', '0')):
            p = self.report_process(*args)
            self.assertEqual((p.returncode, p.stdout), (2, ''))
            self.assertIn('--changed-since', p.stderr)
            self.assertNotIn('unrecognized', p.stderr)  # the refusal is the option's own, not argparse's

    @unittest.skipUnless(os.name == 'nt', 'Windows only: msvcrt byte locks on state.lock')
    def test_changed_since_waits_for_a_held_lock(self):
        self.session([asst('a', ts=self.ts())], project='proj')
        folder = os.path.join(self.root, 'cache')
        os.makedirs(folder)
        holder = subprocess.Popen([PYTHON, '-c', HOLD_LOCK, os.path.join(folder, 'state.lock')],
                                  stdout=subprocess.PIPE, text=True, encoding='utf-8')
        try:
            self.assertEqual(holder.stdout.readline().strip(), 'locked')
            start = time.monotonic()
            p = self.report_process('--json', '--changed-since', '0')
            elapsed = time.monotonic() - start
        finally:
            holder.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertGreaterEqual(elapsed, 1.5)
        self.assertIn('cursor', json.loads(p.stdout))

    @unittest.skipUnless(os.name == 'nt', 'Windows only: msvcrt byte locks on state.lock')
    def test_two_exports_at_once_both_finish(self):
        self.session([asst('a', ts=self.ts())], project='proj')
        args = self.report_args('--json', '--changed-since', '0')
        runs = [subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                 env=CLEAN_ENV) for _ in range(2)]
        for run in runs:
            _, err = run.communicate(timeout=60)
            self.assertEqual(run.returncode, 0, err)
        with open(os.path.join(self.root, 'cache', 'state.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['sequence'], 2)


class SkillsCheckExport(ReportBase):
    SKILL = {'name': 'grill-me', 'description': 'Grills the owner on a plan.', 'role': 'design questions',
             'kind': 'lock', 'source': 'owner/skills', 'version_before': 'aaa', 'version_after': 'bbb',
             'upstream_changed': True, 'decision': 'updated', 'redirect': None,
             'overlaps': [{'skill': 'brainstorming', 'reason': 'both ask questions'}],
             'conflicts': [{'skill': 'other', 'reason': 'both claim design'}]}
    PLUGIN = {'name': 'helper', 'description': 'Helps.', 'role': None, 'kind': 'plugin',
              'source': 'helper@market', 'version_before': None, 'version_after': None, 'upstream_changed': None,
              'decision': None, 'redirect': None, 'overlaps': [], 'conflicts': []}

    def write(self, name, value):
        with open(os.path.join(self.root, name), 'w', encoding='utf-8') as f:
            f.write(value if isinstance(value, str) else json.dumps(value))

    def check(self):
        return self.json()['skills_check']

    def test_skills_check_with_no_files(self):
        data = self.json()
        self.assertEqual(data['skills_check'], {'last': None, 'due': True, 'skills': [], 'searches': []})
        self.assertNotIn('searches', data)

    def test_skills_check_exports_the_result_with_the_lock_time(self):
        self.assertEqual(REPORTER.SKILL_KEYS, tuple(self.SKILL))
        # A key off SKILL_KEYS, in the result or the lock, never reaches --json.
        self.write('skills-check-last.json', {'time': '2026-11-06T12:00:00Z',
                                              'skills': [dict(self.SKILL, sourceUrl='/Users/me/repo'), self.PLUGIN]})
        self.write('skill-lock.json', {'version': 3, 'skills': {
            'grill-me': {'source': 'owner/skills', 'sourceUrl': '/Users/me/repo',
                         'updatedAt': '2026-06-01T18:58:42.411Z'},
            'helper': {'source': 'x/y', 'updatedAt': '2026-06-01T18:58:42.411Z'}}})
        check = self.check()
        self.assertEqual((check['last'], check['due']), ('2026-11-06T12:00:00Z', False))
        self.assertEqual(check['skills'], [dict(self.SKILL, lock_updated_at='2026-06-01T18:58:42Z'),
                                           dict(self.PLUGIN, lock_updated_at=None)])

    def test_the_skill_lock_defaults_to_where_the_skills_command_keeps_it(self):
        state = os.path.join(self.root, 'state')
        os.makedirs(os.path.join(state, 'skills'))
        self.write('skills-check-last.json', {'time': '2026-11-06T12:00:00Z', 'skills': [self.SKILL]})
        self.write(os.path.join(state, 'skills', '.skill-lock.json'),
                   {'version': 3, 'skills': {'grill-me': {'updatedAt': '2026-06-01T18:58:42.411Z'}}})
        args = self.report_args('--json')
        i = args.index('--skill-lock')
        del args[i:i + 2]
        p = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', timeout=60,
                           env=dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root, XDG_STATE_HOME=state))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, '')
        self.assertEqual(json.loads(p.stdout)['skills_check']['skills'][0]['lock_updated_at'], '2026-06-01T18:58:42Z')

    def test_skills_check_cleans_bad_values(self):
        bad = dict(self.SKILL, kind='other', decision='maybe', source='/Users/me/.agents/skills/grill-me',
                   upstream_changed='yes', overlaps=[{'skill': 'a', 'reason': 'r'}, {'skill': 3}, 'b', {'reason': 'r'}],
                   conflicts='none')
        skills = [bad, {'description': 'no name'}, {'name': 4}, 'grill-me'] + [
            dict(self.SKILL, name=name) for name in ('bare-date', 'not-string', 'no-time', 'offset', 'impossible')]
        self.write('skills-check-last.json', {'time': '2026-11-01', 'skills': skills})
        self.write('skill-lock.json', {'skills': {
            'grill-me': {'updatedAt': '2026-06-01T18:58:42Z'}, 'bare-date': {'updatedAt': '2026-06-01'},
            'not-string': {'updatedAt': 1780000000}, 'no-time': {'updatedAt': 'soon'},
            'offset': {'updatedAt': '2026-06-01T20:58:42.5+02:00'},
            'impossible': {'updatedAt': '2026-02-30T10:00:00Z'}}})
        check = self.check()
        self.assertEqual((check['last'], check['due']), (None, True))
        self.assertEqual([s['name'] for s in check['skills']],
                         ['grill-me', 'bare-date', 'not-string', 'no-time', 'offset', 'impossible'])
        first = check['skills'][0]
        self.assertEqual([first[k] for k in ('kind', 'decision', 'source', 'upstream_changed', 'conflicts')],
                         [None, None, None, None, []])
        self.assertEqual(first['overlaps'], [{'skill': 'a', 'reason': 'r'}])
        # A skill whose kind is off its list is no lock skill, so it takes no lock time.
        self.assertIsNone(first['lock_updated_at'])
        self.assertEqual([s['lock_updated_at'] for s in check['skills'][1:]],
                         [None, None, None, '2026-06-01T18:58:42Z', None])
        # A time that fits the pattern but names no day reads as absent too.
        self.write('skills-check-last.json', {'time': '2026-02-30T10:00:00Z', 'skills': []})
        self.assertEqual((self.check()['last'], self.check()['due']), (None, True))
        for text in ('[]', 'not json'):
            with self.subTest(text=text):
                self.write('skills-check-last.json', text)
                self.assertEqual(self.check(), {'last': None, 'due': True, 'skills': None, 'searches': []})

    def test_searches_take_each_matchs_latest_decision(self):
        search = {'topic': 'seo', 'why': 'kit_design', 'time': '2026-11-05T10:00:00Z', 'matches': [
            {'skill': 's', 'source': 'o/s', 'installs': 120, 'what': 'audits pages', 'overlaps': [], 'decision': None},
            {'skill': 't', 'source': 'o/t', 'installs': True, 'what': 'writes copy',
             'overlaps': [{'skill': 'u', 'reason': 'copy'}], 'decision': None}]}
        lines = [search, 'not json', '[1]',
                 {'search': search['time'], 'skill': 's', 'decision': 'pointed_to', 'time': '2026-11-05T11:00:00Z'},
                 {'search': search['time'], 'skill': 's', 'decision': 'adopted', 'time': '2026-11-05T12:00:00Z'},
                 {'why': 'owner', 'matches': [], 'time': '2026-11-05T13:00:00Z'},
                 {'topic': 'odd', 'why': 'curious', 'time': '2026-11-05T14:00:00Z',
                  'matches': [{'skill': 'v', 'decision': 'loved'}, {'source': 'no skill'}]}]
        self.write_lines(os.path.join(self.root, 'skills-check-searches.jsonl'), lines)
        searches = self.check()['searches']
        self.assertEqual(searches, [
            {'time': '2026-11-05T10:00:00Z', 'topic': 'seo', 'why': 'kit_design', 'matches': [
                dict(search['matches'][0], decision='adopted'), dict(search['matches'][1], installs=None)]},
            {'time': '2026-11-05T14:00:00Z', 'topic': 'odd', 'why': None, 'matches': [
                {'skill': 'v', 'source': None, 'installs': None, 'what': None, 'overlaps': [], 'decision': None}]}])

    def test_skills_check_is_whole_under_changed_since(self):
        self.write('skills-check-last.json', {'time': '2026-11-06T12:00:00Z', 'skills': [self.SKILL]})
        self.write_lines(os.path.join(self.root, 'skills-check-searches.jsonl'),
                         [{'topic': 'seo', 'why': 'check', 'time': '2026-11-05T10:00:00Z', 'matches': []}])
        self.assertEqual(self.json('--changed-since', '0')['skills_check'], self.check())

    def test_due_days_match_the_script(self):
        script = load(os.path.join(SCRIPTS_DIR, 'skills_check.py'))
        self.assertEqual(REPORTER.DUE_DAYS, script.DUE_DAYS)
        self.assertEqual(REPORTER.DUE_DAYS, 30)
        self.assertEqual((REPORTER.SKILLS_TIME_FORMAT, REPORTER.SKILLS_TIME.pattern),
                         (script.TIME_FORMAT, script.TIME.pattern))
        renames = (('def due(', 'def skills_due('), ('def parse_time(', 'def skills_time('),
                   ('parse_time(last)', 'skills_time(last)'), ('TIME_FORMAT', 'SKILLS_TIME_FORMAT'),
                   ('TIME.match', 'SKILLS_TIME.match'))
        for theirs, ours in ((script.due, REPORTER.skills_due), (script.parse_time, REPORTER.skills_time)):
            source = inspect.getsource(theirs)
            for old, new in renames:
                source = source.replace(old, new)
            self.assertEqual(source, inspect.getsource(ours))


make_link = load(os.path.join(SCRIPTS_DIR, 'wave.py')).make_link


class KitSearchHealth(HealthRows):
    """A plan record in the kits repo, the project whose checkout holds an installed kit's folder, names the
    /skills-check search its design ran as kit_search, from schema 12."""
    STARTED = '2026-11-05T10:00:00Z'

    def setUp(self):
        super().setUp()
        self.kits_repo = os.path.join(self.root, 'kits repo')
        shutil.copytree(os.path.join(HERE, 'kits', 'standin'), os.path.join(self.kits_repo, 'standin'))
        self.kits = os.path.join(self.root, 'kits')
        os.makedirs(self.kits)
        make_link(os.path.join(self.kits_repo, 'standin'), os.path.join(self.kits, 'standin'))

    def plan_run(self, load=False, project=None, **over):
        """A schema 12 plan record whose spec is in project, the kits repo by default (over replaces any record
        field), written by a session that loads skills-check, at 10:00:02, when load is set."""
        rows = [self.startup()] + ([self.loaded('skills-check')] if load else [])
        self.session(rows + [self.record_write('', started=self.STARTED)], project='proj')
        record = dict(plan_record(started=self.STARTED), schema=12,
                      spec={'project': project or self.kits_repo, 'path': 'docs/x.md'})
        record.update(over)
        self.records([record])

    def kit_search_lines(self):
        return [line for line in self.health('--kits', self.kits) if 'kit_search' in line]

    def test_a_kits_repo_plan_without_kit_search_warns(self):
        self.plan_run()
        self.assertEqual(self.kit_search_lines(),
                         ['WARN: b (2026-11-05): plan record in the kits repo lacks kit_search'])

    def test_no_warning_outside_the_kits_repo_or_before_schema_12(self):
        for project, over in ((os.path.join(self.root, 'elsewhere'), {}), (self.kits, {}),
                              (None, {'schema': 11})):
            with self.subTest(project=project, over=over):
                self.tearDown()
                self.setUp()
                self.plan_run(project=project, **over)
                self.assertEqual(self.kit_search_lines(), [])

    def test_not_a_new_kit_passes(self):
        self.plan_run(kit_search='not a new kit')
        self.assertEqual(self.kit_search_lines(), [])

    def test_kit_search_needs_a_skills_check_load_at_or_before_it(self):
        self.plan_run(load=True, kit_search='2026-11-05T10:00:02Z')
        self.assertEqual(self.kit_search_lines(), [])
        for load, value in ((True, '2026-11-05T10:00:01Z'), (False, '2026-11-05T10:00:02Z'), (True, 'soon')):
            with self.subTest(load=load, value=value):
                self.tearDown()
                self.setUp()
                self.plan_run(load=load, kit_search=value)
                self.assertEqual(self.kit_search_lines(),
                                 [f"WARN: b (2026-11-05): kit_search '{value}' has no skills-check load at or "
                                  'before it'])

    def test_a_predecessor_load_counts_only_up_to_its_handoff(self):
        for before, expected in ((True, []), (False, ["WARN: b (2026-11-05): kit_search '2026-11-05T10:00:06Z' has "
                                                       'no skills-check load at or before it'])):
            with self.subTest(before=before):
                self.tearDown()
                self.setUp()
                old = [self.startup()]
                old += [self.loaded('skills-check')] + self.handoff() if before else self.handoff() + [
                    self.loaded('skills-check')]
                self.session(old, project='proj', sid='aaaa')
                self.session([self.briefed(), self.record_write('', started=self.STARTED)], project='proj',
                             sid='bbbb')
                record = dict(plan_record(started=self.STARTED), schema=12, kit_search='2026-11-05T10:00:06Z',
                              spec={'project': self.kits_repo, 'path': 'docs/x.md'})
                self.records([record])
                self.assertEqual(self.kit_search_lines(), expected)

    def test_schema_prints_kit_search(self):
        schema = json.loads(self.run_report('--schema'))
        self.assertIn('record format: 12', schema['schema'])
        self.assertIn('(schema 12)', schema['kit_search'])

    def test_kit_folders_match_the_script(self):
        script = load(os.path.join(SCRIPTS_DIR, 'skills_check.py'))
        self.assertEqual(inspect.getsource(REPORTER.kit_folders),
                         '@functools.lru_cache(maxsize=None)\n' + inspect.getsource(script.kit_folders))


def run_summary(digit='a', written='2026-11-06T10:00:00Z', record=None, **over):
    """A summary.py side-file line for record's run, run_record's by default, its hash digit 64 times."""
    record = record or run_record()
    line = {'kind': 'run', 'key': {k: record[k] for k in ('date', 'project', 'branch')},
            'link': 'https://claude.ai/artifact/' + digit, 'hash': digit * 64, 'bytes': 12, 'written_at': written,
            'model': 'claude-haiku-4-5', 'account': '0123456789abcdef'}
    return dict(line, **over)


def summary_ref(line):
    """What --json gives of a side-file line."""
    return {k: line[k] for k in ('link', 'hash', 'bytes', 'written_at')}


class SummariesExport(ReportBase):
    SPEC = {'project': '/p', 'path': 'docs/a.md'}

    def summaries(self, lines):
        self.write_lines(os.path.join(self.root, 'summaries.jsonl'), lines)

    def page(self, name, data, folder='pages'):
        os.makedirs(os.path.join(self.root, folder), exist_ok=True)
        with open(os.path.join(self.root, folder, name + '.html'), 'wb') as f:
            f.write(data)

    def pages(self, *hashes):
        return json.loads(self.run_report('--summary-pages', *hashes))

    def test_a_run_entry_carries_its_newest_summary(self):
        self.records([run_record(path='small')])
        newest = run_summary('b', '2026-11-06T11:00:00Z')
        self.summaries([run_summary('a'), newest, run_summary('c', '2026-11-06T09:00:00Z')])
        self.assertEqual(self.json()['runs'][0]['summary'], summary_ref(newest))

    def test_a_summary_with_no_artifact_has_a_null_link(self):
        self.records([run_record()])
        line = run_summary(link=None)
        self.summaries([line])
        self.assertEqual(self.json()['runs'][0]['summary'], summary_ref(line))

    def test_a_run_with_no_line_and_a_plan_record_have_a_null_summary(self):
        plan = plan_record(branch='plan')
        self.records([run_record(branch='none'), plan])
        self.summaries([run_summary(), run_summary(record=plan)])
        self.assertEqual([r['summary'] for r in self.json()['runs']], [None, None])

    def test_change_summaries_lists_the_newest_per_spec(self):
        self.assertEqual(self.json()['change_summaries'], [])
        other = {'project': '/p', 'path': 'docs/b.md'}
        b = run_summary('b', kind='change', key={'spec': other})
        newest = run_summary('c', '2026-11-06T11:00:00Z', kind='change', key={'spec': self.SPEC})
        self.summaries([b, run_summary('a', kind='change', key={'spec': self.SPEC}), newest, run_summary('d')])
        self.assertEqual(self.json()['change_summaries'],
                         [{'spec': self.SPEC, **summary_ref(newest)}, {'spec': other, **summary_ref(b)}])

    def test_malformed_summary_lines_are_skipped(self):
        self.records([run_record()])
        good, late = run_summary('b'), '2026-11-06T11:00:00Z'
        no_link = run_summary('a', late)
        del no_link['link']
        self.summaries([good, '[1]', no_link, run_summary('a', late, kind='session'),
                        run_summary('a', late, hash='abc'), run_summary('a', 'soon'), run_summary('a', late, bytes='12'),
                        run_summary('a', late, key={'date': run_record()['date'], 'project': '/p'})])
        data = self.json()
        self.assertEqual((data['runs'][0]['summary'], data['change_summaries']), (summary_ref(good), []))
        self.assertIn('Malformed lines: skipped=7', self.run_report())

    def test_a_new_summary_marks_its_run_changed_for_changed_since(self):
        self.records([run_record(), run_record(branch='other')])
        first = self.json('--changed-since', '0')
        self.assertEqual(len(first['runs']), 2)
        self.summaries([run_summary()])
        second = self.json('--changed-since', first['cursor'])
        self.assertEqual([r['record']['branch'] for r in second['runs']], ['b'])

    def test_change_summaries_is_whole_in_an_incremental_export(self):
        line = run_summary(kind='change', key={'spec': self.SPEC})
        self.summaries([line])
        cursor = self.json('--changed-since', '0')['cursor']
        self.assertEqual(self.json('--changed-since', cursor)['change_summaries'],
                         [{'spec': self.SPEC, **summary_ref(line)}])

    def test_the_cache_never_changes_the_summaries(self):
        self.records([run_record()])
        self.summaries([run_summary(), run_summary(kind='change', key={'spec': self.SPEC})])
        cached, plain = self.json(), self.json('--no-cache')
        self.assertIsNotNone(cached['runs'][0]['summary'])
        for data in (cached, plain):
            data.pop('generated')
        self.assertEqual(cached, plain)

    def test_summary_pages_prints_the_known_pages(self):
        # summary.py writes a page in text mode, so with \r\n on Windows: it is given back as the text it hashed.
        self.page('a' * 64, '<p>é</p>\r\n<p>b</p>\r\n'.encode('utf-8'))
        self.page('c' * 64, b'\xff')  # not UTF-8, so no page summary.py kept
        self.assertEqual(self.pages('a' * 64, 'b' * 64, 'c' * 64), {'pages': {'a' * 64: '<p>é</p>\n<p>b</p>\n'}})
        self.assertEqual(self.pages('b' * 64), {'pages': {}})

    def test_summary_pages_leaves_out_what_is_not_a_hash(self):
        self.page('x', b'secret', folder='')
        for name in ('A' * 64, 'a' * 63):
            self.page(name, b'secret')
        self.assertEqual(self.pages('../x', 'A' * 64, 'a' * 63), {'pages': {}})

    def test_summary_pages_writes_nothing_and_moves_no_cursor(self):
        self.page('a' * 64, b'page')
        self.session([asst('one')])
        self.json('--changed-since', '0')
        self.session([asst('two')], sid='sess-2')  # a mode that reads transcripts would cache it

        def files():
            found = {}
            for folder, _, names in os.walk(self.root):
                for name in names:
                    with open(os.path.join(folder, name), 'rb') as f:
                        found[os.path.join(folder, name)] = f.read()
            return found
        before = files()
        self.assertEqual(self.pages('a' * 64), {'pages': {'a' * 64: 'page'}})
        self.assertEqual(files(), before)

    def test_summary_pages_refuses_another_mode(self):
        for mode in (('--json',), ('--goals',), ('--changed-since', '0')):
            with self.subTest(mode):
                p = self.report_process(*mode, '--summary-pages', 'a' * 64)
                self.assertEqual((p.returncode, p.stdout), (2, ''))
                self.assertNotIn('unrecognized', p.stderr)


class SummaryHealth(HealthRows):
    INSTALLED = datetime.datetime.fromisoformat(SUMMARIES_FROM + 'T12:00:00')

    def missing(self, age, start=INSTALLED, summary=False, **over):
        """The summary_missing texts of a run finished at start, read age later."""
        record = run_record(date=start.isoformat() + 'Z', **over)
        self.records([record])
        if summary:
            self.write_lines(os.path.join(self.root, 'summaries.jsonl'),
                             [run_summary(record=record)])
        data = self.json('--now', (start + age).isoformat() + 'Z')
        found = [w for w in data['totals']['health']['warnings'] if w['kind'] == 'summary_missing']
        self.assertEqual(found, [w for w in data['runs'][0]['warnings'] if w['kind'] == 'summary_missing'])
        lines = self.health('--now', (start + age).isoformat() + 'Z')
        self.assertEqual([line for line in lines if 'summary' in line], [w['text'] for w in found])
        return [w['text'] for w in found]

    def test_a_run_two_days_old_with_no_summary_warns(self):
        self.assertEqual(self.missing(datetime.timedelta(days=2)),
                         [f'WARN: b ({self.INSTALLED.date()}): no client summary recorded'])

    def test_a_run_under_two_days_old_does_not_warn(self):
        self.assertEqual(self.missing(datetime.timedelta(days=2, seconds=-1)), [])

    def test_a_run_before_the_install_day_does_not_warn(self):
        self.assertEqual(self.missing(datetime.timedelta(days=3), self.INSTALLED - datetime.timedelta(days=1)), [])

    def test_a_run_with_a_summary_and_a_plan_record_do_not_warn(self):
        for over in ({'summary': True}, {'path': 'plan'}):
            with self.subTest(over):
                self.tearDown()
                self.setUp()
                self.assertEqual(self.missing(datetime.timedelta(days=3), **over), [])

    def test_a_run_whose_key_can_hold_no_summary_does_not_warn(self):
        good = run_record(date=self.INSTALLED.isoformat() + 'Z')
        self.records([dict(good, branch=''), {k: v for k, v in good.items() if k != 'branch'}, dict(good, branch=None),
                      dict(good, project=''), good])
        data = self.json('--now', (self.INSTALLED + datetime.timedelta(days=3)).isoformat() + 'Z')
        self.assertEqual([[w['text'] for w in run['warnings'] if w['kind'] == 'summary_missing'] for run in data['runs']],
                         [[], [], [], [], [f'WARN: b ({self.INSTALLED.date()}): no client summary recorded']])


class WindowsPaths(unittest.TestCase):
    R = REPORTER

    def test_norm_path_is_identity_off_windows(self):
        self.assertEqual(self.R.norm_path('C:\\A/b', windows=False), 'C:\\A/b')
        self.assertEqual(self.R.norm_path('/c/x', windows=False), '/c/x')

    def test_norm_path_on_windows(self):
        for path in ('C:\\Users\\Me\\repo', '/c/Users/me/repo', 'c:/users/ME/repo'):
            with self.subTest(path=path):
                self.assertEqual(self.R.norm_path(path, windows=True), 'c:/users/me/repo')
        self.assertEqual(self.R.norm_path('/c', windows=True), 'c:')
        self.assertEqual(self.R.norm_path('/cd/x', windows=True), '/cd/x')

    def test_windows_interpreter_path_reads_as_run(self):
        for command in ('"C:/Program Files/Python313/python.exe" -I x.py', 'C:\\Py\\python.exe -I x.py'):
            with self.subTest(command=command):
                self.assertEqual(self.R.tool_class('Bash', {'command': command}, windows=True), 'run')
        self.assertEqual(self.R.tool_class('Bash', {'command': '/bin/ls'}, windows=False), 'bash_other')


class WindowsLocking(unittest.TestCase):
    R = REPORTER

    @unittest.skipUnless(os.name == 'nt', 'Windows only: an open file blocks its replace')
    def test_write_atomic_retries_while_a_reader_holds_the_file(self):
        root = tempfile.mkdtemp(prefix='workflow report test ')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        path = os.path.join(root, 'held.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('old')
        reader = open(path, encoding='utf-8')
        timer = threading.Timer(0.15, reader.close)
        timer.start()
        try:
            self.R.write_atomic(path, 'new')
        finally:
            timer.join()
            reader.close()
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'new')

    def test_an_export_stopped_while_waiting_for_the_lock_unlocks_nothing_and_closes_it(self):
        root = tempfile.mkdtemp(prefix='workflow report test ')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)

        def unlock(fd, mode, nbytes):  # as msvcrt does for a byte this process never locked
            raise PermissionError(13, 'Permission denied')

        def interrupted(fd):
            raise KeyboardInterrupt

        fake = mock.Mock(LK_UNLCK=0, locking=mock.Mock(side_effect=unlock))
        with mock.patch.object(self.R, 'WINDOWS', True), mock.patch.object(self.R, 'msvcrt', fake, create=True), \
                mock.patch.object(self.R, 'lock_exclusive', interrupted), \
                mock.patch.object(self.R.os, 'close', wraps=os.close) as close:
            with self.assertRaises(KeyboardInterrupt):
                self.R.changed_units({'runs': [], 'sessions': []}, '0', root)
        fake.locking.assert_not_called()
        close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
