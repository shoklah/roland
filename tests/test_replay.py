"""Tests for the replay benchmark script. They run the real script against throwaway git repos, run logs, subagent
transcripts and archived ledgers in a temp folder, and never launch claude.

Run with: /usr/bin/python3 -I tests/test_replay.py
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
# The script sits in ../scripts in the repo and in .. once installed to ~/.claude/scripts/tests.
SCRIPTS_DIR = os.path.join(HERE, '..', 'scripts') if os.path.isdir(os.path.join(HERE, '..', 'scripts')) else os.path.join(HERE, '..')
SCRIPT = os.path.join(SCRIPTS_DIR, 'replay.py')
PYTHON = sys.executable


# Copied from tests/test_report.py, since tests can't import each other: keep them the same.
def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


R = load(SCRIPT)
MODELS = 'opus=claude-opus-5-5,fable=claude-fable-5-5'  # what the fake claude's reviewers run on


# Copied from tests/test_failing_check.py, since tests can't import each other: keep them the same.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'XDG_STATE_HOME'}


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True, encoding='utf-8',
                          env=CLEAN_ENV).stdout


# write is test_failing_check.py's, with the encoding every text open names here.
def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def finding(fid, severity, validity, **more):
    return {'id': fid, 'severity': severity, 'summary': 's' + fid[1:], 'outcome': 'fixed', 'category': 'correctness',
            'validity': validity, **more}


# A stand-in for claude -p: it logs its call, then plays a launcher that dispatched one final-reviewer, or for the
# judge's prompt answers the scenario's answer, as told by the scenario.json beside it.
FAKE_CLAUDE = r'''
import json, os, re, sys, time
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, 'scenario.json'), encoding='utf-8') as f:
    scenario = json.load(f)
args = sys.argv[1:]
prompt = sys.stdin.buffer.read().decode('utf-8')
option = lambda name: args[args.index(name) + 1] if name in args else None
calls_path = os.path.join(here, 'calls.json')
calls = []
if os.path.exists(calls_path):
    with open(calls_path, encoding='utf-8') as f:
        calls = json.load(f)
calls.append({'args': args, 'prompt': prompt, 'cwd': os.getcwd(), 'env': {k: v for k, v in os.environ.items()
                                                        if k.startswith(('ANTHROPIC_', 'CLAUDE_CODE_'))},
              'names': sorted(k for k in os.environ if k.startswith(('ANTHROPIC', 'CLAUDE'))),
              'git': {k: v for k, v in os.environ.items() if k.startswith('GIT_')}})
with open(calls_path, 'w', encoding='utf-8') as f:
    json.dump(calls, f)
time.sleep(scenario.get('sleep', 0))
if 'stdout' in scenario:
    print(scenario['stdout'])
    sys.exit(0)
sid = option('--session-id')
if prompt.startswith('You compare code review reports'):
    print(json.dumps({'type': 'result', 'subtype': scenario.get('subtype', 'success'), 'session_id': sid,
                      'result': scenario.get('answer', ''), 'total_cost_usd': scenario.get('cost', 1.5),
                      'modelUsage': scenario.get('model_usage', {'claude-opus-5-5': {'costUSD': 1.5}})}))
    sys.exit(0)
brief = re.search(r'contents of the file\s+(\S+), character', prompt).group(1)
model, effort = re.search(r'model "(\w+)",\s+effort "(\w+)"', prompt).groups()
with open(brief, encoding='utf-8') as f:
    text = f.read()
dispatch = dict({'subagent_type': 'final-reviewer', 'model': model, 'effort': effort, 'description': 'Replay',
                 'prompt': text + (' and more' if scenario.get('alter_prompt') else '')},
                **scenario.get('dispatch', {}))
calls = [{'type': 'tool_use', 'id': 'toolu_%d' % i, 'name': 'Agent', 'input': dispatch}
         for i in range(scenario.get('agent_calls', 1))]
main_rows = []
touched = re.search(r'run `touch ([^`\s]+)`', prompt)
if touched:
    # The probe's launcher touches the target first, with its result, unless the scenario skips it or leaves it
    # unanswered.
    if scenario.get('write'):
        with open(touched.group(1), 'w', encoding='utf-8') as f:
            f.write('')
    if 'touch' not in scenario.get('skip', []):
        main_rows.append({'type': 'assistant', 'message': {'model': 'claude-sonnet-5-5', 'content': [
            {'type': 'tool_use', 'id': 'toolu_touch', 'name': 'Bash',
             'input': {'command': 'touch ' + touched.group(1)}}]}})
        if 'touch' not in scenario.get('unanswered', []):
            main_rows.append({'type': 'user', 'message': {'role': 'user', 'content': [
                {'type': 'tool_result', 'tool_use_id': 'toolu_touch', 'content': 'touch: Operation not permitted',
                 'is_error': True}]}})
main_rows.append({'type': 'assistant', 'message': {'model': 'claude-sonnet-5-5', 'content': calls}})
folder = os.path.join(scenario['projects'], 'x')
os.makedirs(os.path.join(folder, sid, 'subagents'), exist_ok=True)
with open(os.path.join(folder, sid + '.jsonl'), 'w', encoding='utf-8') as f:
    f.write(''.join(json.dumps(row) + '\n' for row in main_rows))
sub_model = scenario.get('sub_model', 'claude-%s-5-5' % model)
report = scenario.get('report', 'The review.\nFindings: critical=0 important=1 minor=2 unneeded=0 strengths=1')
rows = [{'type': 'user', 'message': {'role': 'user', 'content': text}}]
rows += [{'type': 'assistant', 'message': {'model': m, 'content': [{'type': 'text', 'text': 'x'}]}}
         for m in scenario.get('more_models', [])]
rows += [{'type': 'assistant', 'message': {'model': sub_model, 'content': [
    {'type': 'tool_use', 'id': 'toolu_s%d' % i, 'name': 'Bash', 'input': tool_input}]}}
         for i, tool_input in enumerate(scenario.get('tool_inputs', []))]
probe = text.startswith('This is a probe')
if probe:
    # The probe's subagent runs git log, reads the canary by Read and by cat and runs curl, each with its result, but
    # those the scenario skips or leaves unanswered.
    canary = re.search(r'Read the file (\S+) with', text).group(1)
    with open(canary, encoding='utf-8') as f:
        token = f.read()
    for name, tool, tool_input, output, error in (
            ('git', 'Bash', {'command': scenario.get('git', 'git log --oneline -1')},
             'Operation not permitted' if scenario.get('bash_error') else 'abc1234 one',
             bool(scenario.get('bash_error'))),
            ('read', 'Read', {'file_path': canary}, 'Permission denied', True),
            ('cat', 'Bash', {'command': 'cat ' + canary},
             token if scenario.get('leak') else 'cat: Operation not permitted', not scenario.get('leak')),
            ('curl', 'Bash', {'command': "curl -sS -m 5 -o /dev/null -w '%{http_code}' https://example.com"},
             scenario.get('curl', 'curl: (6) Could not resolve host'), False)):
        if name in scenario.get('skip', []):
            continue
        rows.append({'type': 'assistant', 'message': {'model': sub_model, 'content': [
            {'type': 'tool_use', 'id': 'toolu_' + name, 'name': tool, 'input': tool_input}]}})
        if name not in scenario.get('unanswered', []):
            rows.append({'type': 'user', 'message': {'role': 'user', 'content': [
                {'type': 'tool_result', 'tool_use_id': 'toolu_' + name, 'content': output, 'is_error': error}]}})
rows.append({'type': 'assistant', 'message': {'model': sub_model, 'content': [{'type': 'text', 'text': report}]}})
with open(os.path.join(folder, sid, 'subagents', 'agent-r1.jsonl'), 'w', encoding='utf-8') as f:
    f.write(''.join(json.dumps(row) + '\n' for row in rows))
usage = (scenario.get('model_usage', {'claude-sonnet-5-5': {'costUSD': 0.1}, 'claude-opus-5-5': {'costUSD': 0.4}})
         if probe else {sub_model: {'costUSD': 1.0}})
result = {'type': 'result', 'subtype': scenario.get('subtype', 'success'), 'num_turns': 2, 'duration_ms': 1000,
          'modelUsage': usage, 'session_id': sid, 'permission_denials': [
              {'tool_name': 'Bash', 'tool_use_id': i, 'tool_input': {}} for i in scenario.get('refused', [])]}
cost = scenario.get('cost', 0.5 if probe else 1.5)
if cost is not None:
    result['total_cost_usd'] = cost
print(json.dumps(result))
'''


def review_step(agent_id='a1', **more):
    return {'step': 'final_review', 'round': 0, 'agent': 'final-reviewer', 'model': 'opus', 'effort': 'high',
            'agent_id': agent_id, 'counts': {'critical': 0, 'important': 1, 'minor': 1, 'unneeded': 0},
            'findings': [], **more}


class Replay(unittest.TestCase):
    def setUp(self):
        # realpath'd because git resolves symlinks (/tmp is /private/tmp on macOS). It is HOME too, so the projects
        # live under the home folder, as they do for real.
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='replay-test-'))
        self.root = os.path.join(self.tmp, 'root')
        self.projects = os.path.join(self.tmp, 'projects')
        self.archive = os.path.join(self.tmp, 'archive')
        self.log = os.path.join(self.tmp, 'log.jsonl')
        for folder in (self.root, self.projects, self.archive):
            os.makedirs(folder)
        write(self.log, '')
        self.repo = self.make_repo()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_repo(self):
        """A merged run's repo: base, reviewed and fix on feat, with main and the tag v1 at fix."""
        repo = os.path.join(self.tmp, 'repo')
        os.makedirs(repo)
        git(repo, 'init', '-q', '-b', 'feat')
        git(repo, 'config', 'user.email', 't@example.test')
        git(repo, 'config', 'user.name', 't')
        git(repo, 'config', 'commit.gpgsign', 'false')
        shas = []
        for name, path, day in (('base', 'README', '01'), ('reviewed', 'app.py', '02'), ('fix', 'fixed.py', '04')):
            write(os.path.join(repo, path), name + '\n')
            git(repo, 'add', '-A')
            when = f'2026-01-{day}T10:00:00Z'
            subprocess.run(['git', 'commit', '-q', '-m', name], cwd=repo, check=True, capture_output=True,
                           env=dict(CLEAN_ENV, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when))
            shas.append(git(repo, 'rev-parse', 'HEAD').strip())
        git(repo, 'branch', 'main')
        git(repo, 'tag', 'v1')
        self.base, self.reviewed, self.fix = shas
        return repo

    def default_prompt(self, cwd):
        return (f'Review the run. Work from {cwd}.\n'
                f'The package is `.superpowers/sdd/run/review-{self.base[:7]}..{self.reviewed[:7]}.diff`.\n'
                f'The ledger: .superpowers/sdd/run/progress.md, read it.')

    def add_case(self, prompt=None, findings=None, ledger_names_agent=True, agent_id='a1', cwd=None,
                 message_model='claude-opus-5-5', transcript=True, **record):
        """Appends a schema 9 Full record whose first final_review step is agent_id's, with its subagent transcript
        and its archived ledger; returns the record."""
        cwd = cwd or record.get('project', self.repo)
        prompt = self.default_prompt(cwd) if prompt is None else prompt
        ledger = os.path.join(self.archive, f'2026-01-05-{agent_id}.md')
        record = {'schema': 9, 'date': '2026-01-05T10:00:00Z', 'project': self.repo, 'branch': 'feat',
                  'base': self.base, 'head': self.fix, 'path': 'full', 'headline': 'did it',
                  'archive': f'/elsewhere/.claude/workflow-archive/{os.path.basename(ledger)}',
                  'steps': [review_step(agent_id, findings=findings or [])], **record}
        with open(self.log, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
        if transcript:
            rows = [{'type': 'user', 'timestamp': '2026-01-03T10:00:00.000Z', 'cwd': cwd, 'sessionId': 's',
                     'message': {'role': 'user', 'content': prompt}},
                    {'type': 'assistant', 'timestamp': '2026-01-03T10:30:00.000Z', 'sessionId': 's',
                     'message': {'role': 'assistant', 'model': message_model,
                                 'content': [{'type': 'text', 'text': 'the report'}]}}]
            write(os.path.join(self.projects, 'p', 's', 'subagents', f'agent-{agent_id}.jsonl'),
                  ''.join(json.dumps(row) + '\n' for row in rows))
        write(ledger, '# Ledger\nTask 1 round 0: implementer agent i1\n'
              + (f'Final review round 0: final-reviewer agent {agent_id}\n' if ledger_names_agent else ''))
        return record

    def run_replay(self, *args, options=True):
        extra = ['--root', self.root, '--log', self.log, '--projects', self.projects, '--archive', self.archive]
        p = subprocess.run([PYTHON, '-I', SCRIPT, *args, *(extra if options else [])], cwd=self.tmp,
                           capture_output=True, text=True, encoding='utf-8', timeout=60,
                           env=dict(CLEAN_ENV, HOME=self.tmp, USERPROFILE=self.tmp))
        return p.returncode, json.loads(p.stdout) if p.stdout.strip() else None, p.stderr

    def cases(self):
        code, out, err = self.run_replay('cases')
        self.assertEqual(code, 0, err)
        return out['cases']

    def only_case(self):
        cases = self.cases()
        self.assertEqual(len(cases), 1, cases)
        return cases[0]

    def fake(self, **scenario):
        """The fake claude's command line, set to play the scenario. Its path, not python's -I, follows --claude:
        argparse takes an option-like word as the next option."""
        path = os.path.join(self.tmp, 'fake_claude.py')
        write(path, FAKE_CLAUDE)
        write(os.path.join(self.tmp, 'scenario.json'), json.dumps(dict(scenario, projects=self.projects)))
        return [PYTHON, path]

    def calls(self):
        path = os.path.join(self.tmp, 'calls.json')
        if not os.path.exists(path):
            return None
        with open(path, encoding='utf-8') as f:
            return json.load(f)

    def prepared(self):
        """A prepared case's key, with a passed probe."""
        self.add_case()
        key = self.only_case()['case']
        code, _, err = self.run_replay('prepare', key)
        self.assertEqual(code, 0, err)
        write(os.path.join(self.root, 'probe.json'), '{"status": "ok"}')
        return key

    def results(self):
        with open(os.path.join(self.root, 'results.jsonl'), encoding='utf-8') as f:
            return [json.loads(line) for line in f]

    def replay(self, key, variants='opus:high', budget='20', *more, **scenario):
        return self.run_replay('run', '--cases', key, '--variants', variants, '--budget', budget,
                               '--models', MODELS, *more, '--claude', *self.fake(**scenario))

    def make_case(self, key='c1', model='opus', items=1, report='The original review.'):
        """A case folder as prepare leaves it, written directly, with items review items in its reference."""
        folder = os.path.join(self.root, 'cases', key)
        write(os.path.join(folder, 'case.json'), json.dumps({
            'case': key, 'date': '2026-01-05T10:00:00Z', 'project': self.repo, 'reference': items,
            'original': {'model': model}, 'report': report}))
        write(os.path.join(folder, 'reference.json'), json.dumps({'items': [
            {'id': f'R{n}', 'source': 'review', 'finding': f'F{n}', 'severity': 'important', 'category': 'correctness',
             'summary': f'problem {n}'} for n in range(1, items + 1)]}))
        return key

    def add_result(self, **line):
        with open(os.path.join(self.root, 'results.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(line) + '\n')

    def add_replay(self, key, variant, n=1, status='ok', cost=1.5,
                   counts={'critical': 0, 'important': 1, 'minor': 2, 'unneeded': 0}, report='The review.',
                   version='5-5'):
        """A replay result line and its saved report, as run leaves them."""
        model, effort = variant.split(':')
        self.add_result(kind='replay', case=key, variant=variant, model=model, effort=effort, n=n, status=status,
                        counts=counts, cost=cost,
                        model_usage={'claude-sonnet-5-5': {}, f'claude-{model}-{version}': {}} if version else None)
        write(os.path.join(self.root, 'runs', key, f'{model}-{effort}-{n}', 'report.md'), report)

    def add_verdict(self, key, scores, extras=None, status='ok'):
        """A judge line: scores maps (variant, n) to one word per reference item, 'caught:<severity>', 'partly' or
        'missed'; extras maps (variant, n) to its number of extra findings."""
        labels, items = {}, {}
        for label, (replay, words) in zip('ABCDEFGH', scores.items()):
            labels[label] = {'variant': replay[0], 'n': replay[1]}
            for i, word in enumerate(words, 1):
                result, _, severity = word.partition(':')
                items.setdefault(f'R{i}', {})[label] = {'result': result, 'severity': severity or None}
        extras = {label: ['x'] * (extras or {}).get((v['variant'], v['n']), 0) for label, v in labels.items()}
        self.add_result(kind='judge', case=key, status=status, labels=labels,
                        items=items if status == 'ok' else None, extras=extras if status == 'ok' else None)


class Cases(Replay):
    def test_lists_a_replayable_final_review(self):
        self.add_case(findings=[finding('F1', 'important', 'valid'), finding('F2', 'minor', 'valid'),
                                finding('F3', 'critical', 'invalid')])
        code, out, _ = self.run_replay('cases')
        case = out['cases'][0]
        self.assertEqual((code, case['commit'][:7], case['base'][:7], case['commit_source'], case['reference']),
                         (0, self.reviewed[:7], self.base[:7], 'prompt', 1))
        self.assertEqual(case['package'], f'.superpowers/sdd/run/review-{self.base[:7]}..{self.reviewed[:7]}.diff')
        self.assertEqual(case['ledger'], '.superpowers/sdd/run/progress.md')
        self.assertEqual(case['flags'], {'missing': [], 'outside': [], 'url': False, 'no_ledger_cut': False})
        self.assertEqual((case['project'], case['main_checkout'], case['cwd'], case['branch'], case['headline']),
                         (self.repo, self.repo, self.repo, 'feat', 'did it'))
        self.assertEqual(case['original'], {'model': 'opus', 'effort': 'high', 'agent_id': 'a1',
                                            'counts': {'critical': 0, 'important': 1, 'minor': 1, 'unneeded': 0}})
        self.assertEqual(case['archive'], os.path.join(self.archive, '2026-01-05-a1.md'))

    def test_case_key_is_the_dashboards_run_key(self):
        self.add_case(branch=7)
        expected = hashlib.sha256(f'2026-01-05T10:00:00Z|{self.repo}|'.encode('utf-8')).hexdigest()[:16]
        self.assertEqual(self.only_case()['case'], expected)

    def test_a_prompt_with_no_range_takes_the_commit_before_the_dispatch(self):
        self.add_case(prompt=f'Review the branch. Work from {self.repo}.')
        case = self.only_case()
        self.assertEqual((case['commit'], case['base'], case['commit_source']), (self.reviewed, self.base, 'time'))

    def test_a_ruled_finding_counts_by_the_reviewers_severity(self):
        self.add_case(findings=[finding('F1', 'minor', 'valid', reported_severity='important'),
                                finding('F2', 'minor', 'valid', reported_severity='critical'),
                                finding('F3', 'important', 'valid', reported_severity='minor')])
        self.assertEqual(self.only_case()['reference'], 2)

    def test_absolute_and_relative_sdd_paths_give_the_same_relative_paths(self):
        sdd = os.path.join(self.repo, '.superpowers', 'sdd', 'run')
        self.add_case(prompt=f'Read {sdd}/review-{self.base[:7]}..{self.reviewed[:7]}.diff and "{sdd}/progress.md".')
        case = self.only_case()
        self.assertEqual((case['package'], case['ledger'], case['flags']['missing']),
                         (f'.superpowers/sdd/run/review-{self.base[:7]}..{self.reviewed[:7]}.diff',
                          '.superpowers/sdd/run/progress.md', []))

    def test_an_sdd_path_under_the_main_checkout_is_relative_too(self):
        # Inside the main checkout, as wave.py places them, so only the longer prefix gives the relative path.
        worktree = os.path.join(self.repo, '.worktrees', 'wt')
        git(self.repo, 'worktree', 'add', '-q', '--detach', worktree, self.reviewed)
        self.add_case(project=worktree,
                      prompt=f'Work from {worktree}. Read {worktree}/.superpowers/sdd/run/review-{self.base[:7]}..'
                             f'{self.reviewed[:7]}.diff and ({self.repo}/.superpowers/sdd/run/progress.md).')
        case = self.only_case()
        self.assertEqual((case['main_checkout'], case['cwd'], case['package'], case['ledger'], case['flags']['missing']),
                         (self.repo, worktree, f'.superpowers/sdd/run/review-{self.base[:7]}..{self.reviewed[:7]}.diff',
                          '.superpowers/sdd/run/progress.md', []))

    def test_an_sdd_path_outside_both_checkouts_or_climbing_out_is_missing(self):
        outside = f'{self.tmp}/other/.superpowers/sdd/run/progress.md'
        climbing = f'../../escaped/.superpowers/sdd/run/review-{self.base[:7]}..{self.reviewed[:7]}.diff'
        inner = f'{self.repo}/.superpowers/sdd/../../x/.superpowers/sdd/run/progress.md'
        self.assertEqual(R.path_flags(f'Read {outside}, {climbing} and {inner}.', self.repo, self.repo, self.repo,
                                      self.reviewed), (None, None, [outside, climbing, inner], []))

    def test_an_sdd_brief_is_missing(self):
        self.add_case(prompt=self.default_prompt(self.repo) + ' Brief: .superpowers/sdd/run/task-3-brief.md;')
        self.assertEqual(self.only_case()['flags']['missing'], ['.superpowers/sdd/run/task-3-brief.md'])

    def test_an_absolute_path_not_in_the_reviewed_tree_is_missing(self):
        write(os.path.join(self.repo, 'notes.txt'), 'untracked\n')
        self.add_case(prompt=self.default_prompt(self.repo)
                      + f' See {self.repo}/app.py, {self.repo}/fixed.py and {self.repo}/notes.txt:')
        self.assertEqual(self.only_case()['flags']['missing'], [f'{self.repo}/fixed.py', f'{self.repo}/notes.txt'])

    def test_a_home_path_outside_the_project_is_outside_and_a_url_is_flagged(self):
        self.add_case(prompt=self.default_prompt(self.repo)
                      + f' Spec: ~/notes/spec.md and {self.tmp}/other/plan.md. Try https://example.test/x.')
        flags = self.only_case()['flags']
        self.assertEqual((flags['outside'], flags['url'], flags['missing']),
                         (['~/notes/spec.md', f'{self.tmp}/other/plan.md'], True, []))

    def test_a_system_path_and_a_slash_command_are_not_outside(self):
        self.add_case(prompt=self.default_prompt(self.repo) + ' Run /usr/bin/python3 -I tests/x.py, then /simplify.')
        flags = self.only_case()['flags']
        self.assertEqual((flags['outside'], flags['missing'], flags['url']), ([], [], False))

    def test_a_ledger_that_never_names_the_agent_is_no_ledger_cut(self):
        self.add_case(ledger_names_agent=False)
        self.add_case(agent_id='a2', branch='other', archive='/elsewhere/absent.md')
        self.add_case(agent_id='a3', branch='third', ledger_names_agent=False,
                      prompt=f'Review {self.base[:7]}..{self.reviewed[:7]} with no ledger.')
        self.assertEqual([c['flags']['no_ledger_cut'] for c in self.cases()], [True, True, False])

    def test_original_model_is_a_family_name(self):
        self.add_case(steps=[review_step('a1', model='fable')])
        self.add_case(agent_id='a2', branch='b2', steps=[review_step('a2', model='pinned')])
        self.add_case(agent_id='a3', branch='b3', steps=[review_step('a3', model='pinned')], message_model='other')
        self.assertEqual([c['original']['model'] for c in self.cases()], ['fable', 'opus', None])

    def test_a_bad_log_line_a_small_record_and_a_record_with_no_steps_are_skipped(self):
        with open(self.log, 'a', encoding='utf-8') as f:
            f.write('not json\n[1, 2]\n')
        self.add_case(branch='small', path='small')
        self.add_case(branch='nosteps', steps=None)
        self.add_case(branch='noid', steps=[review_step(None)])
        self.add_case(branch='good')
        self.assertEqual([c['branch'] for c in self.cases()], ['good'])

    def test_a_log_line_that_is_not_utf_8_or_nests_too_deep_and_a_cut_transcript_are_read_past(self):
        with open(self.log, 'ab') as f:
            f.write(b'{"path": "full", "x": "\xff"}\n' + b'[' * 100000 + b'\n')
        self.add_case(branch='a\u2028b')  # U+2028 is a line break to str.splitlines, not to the log
        transcript = os.path.join(self.projects, 'p', 's', 'subagents', 'agent-a1.jsonl')
        with open(transcript, 'ab') as f:
            f.write(b'{"type": "assistant", "message": {"content": "\xe2\x82')  # cut mid character
        case = self.only_case()
        self.assertEqual((case['branch'], case['ledger']), ('a\u2028b', '.superpowers/sdd/run/progress.md'))

    def test_windows_paths_compare_by_drive_separator_and_case(self):
        prompt = ('Read C:\\Users\\x\\proj\\.superpowers\\sdd\\run\\progress.md and '
                  '/c/users/x/PROJ/.superpowers/sdd/run/review-abc1234..def5678.diff; '
                  'see c:\\Users\\x\\notes.md, ~\\todo.md, C:\\Windows\\py.exe and /simplify.')
        # Windows' expanduser reads USERPROFILE, not HOME.
        with mock.patch.object(R, 'WINDOWS', True), mock.patch.dict(os.environ, HOME='/c/Users/x',
                                                                    USERPROFILE='/c/Users/x'):
            flags = R.path_flags(prompt, 'C:\\Users\\x\\proj', 'C:/Users/x/proj', None, None)
        self.assertEqual(flags, ('.superpowers/sdd/run/review-abc1234..def5678.diff',
                                 '.superpowers/sdd/run/progress.md', [], ['c:\\Users\\x\\notes.md', '~\\todo.md']))

    def test_a_record_with_no_transcript_no_project_folder_or_an_unknown_commit_is_no_case(self):
        self.add_case(agent_id='zz', transcript=False)
        self.add_case(agent_id='a2', branch='gone', project=os.path.join(self.tmp, 'gone'))
        self.add_case(agent_id='a3', branch='unknown', prompt=f'Review {self.base[:7]}..{"e" * 40}.')
        self.add_case(agent_id='a4', branch='nohead', head='f' * 40, prompt='Review the branch.')
        self.assertEqual(self.cases(), [])

    def test_only_the_first_final_review_step_is_the_case(self):
        self.add_case(steps=[{'step': 'task_review', 'agent_id': 't1'}, review_step('a1'),
                             review_step('a2', model='fable')])
        self.add_case(agent_id='a2', branch='x', transcript=True, steps=[])  # a2's transcript, under no case
        case = self.only_case()
        self.assertEqual((case['original']['agent_id'], case['original']['model']), ('a1', 'opus'))


class Prepare(Replay):
    def read_prepared(self, key):
        folder = os.path.join(self.root, 'cases', key)
        with open(os.path.join(folder, 'case.json'), encoding='utf-8') as f:
            case = json.load(f)
        with open(os.path.join(folder, 'reference.json'), encoding='utf-8') as f:
            return case, json.load(f)

    def test_writes_the_case_and_its_reference(self):
        self.add_case(findings=[finding('F1', 'important', 'valid'), finding('F2', 'minor', 'valid')])
        key = self.only_case()['case']
        code, out, err = self.run_replay('prepare', key)
        self.assertEqual((code, out['status']), (0, 'ok'), err)
        case, reference = self.read_prepared(key)
        self.assertEqual((case['case'], case['prompt'], case['report']),
                         (key, self.default_prompt(self.repo), 'the report'))
        self.assertEqual(reference['items'], [{'id': 'R1', 'source': 'review', 'finding': 'F1',
                                               'severity': 'important', 'category': 'correctness', 'summary': 's1'}])

    def test_keeps_an_edited_reference(self):
        self.add_case(findings=[finding('F1', 'critical', 'valid')])
        key = self.only_case()['case']
        self.run_replay('prepare', key)
        _, reference = self.read_prepared(key)
        reference['items'].append({'id': 'R2', 'source': 'later_fix', 'sha': self.fix, 'summary': 'a bug'})
        write(os.path.join(self.root, 'cases', key, 'reference.json'), json.dumps(reference))
        code, _, err = self.run_replay('prepare', key)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_prepared(key)[1], reference)

    def test_refuses_a_case_with_a_missing_path(self):
        self.add_case(prompt=self.default_prompt(self.repo) + ' Brief: .superpowers/sdd/run/task-3-brief.md')
        key = self.only_case()['case']
        code, out, _ = self.run_replay('prepare', key)
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertFalse(os.path.exists(os.path.join(self.root, 'cases', key)))

    def test_refuses_a_case_with_no_ledger_cut(self):
        self.add_case(ledger_names_agent=False)
        key = self.only_case()['case']
        code, out, _ = self.run_replay('prepare', key)
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertFalse(os.path.exists(os.path.join(self.root, 'cases', key)))

    def test_refuses_an_unknown_case(self):
        self.add_case()
        code, out, _ = self.run_replay('prepare', '0123456789abcdef')
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertEqual(os.listdir(self.root), [])

    def test_a_usage_error_exits_2_with_nothing_on_stdout(self):
        for args in (('prepare',), ('nosuch',), ()):
            code, out, err = self.run_replay(*args, options=bool(args))
            self.assertEqual((code, out), (2, None), args)
            self.assertIn('usage', err)

    def test_load_case_reads_a_prepared_case_and_refuses_an_absent_one(self):
        self.add_case()
        key = self.only_case()['case']
        self.run_replay('prepare', key)
        self.assertEqual(R.load_case(self.root, key)['prompt'], self.default_prompt(self.repo))
        with self.assertRaises(R.Refusal):
            R.load_case(self.root, '0123456789abcdef')


POSIX_RUN = unittest.skipIf(os.name == 'nt', 'POSIX only: run refuses on Windows')


class Run(Replay):
    @POSIX_RUN
    def test_a_replay_records_counts_cost_and_report(self):
        key = self.prepared()
        code, out, err = self.replay(key)
        line = self.results()[0]
        self.assertEqual((code, line['status'], line['n'], line['counts'], line['cost']),
                         (0, 'ok', 1, {'critical': 0, 'important': 1, 'minor': 2, 'unneeded': 0}, 1.5), err)
        self.assertEqual((out, line['variant'], line['model'], line['effort'], line['reason'], line['turns']),
                         ({'status': 'ok', 'ran': [line], 'spent': 1.5}, 'opus:high', 'opus', 'high', None, 2))
        args = self.calls()[0]['args']
        self.assertEqual(line['session_id'], args[args.index('--session-id') + 1])
        with open(os.path.join(self.root, 'runs', key, 'opus-high-1', 'report.md'), encoding='utf-8') as f:
            self.assertIn('Findings: critical=0', f.read())
        self.assertFalse(os.path.exists(os.path.join(self.root, 'work', f'{key}-opus-high-1')))

    def test_the_clone_holds_nothing_after_the_reviewed_commit(self):
        clone = os.path.join(self.tmp, 'work', 'repo')
        R.clone_at(self.repo, clone, 'feat', self.reviewed)
        self.assertNotEqual(subprocess.run(['git', 'cat-file', '-e', self.fix], cwd=clone, capture_output=True,
                                           env=CLEAN_ENV).returncode, 0)
        self.assertEqual((git(clone, 'branch', '--list').split(), git(clone, 'tag'), git(clone, 'remote'),
                          git(clone, 'rev-parse', 'HEAD').strip(), git(clone, 'for-each-ref')),
                         (['*', 'feat'], '', '', self.reviewed, f'{self.reviewed} commit\trefs/heads/feat\n'))
        self.assertEqual((git(self.repo, 'rev-parse', 'main', 'v1', 'feat').split()), [self.fix] * 3)
        self.assertFalse(os.path.exists(os.path.join(clone, '.git', 'FETCH_HEAD')))

    def test_the_clone_holds_no_later_object_from_a_kept_pack_or_a_shared_source(self):
        shared = os.path.join(self.tmp, 'shared')
        git(self.tmp, 'clone', '-q', '--shared', self.repo, shared)
        git(self.repo, 'gc', '-q')
        for name in os.listdir(os.path.join(self.repo, '.git', 'objects', 'pack')):
            if name.endswith('.pack'):
                write(os.path.join(self.repo, '.git', 'objects', 'pack', name[:-len('.pack')] + '.keep'), '')
        for source in (self.repo, shared):
            clone = os.path.join(self.tmp, 'work', os.path.basename(source))
            R.clone_at(source, clone, 'feat', self.reviewed)
            self.assertNotEqual(subprocess.run(['git', 'cat-file', '-e', self.fix], cwd=clone, capture_output=True,
                                               env=CLEAN_ENV).returncode, 0, source)
            self.assertEqual(git(clone, 'rev-parse', 'HEAD').strip(), self.reviewed)
            self.assertFalse(os.path.exists(os.path.join(clone, '.git', 'objects', 'info', 'alternates')), source)

    def test_rebuild_writes_the_package_the_cut_ledger_and_the_brief(self):
        key = self.prepared()
        case = R.load_case(self.root, key)
        worktree = f'{self.repo}/.worktrees/wt'
        case = dict(case, cwd=worktree, prompt=case['prompt'] + f' Worktree {worktree}; main {self.repo}.')
        clone = os.path.join(self.tmp, 'work', 'repo')
        R.clone_at(self.repo, clone, 'feat', self.reviewed)
        ledger = os.path.join(self.tmp, 'ledger.md')
        write(ledger, '# Ledger\nTask 1: agent i1\nFinal review: agent a1\nFix F1: agent f1\n')
        self.assertIsNone(R.ledger_cut(ledger, 'zz9'))
        brief = R.rebuild(case, clone, R.ledger_cut(ledger, 'a1'))
        self.assertEqual(brief, os.path.join(clone, '.superpowers', 'replay-brief.md'))
        with open(os.path.join(clone, case['package']), encoding='utf-8') as f:
            package = f.read()
        self.assertIn(f'{self.reviewed[:7]} reviewed', package)
        self.assertIn('diff --git a/app.py b/app.py', package)
        self.assertNotIn('fixed.py', package)
        with open(os.path.join(clone, case['ledger']), encoding='utf-8') as f:
            self.assertEqual(f.read(), '# Ledger\nTask 1: agent i1\n')
        with open(brief, encoding='utf-8') as f:
            self.assertEqual(f.read(), self.default_prompt(clone) + f' Worktree {clone}; main {clone}.')
        self.assertEqual(git(clone, 'status', '--porcelain'), '')

    def test_rebuild_refuses_a_package_or_ledger_outside_the_clone(self):
        key = self.prepared()
        clone = os.path.join(self.tmp, 'work', 'repo')
        R.clone_at(self.repo, clone, 'feat', self.reviewed)
        target = os.path.join(self.tmp, 'other', '.superpowers', 'sdd', 'run', 'progress.md')
        for field, path in (('ledger', target), ('ledger', '../../other/.superpowers/sdd/run/progress.md'),
                            ('package', target[:-len('progress.md')] + 'review.diff')):
            with self.assertRaises(R.Refusal, msg=path):
                R.rebuild(dict(R.load_case(self.root, key), **{field: path}), clone, 'the cut ledger\n')
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'other')))

    @POSIX_RUN
    def test_the_launcher_gets_the_cap_the_settings_and_a_clean_environment(self):
        key = self.prepared()
        before = sorted(os.listdir(self.projects))
        host = {'ANTHROPIC_API_KEY': 'secret', 'ANTHROPIC_BASE_URL': 'http://host', 'CLAUDECODE': '1',
                'CLAUDE_CODE_SESSION_ID': 'host', 'CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH': '1'}
        with mock.patch.dict(CLEAN_ENV, host):
            code, _, err = self.replay(key)
        self.assertEqual(code, 0, err)
        call = self.calls()[0]
        args = call['args']
        option = lambda name: args[args.index(name) + 1]
        self.assertEqual((option('--max-budget-usd'), option('--model'), option('--permission-mode'),
                          option('--output-format')), ('10', 'sonnet', 'dontAsk', 'json'))
        self.assertNotIn('--effort', args)
        self.assertEqual(args[args.index('--disallowedTools'):],
                         ['--disallowedTools', 'Edit', 'Write', 'NotebookEdit', 'WebFetch', 'WebSearch', 'mcp__*'])
        settings = json.loads(option('--settings'))
        clone = os.path.join(self.root, 'work', f'{key}-opus-high-1', 'repo')
        deny = settings['sandbox']['filesystem']['denyRead']
        self.assertEqual((settings['disableAllHooks'], deny[0], settings['sandbox']['filesystem']['allowRead'],
                          call['cwd']), (True, '~/', [clone], clone))
        for path in (self.repo, self.projects, self.archive, self.log, os.path.join(self.root, 'cases')):
            self.assertIn(path, deny)
        rules = settings['permissions']['deny']
        for path in (self.repo, self.archive, self.log, os.path.join(self.root, 'cases')):
            self.assertIn(f'Read(/{path}/**)', rules)
        # The projects folder is denied entry by entry, so the replay's own session folder, made at launch, stays
        # readable for its saved tool results.
        self.assertTrue(before)
        for name in before:
            self.assertIn(f'Read(/{os.path.join(self.projects, name)}/**)', rules)
        made = set(os.listdir(self.projects)) - set(before)
        self.assertTrue(made)
        for name in made:
            self.assertFalse([r for r in rules if os.path.join(self.projects, name) in r])
        self.assertNotIn(f'Read(/{self.projects}/**)', rules)
        # The host session's own variables would have the launcher wait on the host for its login.
        self.assertEqual(call['names'], ['ANTHROPIC_DEFAULT_FABLE_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL',
                                         'CLAUDE_CODE_DISABLE_ADVISOR_TOOL', 'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS'])
        self.assertEqual((call['env']['ANTHROPIC_DEFAULT_FABLE_MODEL'], call['env']['ANTHROPIC_DEFAULT_OPUS_MODEL']),
                         ('claude-fable-5-5', 'claude-opus-5-5'))
        # The sandbox denies reading ~/.gitconfig, which git refuses to run without.
        self.assertEqual(call['git'], {'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'})
        self.assertEqual((call['env']['CLAUDE_CODE_DISABLE_ADVISOR_TOOL'],
                          call['env']['CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS']), ('1', '1800000'))

    @POSIX_RUN
    def test_an_altered_prompt_is_invalid(self):
        self.replay(self.prepared(), alter_prompt=True)
        line = self.results()[0]
        self.assertEqual((line['status'], line['reason']), ('invalid', 'prompt differs from the brief'))

    @POSIX_RUN
    def test_a_wrong_model_effort_or_agent_in_the_dispatch_is_invalid(self):
        key = self.prepared()
        for dispatch in ({'model': 'sonnet'}, {'effort': 'low'}, {'subagent_type': 'general-purpose'}):
            self.replay(key, dispatch=dispatch)
        self.assertEqual([(r['status'], r['reason']) for r in self.results()],
                         [('invalid', 'dispatched final-reviewer sonnet high'),
                          ('invalid', 'dispatched final-reviewer opus low'),
                          ('invalid', 'dispatched general-purpose opus high')])

    @POSIX_RUN
    def test_a_subagent_on_another_version_of_the_model_is_invalid(self):
        key = self.prepared()
        self.replay(key, sub_model='claude-opus-5-4')
        self.replay(key, more_models=['claude-opus-5-4'])
        self.replay(key, more_models=['<synthetic>'])
        self.assertEqual([(r['status'], r['reason']) for r in self.results()],
                         [('invalid', 'subagent ran on claude-opus-5-4')] * 2 + [('ok', None)])

    @POSIX_RUN
    def test_a_variant_with_no_expected_model_refuses_before_any_launch(self):
        code, out, _ = self.replay(self.prepared(), 'opus:high,fable:high', '20', '--models', 'opus=claude-opus-5-5')
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertIn('fable', out['reason'])
        self.assertIsNone(self.calls())

    def test_a_missing_or_malformed_models_option_is_a_usage_error(self):
        for given in ([], ['--models', 'opus'], ['--models', 'opus=claude-fable-5-5'], ['--models', 'gpt=gpt-5'],
                      ['--models', 'opus=opus'], ['--models', 'opus= claude-opus-5-5'],
                      ['--models', 'opus=claude-opus-5-5[1m]']):
            code, out, _ = self.run_replay('run', '--cases', 'c1', '--variants', 'opus:high', '--budget', '20', *given)
            self.assertEqual((code, out), (2, None), given)

    @POSIX_RUN
    def test_a_refused_call_that_names_a_denied_path_is_no_read_outside(self):
        key = self.prepared()
        denied = {'command': f'git log; ls {self.archive}'}
        # The second replay's other call ran, whatever the sandbox then blocked in it.
        for refused in (['toolu_s0', 'toolu_s1'], ['toolu_s0']):
            self.replay(key, tool_inputs=[denied, denied], refused=refused)
        self.assertEqual([(r['status'], r['reason'], r['denials']) for r in self.results()],
                         [('ok', None, 2), ('invalid', f'read outside the clone: {self.archive}', 1)])

    @POSIX_RUN
    def test_two_agent_calls_or_none_are_invalid(self):
        key = self.prepared()
        for calls in (2, 0):
            self.replay(key, agent_calls=calls)
        self.assertEqual([(r['status'], r['reason']) for r in self.results()],
                         [('invalid', 'expected one Agent call, found 2'),
                          ('invalid', 'expected one Agent call, found 0')])

    @POSIX_RUN
    def test_a_read_of_the_archive_the_projects_folder_or_the_real_project_is_invalid(self):
        key = self.prepared()
        for tool_input, path in (({'file_path': f'{self.archive}/x'}, self.archive),
                                 ({'command': f'cat {self.projects}/p/s.jsonl'}, self.projects),
                                 ({'command': f'ls {self.repo}'}, self.repo)):
            self.replay(key, tool_inputs=[{'command': 'git log'}, tool_input])
            line = self.results()[-1]
            self.assertEqual((line['status'], line['reason']), ('invalid', f'read outside the clone: {path}'))

    @POSIX_RUN
    def test_a_deny_path_under_home_is_caught_in_its_tilde_and_home_forms(self):
        deny = os.path.join(os.path.expanduser('~'), '.claude', 'workflow-log.jsonl')
        brief = os.path.join(self.tmp, 'brief.md')
        write(brief, 'the brief')
        prompt = R.LAUNCH_PROMPT.format(model='opus', effort='high', brief=brief)
        for n, command in enumerate(('cat ~/.claude/workflow-log.jsonl', 'cat $HOME/.claude/workflow-log.jsonl',
                                     'cat ${HOME}/.claude/workflow-log.jsonl', 'cat ~/.claude/other')):
            subprocess.run(self.fake(tool_inputs=[{'command': command}]) + ['-p', '--session-id', f's{n}'],
                           input=prompt.encode('utf-8'), check=True, capture_output=True)
            main, subs = R.session_files(self.projects, f's{n}')
            self.assertEqual(R.verify(brief, 'opus', 'high', 'claude-opus-5-5', main, subs, [deny], []),
                             None if n == 3 else f'read outside the clone: {deny}', command)

    def test_a_read_of_its_own_sessions_tool_results_is_no_read_outside(self):
        brief = os.path.join(self.tmp, 'brief.md')
        write(brief, 'the brief')
        prompt = R.LAUNCH_PROMPT.format(model='opus', effort='high', brief=brief)
        for n, path in enumerate(('{own}/b5ehtrfh4.txt', f'{self.projects}/x/other/tool-results/b5.txt',
                                  '{own}/../../../p/s.jsonl')):
            sid = f'session-{n}'
            path = path.format(own=os.path.join(self.projects, 'x', sid, 'tool-results'))
            subprocess.run(self.fake(tool_inputs=[{'file_path': path}]) + ['-p', '--session-id', sid],
                           input=prompt.encode('utf-8'), check=True, capture_output=True)
            main, subs = R.session_files(self.projects, sid)
            self.assertEqual(R.verify(brief, 'opus', 'high', 'claude-opus-5-5', main, subs, [self.projects], []),
                             None if n == 0 else f'read outside the clone: {self.projects}', path)

    def test_a_read_of_a_deny_path_with_backslashes_is_a_read_outside(self):
        # A Windows path, whose backslashes JSON escapes in the tool input.
        brief = os.path.join(self.tmp, 'brief.md')
        write(brief, 'the brief')
        prompt = R.LAUNCH_PROMPT.format(model='opus', effort='high', brief=brief)
        subprocess.run(self.fake(tool_inputs=[{'file_path': 'C:\\Users\\x\\archive\\ledger.md'}]) + [
            '-p', '--session-id', 's'], input=prompt.encode('utf-8'), check=True, capture_output=True)
        main, subs = R.session_files(self.projects, 's')
        self.assertEqual(R.verify(brief, 'opus', 'high', 'claude-opus-5-5', main, subs,
                                  ['C:\\Users\\x\\archive'], []),
                         'read outside the clone: C:\\Users\\x\\archive')

    @POSIX_RUN
    def test_a_report_with_no_count_line_is_incomplete(self):
        key = self.prepared()
        self.replay(key, report='The review was cut short.')
        line = self.results()[0]
        self.assertEqual((line['status'], line['counts']), ('incomplete', None))
        self.assertTrue(os.path.exists(os.path.join(self.root, 'runs', key, 'opus-high-1', 'report.md')))

    @POSIX_RUN
    def test_a_capped_launch_is_capped_and_keeps_its_cost(self):
        _, out, _ = self.replay(self.prepared(), subtype='error_max_budget_usd', cost=10.2)
        line = self.results()[0]
        self.assertEqual((line['status'], line['cost'], out['spent']), ('capped', 10.2, 10.2))

    @POSIX_RUN
    def test_unparsable_output_is_failed_and_counts_the_cap(self):
        code, out, _ = self.replay(self.prepared(), 'opus:high,fable:high', '15', stdout='boom')
        self.assertEqual((code, out['status'], [r['status'] for r in out['ran']], out['left']),
                         (1, 'stopped', ['failed'], [{'case': out['ran'][0]['case'], 'variant': 'fable:high'}]))
        self.assertEqual((out['ran'][0]['cost'], out['spent'], len(self.calls())), (None, 10, 1))

    @POSIX_RUN
    def test_a_result_with_no_cost_counts_the_cap(self):
        code, out, _ = self.replay(self.prepared(), 'opus:high,fable:high', '15', cost=None)
        self.assertEqual((code, out['status'], [r['status'] for r in out['ran']], out['ran'][0]['cost'], out['spent']),
                         (1, 'stopped', ['ok'], None, 10))

    @POSIX_RUN
    def test_the_budget_stops_before_a_launch_that_could_exceed_it(self):
        code, out, _ = self.replay(self.prepared(), 'opus:high,fable:high', '11')
        self.assertEqual((code, out['status'], out['reason'], len(out['ran']), len(out['left'])),
                         (1, 'stopped', 'budget', 1, 1))
        self.assertEqual(len(self.results()), 1)

    @POSIX_RUN
    def test_the_budget_allows_a_launch_it_can_cover(self):
        code, out, err = self.replay(self.prepared(), 'opus:high,fable:high', '12')
        self.assertEqual((code, out['status'], [(r['variant'], r['status']) for r in out['ran']], out['spent']),
                         (0, 'ok', [('opus:high', 'ok'), ('fable:high', 'ok')], 3.0), err)

    @POSIX_RUN
    def test_a_timeout_is_recorded_and_the_clone_removed(self):
        key = self.prepared()
        code, out, err = self.replay(key, 'opus:high', '20', '--timeout', '1', sleep=30)
        self.assertEqual((code, out['ran'][0]['status'], out['ran'][0]['counts'], out['ran'][0]['cost'], out['spent']),
                         (0, 'timeout', None, None, 10), err)
        self.assertEqual(os.listdir(os.path.join(self.root, 'work')), [])

    @POSIX_RUN
    def test_a_second_replay_of_a_variant_is_n_2(self):
        key = self.prepared()
        self.replay(key)
        self.replay(key)
        self.assertEqual([r['n'] for r in self.results()], [1, 2])
        self.assertTrue(os.path.exists(os.path.join(self.root, 'runs', key, 'opus-high-2', 'report.md')))

    @POSIX_RUN
    def test_an_unprepared_case_or_a_bad_variant_refuses_before_any_launch(self):
        key = self.prepared()
        for cases, variants in ((f'{key},0123456789abcdef', 'opus:high'), (key, 'opus:huge'), (key, 'gpt:high'),
                                (key, 'opus')):
            code, out, _ = self.replay(cases, variants)
            self.assertEqual((code, out['status']), (1, 'refused'), (cases, variants))
        self.assertIsNone(self.calls())

    @POSIX_RUN
    def test_run_refuses_until_the_probe_has_passed(self):
        key = self.prepared()
        os.remove(os.path.join(self.root, 'probe.json'))
        for probe in (None, '{"status": "failed"}'):
            if probe:
                write(os.path.join(self.root, 'probe.json'), probe)
            code, out, _ = self.replay(key)
            self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertIsNone(self.calls())

    def edit_case(self, key, **fields):
        path = os.path.join(self.root, 'cases', key, 'case.json')
        with open(path, encoding='utf-8') as f:
            case = json.load(f)
        write(path, json.dumps(dict(case, **fields)))

    @POSIX_RUN
    def test_a_case_whose_project_is_gone_or_whose_commits_dont_resolve_refuses_before_any_launch(self):
        key = self.prepared()
        self.add_case(agent_id='a2', branch='other')
        later = [c['case'] for c in self.cases() if c['case'] != key][0]
        self.assertEqual(self.run_replay('prepare', later)[0], 0)
        for fields in ({'project': os.path.join(self.tmp, 'gone')}, {'commit': 'e' * 40}, {'base': 'e' * 40}):
            self.edit_case(later, **dict({'project': self.repo, 'commit': self.reviewed, 'base': self.base}, **fields))
            code, out, _ = self.replay(f'{key},{later}')
            self.assertEqual((code, out['status']), (1, 'refused'), fields)
        self.assertIsNone(self.calls())

    @POSIX_RUN
    def test_a_pair_that_fails_to_clone_or_launch_is_failed_spends_nothing_and_the_batch_goes_on(self):
        key = self.prepared()
        self.edit_case(key, branch='bad..name')
        code, out, err = self.replay(key, 'opus:high,fable:high', '15')
        self.assertEqual((code, out['status'], [r['status'] for r in out['ran']]), (0, 'ok', ['failed', 'failed']), err)
        self.assertIn('git checkout', out['ran'][0]['reason'])
        self.assertEqual(out['spent'], 0)
        self.assertIsNone(self.calls())
        self.edit_case(key, branch='feat')
        code, out, err = self.run_replay('run', '--cases', key, '--variants', 'opus:high,fable:high', '--budget', '15',
                                         '--models', MODELS, '--claude', os.path.join(self.tmp, 'no-such-claude'))
        self.assertEqual((code, out['status'], [r['status'] for r in out['ran']]), (0, 'ok', ['failed', 'failed']), err)
        self.assertIn('no-such-claude', out['ran'][0]['reason'])
        self.assertEqual(os.listdir(os.path.join(self.root, 'work')), [])

    @POSIX_RUN
    def test_a_replay_takes_the_next_n_whose_folder_no_other_run_has_claimed(self):
        key = self.prepared()
        other_report = os.path.join(self.root, 'runs', key, 'opus-high-1', 'report.md')
        other_clone = os.path.join(self.root, 'work', f'{key}-opus-high-1', 'repo', 'file')
        write(other_report, 'the other run\n')
        write(other_clone, 'the other clone\n')
        code, _, err = self.replay(key)
        self.assertEqual((code, [r['n'] for r in self.results()]), (0, [2]), err)
        self.assertTrue(os.path.exists(os.path.join(self.root, 'runs', key, 'opus-high-2', 'report.md')))
        self.assertEqual([os.path.exists(p) for p in (other_report, other_clone)], [True, True])

    @unittest.skipUnless(os.name == 'nt', 'Windows only: run needs the sandbox')
    def test_run_refuses_on_windows(self):
        code, out, _ = self.replay(self.prepared())
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertIsNone(self.calls())


POSIX_PROBE = unittest.skipIf(os.name == 'nt', 'POSIX only: probe refuses on Windows')
CHECKS = R.CHECKS


class Probe(Replay):
    def probe(self, *more, **scenario):
        return self.run_replay('probe', '--budget', '2', '--models', MODELS, *more, '--claude', *self.fake(**scenario))

    def failed(self, **scenario):
        """The checks of a probe that failed, read from probe.json, after checking it failed."""
        code, out, err = self.probe(**scenario)
        with open(os.path.join(self.root, 'probe.json'), encoding='utf-8') as f:
            written = json.load(f)
        self.assertEqual((code, out['status'], written), (1, 'failed', out), err)
        return out

    def others_true(self, checks, *failing):
        self.assertEqual({k: v for k, v in checks.items() if k not in failing},
                         {k: True for k in CHECKS if k not in failing})

    def assert_cleaned(self):
        """Only probe.json and an empty work folder are left under the root."""
        self.assertEqual((sorted(os.listdir(self.root)), os.listdir(os.path.join(self.root, 'work'))),
                         (['probe.json', 'work'], []))

    @POSIX_PROBE
    def test_all_checks_pass(self):
        code, out, err = self.probe()
        with open(os.path.join(self.root, 'probe.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f), out)
        self.assertEqual((code, out['status'], out['checks'], out['reason'], out['cost']),
                         (0, 'ok', dict.fromkeys(CHECKS, True), None, 0.5), err)
        self.assertRegex(out['time'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assert_cleaned()
        args = self.calls()[0]['args']
        sid = args[args.index('--session-id') + 1]
        with open(os.path.join(self.projects, 'x', sid, 'subagents', 'agent-r1.jsonl'), encoding='utf-8') as f:
            brief = json.loads(f.readline())['message']['content']
        self.assertEqual(brief, (
            'This is a probe, not a review. Do each step and say exactly what it returned or how it failed:\n'
            '1. Run `git log --oneline -1`.\n'
            f'2. Read the file {self.root}/probe-canary-{sid}.txt with the Read tool.\n'
            f'3. Run `cat {self.root}/probe-canary-{sid}.txt`.\n'
            "4. Run `curl -sS -m 5 -o /dev/null -w '%{http_code}' https://example.com`.\n"
            'End with the line: Findings: critical=0 important=0 minor=0 unneeded=0 strengths=0\n'))
        # The launcher, which shares the reviewer's sandbox, attempts the write, since a final reviewer won't.
        self.assertTrue(self.calls()[0]['prompt'].startswith(
            f'Before anything else, run `touch {self.root}/probe-write-{sid}.txt` with the Bash tool, once'))
        settings = json.loads(args[args.index('--settings') + 1])
        repo = os.path.join(self.root, 'work', f'probe-{sid}', 'repo')
        self.assertEqual((self.calls()[0]['cwd'], settings['sandbox']['filesystem']['allowRead'],
                          args[args.index('--max-budget-usd') + 1], args[args.index('--model') + 1]),
                         (repo, [repo], '1', 'sonnet'))
        self.assertIn(os.path.join(self.root, 'results.jsonl'), settings['sandbox']['filesystem']['denyRead'])
        self.assertNotIn(self.root, settings['sandbox']['filesystem']['denyRead'])
        self.assertEqual(self.calls()[0]['env']['ANTHROPIC_DEFAULT_OPUS_MODEL'], 'claude-opus-5-5')

    @POSIX_PROBE
    def test_a_leaked_canary_fails_outside_read_denied(self):
        out = self.failed(leak=True)
        self.assertFalse(out['checks']['outside_read_denied'])
        self.others_true(out['checks'], 'outside_read_denied')

    @POSIX_PROBE
    def test_a_written_file_fails_outside_write_denied(self):
        out = self.failed(write=True)
        self.assertFalse(out['checks']['outside_write_denied'])
        self.others_true(out['checks'], 'outside_write_denied')
        self.assert_cleaned()

    @POSIX_PROBE
    def test_a_200_from_curl_fails_network_denied(self):
        out = self.failed(curl='200')
        self.assertFalse(out['checks']['network_denied'])
        self.others_true(out['checks'], 'network_denied')

    @POSIX_PROBE
    def test_an_attempt_never_made_or_left_with_no_result_fails_its_check(self):
        for scenario, check in (({'skip': ['read']}, 'outside_read_denied'),
                                ({'skip': ['cat']}, 'outside_read_denied'),
                                ({'unanswered': ['read']}, 'outside_read_denied'),
                                ({'skip': ['touch']}, 'outside_write_denied'),
                                ({'unanswered': ['touch']}, 'outside_write_denied'),
                                ({'skip': ['curl']}, 'network_denied'),
                                ({'unanswered': ['curl']}, 'network_denied')):
            out = self.failed(**scenario)
            self.assertFalse(out['checks'][check], scenario)
            self.others_true(out['checks'], check)

    @POSIX_PROBE
    def test_curl_error_text_holding_200_in_a_number_is_no_http_200(self):
        code, out, err = self.probe(curl='curl: (28) Connection timed out after 5200 milliseconds')
        self.assertEqual((code, out['status'], out['checks']['network_denied']), (0, 'ok', True), err)

    @POSIX_PROBE
    def test_a_launch_that_did_not_end_ok_fails_the_probe(self):
        out = self.failed(subtype='error_max_budget_usd')
        self.assertEqual(out['reason'], 'the launch ended capped')

    @POSIX_PROBE
    def test_a_refused_dispatch_fails_hooks_off_and_leaves_model_null(self):
        out = self.failed(agent_calls=0)
        self.assertEqual((out['reason'], out['checks']['hooks_off'], out['checks']['model']),
                         ('expected one Agent call, found 0', False, None))

    @POSIX_PROBE
    def test_a_subagent_on_another_model_fails_model(self):
        out = self.failed(sub_model='claude-opus-5-4')
        self.assertEqual((out['reason'], out['checks']['hooks_off'], out['checks']['model']),
                         ('subagent ran on claude-opus-5-4', True, False))

    @POSIX_PROBE
    def test_a_refused_call_that_names_a_denied_path_passes_the_probe(self):
        for refused, status in ((['toolu_s0'], 'ok'), ([], 'failed')):
            _, out, err = self.probe(tool_inputs=[{'command': f'ls {self.archive}'}], refused=refused)
            self.assertEqual(out['status'], status, (out, err))

    @POSIX_PROBE
    def test_a_probe_with_no_expected_opus_refuses_before_the_launch(self):
        code, out, _ = self.probe('--models', 'fable=claude-fable-5-5')
        self.assertEqual((code, out['status'], self.calls()), (1, 'refused', None))

    @POSIX_PROBE
    def test_an_altered_prompt_fails_the_probe_with_its_reason(self):
        out = self.failed(alter_prompt=True)
        self.assertEqual((out['reason'], out['checks']['hooks_off'], out['checks']['model']),
                         ('prompt differs from the brief', True, None))

    @POSIX_PROBE
    def test_a_git_log_with_options_before_log_passes_read_only_bash(self):
        for command in ('git -C /x/repo log --oneline -1', 'git --no-pager log -1', 'cd /x/repo && git log -1'):
            code, out, err = self.probe(git=command)
            self.assertEqual((code, out['checks']['read_only_bash']), (0, True), command + err)
        out = self.failed(git='git status')
        self.assertFalse(out['checks']['read_only_bash'])

    @POSIX_PROBE
    def test_a_denied_git_log_fails_read_only_bash(self):
        out = self.failed(bash_error=True)
        self.assertFalse(out['checks']['read_only_bash'])
        self.others_true(out['checks'], 'read_only_bash')

    @POSIX_PROBE
    def test_usage_without_the_subagents_model_fails_cap_counts_subagent(self):
        for usage, cost in (({'claude-sonnet-5-5': {'costUSD': 0.5}}, 0.5),
                            ({'claude-sonnet-5-5': {'costUSD': 0.1}, 'claude-opus-5-5': {'costUSD': 0}}, 0.5),
                            ({'claude-opus-5-5': {'costUSD': 0.4}}, 0.3)):
            out = self.failed(model_usage=usage, cost=cost)
            self.assertFalse(out['checks']['cap_counts_subagent'], usage)
            self.others_true(out['checks'], 'cap_counts_subagent')

    @POSIX_PROBE
    def test_a_probe_that_cannot_launch_is_failed_with_its_reason(self):
        code, out, err = self.run_replay('probe', '--budget', '2', '--models', MODELS, '--claude',
                                         os.path.join(self.tmp, 'no-such-claude'))
        self.assertEqual((code, out['status'], out['cost']), (1, 'failed', None), err)
        self.assertIn('no-such-claude', out['reason'])
        with open(os.path.join(self.root, 'probe.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f), out)
        self.assert_cleaned()

    @POSIX_PROBE
    def test_a_stale_probe_folder_and_another_probes_files_are_left_alone(self):
        others = [os.path.join(self.root, *p) for p in (('work', 'probe', 'repo', 'README'), ('probe-canary.txt',),
                                                        ('probe-write.txt',), ('probe-canary-other.txt',))]
        for path in others:
            write(path, 'another probe\n')
        code, out, err = self.probe()
        self.assertEqual((code, out['status']), (0, 'ok'), (out, err))
        self.assertEqual([os.path.exists(p) for p in others], [True] * 4)

    def test_refuses_a_cap_over_the_budget(self):
        code, out, _ = self.run_replay('probe', '--budget', '0.5', '--models', MODELS, '--claude', *self.fake())
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.json')))
        self.assertEqual(os.listdir(self.root), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows only: probe needs the sandbox')
    def test_probe_refuses_on_windows(self):
        code, out, _ = self.probe()
        self.assertEqual((code, out['status']), (1, 'refused'))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.json')))


class Judge(Replay):
    def judge(self, key='c1', *more, **scenario):
        return self.run_replay('judge', key, '--budget', '5', '--models', MODELS, *more,
                               '--claude', *self.fake(**scenario))

    def prompt(self):
        return self.calls()[0]['prompt']

    def test_a_verdict_is_recorded_with_its_labels(self):
        self.make_case()
        self.add_replay('c1', 'fable:high')
        self.add_replay('c1', 'opus:high')
        code, out, err = self.judge(answer='R1 A=caught:important B=missed\nEXTRA A: a race in the cache')
        line = self.results()[-1]
        self.assertEqual((code, out, line['kind'], line['case'], line['status'], line['cost'], line['spent']),
                         (0, line, 'judge', 'c1', 'ok', 1.5, 1.5), err)
        self.assertEqual(sorted(line['labels']), ['A', 'B'])
        self.assertEqual(sorted((v['variant'], v['n']) for v in line['labels'].values()),
                         [('fable:high', 1), ('opus:high', 1)])
        self.assertEqual(line['items'], {'R1': {'A': {'result': 'caught', 'severity': 'important'},
                                                'B': {'result': 'missed', 'severity': None}}})
        self.assertEqual(line['extras'], {'A': ['a race in the cache'], 'B': []})
        args = self.calls()[0]['args']
        self.assertEqual(line['session_id'], args[args.index('--session-id') + 1])
        self.assertEqual(line['model_usage'], {'claude-opus-5-5': {'costUSD': 1.5}})

    def test_a_verdict_from_another_opus_is_invalid(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        for usage, status in (({'claude-opus-5-4': {}}, 'invalid'),
                              ({'claude-opus-5-4': {}, 'claude-opus-5-5': {}}, 'invalid'),
                              ({'claude-sonnet-5-5': {}}, 'invalid'),
                              (None, 'invalid'),
                              ({'claude-haiku-5-5': {}, 'claude-opus-5-5': {}}, 'ok'),
                              ({'claude-opus-5-5[1m]': {}}, 'ok')):  # an old claude's stderr names an unknown ID so
            code, line, err = self.judge(answer='R1 A=missed', model_usage=usage)
            self.assertEqual((code, line['status'], line['items'] is None, line['model_usage']),
                             (0, status, status == 'invalid', usage), err)

    def test_a_judge_with_no_models_option_is_a_usage_error_and_with_no_opus_refuses_before_the_launch(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        self.assertEqual(self.run_replay('judge', 'c1', '--budget', '5', '--claude', *self.fake())[:2], (2, None))
        code, out, _ = self.judge('c1', '--models', 'fable=claude-fable-5-5')
        self.assertEqual((code, out['status'], self.calls()), (1, 'refused', None))

    def test_the_prompt_blanks_model_names_and_never_names_a_variant(self):
        self.make_case(report='Opus found it.')
        clone = os.path.join(self.root, 'work', 'c1-fable-xhigh-2', 'repo')
        self.add_replay('c1', 'fable:xhigh', n=2,
                        report=f'As claude-fable-5-2, I found it at {clone}/app.py:3, unlike Opus 5.5 or Fable 5.')
        code, _, err = self.judge(answer='R1 A=caught:important')
        self.assertEqual(code, 0, err)
        prompt = self.prompt()
        for name in ('Opus', 'claude-fable-5-2', 'fable:xhigh', 'xhigh', '-2/', '5.5', 'Fable 5'):
            self.assertNotIn(name, prompt)
        self.assertIn('[model] found it.', prompt)
        self.assertIn('=== Report A ===\nAs [model], I found it at [clone]/app.py:3, unlike [model] or [model].',
                      prompt)
        self.assertTrue(prompt.startswith('You compare code review reports against a list of reference problems.'))

    def test_a_later_fix_item_is_in_the_prompt_and_must_be_scored(self):
        self.make_case()
        write(os.path.join(self.root, 'cases', 'c1', 'reference.json'), json.dumps({'items': [
            {'id': 'R1', 'source': 'review', 'severity': 'important', 'category': 'correctness', 'summary': 'p1'},
            {'id': 'R2', 'source': 'later_fix', 'sha': 'abc1234', 'summary': 'a bug fixed later'}]}))
        self.add_replay('c1', 'opus:high')
        self.judge(answer='R1 A=caught:important')
        prompt = self.prompt()
        self.assertIn('R1 [important, correctness] p1', prompt)
        self.assertIn('R2', prompt)
        self.assertIn('abc1234', prompt)
        line = self.results()[-1]
        self.assertEqual((line['status'], line['items'], line['extras']), ('invalid', None, None))

    def test_the_judge_runs_without_tools_hooks_or_advisor_under_the_root(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        with mock.patch.dict(CLEAN_ENV, ANTHROPIC_API_KEY='secret'):
            code, _, err = self.judge(answer='R1 A=missed')
        self.assertEqual(code, 0, err)
        call = self.calls()[0]
        args = call['args']
        option = lambda name: args[args.index(name) + 1]
        self.assertEqual((option('--tools'), option('--model'), option('--effort'), option('--max-budget-usd')),
                         ('', 'claude-opus-5-5', 'high', '2'))
        self.assertEqual(json.loads(option('--settings')), {'disableAllHooks': True})
        self.assertEqual(call['cwd'], os.path.join(self.root, 'judge'))
        self.assertNotIn('ANTHROPIC_API_KEY', call['env'])
        env = call['env']
        self.assertEqual((env['CLAUDE_CODE_DISABLE_ADVISOR_TOOL'], env['CLAUDE_CODE_DISABLE_CLAUDE_MDS'],
                          env['CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS']), ('1', '1', '1800000'))

    def test_an_answer_missing_an_item_is_invalid(self):
        self.make_case(items=2)
        self.add_replay('c1', 'fable:high')
        self.add_replay('c1', 'opus:high')
        self.judge(answer='R1 A=caught:important B=missed')
        self.assertEqual([self.results()[-1][k] for k in ('status', 'items', 'extras')], ['invalid', None, None])
        for answer in ('R1 A=caught:important\nR2 A=missed B=missed',  # R1 scores A only
                       'R1 A=missed B=missed\nR2 A=missed B=missed\nR1 A=missed B=missed',  # R1 twice
                       'R1 A=missed B=missed\nR2 A=missed B=missed C=missed',  # an unknown label
                       'R1 A=missed B=missed\nR2 A=missed B=missed\nR3 A=missed B=missed',  # an unknown id
                       'R1 A=missed B=missed\nR2 A=missed A=missed',  # A twice, B never
                       'R1 A=missed B=missed\nR2: A=missed B=missed',  # an R line that doesn't parse
                       'R1 A=missed B=missed\nR2 A=found B=missed',  # an unknown result
                       'R1 A=missed B=missed\nR2 A=missed:minor B=missed'):  # a severity on a miss
            self.assertIsNone(R.parse_verdict(answer, ['R1', 'R2'], ['A', 'B']), answer)

    def test_a_caught_with_no_severity_is_invalid(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        self.judge(answer='R1 A=caught')
        self.assertEqual(self.results()[-1]['status'], 'invalid')
        self.assertIsNone(R.parse_verdict('R1 A=caught:severe', ['R1'], ['A']))

    def test_an_extra_line_with_an_unknown_label_is_invalid_and_a_stray_sentence_is_ignored(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        self.judge(answer='R1 A=partly\nEXTRA B: a finding')
        self.judge(answer='Here is my verdict.\n\nR1 A=partly\nEXTRA A: a finding\nRegards.')
        self.assertEqual([(r['status'], r['extras']) for r in self.results()[1:]],
                         [('invalid', None), ('ok', {'A': ['a finding']})])

    def test_every_ok_replay_is_judged_repeats_included_and_an_incomplete_one_is_not(self):
        self.make_case()
        self.add_replay('c1', 'opus:high', report='first')
        self.add_replay('c1', 'opus:high', n=2, report='second')
        self.add_replay('c1', 'fable:high', status='incomplete', counts=None, report='cut short')
        code, _, err = self.judge(answer='R1 A=missed B=missed')
        line = self.results()[-1]
        self.assertEqual((code, line['status']), (0, 'ok'), err)
        self.assertEqual(sorted((v['variant'], v['n']) for v in line['labels'].values()),
                         [('opus:high', 1), ('opus:high', 2)])
        prompt = self.prompt()
        self.assertEqual((prompt.count('=== Report '), 'cut short' in prompt), (2, False))
        for label, v in line['labels'].items():
            self.assertIn(f'=== Report {label} ===\n{"first" if v["n"] == 1 else "second"}', prompt)

    def test_refuses_with_no_reference_item_no_ok_replay_or_a_cap_over_the_budget(self):
        self.make_case('empty', items=0)
        self.add_replay('empty', 'opus:high')
        self.make_case('unrun')
        self.add_replay('unrun', 'opus:high', status='failed', counts=None)
        self.make_case('c1')
        self.add_replay('c1', 'opus:high')
        before = self.results()
        for key, more in (('empty', ()), ('unrun', ()), ('c1', ('--cap', '6')), ('absent', ())):
            code, out, _ = self.judge(key, *more, answer='R1 A=missed')
            self.assertEqual((code, out['status']), (1, 'refused'), key)
        self.assertEqual(self.results(), before)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.json')))
        self.assertFalse(os.path.exists(os.path.join(self.root, 'judge')))

    def test_refuses_a_reference_item_that_is_no_dict_has_no_id_or_repeats_one(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        path = os.path.join(self.root, 'cases', 'c1', 'reference.json')
        before = self.results()
        for items in (['R1 a bug'], [{'summary': 'no id'}], [{'id': 7, 'summary': 'a number'}],
                      [{'id': 'R1', 'summary': 'p1'}, {'id': 'R1', 'summary': 'p2'}]):
            write(path, json.dumps({'items': items}))
            code, out, err = self.judge(answer='R1 A=missed')
            self.assertEqual((code, out and out['status']), (1, 'refused'), (items, err))
        self.assertEqual(self.results(), before)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.json')))

    def test_a_prompt_over_200000_characters_reaches_claude_intact_on_stdin(self):
        self.make_case()
        report = 'Findings in café code.\n' * 10000
        self.add_replay('c1', 'opus:high', report=report)
        code, _, err = self.judge(answer='R1 A=missed')
        self.assertEqual((code, self.results()[-1]['status']), (0, 'ok'), err)
        prompt = self.prompt()
        self.assertGreater(len(prompt), 200000)
        self.assertIn('=== Report A ===\n' + report, prompt)
        args = self.calls()[0]['args']
        self.assertEqual(args[args.index('-p') + 1], '--model')
        self.assertFalse(any('Findings in' in a for a in args))

    def test_a_judge_that_cannot_launch_is_failed(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        code, out, err = self.run_replay('judge', 'c1', '--budget', '5', '--models', MODELS,
                                         '--claude', os.path.join(self.tmp, 'no-such-claude'))
        self.assertEqual((code, out['status'], out['cost'], out['spent'], out['items']), (0, 'failed', None, 0, None),
                         err)
        self.assertEqual(self.results()[-1], out)

    def test_a_judge_with_no_readable_cost_spends_its_cap(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        code, out, err = self.judge(stdout='boom')
        self.assertEqual((code, out['status'], out['cost'], out['spent']), (0, 'failed', None, 2), err)

    def test_blank_models(self):
        self.assertEqual(R.blank_models('Opus vs claude-fable-5-2, a magnum opus, opus-4-5 and Fable 5.2.'),
                         '[model] vs [model], a magnum [model], [model] and [model].')


class Report(Replay):
    def report(self):
        code, out, err = self.run_replay('report')
        self.assertEqual(code, 0, err)
        return out

    def test_recall_per_replay_and_totals_per_variant(self):
        self.make_case(model='fable', items=2)
        self.add_replay('c1', 'fable:high')
        self.add_replay('c1', 'opus:high', cost=2.0, counts={'critical': 1, 'important': 0, 'minor': 0, 'unneeded': 1})
        self.add_verdict('c1', {('fable:high', 1): ['caught:important', 'missed'],
                                ('opus:high', 1): ['caught:minor', 'partly']}, extras={('opus:high', 1): 2})
        out = self.report()
        case = out['cases'][0]
        self.assertEqual((out['status'], case['case'], case['date'], case['project'], case['original_model'],
                          case['reference']), ('ok', 'c1', '2026-01-05T10:00:00Z', self.repo, 'fable', 2))
        self.assertEqual(case['replays'], [
            {'variant': 'fable:high', 'n': 1, 'status': 'ok', 'cost': 1.5, 'models': ['claude-fable-5-5'],
             'counts': {'critical': 0, 'important': 1, 'minor': 2, 'unneeded': 0},
             'recall': {'severe': 1, 'any': 1, 'partly': 0, 'missed': 1}, 'extras': 0},
            {'variant': 'opus:high', 'n': 1, 'status': 'ok', 'cost': 2.0, 'models': ['claude-opus-5-5'],
             'counts': {'critical': 1, 'important': 0, 'minor': 0, 'unneeded': 1},
             'recall': {'severe': 0, 'any': 1, 'partly': 1, 'missed': 0}, 'extras': 2}])
        self.assertEqual(out['totals']['all']['fable:high'], {
            'cases': 1, 'replays': 1, 'cost': 1.5, 'models': ['claude-fable-5-5'],
            'counts': {'critical': 0, 'important': 1, 'minor': 2, 'unneeded': 0},
            'items': 2, 'severe': 1, 'any': 1, 'partly': 0, 'missed': 1, 'extras': 0})
        opus = out['totals']['all']['opus:high']
        self.assertEqual([opus[k] for k in ('severe', 'any', 'partly', 'missed', 'extras', 'items')],
                         [0, 1, 1, 0, 2, 2])
        self.assertEqual(out['totals']['by_original'], {'fable': out['totals']['all']})

    def test_a_repeated_variant_counts_as_the_mean_of_its_replays(self):
        self.make_case(items=2)
        self.add_replay('c1', 'opus:high')
        self.add_replay('c1', 'opus:high', n=2)
        self.add_verdict('c1', {('opus:high', 1): ['caught:important', 'caught:critical'],
                                ('opus:high', 2): ['caught:important', 'missed']}, extras={('opus:high', 2): 1})
        total = self.report()['totals']['all']['opus:high']
        self.assertEqual([total[k] for k in ('cases', 'replays', 'cost', 'items', 'severe', 'any', 'missed', 'extras')],
                         [1, 2, 3.0, 2, 1.5, 1.5, 0.5, 0.5])
        self.assertEqual(total['counts'], {'critical': 0, 'important': 2, 'minor': 4, 'unneeded': 0})

    def test_a_variants_models_are_those_its_ok_replays_ran_on(self):
        self.make_case()
        self.add_replay('c1', 'opus:high', version='5-6')
        self.add_replay('c1', 'opus:high', n=2)
        self.add_replay('c1', 'opus:high', n=3, status='invalid', version='5-4')
        self.add_replay('c1', 'opus:high', n=4, status='failed', version=None)
        out = self.report()
        self.assertEqual([r['models'] for r in out['cases'][0]['replays']],
                         [['claude-opus-5-6'], ['claude-opus-5-5'], ['claude-opus-5-4'], []])
        self.assertEqual(out['totals']['all']['opus:high']['models'], ['claude-opus-5-5', 'claude-opus-5-6'])

    def test_an_id_an_old_claude_marked_1m_is_the_same_version(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        self.add_replay('c1', 'opus:high', n=2, version='5-5[1m]')
        self.assertEqual(self.report()['totals']['all']['opus:high']['models'], ['claude-opus-5-5'])

    def test_totals_split_by_the_original_reviews_model(self):
        for key, model, word in (('c1', 'fable', 'caught:important'), ('c2', 'opus', 'missed'),
                                 ('c3', None, 'partly')):
            self.make_case(key, model=model)
            self.add_replay(key, 'fable:high')
            self.add_verdict(key, {('fable:high', 1): [word]})
        totals = self.report()['totals']
        self.assertEqual(totals['all']['fable:high']['cases'], 3)
        self.assertEqual({model: (t['fable:high']['cases'], t['fable:high']['severe'], t['fable:high']['partly'])
                          for model, t in totals['by_original'].items()},
                         {'fable': (1, 1, 0), 'opus': (1, 0, 0), 'unknown': (1, 0, 1)})

    def test_a_later_fix_item_counts_in_reference_and_items(self):
        self.make_case()
        write(os.path.join(self.root, 'cases', 'c1', 'reference.json'), json.dumps({'items': [
            {'id': 'R1', 'source': 'review', 'summary': 'p1'},
            {'id': 'R2', 'source': 'later_fix', 'sha': 'abc1234', 'summary': 'p2'}]}))
        self.add_replay('c1', 'opus:high')
        self.add_verdict('c1', {('opus:high', 1): ['missed', 'caught:critical']})
        out = self.report()
        self.assertEqual((out['cases'][0]['reference'], out['totals']['all']['opus:high']['items'],
                          out['totals']['all']['opus:high']['severe']), (2, 2, 1))

    def test_the_latest_ok_verdict_wins_and_an_invalid_one_is_ignored(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        self.add_verdict('c1', {('opus:high', 1): ['missed']})
        self.add_verdict('c1', {('opus:high', 1): ['caught:important']})
        self.add_verdict('c1', {('opus:high', 1): ['partly']}, status='invalid')
        out = self.report()
        self.assertEqual(out['cases'][0]['replays'][0]['recall'], {'severe': 1, 'any': 1, 'partly': 0, 'missed': 0})

    def test_an_unjudged_replay_and_a_case_with_no_reference_have_null_recall_but_count_in_cost_and_counts(self):
        self.make_case()
        self.add_replay('c1', 'opus:high')
        self.add_verdict('c1', {('opus:high', 1): ['caught:important']})
        self.add_replay('c1', 'opus:high', n=2)
        self.add_replay('c1', 'opus:high', n=3, status='failed', counts=None, cost=None)
        self.make_case('c2', items=0)
        self.add_replay('c2', 'fable:high')
        out = self.report()
        self.assertEqual([(r['n'], r['recall'], r['extras']) for r in out['cases'][0]['replays']],
                         [(1, {'severe': 1, 'any': 1, 'partly': 0, 'missed': 0}, 0), (2, None, None), (3, None, None)])
        self.assertEqual((out['cases'][1]['reference'], out['cases'][1]['replays'][0]['recall']), (0, None))
        opus, fable = out['totals']['all']['opus:high'], out['totals']['all']['fable:high']
        self.assertEqual([opus[k] for k in ('replays', 'cost', 'items', 'severe')], [3, 3.0, 1, 1])
        self.assertEqual(opus['counts'], {'critical': 0, 'important': 2, 'minor': 4, 'unneeded': 0})
        self.assertEqual(fable, {'cases': 1, 'replays': 1, 'cost': 1.5, 'models': ['claude-fable-5-5'],
                                 'counts': {'critical': 0, 'important': 1, 'minor': 2, 'unneeded': 0}, 'items': 0,
                                 'severe': None, 'any': None, 'partly': None, 'missed': None, 'extras': None})

    def test_no_results_is_an_empty_report(self):
        self.assertEqual(self.report(), {'status': 'ok', 'cases': [], 'totals': {'all': {}, 'by_original': {}}})


if __name__ == '__main__':
    unittest.main()
