"""Tests for the skills check script. They run the real script against a temp folder standing in for the home.

Run with: /usr/bin/python3 -I tests/test_skills_check.py
"""
import datetime
import importlib.util
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
# The script sits in ../scripts in the repo and in .. once installed to ~/.claude/scripts/tests.
SCRIPTS_DIR = os.path.join(HERE, '..', 'scripts') if os.path.isdir(os.path.join(HERE, '..', 'scripts')) else os.path.join(HERE, '..')
SCRIPT = os.path.join(SCRIPTS_DIR, 'skills_check.py')
PYTHON = sys.executable
TIME = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
FORMAT = '%Y-%m-%dT%H:%M:%SZ'


# Copied from tests/test_report.py, since tests can't import each other: keep them the same.
def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# A linked folder as the scripts make one: a junction on Windows, which needs no Developer Mode.
make_link = load(os.path.join(SCRIPTS_DIR, 'wave.py')).make_link


def can_symlink():
    """Whether this account can make a symlink: on Windows only in Developer Mode or elevated."""
    folder = tempfile.mkdtemp(prefix='skills-check-test-probe-')
    try:
        os.symlink(folder, os.path.join(folder, 'link'))
        return True
    except OSError:
        return False
    finally:
        shutil.rmtree(folder, ignore_errors=True)


SYMLINKS = can_symlink()
# A file with no permissions stays readable to root, so a copy that must fail needs another user.
UNREADABLE = os.name != 'nt' and os.geteuid() != 0

# Copied from tests/test_failing_check.py, since tests can't import each other: keep them the same.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'XDG_STATE_HOME'}


def ago(**delta):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**delta)).strftime(FORMAT)


class SkillsFixture(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='skills check-'))
        self.home = os.path.join(self.root, '.claude')
        self.lock = os.path.join(self.root, '.agents', '.skill-lock.json')
        self.skills = os.path.join(self.root, '.agents', 'skills')
        self.last = os.path.join(self.home, 'skills-check-last.json')
        self.searches = os.path.join(self.home, 'skills-check-searches.jsonl')
        self.backups = os.path.join(self.home, 'skills-check-backups')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run_script(self, *args, stdin=None, **env):
        env = dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root, **env)
        p = subprocess.run([PYTHON, '-I', SCRIPT, *args], cwd=self.root, capture_output=True,
                           input=None if stdin is None else stdin.encode('utf-8'), env=env, timeout=60)
        return p.returncode, p.stdout.decode('utf-8'), p.stderr.decode('utf-8')

    def command(self, name, *args, stdin=None):
        return self.run_script(name, *args, '--home', self.home, '--lock', self.lock, '--skills', self.skills,
                               stdin=stdin)

    def ok(self, name, *args, stdin=None):
        rc, stdout, stderr = self.command(name, *args, stdin=stdin)
        self.assertEqual(rc, 0, stdout + stderr)
        return json.loads(stdout)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def read(self, path):
        with open(path, encoding='utf-8') as f:
            return f.read()


class SkillsCheck(SkillsFixture):
    def lines(self):
        return [json.loads(line) for line in self.read(self.searches).splitlines()]

    # due

    def test_due_with_no_result_file(self):
        self.assertEqual(self.ok('due'), {'status': 'ok', 'due': True, 'last': None})

    def test_due_reads_the_result_time(self):
        old = ago(days=31)
        self.write(self.last, json.dumps({'time': old, 'skills': []}))
        self.assertEqual(self.ok('due'), {'status': 'ok', 'due': True, 'last': old})
        recent = ago(days=1)
        self.write(self.last, json.dumps({'time': recent, 'skills': []}))
        self.assertEqual(self.ok('due'), {'status': 'ok', 'due': False, 'last': recent})

    def test_a_result_file_with_no_time_is_due(self):
        for label, text in (('a bare date', json.dumps({'time': '2026-12-01'})), ('garbage', 'garbage'),
                            ('a list', '[]')):
            with self.subTest(label):
                self.write(self.last, text)
                out = self.ok('due')
                self.assertEqual((out['due'], out['last']), (True, None))

    # stamp

    def test_stamp_writes_the_result_with_its_time(self):
        entry = {'name': 'grill-me', 'kind': 'lock'}
        out = self.ok('stamp', stdin=json.dumps({'skills': [entry]}))
        self.assertRegex(out['time'], TIME)
        self.assertEqual(out, {'status': 'ok', 'time': out['time']})
        self.assertEqual(json.loads(self.read(self.last)), {'time': out['time'], 'skills': [entry]})
        self.assertEqual(os.listdir(self.home), ['skills-check-last.json'])
        self.assertFalse(self.ok('due')['due'])

    def test_stamp_refuses_a_bad_result(self):
        for label, text in (('invalid JSON', '{not json'), ('a list', '[]')):
            with self.subTest(label):
                rc, stdout, stderr = self.command('stamp', stdin=text)
                self.assertEqual((rc, stdout), (2, ''), stderr)
                self.assertFalse(os.path.exists(self.last))

    # search-record

    def test_search_record_appends_a_search(self):
        search = {'topic': 'seo', 'why': 'kit_design',
                  'matches': [{'skill': 's', 'source': 'o/r', 'installs': 12, 'what': 'w',
                               'overlaps': [{'skill': 'kit:seo', 'reason': 'r'}], 'decision': None}]}
        out = self.ok('search-record', stdin=json.dumps(search))
        self.assertRegex(out['time'], TIME)
        self.assertEqual(out, {'status': 'ok', 'time': out['time']})
        self.assertEqual(self.lines(), [dict(search, time=out['time'])])

    def test_two_searches_in_one_second_get_distinct_times(self):
        first = self.ok('search-record', stdin=json.dumps({'topic': 'a'}))['time']
        second = self.ok('search-record', stdin=json.dumps({'topic': 'b'}))['time']
        self.assertNotEqual(first, second)
        self.assertGreater(second, first)

    def test_a_search_takes_the_next_second_no_search_holds(self):
        start = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        # an hour of held seconds, so a slow machine still reads its clock inside them
        held = [(start + datetime.timedelta(seconds=n)).strftime(FORMAT) for n in range(3600)]
        self.write(self.searches, ''.join(json.dumps({'topic': 't', 'time': t}) + '\n' for t in held))
        out = self.ok('search-record', stdin=json.dumps({'topic': 'u'}))
        self.assertEqual(out['time'], (start + datetime.timedelta(seconds=3600)).strftime(FORMAT))

    def test_parallel_searches_get_distinct_times(self):
        env = dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root)
        args = ['search-record', '--home', self.home, '--lock', self.lock, '--skills', self.skills]
        calls = [subprocess.Popen([PYTHON, '-I', SCRIPT, *args], cwd=self.root, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for _ in range(20)]
        for n, p in enumerate(calls):
            p.stdin.write(json.dumps({'topic': 't%d' % n}).encode('utf-8'))
            p.stdin.close()
        for p in calls:
            p.wait(timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr.read().decode('utf-8'))
            p.stdout.close()
            p.stderr.close()
        times = [line['time'] for line in self.lines()]
        self.assertEqual(len(times), 20)
        self.assertEqual(len(set(times)), 20, times)

    def test_search_record_appends_a_decision(self):
        earlier = self.ok('search-record', stdin=json.dumps({'topic': 'seo', 'matches': []}))['time']
        before = self.read(self.searches)
        decision = {'search': earlier, 'skill': 's', 'decision': 'adopted'}
        out = self.ok('search-record', stdin=json.dumps(decision))
        text = self.read(self.searches)
        self.assertTrue(text.startswith(before))
        self.assertEqual(self.lines()[1:], [dict(decision, time=out['time'])])

    def test_search_record_refuses_bad_lines(self):
        for label, text in (('invalid JSON', '{not json'), ('a list', '[]')):
            with self.subTest(label):
                rc, stdout, stderr = self.command('search-record', stdin=text)
                self.assertEqual((rc, stdout), (2, ''), stderr)
                self.assertFalse(os.path.exists(self.searches))

    # backup and restore

    def make_skills(self):
        self.entries = {
            'x': {'source': 'o/a', 'skillPath': 'skills/x/SKILL.md', 'skillFolderHash': '1'},
            'y': {'source': 'o/a', 'skillPath': 'skills/y/SKILL.md', 'skillFolderHash': '2'},
            'z': {'source': 'o/b', 'skillPath': 'skills/z/SKILL.md', 'skillFolderHash': '3'},
        }
        self.write(self.lock, json.dumps({'version': 3, 'skills': self.entries}))
        for name in self.entries:
            self.write(os.path.join(self.skills, name, 'SKILL.md'), 'skill %s\n' % name)

    def backups_made(self):
        return os.listdir(self.backups) if os.path.isdir(self.backups) else []

    def test_backup_copies_a_sources_skills_and_lock_entries(self):
        self.make_skills()
        out = self.ok('backup', 'o/a')
        folder = out['folder']
        self.assertEqual(out, {'status': 'ok', 'folder': folder, 'skills': ['x', 'y']})
        self.assertEqual(os.path.dirname(folder), self.backups)
        self.assertNotIn(':', os.path.basename(folder))
        self.assertEqual(sorted(os.listdir(folder)), ['lock.json', 'x', 'y'])
        self.assertEqual(self.read(os.path.join(folder, 'x', 'SKILL.md')), 'skill x\n')
        self.assertEqual(json.loads(self.read(os.path.join(folder, 'lock.json'))),
                         {'x': self.entries['x'], 'y': self.entries['y']})

    def test_backup_refuses_an_unknown_source_or_a_missing_folder(self):
        self.make_skills()
        rc, stdout, stderr = self.command('backup', 'o/none')
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        shutil.rmtree(os.path.join(self.skills, 'z'))
        rc, stdout, stderr = self.command('backup', 'o/b')
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(self.backups_made(), [])

    @unittest.skipUnless(UNREADABLE, 'POSIX only, not as root: a file the copy cannot read')
    def test_a_backup_that_cannot_copy_refuses_and_leaves_no_folder(self):
        self.make_skills()
        secret = os.path.join(self.skills, 'y', 'secret.md')
        self.write(secret, 'secret\n')
        os.chmod(secret, 0)
        try:
            rc, stdout, stderr = self.command('backup', 'o/a')
        finally:
            os.chmod(secret, 0o644)
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertEqual(self.backups_made(), [])

    @unittest.skipUnless(UNREADABLE, 'POSIX only, not as root: a file the copy cannot read')
    def test_a_restore_that_cannot_copy_refuses_and_changes_nothing(self):
        self.make_skills()
        folder = self.ok('backup', 'o/a')['folder']
        self.write(os.path.join(self.skills, 'x', 'SKILL.md'), 'changed\n')
        lock = json.loads(self.read(self.lock))
        lock['skills']['x']['skillFolderHash'] = 'changed x'
        self.write(self.lock, json.dumps(lock))
        lock_before = self.read(self.lock)
        secret = os.path.join(folder, 'y', 'secret.md')
        self.write(secret, 'secret\n')
        os.chmod(secret, 0)
        try:
            rc, stdout, stderr = self.command('restore', folder)
        finally:
            os.chmod(secret, 0o644)
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertEqual(sorted(os.listdir(self.skills)), ['x', 'y', 'z'])
        self.assertEqual(self.read(os.path.join(self.skills, 'x', 'SKILL.md')), 'changed\n')
        self.assertEqual(self.read(os.path.join(self.skills, 'y', 'SKILL.md')), 'skill y\n')
        self.assertEqual(self.read(self.lock), lock_before)

    def test_restore_puts_folders_and_lock_entries_back(self):
        self.make_skills()
        folder = self.ok('backup', 'o/a')['folder']
        self.write(os.path.join(self.skills, 'x', 'SKILL.md'), 'changed\n')
        self.write(os.path.join(self.skills, 'x', 'extra.md'), 'new\n')
        lock = json.loads(self.read(self.lock))
        lock['skills']['x']['skillFolderHash'] = 'changed x'
        lock['skills']['y']['skillFolderHash'] = 'changed y'
        self.write(self.lock, json.dumps(lock))
        out = self.ok('restore', folder, 'x')
        self.assertEqual(out['status'], 'ok')
        self.assertEqual(os.listdir(os.path.join(self.skills, 'x')), ['SKILL.md'])
        self.assertEqual(self.read(os.path.join(self.skills, 'x', 'SKILL.md')), 'skill x\n')
        after = json.loads(self.read(self.lock))
        self.assertEqual(after['skills']['x'], self.entries['x'])
        self.assertEqual(after['skills']['y']['skillFolderHash'], 'changed y')
        self.assertEqual(after['skills']['z'], self.entries['z'])
        self.assertEqual(after['version'], 3)
        self.ok('restore', folder)
        after = json.loads(self.read(self.lock))
        self.assertEqual(after['skills'], self.entries)

    def test_restore_refuses_a_skill_the_backup_lacks(self):
        self.make_skills()
        folder = self.ok('backup', 'o/a')['folder']
        self.write(os.path.join(self.skills, 'x', 'SKILL.md'), 'changed\n')
        lock_before = self.read(self.lock)
        rc, stdout, stderr = self.command('restore', folder, 'x', 'ghost')
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertEqual(self.read(os.path.join(self.skills, 'x', 'SKILL.md')), 'changed\n')
        self.assertEqual(self.read(self.lock), lock_before)
        empty = os.path.join(self.root, 'not a backup')
        os.makedirs(empty)
        rc, stdout, stderr = self.command('restore', empty)
        self.assertEqual(rc, 1, stdout + stderr)

    @unittest.skipUnless(SYMLINKS, 'Symlinks only: a skill folder that is a link')
    def test_restore_replaces_a_linked_folder_without_following_it(self):
        self.make_skills()
        folder = self.ok('backup', 'o/a')['folder']
        outside = os.path.join(self.root, 'outside')
        self.write(os.path.join(outside, 'SKILL.md'), 'outside\n')
        shutil.rmtree(os.path.join(self.skills, 'x'))
        os.symlink(outside, os.path.join(self.skills, 'x'))
        self.ok('restore', folder, 'x')
        target = os.path.join(self.skills, 'x')
        self.assertFalse(os.path.islink(target))
        self.assertEqual(self.read(os.path.join(target, 'SKILL.md')), 'skill x\n')
        self.assertEqual(os.listdir(outside), ['SKILL.md'])
        self.assertEqual(self.read(os.path.join(outside, 'SKILL.md')), 'outside\n')

    def changed_since_backup(self):
        """Back up o/a, then change x's folder and lock entry; returns the backup folder and the lock's text."""
        self.make_skills()
        folder = self.ok('backup', 'o/a')['folder']
        self.write(os.path.join(self.skills, 'x', 'SKILL.md'), 'changed x\n')
        self.write(os.path.join(self.skills, 'y', 'SKILL.md'), 'changed y\n')
        lock = json.loads(self.read(self.lock))
        lock['skills']['x']['skillFolderHash'] = 'changed x'
        self.write(self.lock, json.dumps(lock))
        return folder, self.read(self.lock)

    def assert_restore_changed_nothing(self, rc, stdout, stderr, lock_before):
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertEqual(sorted(os.listdir(self.skills)), ['x', 'y', 'z'])
        for name in ('x', 'y'):
            self.assertEqual(os.listdir(os.path.join(self.skills, name)), ['SKILL.md'])
            self.assertEqual(self.read(os.path.join(self.skills, name, 'SKILL.md')), 'changed %s\n' % name)
        self.assertEqual(self.read(self.lock), lock_before)
        self.assertFalse(os.path.lexists(self.lock + '.lock'))

    @unittest.skipUnless(UNREADABLE, 'POSIX only, not as root: a folder the lock write cannot write to')
    def test_a_restore_that_cannot_write_beside_the_lock_changes_nothing(self):
        folder, lock_before = self.changed_since_backup()
        agents = os.path.dirname(self.lock)
        os.chmod(agents, 0o555)
        try:
            result = self.command('restore', folder)
        finally:
            os.chmod(agents, 0o755)
        self.assert_restore_changed_nothing(*result, lock_before)

    @unittest.skipUnless(UNREADABLE and SYMLINKS, 'POSIX only, not as root: a linked lock in a folder it cannot write')
    def test_a_restore_whose_lock_write_fails_after_the_swaps_changes_nothing(self):
        folder, lock_before = self.changed_since_backup()
        real = os.path.join(self.root, 'held', 'lock.json')
        self.write(real, lock_before)
        os.unlink(self.lock)
        os.symlink(real, self.lock)
        os.chmod(os.path.dirname(real), 0o555)
        try:
            result = self.command('restore', folder)
        finally:
            os.chmod(os.path.dirname(real), 0o755)
        self.assert_restore_changed_nothing(*result, lock_before)
        self.assertTrue(os.path.islink(self.lock))

    @unittest.skipUnless(UNREADABLE, 'POSIX only, not as root: a folder that cannot be moved')
    def test_a_restore_whose_second_swap_fails_changes_nothing(self):
        folder, lock_before = self.changed_since_backup()
        held = os.path.join(self.skills, 'y')
        os.chmod(held, 0o555)  # a folder that can't be written can't be moved to another folder
        try:
            result = self.command('restore', folder)
        finally:
            os.chmod(held, 0o755)
        self.assert_restore_changed_nothing(*result, lock_before)
        self.assertEqual([n for n in os.listdir(self.skills) if n.startswith('.')], [])

    def test_a_restore_that_cannot_move_the_skills_back_keeps_their_old_folders(self):
        folder, lock_before = self.changed_since_backup()
        script = load(SCRIPT)
        rename = os.rename

        def no_move_back(src, dst):  # the move-back takes each restored folder into the stage's new/ first
            if os.path.basename(os.path.dirname(dst)) == 'new' and os.path.dirname(src) == self.skills:
                raise PermissionError('held')
            rename(src, dst)

        with mock.patch.object(script.os, 'rename', no_move_back), \
                mock.patch.object(script, 'write_atomic', side_effect=OSError('disk full')):
            with self.assertRaises(script.Refused) as refused:
                script.restore(self.lock, self.skills, folder, [])
        found = re.search(r'their old folders are in (.+)$', str(refused.exception))
        self.assertIsNotNone(found, str(refused.exception))
        old = found.group(1)
        self.assertEqual(sorted(os.listdir(old)), ['x', 'y'])
        for name in ('x', 'y'):
            self.assertEqual(self.read(os.path.join(old, name, 'SKILL.md')), 'changed %s\n' % name)
        self.assertEqual(self.read(self.lock), lock_before)
        self.assertFalse(os.path.lexists(self.lock + '.lock'))

    def test_restore_with_no_lock_refuses_and_writes_none(self):
        self.make_skills()
        folder = self.ok('backup', 'o/a')['folder']
        self.write(os.path.join(self.skills, 'x', 'SKILL.md'), 'changed x\n')
        os.unlink(self.lock)
        rc, stdout, stderr = self.command('restore', folder)
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertFalse(os.path.lexists(self.lock))
        self.assertEqual(self.read(os.path.join(self.skills, 'x', 'SKILL.md')), 'changed x\n')

    def test_backup_with_no_lock_refuses_and_writes_nothing(self):
        self.make_skills()
        os.unlink(self.lock)
        rc, stdout, stderr = self.command('backup', 'o/a')
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertFalse(os.path.exists(self.home))

    @unittest.skipUnless(SYMLINKS, 'Symlinks only: a lock that is a link')
    def test_restore_writes_through_a_linked_lock(self):
        folder, lock_before = self.changed_since_backup()
        real = os.path.join(self.root, 'dotfiles', 'skill-lock.json')
        self.write(real, lock_before)
        os.unlink(self.lock)
        os.symlink(real, self.lock)
        self.ok('restore', folder, 'x')
        self.assertTrue(os.path.islink(self.lock))
        self.assertEqual(json.loads(self.read(real))['skills']['x'], self.entries['x'])

    def test_restore_refuses_while_the_lock_mutex_is_held(self):
        folder, lock_before = self.changed_since_backup()
        self.write(self.lock + '.lock', '')
        fresh = datetime.datetime.now().timestamp() + 3600  # stays held however slow the machine, never turning stale
        os.utime(self.lock + '.lock', (fresh, fresh))
        rc, stdout, stderr = self.command('restore', folder)
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')
        self.assertEqual(self.read(os.path.join(self.skills, 'x', 'SKILL.md')), 'changed x\n')
        self.assertEqual(self.read(self.lock), lock_before)
        self.assertTrue(os.path.exists(self.lock + '.lock'))
        self.assertEqual([n for n in os.listdir(self.skills) if n.startswith('.')], [])

    def test_restore_takes_a_stale_lock_mutex(self):
        folder, _ = self.changed_since_backup()
        mutex = self.lock + '.lock'
        self.write(mutex, '')
        stale = datetime.datetime.now().timestamp() - 10
        os.utime(mutex, (stale, stale))
        self.ok('restore', folder, 'x')
        self.assertEqual(json.loads(self.read(self.lock))['skills']['x'], self.entries['x'])
        self.assertFalse(os.path.lexists(mutex))

    def test_usage_errors_exit_2(self):
        for label, args in (('no subcommand', []), ('backup with no source', ['backup'])):
            with self.subTest(label):
                rc, stdout, stderr = self.run_script(*args)
                self.assertEqual((rc, stdout), (2, ''), stderr)

    def test_the_copied_definitions_match_their_sources(self):
        script = load(SCRIPT)
        report = load(os.path.join(SCRIPTS_DIR, 'workflow-report.py'))
        wave = load(os.path.join(SCRIPTS_DIR, 'wave.py'))
        self.assertEqual(inspect.getsource(script.write_atomic), inspect.getsource(report.write_atomic))
        for name in ('lock_exclusive', 'unlock', 'default_lock'):
            with self.subTest(name):
                self.assertEqual(inspect.getsource(getattr(script, name)), inspect.getsource(getattr(report, name)))
        for name in ('is_junction', 'is_link', 'remove_link'):
            with self.subTest(name):
                self.assertEqual(inspect.getsource(getattr(script, name)), inspect.getsource(getattr(wave, name)))
        with self.subTest('CLEAN_ENV'):
            line = next(line for line in self.read(os.path.join(SCRIPTS_DIR, 'wave.py')).splitlines()
                        if line.startswith('CLEAN_ENV = '))
            self.assertIn('\n' + line + '\n', self.read(SCRIPT))


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True, encoding='utf-8',
                          env=CLEAN_ENV).stdout


class ListAndCli(SkillsFixture):
    def make_upstream(self, name='upstream', folders=('skills/grill-me',)):
        """A git repo in the temp root with a SKILL.md in each folder, committed once."""
        repo = os.path.join(self.root, name)
        os.makedirs(repo)
        git(repo, 'init', '-q', '-b', 'main')
        git(repo, 'config', 'user.email', 't@example.test')
        git(repo, 'config', 'user.name', 't')
        git(repo, 'config', 'commit.gpgsign', 'false')
        for folder in folders:
            self.write(os.path.join(repo, folder, 'SKILL.md'), 'first line\n')
        self.write(os.path.join(repo, 'README.md'), 'readme\n')
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', 'first')
        return repo

    def commit(self, repo, rel, text):
        self.write(os.path.join(repo, rel), text)
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', 'change %s' % rel)

    def entry(self, repo, folder='skills/grill-me'):
        tree = git(repo, 'rev-parse', 'HEAD:%s' % folder).strip() if os.path.isdir(repo) else 'f' * 40
        return {'source': 'o/r', 'sourceType': 'github', 'sourceUrl': repo, 'skillPath': folder + '/SKILL.md',
                'skillFolderHash': tree, 'installedAt': '2026-06-01T18:58:42.411Z',
                'updatedAt': '2026-06-02T18:58:42.411Z'}

    def write_lock(self, entries):
        self.write(self.lock, json.dumps({'version': 3, 'skills': entries}))

    def skill(self, out, name):
        return next(s for s in out['skills'] if s['name'] == name)

    def test_upstream_false_then_true_after_a_change(self):
        repo = self.make_upstream()
        entry = self.entry(repo)
        self.write_lock({'grill-me': entry})
        self.write(os.path.join(self.skills, 'grill-me', 'SKILL.md'), 'first line\n')
        first = self.skill(self.ok('list'), 'grill-me')
        self.assertEqual(first, {
            'name': 'grill-me', 'source': 'o/r', 'source_url': repo, 'skill_path': 'skills/grill-me/SKILL.md',
            'hash': entry['skillFolderHash'], 'installed_at': entry['installedAt'], 'updated_at': entry['updatedAt'],
            'upstream': False, 'upstream_hash': entry['skillFolderHash'], 'dependents': []})
        self.commit(repo, 'README.md', 'changed readme\n')
        self.assertFalse(self.skill(self.ok('list'), 'grill-me')['upstream'])
        self.commit(repo, 'skills/grill-me/SKILL.md', 'second line\n')
        after = self.skill(self.ok('list'), 'grill-me')
        self.assertIs(after['upstream'], True)
        self.assertEqual(after['upstream_hash'], git(repo, 'rev-parse', 'HEAD:skills/grill-me').strip())

    def test_unreadable_upstream_is_null_never_false(self):
        repo = self.make_upstream()
        absent = dict(self.entry(repo), skillPath='skills/absent/SKILL.md')
        missing = self.entry(os.path.join(self.root, 'no such repo'))
        self.write_lock({'absent': absent, 'missing': missing})
        out = self.ok('list')
        for name in ('absent', 'missing'):
            with self.subTest(name):
                self.assertIsNone(self.skill(out, name)['upstream'])
                self.assertIsNone(self.skill(out, name)['upstream_hash'])

    def test_an_empty_or_missing_folder_hash_is_null(self):
        repo = self.make_upstream()
        empty = dict(self.entry(repo), skillFolderHash='')
        missing = self.entry(repo)
        del missing['skillFolderHash']
        self.write_lock({'empty': empty, 'missing': missing})
        out = self.ok('list')
        for name in ('empty', 'missing'):
            with self.subTest(name):
                self.assertIsNone(self.skill(out, name)['upstream'])

    def test_a_skill_path_in_folder_form_is_the_folder(self):
        repo = self.make_upstream()
        entry = dict(self.entry(repo), skillPath='skills/grill-me')
        self.write_lock({'grill-me': entry})
        listed = self.skill(self.ok('list'), 'grill-me')
        self.assertEqual((listed['upstream'], listed['upstream_hash']), (False, entry['skillFolderHash']))

    def test_upstream_and_diff_read_the_entrys_ref(self):
        repo = self.make_upstream()
        git(repo, 'checkout', '-q', '-b', 'dev')
        self.commit(repo, 'skills/grill-me/SKILL.md', 'first line\nthe dev line\n')
        dev = self.entry(repo)
        git(repo, 'checkout', '-q', 'main')
        self.commit(repo, 'skills/grill-me/SKILL.md', 'first line\nthe main line\n')
        self.write_lock({'grill-me': dict(dev, ref='dev'), 'other': dict(dev, ref='')})
        self.write(os.path.join(self.skills, 'grill-me', 'SKILL.md'), 'first line\n')
        out = self.ok('list')
        self.assertIs(self.skill(out, 'grill-me')['upstream'], False)
        self.assertIs(self.skill(out, 'other')['upstream'], True)
        files = self.ok('diff', 'grill-me')['files']
        self.assertEqual([f['path'] for f in files], ['SKILL.md'])
        self.assertIn('+the dev line', files[0]['diff'])

    def snapshot_of(self, top):
        """Every file under top with its bytes."""
        found = {}
        for folder, _, files in os.walk(top):
            for name in files:
                with open(os.path.join(folder, name), 'rb') as f:
                    found[os.path.join(folder, name)] = f.read()
        return found

    def test_the_lock_defaults_to_where_the_skills_command_keeps_it(self):
        state = os.path.join(self.root, 'state')
        xdg_lock = os.path.join(state, 'skills', '.skill-lock.json')
        lock = json.dumps({'version': 3, 'skills': {'grill-me': self.entry(os.path.join(self.root, 'no repo'))}})
        for label, xdg, path in (('XDG_STATE_HOME set', {'XDG_STATE_HOME': state}, xdg_lock),
                                 ('XDG_STATE_HOME empty', {'XDG_STATE_HOME': ''}, self.lock),
                                 ('XDG_STATE_HOME unset', {}, self.lock)):
            with self.subTest(label):
                self.write(path, lock)
                rc, stdout, stderr = self.run_script('list', '--home', self.home, '--skills', self.skills, **xdg)
                os.remove(path)
                self.assertEqual(rc, 0, stdout + stderr)
                self.assertEqual([s['name'] for s in json.loads(stdout)['skills']], ['grill-me'])

    def test_list_ignores_the_callers_git_variables(self):
        repo = self.make_upstream()
        self.write_lock({'grill-me': self.entry(repo)})
        other = os.path.join(self.root, 'other.git')
        git(self.root, 'init', '-q', '--bare', other)
        before = self.snapshot_of(other)
        env = dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root, GIT_DIR=other)
        p = subprocess.run([PYTHON, '-I', SCRIPT, 'list', '--home', self.home, '--lock', self.lock, '--skills',
                            self.skills], cwd=self.root, capture_output=True, env=env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIs(self.skill(json.loads(p.stdout), 'grill-me')['upstream'], False)
        self.assertEqual(self.snapshot_of(other), before)

    def test_a_cache_folder_that_is_no_repo_reaches_no_enclosing_one(self):
        repo = self.make_upstream()
        self.write_lock({'grill-me': self.entry(repo)})
        git(self.root, 'init', '-q')
        cache = os.path.join(self.home, 'skills-check-cache')
        os.makedirs(cache)
        self.ok('list')
        for name in os.listdir(cache):  # empty every cache folder, so it is no repo; a rename, since Windows refuses to delete git's read-only objects
            os.rename(os.path.join(cache, name), os.path.join(self.root, name + '.old'))
            os.mkdir(os.path.join(cache, name))
        before = self.snapshot_of(os.path.join(self.root, '.git'))
        self.assertIsNone(self.skill(self.ok('list'), 'grill-me')['upstream'])
        self.assertEqual(self.snapshot_of(os.path.join(self.root, '.git')), before)

    def test_a_missing_lock_lists_no_lock_skills(self):
        self.write(os.path.join(self.home, 'skills', 'mine', 'SKILL.md'), 'mine\n')
        out = self.ok('list')
        self.assertEqual(out['skills'], [])
        self.assertEqual([e['name'] for e in out['elsewhere']], ['mine'])

    def test_a_missing_skill_folder_still_lists(self):
        self.write_lock({'grill-me': self.entry(os.path.join(self.root, 'no such repo'))})
        self.write(os.path.join(self.home, 'CLAUDE.md'), 'offer grill-me\n')
        out = self.ok('list')
        self.assertEqual(self.skill(out, 'grill-me')['dependents'],
                         [{'file': os.path.join(self.home, 'CLAUDE.md'), 'line': 1}])

    def test_dependents_match_names_not_words(self):
        missing = self.entry(os.path.join(self.root, 'no such repo'))
        self.write_lock({'brainstorming': missing, 'grill-me': missing})
        self.write(os.path.join(self.home, 'CLAUDE.md'), '\n'.join([
            'use `brainstorming` first', 'a brainstorming session', 'see ~/.claude/skills/brainstorming/prompt.md',
            'offer grill-me', 'the grill-meet', 'skill: "brainstorming"']) + '\n')
        out = self.ok('list')
        claude = os.path.join(self.home, 'CLAUDE.md')
        self.assertEqual(self.skill(out, 'brainstorming')['dependents'],
                         [{'file': claude, 'line': n} for n in (1, 3, 6)])
        self.assertEqual(self.skill(out, 'grill-me')['dependents'], [{'file': claude, 'line': 4}])

    def test_dependents_cover_every_workflow_place(self):
        missing = self.entry(os.path.join(self.root, 'no such repo'))
        self.write_lock({'grill-me': missing, 'other': missing})
        plugin = os.path.join(self.home, 'plugins', 'cache', 'm', 'p', '1.0.0')
        self.write(os.path.join(self.home, 'plugins', 'installed_plugins.json'),
                   json.dumps({'version': 2, 'plugins': {'p@m': [{'installPath': plugin}]}}))
        shutil.copytree(os.path.join(HERE, 'kits', 'standin'), os.path.join(self.home, 'kits', 'standin'))
        expected = [os.path.join(self.home, *parts) for parts in (
            ('agents', 'a.md'), ('hooks', 'h.py'), ('hooks', 'tests', 't.py'), ('docs', 'd.md'),
            ('scripts', 's.py'), ('skills', 'mine', 'SKILL.md'), ('kits', 'standin', 'notes.md'))]
        expected += [os.path.join(self.skills, 'other', 'SKILL.md'), os.path.join(plugin, 'skills', 'k', 'SKILL.md')]
        for path in expected:
            self.write(path, 'offer grill-me\n')
        self.write(os.path.join(self.skills, 'grill-me', 'SKILL.md'), 'offer grill-me\n')
        bad = os.path.join(self.home, 'docs', 'bad.md')
        with open(bad, 'wb') as f:
            f.write(b'\xff offer grill-me\n')
        files = [d['file'] for d in self.skill(self.ok('list'), 'grill-me')['dependents']]
        self.assertEqual(files, sorted(expected))

    def test_elsewhere_lists_plugin_and_local_skills(self):
        self.write_lock({'grill-me': self.entry(os.path.join(self.root, 'no such repo'))})
        plugin = os.path.join(self.home, 'plugins', 'cache', 'm', 'p', '1.0.0')
        self.write(os.path.join(self.home, 'plugins', 'installed_plugins.json'),
                   json.dumps({'version': 2, 'plugins': {'p@m': [{'installPath': plugin}]}}))
        self.write(os.path.join(plugin, 'skills', 'k', 'SKILL.md'), 'k\n')
        self.write(os.path.join(self.home, 'plugins', 'marketplaces', 'm', 'q', 'skills', 'stray', 'SKILL.md'), 's\n')
        local = os.path.join(self.home, 'skills')
        self.write(os.path.join(local, 'mine', 'SKILL.md'), 'mine\n')
        self.write(os.path.join(local, 'synced', 'u1', 'syn', 'SKILL.md'), 'syn\n')
        self.write(os.path.join(local, 'grill-me', 'SKILL.md'), 'g\n')
        os.makedirs(os.path.join(local, 'empty', 'deeper'))
        out = self.ok('list')
        self.assertEqual(out['elsewhere'], [
            {'name': 'k', 'kind': 'plugin', 'source': 'p@m', 'folder': os.path.join(plugin, 'skills', 'k'),
             'dependents': []},
            {'name': 'mine', 'kind': 'local', 'source': None, 'folder': os.path.join(local, 'mine'),
             'dependents': []},
            {'name': 'syn', 'kind': 'local', 'source': None, 'folder': os.path.join(local, 'synced', 'u1', 'syn'),
             'dependents': []}])

    def test_list_refuses_a_malformed_lock(self):
        self.write(self.lock, '[]')
        rc, stdout, stderr = self.command('list')
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')

    def snapshot(self):
        """Every file under the temp root but the cache, with its bytes."""
        cache = os.path.join(self.home, 'skills-check-cache')
        found = {}
        for folder, dirs, files in os.walk(self.root):
            if folder == cache:
                dirs[:] = []
                continue
            for name in files:
                with open(os.path.join(folder, name), 'rb') as f:
                    found[os.path.join(folder, name)] = f.read()
        return found

    def test_diff_shows_the_upstream_change(self):
        repo = self.make_upstream()
        self.write_lock({'grill-me': self.entry(repo)})
        self.write(os.path.join(self.skills, 'grill-me', 'SKILL.md'), 'first line\n')
        self.commit(repo, 'skills/grill-me/SKILL.md', 'first line\nthe new line\n')
        self.commit(repo, 'skills/grill-me/extra.md', 'extra\n')
        self.ok('list')
        before = self.snapshot()
        out = self.ok('diff', 'grill-me')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((out['status'], out['skill']), ('ok', 'grill-me'))
        files = {f['path']: f for f in out['files']}
        self.assertEqual(sorted(files), ['SKILL.md', 'extra.md'])
        self.assertEqual(files['SKILL.md']['change'], 'changed')
        self.assertIn('+the new line', files['SKILL.md']['diff'])
        self.assertEqual(files['extra.md']['change'], 'added')
        self.assertIn('+extra', files['extra.md']['diff'])
        rc, stdout, stderr = self.command('diff', 'ghost')
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertEqual(json.loads(stdout)['status'], 'refused')

    def cli(self, commands):
        """Run cli with PATH holding only the given stand-in sh scripts, {name: script text}."""
        bin_dir = os.path.join(self.root, 'bin')
        os.makedirs(bin_dir, exist_ok=True)
        for name, text in commands.items():
            path = os.path.join(bin_dir, name)
            self.write(path, '#!/bin/sh\n' + text)
            os.chmod(path, 0o755)
        env = dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root, PATH=bin_dir)
        p = subprocess.run([PYTHON, '-I', SCRIPT, 'cli', '--home', self.home], cwd=self.root, capture_output=True,
                           env=env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout.decode('utf-8'))

    @unittest.skipIf(os.name == 'nt', 'POSIX only: stand-in commands are sh scripts on PATH')
    def test_cli_reads_both_versions(self):
        skills = 'echo "skills 1.11.0"\n'
        npm = '[ "$*" = "view skills version" ] && echo %s\n'
        self.assertEqual(self.cli({'skills': skills, 'npm': npm % '1.12.0'}),
                         {'status': 'ok', 'installed': '1.11.0', 'latest': '1.12.0', 'newer': True})
        self.assertEqual(self.cli({'skills': skills, 'npm': npm % '1.11.0'}),
                         {'status': 'ok', 'installed': '1.11.0', 'latest': '1.11.0', 'newer': False})

    @unittest.skipIf(os.name == 'nt', 'POSIX only: PATH without the commands')
    def test_cli_unknown_is_null(self):
        self.assertEqual(self.cli({}), {'status': 'ok', 'installed': None, 'latest': None, 'newer': None})


if __name__ == '__main__':
    unittest.main()
