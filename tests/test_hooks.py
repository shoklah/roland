"""Tests for the two draft hooks. They run the real scripts against real git repos in a temp folder.

Run with: /usr/bin/python3 -I test_hooks.py
"""
import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# Hooks sit in ../hooks in the repo and in .. once installed to ~/.claude/hooks/tests.
HOOKS_DIR = os.path.join(HERE, '..', 'hooks') if os.path.isdir(os.path.join(HERE, '..', 'hooks')) else os.path.join(HERE, '..')
GUARD = os.path.join(HOOKS_DIR, 'guard-main-commit.py')
SESSION_START = os.path.join(HOOKS_DIR, 'session-start-superpowers.sh')
SNIPPET = os.path.join(HERE, 'settings-snippet.json')
CONTEXT_CAP_HOOK = os.path.join(HOOKS_DIR, 'remind-context-cap.py')
KIT_OFFER_HOOK = os.path.join(HOOKS_DIR, 'remind-kit-offer.py')
REPORTER = os.path.join(HERE, '..', 'scripts', 'workflow-report.py')
KIT_SCRIPT = os.path.join(HERE, '..', 'scripts', 'kit.py')
STANDIN_KIT = os.path.join(HERE, 'kits', 'standin')
KIT_TESTS = unittest.skipUnless(os.path.exists(KIT_SCRIPT) and os.path.isdir(STANDIN_KIT),
                                'kit.py and the stand-in kit are not installed beside the hooks')
SKILLS_CHECK_SCRIPT = os.path.join(HERE, '..', 'scripts', 'skills_check.py')
SKILLS_CHECK_TESTS = unittest.skipUnless(os.path.exists(SKILLS_CHECK_SCRIPT),
                                         'skills_check.py is not installed beside the hooks')
INSTALL = os.path.join(HERE, '..', 'install.py')
PYTHON = sys.executable
# Windows' CreateProcess looks in System32 before PATH, and System32's bash.exe is WSL's, not Git Bash.
BASH = shutil.which('bash') if os.name == 'nt' else 'bash'
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'XDG_STATE_HOME'}


# Copied from tests/test_report.py, since tests can't import each other: keep them the same.
def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# A linked folder as the scripts make one: a junction on Windows, which needs no Developer Mode. A plain symlink
# where wave.py is not beside the tests, as once they are installed beside the hooks.
WAVE = os.path.join(HERE, '..', 'scripts', 'wave.py')
make_link = load(WAVE).make_link if os.path.exists(WAVE) else os.symlink
# None where install.py is not beside the tests, as once the tests are installed beside hooks the installer wrote.
INSTALLER = load(INSTALL) if os.path.exists(INSTALL) else None


def installed(data):
    """data, a copied text file's bytes, as install.py writes it on this machine."""
    return INSTALLER.local_text(data) if INSTALLER else data


def install_hook(source, target):
    """Copies the hook at source to target as install.py writes it."""
    with open(source, 'rb') as f:
        data = f.read()
    with open(target, 'wb') as f:
        f.write(installed(data) if INSTALLER and INSTALLER.rewrites('hooks', source) else data)


def git(cwd, *args):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, env=CLEAN_ENV)


def make_repo(path, branch='main', commit=True):
    os.makedirs(path)
    git(path, 'init', '-q', '-b', branch)
    git(path, 'config', 'user.email', 't@example.test')
    git(path, 'config', 'user.name', 't')
    git(path, 'config', 'commit.gpgsign', 'false')
    if commit:
        git(path, 'commit', '-q', '--allow-empty', '-m', 'first')


class RepoFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='guard-test-')
        r = cls.root
        cls.dirs = {
            'root': r,
            'plain': f'{r}/plain',
            'main': f'{r}/main-repo',
            'sub': f'{r}/main-repo/sub',
            'spaced': f'{r}/repo with spaces',
            'master': f'{r}/master-repo',
            'feature': f'{r}/feature-repo',
            'worktree': f'{r}/feature-worktree',
            'detached': f'{r}/detached-repo',
            'unborn': f'{r}/unborn-repo',
        }
        os.makedirs(cls.dirs['plain'])
        make_repo(cls.dirs['main'])
        os.makedirs(cls.dirs['sub'])
        make_repo(cls.dirs['spaced'])
        make_repo(cls.dirs['master'], branch='master')
        make_repo(cls.dirs['feature'])
        git(cls.dirs['feature'], 'checkout', '-q', '-b', 'feature')
        git(cls.dirs['main'], 'worktree', 'add', '-q', '-b', 'in-worktree', cls.dirs['worktree'])
        make_repo(cls.dirs['detached'])
        git(cls.dirs['detached'], 'checkout', '-q', '--detach')
        make_repo(cls.dirs['unborn'], commit=False)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def fill(self, text):
        for key, path in self.dirs.items():
            text = text.replace(f'@{key}@', path.replace('\\', '/'))  # as a command writes it: bash drops a bare backslash
        return text

    def run_guard(self, command, cwd='main', mode='default', tool='Bash', env=None):
        payload = {
            'session_id': 't', 'transcript_path': '/tmp/t.jsonl', 'cwd': self.dirs[cwd], 'permission_mode': mode,
            'hook_event_name': 'PreToolUse', 'tool_name': tool, 'tool_use_id': 'toolu_1',
            'tool_input': {'command': self.fill(command), 'description': 'x', 'timeout': 120000, 'run_in_background': False},
        }
        p = subprocess.run([PYTHON, '-I', GUARD], input=json.dumps(payload), capture_output=True, text=True,
                           encoding='utf-8', timeout=20, env=dict(CLEAN_ENV, **(env or {})))
        self.assertEqual(p.returncode, 0, p.stderr)
        if not p.stdout.strip():
            return None
        out = json.loads(p.stdout)['hookSpecificOutput']
        self.assertEqual(out['hookEventName'], 'PreToolUse')
        # An updatedInput here would replace the command and undo another hook's rewrite.
        self.assertEqual(sorted(out), ['hookEventName', 'permissionDecision', 'permissionDecisionReason'])
        return out

    def decision(self, *args, **kwargs):
        out = self.run_guard(*args, **kwargs)
        return out and out['permissionDecision']


class StopsCommitsOnProtectedBranches(RepoFixture):
    def test_every_way_of_writing_a_commit_on_main(self):
        cases = [
            'git commit -m x',
            'git commit -am x',
            'git commit --amend --no-edit',
            'git add . && git commit -m x',
            'git add .; git commit -m x',
            'git add .\ngit commit -m x',
            'git status || git commit -m x',
            'git commit -m "$(cat <<\'EOF\'\nfix: don\'t break "this"\nEOF\n)"',
            'git -c user.name=x commit -m x',
            'git --no-pager commit -m x',
            '/usr/bin/git commit -m x',
            'FOO=1 git commit -m x',
            'env FOO=1 git commit -m x',
            'env -u FOO git commit -m x',
            'timeout 5 git commit -m x',
            'command git commit -m x',
            'nohup git commit -m x &',
            'bash -c "git commit -m x"',
            "sh -lc 'git add . && git commit -m x'",
            'eval "git commit -m x"',
            'if true; then git commit -m x; fi',
            '(git commit -m x)',
            '{ git commit -m x; }',
            'for i in 1; do git commit -m x; done',
            '! git commit -m x',
            'git add . && git commit -m x > /dev/null 2>&1',
            'x=$(git commit -m y)',
            'git add . && \\\ngit commit -m x',  # The shell drops a backslash-newline before it reads words.
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'ask')

    def test_commit_reached_from_another_folder(self):
        cases = [
            ('plain', 'cd @main@ && git commit -m x'),
            ('plain', 'git -C @main@ commit -m x'),
            ('plain', 'cd "@spaced@" && git commit -m x'),
            ('plain', 'git -C "@spaced@" commit -m x'),
            ('feature', 'cd @main@ && git commit -m x'),
            ('root', 'cd main-repo && git commit -m x'),
            ('main', 'cd sub && git commit -m x'),
            ('sub', 'git commit -m x'),
            ('plain', 'cd @main@; git status; git commit -m x'),
            # An escaped > is no redirect, so its & is a background job and the cd after it runs in this shell.
            ('feature', 'echo x\\>& cd @main@; git commit -m x'),
        ]
        for cwd, command in cases:
            with self.subTest(cwd=cwd, command=command):
                self.assertEqual(self.decision(command, cwd=cwd), 'ask')

    def test_commit_after_switching_onto_main(self):
        for command in ('git switch main && git commit -m x', 'git checkout main && git commit -m x'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command, cwd='feature'), 'ask')

    def test_reason_names_the_branch_it_found(self):
        self.assertIn('master', self.run_guard('git commit -m x', cwd='master')['permissionDecisionReason'])
        self.assertIn('main', self.run_guard('git commit -m x', cwd='main')['permissionDecisionReason'])

    def test_asks_when_the_branch_cannot_be_worked_out(self):
        cases = [
            ('plain', 'cd "$REPO" && git commit -m x'),
            ('plain', 'git -C "$REPO" commit -m x'),
            ('feature', 'cd $(git rev-parse --show-toplevel)/.. && git commit -m x'),
            ('feature', 'git --git-dir=/elsewhere/.git commit -m x'),
            ('feature', 'GIT_DIR=/elsewhere/.git git commit -m x'),
            ('main', 'git commit -m "unbalanced'),
        ]
        for cwd, command in cases:
            with self.subTest(cwd=cwd, command=command):
                self.assertEqual(self.decision(command, cwd=cwd), 'ask')

    def test_asks_when_a_cd_or_dash_c_target_does_not_exist(self):
        # Bash fails a cd to a missing folder and stays where it was, so `;` or `||` commits here, on main.
        cases = [
            'cd @root@/no-such-dir; git commit -m x',
            'cd @root@/no-such-dir || git commit -m x',
            'cd no-such-dir; git commit -m x',
            'git -C @root@/no-such-dir commit -m x',
            'cd @main@/.git/HEAD; git commit -m x',
            'git worktree add ../not-created-yet -b later && cd ../not-created-yet && git commit -m x',
            'pushd @root@/no-such-dir; git commit -m x',
            # Bash fails a cd whose `..` follows a missing folder or a file, though the path would collapse to one that exists.
            'cd @feature@/no-such-dir/..; git commit -m x',
            'cd ../feature-repo/no-such-dir/.. || git commit -m x',
            'cd @feature@/.git/HEAD/../..; git commit -m x',
        ]
        for command in cases:
            with self.subTest(command=command):
                out = self.run_guard(command, cwd='main')
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn("can't tell", out['permissionDecisionReason'])

    @unittest.skipIf(os.name == 'nt', 'POSIX only: Windows collapses a .. before following a symlink, as the guard reads it')
    def test_git_dash_c_follows_a_symlink_before_its_dot_dot(self):
        link = os.path.join(self.dirs['root'], 'to-sub')
        make_link(self.dirs['sub'], link)
        self.addCleanup(os.remove, link)
        out = self.run_guard('git -C @root@/to-sub/.. commit -m x', cwd='feature')
        self.assertEqual(out and out['permissionDecision'], 'ask')
        self.assertIn("'main'", out['permissionDecisionReason'])

    def test_asks_after_a_cd_pushd_or_popd_it_cannot_follow(self):
        # The guard keeps no directory stack, and bash and zsh disagree on a bare pushd, on two paths (zsh's string
        # substitution) and on `cd +N`; both fail `cd -1` and stay put, and `cd -P` reads a `..` after a symlink physically.
        # A folder named +1 makes the old reading land on main, so only the + rule makes the +1 cases ask "can't tell".
        os.mkdir(os.path.join(self.dirs['main'], '+1'))
        self.addCleanup(os.rmdir, os.path.join(self.dirs['main'], '+1'))
        # A quoted folder name that starts with # is no comment, but the guard sees it unquoted, so it can't tell.
        os.mkdir(os.path.join(self.dirs['main'], '#x'))
        self.addCleanup(os.rmdir, os.path.join(self.dirs['main'], '#x'))
        cases = [
            'pushd @feature@; popd; git commit -m x',
            'popd; git commit -m x',
            'popd -n; git commit -m x',
            'pushd; git commit -m x',
            'pushd -1; git commit -m x',
            'pushd -n @feature@; git commit -m x',
            'pushd +1; git commit -m x',
            'pushd @feature@ x; git commit -m x',
            'cd -1; git commit -m x',
            'cd @feature@ x; git commit -m x',
            'cd +1; git commit -m x',
            'cd -P @feature@; git commit -m x',
            "cd '#x'; git commit -m x",
        ]
        for command in cases:
            with self.subTest(command=command):
                out = self.run_guard(command, cwd='main')
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn("can't tell", out['permissionDecisionReason'])

    @unittest.skipIf(os.name == 'nt', 'POSIX only: Windows forbids > in a folder name')
    def test_asks_after_a_cd_into_a_quoted_folder_holding_a_redirect_sign(self):
        # The guard sees the quoted name unquoted, as a redirect, so it can't tell the shell lands in main/a>b.
        os.mkdir(os.path.join(self.dirs['main'], 'a>b'))
        self.addCleanup(os.rmdir, os.path.join(self.dirs['main'], 'a>b'))
        out = self.run_guard("cd 'a>b'; git commit -m x", cwd='main')
        self.assertEqual(out and out['permissionDecision'], 'ask')
        self.assertIn("can't tell", out['permissionDecisionReason'])

    def test_asks_after_a_checkout_or_switch_it_cannot_place(self):
        # The feature repo also has a main branch, so a checkout the guard can't tie to it may move it onto main.
        cases = [
            ('popd; git checkout main; cd @feature@ && git commit -m x', "can't tell"),
            ('popd; git switch main; (cd @feature@ && git commit -m x)', "can't tell"),
            ('popd; git checkout main; bash -c "cd @feature@ && git commit -m x"', "can't tell"),
            ('pushd @feature@ >/dev/null && git checkout main && git -C @feature@ commit -m x', "'main'"),
        ]
        for command, reason in cases:
            with self.subTest(command=command):
                out = self.run_guard(command, cwd='feature')
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn(reason, out['permissionDecisionReason'])

    @unittest.skipIf(os.name == 'nt', 'POSIX only: Windows ignores a folder\'s mode bits, so chmod 0 leaves it searchable')
    @unittest.skipIf(os.name != 'nt' and os.geteuid() == 0, 'root searches any folder')
    def test_asks_when_a_cd_target_cannot_be_searched(self):
        locked = os.path.join(self.dirs['root'], 'locked')
        os.makedirs(locked)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)  # so tearDownClass can remove it
        self.assertEqual(self.decision('cd @root@/locked; git commit -m x', cwd='main'), 'ask')

    def test_git_variables_in_the_hook_environment_do_not_hide_main(self):
        env = {'GIT_DIR': os.path.join(self.dirs['feature'], '.git')}
        self.assertEqual(self.decision('git commit -m x', cwd='main', env=env), 'ask')

    def msys(self, key):
        """The fixture folder as Git Bash writes it: C:\\x\\main-repo as /c/x/main-repo."""
        path = self.dirs[key]
        return f'/{path[0].lower()}{path[2:]}'.replace('\\', '/')

    @unittest.skipUnless(os.name == 'nt', 'Windows only: Git Bash /c/ paths name native folders')
    def test_cd_to_an_msys_path_on_main_is_denied(self):
        native = self.dirs['main'].replace('\\', '/')  # shlex would drop the backslashes
        self.assertEqual(self.decision(f'cd {native} && git commit -m x', cwd='plain'), 'ask')
        self.assertEqual(self.decision(f'cd {self.msys("main")} && git commit -m x', cwd='plain'), 'ask')

    @unittest.skipUnless(os.name == 'nt', 'Windows only: Git Bash /c/ paths name native folders')
    def test_an_msys_cwd_on_main_still_asks(self):
        self.dirs = dict(self.dirs, msys=self.msys('main'))
        self.assertEqual(self.decision('git commit -m x', cwd='msys'), 'ask')

    @unittest.skipUnless(os.name == 'nt', 'Windows only: Git Bash /c/ paths name native folders')
    def test_cd_to_a_bare_msys_drive_then_into_main_asks(self):
        drive, rest = self.msys('main')[:2], self.msys('main')[3:]
        self.assertEqual(self.decision(f'cd {drive} && cd {rest} && git commit -m x', cwd='plain'), 'ask')

    def test_a_git_bash_drive_reads_as_its_native_form_on_windows(self):
        guard = load(GUARD)
        guard.WINDOWS = True
        cases = {'/c': 'C:/', '/c/': 'C:/', '/c/Users/x': 'C:/Users/x', '/D/x': 'D:/x', '/cd/x': '/cd/x',
                 '/usr/bin': '/usr/bin', 'c/x': 'c/x'}
        for path, native in cases.items():
            with self.subTest(path=path):
                self.assertEqual(guard.native_drive(path), native)
        guard.WINDOWS = False
        self.assertEqual(guard.native_drive('/c'), '/c')

    def test_a_command_named_with_exe_is_read_without_it_on_windows(self):
        guard = load(GUARD)
        commands = ['git.exe commit -m x', 'git.EXE commit -m x', '"C:/Program Files/Git/cmd/git.exe" commit -m x',
                    'bash.exe -c "git commit -m x"', 'timeout.exe 5 git commit -m x']
        guard.WINDOWS = True
        for command in commands:
            with self.subTest(command=command):
                self.assertIn("commits directly to 'main'", guard.stop_reason(command, self.dirs['main']))
        guard.WINDOWS = False
        self.assertIsNone(guard.stop_reason('git.exe commit -m x', self.dirs['main']))

    def test_a_path_git_bash_mounts_is_unknown_on_windows(self):
        guard = load(GUARD)
        guard.WINDOWS = True
        self.assertIs(guard.resolve(self.dirs['plain'], '/tmp/repo', {}), guard.UNKNOWN)
        self.assertIn("can't tell", guard.stop_reason('cd /tmp/repo && git commit -m x', self.dirs['plain']))
        guard.WINDOWS = False
        self.assertEqual(guard.resolve(self.dirs['plain'], self.dirs['plain'], {}), os.path.normpath(self.dirs['plain']))

    def test_asks_after_eval_or_a_subshell_moves_the_folder_or_branch(self):
        # eval runs in this shell, and a branch is repository state, so neither is undone afterwards.
        cases = [
            ('feature', 'eval "cd @main@"; git commit -m x', "'main'"),
            ('main', 'pushd @feature@; eval popd; git commit -m x', "can't tell"),
            ('feature', '(git checkout main); git commit -m x', "'main'"),
            ('feature', "bash -c 'git checkout main'; git commit -m x", "'main'"),
            ('main', "bash -c 'cd @feature@'; git commit -m x", "'main'"),  # A child shell's folder is its own.
            ('main', '(cd @feature@; git checkout main); git -C @feature@ commit -m x', "'main'"),
            # A checkout after && counts only while its chain goes on, so the ) leaves it unknown.
            ('main', '(cd @feature@ && git checkout main); git -C @feature@ commit -m x', "can't tell"),
            # Eval text that leaves a ( open is a syntax error: zsh runs none of it, bash the lines before the error.
            ('main', 'eval "(cd @feature@"; git commit -m x', "can't parse"),
            ('main', 'eval "cd @feature@\n("; git commit -m x', "can't parse"),
            ('feature', 'B=@main@; eval "B=@feature@\n("; git -C "$B" commit -m x', "can't parse"),
            ('main', 'eval "git checkout -b new-work\n("; git commit -m x', "can't parse"),
            # ) restores the variables an eval shares with this shell.
            ('feature', 'B=@main@; eval "(B=@feature@)"; git -C "$B" commit -m x', "'main'"),
            # eval's text with the variables the guard knows filled in; one still holding a $ or a ` can do anything.
            ('feature', 'X="cd @main@"; eval "$X"; git commit -m x', "'main'"),
            ('feature', 'eval "$(echo cd @main@)"; git commit -m x', "can't tell"),
            ('feature', 'eval "`echo cd @main@`"; git commit -m x', "can't tell"),
            ('feature', 'eval "$(echo cd @main@) && git commit -m x"', "can't tell"),
            ('main', 'eval "git commit -m $MSG"', "can't tell"),
        ]
        for cwd, command, reason in cases:
            with self.subTest(cwd=cwd, command=command):
                out = self.run_guard(command, cwd=cwd)
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn(reason, out['permissionDecisionReason'])

    def test_asks_after_a_folder_change_the_shell_may_not_make(self):
        # zsh's chdir is cd, bash has none. After && or || a change may not run; in a pipeline or behind & it runs in a
        # subshell (in bash, and in zsh but for a pipeline's last part); inside if, do or { } it depends on a test or a pipe.
        cases = [
            ('feature', 'chdir @main@ && git commit -m x'),
            ('main', 'cd @feature@ | cat; git commit -m x'),
            ('main', 'cd @feature@ |& cat; git commit -m x'),
            ('main', 'cd @feature@ 2>&1 | cat; git commit -m x'),
            ('main', 'echo x | cd @feature@; git commit -m x'),
            ('main', 'cd @feature@ & git commit -m x'),
            ('main', 'cd @feature@ &| git commit -m x'),
            ('main', 'cd @feature@ &; git commit -m x'),
            ('main', 'cd @feature@ &>/dev/null && git commit -m x'),
            ('main', 'false && cd @feature@; git commit -m x'),
            ('main', 'true || cd @feature@; git commit -m x'),
            ('main', 'git status &&\ncd @feature@\ngit commit -m x'),
            ('main', 'false && eval "cd @feature@"; git commit -m x'),
            ('main', 'if false; then cd @feature@; fi; git commit -m x'),
            ('main', 'for d in a; do cd @feature@; done; git commit -m x'),
            ('main', '{ cd @feature@; } | cat; git commit -m x'),
            ('main', '{\ncd @feature@\n} | cat; git commit -m x'),
            ('main', 'for d in a\ndo\ncd @feature@\ndone; git commit -m x'),
            ('main', 'git checkout -b new-work && cd sub && git commit -m x'),
            ('main', 'false && \\\n  cd @feature@; git commit -m x'),
            ('main', 'true || \\\n  cd @feature@; git commit -m x'),
            ('main', 'echo x | \\\n  cd @feature@; git commit -m x'),
            # Blanks between an operator and the newline after it leave one operator.
            ('main', 'false && \ncd @feature@; git commit -m x'),
            ('main', 'true || \ncd @feature@; git commit -m x'),
            ('main', 'echo x | \ncd @feature@; git commit -m x'),
            ('main', 'false &&\n \ncd @feature@; git commit -m x'),
            ('main', 'false &&\r\ncd @feature@; git commit -m x'),
            # A $( ) inside a command neither starts nor ends a command.
            ('main', 'false && $(true) cd @feature@; git commit -m x'),
            ('main', 'cd @feature@ >$(tty) | cat; git commit -m x'),
            # bash sends a whole && / || list behind a & to the background.
            ('main', 'cd @feature@ && npm run dev &\ngit commit -m x'),
            ('main', 'cd @feature@ && true & git commit -m x'),
            ('main', 'cd @feature@ || true & git commit -m x'),
            ('main', 'pushd @feature@ && make & git commit -m x'),
            ('main', 'eval "cd @feature@ && true &"; git commit -m x'),
            ('main', 'cd @feature@ && { true; true; } & git commit -m x'),
            ('main', 'cd @feature@ && (true; true) & git commit -m x'),
            # A function's or coproc's { opens a block, and a closer that is only an argument closes none.
            ('main', 'function f { :; }; if false; then cd @feature@; fi; git commit -m x'),
            ('main', 'function f {\n  cd @feature@\n}\ngit commit -m x'),
            ('main', 'coproc p { cat; }; if false; then cd @feature@; fi; git commit -m x'),
            ('main', 'command -v fi; if false; then cd @feature@; fi; git commit -m x'),
            ('main', 'if false; then command -v fi; cd @feature@; fi; git commit -m x'),
        ]
        for cwd, command in cases:
            with self.subTest(cwd=cwd, command=command):
                out = self.run_guard(command, cwd=cwd)
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn("can't tell", out['permissionDecisionReason'])

    def test_asks_after_a_checkout_the_shell_may_not_make(self):
        # A checkout after &&, || or a pipe, or inside if, do or { }, counts only while its && chain goes on; one in a
        # list behind a & or before a pipe may not be done when the next command runs.
        cases = [
            'false && git checkout -b nw; git commit -m x',
            'if false; then git checkout -b nw; fi; git commit -m x',
            '(false && git checkout -b nw); git commit -m x',
            '(if false; then git checkout -b nw; fi); git commit -m x',
            "bash -c 'false && git checkout -b nw'; git commit -m x",
            'eval "false && git checkout -b nw"; git commit -m x',
            'git stash && (git checkout -b nw || true) && git commit -m x',
            'false && git checkout -b nw\ngit commit -m x',
            'false && git checkout -b nw || git commit -m x',
            '(git checkout -b nw) & git commit -m x',
            'git checkout -b nw && true & git commit -m x',
            '(git checkout -b nw) | cat; git commit -m x',
            'git checkout -b nw || git commit -m x',
        ]
        for command in cases:
            with self.subTest(command=command):
                out = self.run_guard(command, cwd='main')
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn("can't tell", out['permissionDecisionReason'])

    def test_a_comment_runs_to_the_end_of_its_line(self):
        # A # starting a word, outside quotes, comments out the rest of its line, a trailing backslash included.
        cases = [
            ('echo hi # note \\\ngit commit -m x', "'main'"),
            ('false && # note\ncd @feature@; git commit -m x', "can't tell"),
            ('false &&\n# note\ncd @feature@; git commit -m x', "can't tell"),
        ]
        for command, reason in cases:
            with self.subTest(command=command):
                out = self.run_guard(command, cwd='main')
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn(reason, out['permissionDecisionReason'])


class FolderVariablesSetInTheSameCommand(RepoFixture):
    """Real sessions write `B=/path; git -C "$B" commit`. Prompting on those was a false alarm on branches."""

    def test_stays_silent_when_the_variable_points_at_a_branch(self):
        cases = [
            ('main', 'B=@feature@; git -C "$B" commit -m x'),
            ('main', 'B=@feature@\ngit -C "$B" commit -m x'),
            ('main', 'W=@feature@; cd "$W" && git commit -m x'),
            ('main', 'W=@feature@; cd ${W} && git commit -m x'),
            ('main', 'SP=/tmp/unused B=@feature@; git -C "$B" commit -m x'),
            ('main', 'export W=@worktree@; git -C "$W" commit -m x'),
            ('main', 'R=@root@; W=$R/feature-repo; git -C "$W" commit -m x'),
            ('main', 'R=@root@; git -C "${R}/feature-repo" commit -m x'),
            ('main', "S=/tmp/s\nW=@feature@\ncat > \"$S/msg\" <<'EOF'\nfix: don't\nEOF\ngit -C \"$W\" commit -F \"$S/msg\""),
        ]
        for cwd, command in cases:
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command, cwd=cwd))

    def test_still_asks_when_the_variable_points_at_main(self):
        cases = [
            ('plain', 'B=@main@; git -C "$B" commit -m x'),
            ('feature', 'W=@main@\ncd "$W" && git commit -m x'),
            ('feature', 'B="@spaced@"; git -C "$B" commit -m x'),
            ('feature', 'R=@root@; W=$R/main-repo; git -C "$W" commit -m x'),
            ('feature', 'export W=@main@; git -C "$W" commit -m x'),
            ('feature', 'W=@feature@; W=@main@; git -C "$W" commit -m x'),
            ('feature', 'W=@feature@; (W=@main@; git -C "$W" commit -m x)'),
        ]
        for cwd, command in cases:
            with self.subTest(command=command):
                out = self.run_guard(command, cwd=cwd)
                self.assertEqual(out and out['permissionDecision'], 'ask')
                self.assertIn('commits directly', out['permissionDecisionReason'])

    def test_a_subshell_assignment_does_not_leak_out(self):
        self.assertIsNone(self.decision('W=@feature@; (W=@main@; true); git -C "$W" commit -m x', cwd='main'))

    def test_still_asks_when_the_value_cannot_be_worked_out(self):
        cases = [
            'git -C "$NEVER_SET" commit -m x',
            'B=$(pwd)/x; git -C "$B" commit -m x',
            'B="$(pwd)/x"; git -C "$B" commit -m x',
            'B=$OTHER/x; git -C "$B" commit -m x',
            'for W in a b; do git -C "$W" commit -m x; done',
            # The shell expands $W before a prefix assignment applies, so the prefix tells us nothing.
            'W=@feature@ git -C "$W" commit -m x',
            # A child shell doesn't see unexported variables from this one.
            'W=@feature@; bash -c \'git -C "$W" commit -m x\'',
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command, cwd='plain'), 'ask')


class PermissionModes(RepoFixture):
    def test_prompts_in_modes_where_the_docs_promise_a_prompt(self):
        for mode in ('default', 'acceptEdits', 'auto'):
            with self.subTest(mode=mode):
                self.assertEqual(self.decision('git commit -m x', mode=mode), 'ask')

    def test_refuses_in_bypass_mode_where_nobody_is_prompted(self):
        self.assertEqual(self.decision('git commit -m x', mode='bypassPermissions'), 'deny')


class LeavesEverythingElseAlone(RepoFixture):
    def test_commits_that_do_not_land_on_a_protected_branch(self):
        cases = [
            ('feature', 'git commit -m x'),
            ('worktree', 'git commit -m x'),
            ('detached', 'git commit -m x'),
            ('unborn', 'git commit -m first'),
            ('unborn', 'git add . && git commit -m first'),
            ('plain', 'git commit -m x'),
            ('main', 'git checkout -b new-work && git commit -m x'),
            ('main', 'git checkout -B new-work && git commit -m x'),
            ('main', 'git switch -c new-work && git commit -m x'),
            ('main', 'git add . && git checkout -b new-work && git commit -m x'),
            ('main', 'git stash && git switch -c new-work &&\ngit commit -m x'),
            ('main', 'git switch in-worktree && git commit -m x'),
            ('main', 'git checkout -b new-work; cd sub && git commit -m x'),
            ('main', 'cd @feature@ && git commit -m x'),
            ('main', 'git -C @feature@ commit -m x'),
            ('main', 'cd @root@/no-such-dir; cd @feature@ && git commit -m x'),
            ('main', 'cd sub/../../feature-repo && git commit -m x'),
            ('feature', '(cd @main@ && git status); git commit -m x'),
            ('feature', 'git checkout main -- file.txt && git commit -m x'),
            ('feature', '(pushd @main@; popd); git commit -m x'),
            ('main', 'popd; cd @feature@ && git commit -m x'),
            ('main', 'pushd @feature@ && git commit -m x'),
            ('main', 'cd -- @feature@ && git commit -m x'),
            ('main', 'pushd @feature@ >/dev/null && git commit -m x'),
            ('main', 'cd @feature@ 2>/dev/null && git commit -m x'),
            ('main', 'cd @feature@ > /dev/null && git commit -m x'),
            ('main', 'cd @feature@ # note\ngit commit -m x'),
            ('main', 'cd -L @feature@ && git commit -m x'),
            ('main', 'git -C @feature@ commit -m x # see (1'),  # A ( in a comment leaves nothing open.
        ]
        for cwd, command in cases:
            with self.subTest(cwd=cwd, command=command):
                self.assertIsNone(self.decision(command, cwd=cwd))

    @unittest.skipIf(os.name == 'nt', 'POSIX only: Windows collapses a .. before following a symlink, as the guard reads it')
    def test_git_dash_c_through_a_symlink_into_a_feature_checkout(self):
        inner = os.path.join(self.dirs['feature'], 'inner')
        link = os.path.join(self.dirs['sub'], 'to-feature')
        os.mkdir(inner)
        self.addCleanup(os.rmdir, inner)
        make_link(inner, link)
        self.addCleanup(os.remove, link)
        self.assertIsNone(self.decision('git -C sub/to-feature/.. commit -m x', cwd='main'))

    def test_folder_changes_the_shell_always_makes(self):
        cases = [
            'git status | cat; cd @feature@ && git commit -m x',
            'cd @feature@ && git log | cat && git commit -m x',
            'cd @feature@ 2>&1 && git commit -m x',
            'if true; then true; fi; cd @feature@ && git commit -m x',
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command, cwd='main'))

    def test_commands_that_only_mention_commit_on_main(self):
        cases = [
            'git status',
            'git log --grep=commit',
            'git log --format=commit',
            'git commit-tree HEAD^{tree} -m x',
            'git help commit',
            'git config alias.ci commit',
            'git notes add -m commit',
            'git merge feature',
            'git pull',
            'git push origin main',
            'echo git commit -m x',
            'echo "git commit -m x"',
            "printf 'git commit\\n'",
            'grep -rn "git commit" .',
            "rg 'git commit'",
            'git diff && echo commit',
            "cat > notes.txt <<'EOF'\ngit commit -m x\ndon't\nEOF",
            'git status # git commit -m x',
            "# don't commit yet\ngit status",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_ignores_other_tools(self):
        self.assertIsNone(self.decision('git commit -m x', tool='Edit'))

    def test_bad_input_never_blocks_the_call(self):
        for text in ('not json', '{}', '{"tool_name":"Bash"}', '{"tool_name":"Bash","tool_input":{"command":3},"cwd":null}'):
            with self.subTest(text=text):
                p = subprocess.run([PYTHON, '-I', GUARD], input=text, capture_output=True, text=True,
                                   encoding='utf-8', timeout=20, env=CLEAN_ENV)
                self.assertEqual((p.returncode, p.stdout), (0, ''))

    def test_eval_and_subshell_moves_off_main(self):
        cases = [
            'eval "cd @feature@"; git commit -m x',
            'X="cd @feature@"; eval "$X"; git commit -m x',
            '(git checkout -b new-work); git commit -m x',
            "bash -c 'git switch -c new-work'; git commit -m x",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command, cwd='main'))


def install_script(home, source, body=None):
    """Puts the script SOURCE, or a script holding BODY under its name, where the hooks look for it under HOME."""
    os.makedirs(f'{home}/.claude/scripts', exist_ok=True)
    target = f'{home}/.claude/scripts/{os.path.basename(source)}'
    if body is None:
        shutil.copy(source, target)
    else:
        with open(target, 'w', encoding='utf-8') as f:
            f.write(body)


def install_kit(home, name='standin', **changes):
    """Copies the stand-in kit into HOME as the kit NAME, with CHANGES applied to its manifest."""
    folder = f'{home}/.claude/kits/{name}'
    shutil.copytree(STANDIN_KIT, folder)
    with open(f'{folder}/kit.json') as f:
        manifest = dict(json.load(f), name=name, **changes)
    with open(f'{folder}/kit.json', 'w') as f:
        json.dump(manifest, f)


class SessionStart(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='session-start-test-')
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.hook = os.path.join(self.home, 'session-start-superpowers.sh')
        install_hook(SESSION_START, self.hook)

    def install_linked_skill(self, body):
        # Skills are often symlinks: ~/.claude/skills/<name> links to a folder elsewhere.
        target = self.write_skill('shared-skills/using-superpowers', body)
        os.makedirs(f'{self.home}/.claude/skills')
        make_link(target, f'{self.home}/.claude/skills/using-superpowers')

    def install_guidelines(self, body):
        self.write_skill('.claude/plugins/marketplaces/karpathy-skills/skills/karpathy-guidelines', body)

    def write_skill(self, folder, body):
        """Writes <home>/<folder>/SKILL.md and returns the folder's full path."""
        target = f'{self.home}/{folder}'
        os.makedirs(target)
        with open(f'{target}/SKILL.md', 'w') as f:
            f.write(body)
        return target

    def run_hook(self, home, source='startup'):
        return subprocess.run(['sh', self.hook], input=json.dumps({'hook_event_name': 'SessionStart', 'source': source}),
                              capture_output=True, text=True, encoding='utf-8', timeout=10,
                              env=dict(CLEAN_ENV, HOME=home, USERPROFILE=home))

    def kit_block(self, stdout):
        """The lines the hook printed between its kit tags."""
        return stdout.split('<kits-session-start>\n')[1].split('</kits-session-start>')[0].splitlines()

    def test_prints_the_skill_through_the_symlink(self):
        self.install_linked_skill('FIXTURE RULE BODY\n')
        p = self.run_hook(self.home)
        self.assertEqual(p.returncode, 0)
        self.assertIn('FIXTURE RULE BODY', p.stdout)

    def test_a_missing_skill_adds_nothing_and_does_not_fail(self):
        p = self.run_hook(self.home)
        self.assertEqual((p.returncode, p.stdout), (0, ''))
        self.assertIn('using-superpowers', p.stderr)

    def test_prints_the_guidelines_after_the_skill(self):
        self.install_linked_skill('FIXTURE RULE BODY\n')
        self.install_guidelines('FIXTURE GUIDELINE BODY\n')
        p = self.run_hook(self.home)
        self.assertLess(p.stdout.index('FIXTURE RULE BODY'), p.stdout.index('FIXTURE GUIDELINE BODY'))

    def test_missing_guidelines_still_print_the_skill(self):
        self.install_linked_skill('FIXTURE RULE BODY\n')
        p = self.run_hook(self.home)
        self.assertEqual(p.returncode, 0)
        self.assertIn('FIXTURE RULE BODY', p.stdout)
        self.assertIn('karpathy-guidelines', p.stderr)

    def test_guidelines_alone_still_print_when_the_skill_is_missing(self):
        self.install_guidelines('FIXTURE GUIDELINE BODY\n')
        self.assertIn('FIXTURE GUIDELINE BODY', self.run_hook(self.home).stdout)

    @KIT_TESTS
    def test_prints_the_kit_list_after_the_guidelines(self):
        self.install_linked_skill('FIXTURE RULE BODY\n')
        self.install_guidelines('FIXTURE GUIDELINE BODY\n')
        install_script(self.home, KIT_SCRIPT)
        install_kit(self.home)
        p = self.run_hook(self.home)
        self.assertLess(p.stdout.index('FIXTURE GUIDELINE BODY'), p.stdout.index('<kits-session-start>'))
        intro, listed = self.kit_block(p.stdout)
        self.assertIn('kit.py list', intro)
        self.assertIn('names a Small or Full path', intro)
        self.assertIn('`Kits: none fit`', intro)
        with open(f'{STANDIN_KIT}/kit.json') as f:
            applies_when = json.load(f)['applies_when']
        self.assertEqual(json.loads(listed), {'status': 'ok', 'refused': [], 'kits': [
            {'name': 'standin', 'applies_when': applies_when}]})

    @KIT_TESTS
    def test_no_kit_still_prints_an_empty_list(self):
        # A session with no block runs kit.py list itself, so an empty list is printed, not left out.
        install_script(self.home, KIT_SCRIPT)
        p = self.run_hook(self.home)
        self.assertEqual(json.loads(self.kit_block(p.stdout)[1]), {'status': 'ok', 'kits': [], 'refused': []})
        self.assertNotIn('kit.py', p.stderr)

    @KIT_TESTS
    def test_a_refused_kit_reaches_the_block(self):
        install_script(self.home, KIT_SCRIPT)
        install_kit(self.home, format=2)
        listed = json.loads(self.kit_block(self.run_hook(self.home).stdout)[1])
        self.assertEqual((listed['kits'], listed['refused'][0]['name']), ([], 'standin'))

    @KIT_TESTS
    def test_a_kit_sentence_with_quotes_and_backslashes_is_printed_unchanged(self):
        sentence = 'Say "hi"\n then C:\\temp'
        install_script(self.home, KIT_SCRIPT)
        install_kit(self.home, applies_when=sentence)
        listed = json.loads(self.kit_block(self.run_hook(self.home).stdout)[1])
        self.assertEqual(listed['kits'][0]['applies_when'], sentence)

    def check_no_kit_block_and_the_skill_still_prints(self):
        self.install_linked_skill('FIXTURE RULE BODY\n')
        p = self.run_hook(self.home)
        self.assertEqual(p.returncode, 0)
        self.assertIn('FIXTURE RULE BODY', p.stdout)
        self.assertNotIn('kits-session-start', p.stdout)
        self.assertIn('kit.py', p.stderr)

    def test_a_missing_kit_script_is_noted_and_the_skill_still_prints(self):
        self.check_no_kit_block_and_the_skill_still_prints()

    def test_a_failing_kit_script_is_noted_and_the_skill_still_prints(self):
        install_script(self.home, KIT_SCRIPT, 'import sys\nsys.exit(1)\n')
        self.check_no_kit_block_and_the_skill_still_prints()

    def due_lines(self, stdout):
        return [line for line in stdout.splitlines() if line.startswith('A skills check is due')]

    @SKILLS_CHECK_TESTS
    def test_a_due_check_prints_one_line_on_a_fresh_start(self):
        install_script(self.home, SKILLS_CHECK_SCRIPT)
        p = self.run_hook(self.home)
        self.assertEqual(p.returncode, 0)
        [line] = self.due_lines(p.stdout)
        self.assertIn('"due": true', line)
        self.assertIn('/skills-check', line)
        self.assertIn('started from a plan, a handoff or by another session', line)

    @SKILLS_CHECK_TESTS
    @KIT_TESTS
    def test_the_due_line_comes_after_the_kit_block(self):
        install_script(self.home, KIT_SCRIPT)
        install_script(self.home, SKILLS_CHECK_SCRIPT)
        p = self.run_hook(self.home)
        [line] = self.due_lines(p.stdout)
        self.assertLess(p.stdout.index('</kits-session-start>'), p.stdout.index(line))

    @SKILLS_CHECK_TESTS
    def test_no_line_on_clear_or_compact(self):
        install_script(self.home, SKILLS_CHECK_SCRIPT)
        for source in ('clear', 'compact'):
            with self.subTest(source=source):
                p = self.run_hook(self.home, source)
                self.assertEqual((p.returncode, self.due_lines(p.stdout)), (0, []))

    @SKILLS_CHECK_TESTS
    def test_no_line_when_not_due(self):
        install_script(self.home, SKILLS_CHECK_SCRIPT)
        hour_ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
        with open(f'{self.home}/.claude/skills-check-last.json', 'w', encoding='utf-8') as f:
            json.dump({'time': hour_ago.strftime('%Y-%m-%dT%H:%M:%SZ')}, f)
        p = self.run_hook(self.home)
        self.assertEqual((p.returncode, self.due_lines(p.stdout)), (0, []))

    @KIT_TESTS
    def test_a_failing_due_prints_nothing(self):
        self.install_linked_skill('FIXTURE RULE BODY\n')
        install_script(self.home, KIT_SCRIPT)
        before = self.run_hook(self.home)
        install_script(self.home, SKILLS_CHECK_SCRIPT, 'import sys\nsys.exit(1)\n')
        p = self.run_hook(self.home)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.due_lines(p.stdout), [])
        self.assertEqual(p.stdout, before.stdout)

    # CI machines have no real ~/.claude; everywhere else a missing file must fail, not skip.
    @unittest.skipIf(os.environ.get('CI') == 'true', 'reads the real ~/.claude, which CI does not have')
    def test_the_real_skill_fits_under_the_10000_character_cap(self):
        # Past the cap Claude Code replaces the output with a file path, so the rules would not load.
        # The cap covers the combined output: the skill and the guidelines together.
        p = self.run_hook(os.path.expanduser('~'))
        self.assertIn('## The Rule', p.stdout)
        self.assertIn('## 2. Simplicity First', p.stdout)
        self.assertLess(len(p.stdout), 10000)


class SettingsSnippet(unittest.TestCase):
    """Runs each command exactly as the snippet writes it, from an installed layout in a temp HOME."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='snippet-test-')
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        os.makedirs(f'{self.home}/.claude/hooks')
        for hook in (GUARD, SESSION_START, KIT_OFFER_HOOK):
            install_hook(hook, os.path.join(self.home, '.claude', 'hooks', os.path.basename(hook)))
        with open(SNIPPET) as f:
            self.hooks = json.load(f)['hooks']

    def commands(self, event):
        # As the README has the owner copy them on Windows: with their Python for /usr/bin/python3.
        return [installed(h['command'].encode('utf-8')).decode('utf-8') for group in self.hooks[event] for h in group['hooks']]

    def run_command(self, command, stdin):
        return subprocess.run([BASH, '-c', command], input=stdin, capture_output=True, text=True,
                              encoding='utf-8', timeout=20, env=dict(CLEAN_ENV, HOME=self.home, USERPROFILE=self.home))

    def test_guard_command_stops_a_commit_on_main(self):
        repo = f'{self.home}/repo'
        make_repo(repo)
        command = next(c for c in self.commands('PreToolUse') if 'guard-main-commit' in c)
        payload = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'cwd': repo, 'permission_mode': 'auto',
                   'tool_input': {'command': 'git commit -m x'}}
        p = self.run_command(command, json.dumps(payload))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)['hookSpecificOutput']['permissionDecision'], 'ask')

    def test_session_start_command_prints_the_skill(self):
        skill = f'{self.home}/.claude/skills/using-superpowers'
        os.makedirs(skill)
        with open(f'{skill}/SKILL.md', 'w') as f:
            f.write('FIXTURE RULE BODY\n')
        p = self.run_command(self.commands('SessionStart')[0], '{}')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('FIXTURE RULE BODY', p.stdout)

    @KIT_TESTS
    def test_kit_offer_command_holds_a_turn_that_names_a_path(self):
        install_script(self.home, KIT_SCRIPT)
        install_kit(self.home)
        command = next(c for c in self.commands('Stop') if 'remind-kit-offer' in c)
        transcript = f'{self.home}/session.jsonl'
        with open(transcript, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Path: Full'}]}}) + '\n')
        p = self.run_command(command, json.dumps({'transcript_path': transcript, 'cwd': self.home,
                                                  'stop_hook_active': False}))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)['decision'], 'block')


def user(text):
    return {'type': 'user', 'message': {'role': 'user', 'content': text}}


def say(text):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}


def tool_row(name, **tool_input):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': f'toolu_{name}', 'name': name, 'input': tool_input}]}}


# The shape of a first turn that reviews the request and names the path, with no kit offer and no Kits: line.
REVIEW_TURN = [user("Let's rework this landing page: example.test"),
               say('Let me look at the page first.'),
               tool_row('Bash', command='ls'),
               tool_row('mcp__Claude_Browser__navigate', url='https://example.test'),
               say('**Path: Full.** This reworks the landing page from scratch, so it goes through design, then '
                   'plan, then build.\n\nGoal: landing-page\n\nThree directions: ...')]


def definition(name, path):
    """The source text of the top-level function name in the file at path."""
    with open(path, encoding='utf-8') as f:
        found = re.search(rf'\ndef {name}\([^)]*\):\n(?:    .*\n|\n(?=    ))*', f.read())
    assert found, (name, path)
    return found.group(0)


@KIT_TESTS
class KitOfferHook(unittest.TestCase):
    KIT_REASON = ("This session named a Small or Full path, and the project's `## Kits` neither names nor declines: "
                  '{}. Before ending this turn: if the request fits one, read ~/.claude/docs/kits.md and offer it as '
                  '**Suggest** says, with buttons labelled "Use it", "Not now" and "Never here"; if none fits, or the '
                  'path is Direct, write the line `Kits: none fit`.')

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='kit-offer-test-')
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        install_script(self.home, KIT_SCRIPT)
        self.project = f'{self.home}/project'  # no CLAUDE.md, no .git
        os.makedirs(self.project)
        self.path = f'{self.home}/session.jsonl'
        with open(f'{STANDIN_KIT}/kit.json') as f:
            self.applies_when = json.load(f)['applies_when']

    def kits_section(self, *lines, folder=None):
        with open(os.path.join(folder or self.project, 'CLAUDE.md'), 'w') as f:
            f.write('# p\n\n## Kits\n' + ''.join(line + '\n' for line in lines))

    def run_raw(self, stdin):
        p = subprocess.run([PYTHON, '-I', KIT_OFFER_HOOK], input=stdin, capture_output=True, text=True,
                           encoding='utf-8', timeout=30, env=dict(CLEAN_ENV, HOME=self.home, USERPROFILE=self.home))
        return p.returncode, p.stdout

    def run_hook(self, rows, **extra):
        with open(self.path, 'w') as f:
            f.writelines(json.dumps(row) + '\n' for row in rows)
        payload = {'transcript_path': self.path, 'cwd': self.project, 'stop_hook_active': False, **extra}
        return self.run_raw(json.dumps(payload))

    def reason(self, *kits):
        return self.KIT_REASON.format('; '.join(f'{name} (applies when: {sentence})' for name, sentence in kits))

    def assert_holds(self, result, reason):
        code, out = result
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {'decision': 'block', 'reason': reason})

    def assert_quiet(self, result):
        self.assertEqual(result, (0, ''))

    def test_holds_a_first_turn_that_reviews_and_names_the_full_path(self):
        install_kit(self.home)
        self.assert_holds(self.run_hook(REVIEW_TURN), self.reason(('standin', self.applies_when)))

    def test_says_nothing_with_no_path_named(self):
        install_kit(self.home)
        self.assert_quiet(self.run_hook(REVIEW_TURN[:-1] + [say('Three directions: ...')]))

    def test_says_nothing_on_the_direct_path(self):
        install_kit(self.home)
        self.assert_quiet(self.run_hook(REVIEW_TURN[:-1] + [say('**Path: Direct**, a docs edit.')]))

    def test_a_lower_case_full_path_is_no_path_naming(self):
        install_kit(self.home)
        self.assert_quiet(self.run_hook(REVIEW_TURN[:-1] + [say('Print the full path of the file.')]))

    def test_each_path_wording_holds(self):
        install_kit(self.home)
        for text in ('Path: **Small**', '**Path:** Full', 'Path: Full', 'This takes the Small path.',
                     'A Small-path change.'):
            with self.subTest(text=text):
                self.assert_holds(self.run_hook(REVIEW_TURN[:-1] + [say(text)]),
                                  self.reason(('standin', self.applies_when)))

    def test_a_kits_line_settles_it(self):
        install_kit(self.home)
        for rows in (REVIEW_TURN + [say('Kits: none fit')],
                     REVIEW_TURN[:-1] + [say('Path: Full\n**Kits:** standin offered')]):
            with self.subTest(rows=rows[-1]):
                self.assert_quiet(self.run_hook(rows))

    def test_a_kits_line_quoted_mid_sentence_is_no_decision(self):
        install_kit(self.home)
        self.assert_holds(self.run_hook(REVIEW_TURN + [say('I should write the line `Kits: none fit`.')]),
                          self.reason(('standin', self.applies_when)))

    def test_an_offer_settles_it(self):
        install_kit(self.home)
        for offer in (tool_row('mcp__ccd_turn__wrap_up', recap='r', ask='Use the kit?',
                           actions=[{'label': 'Use it'}, {'label': 'Not now'}]),
                      tool_row('AskUserQuestion', questions=[{'question': 'q', 'options': [{'label': 'Never here'}]}])):
            with self.subTest(offer=offer['message']['content'][0]['name']):
                self.assert_quiet(self.run_hook(REVIEW_TURN + [offer]))

    def test_reading_the_kit_rules_is_no_decision(self):
        install_kit(self.home)
        rows = REVIEW_TURN + [tool_row('Read', file_path='/h/.claude/docs/kits.md'),
                              tool_row('Bash', command='cat ~/.claude/docs/kits.md')]
        self.assert_holds(self.run_hook(rows), self.reason(('standin', self.applies_when)))

    def test_a_project_that_names_the_kit_is_left_alone(self):
        install_kit(self.home)
        for lines in (('- standin',), ('- standin [alpha]', '  - serve: x'), ('- standin: declined, not here',)):
            with self.subTest(lines=lines):
                self.kits_section(*lines)
                self.assert_quiet(self.run_hook(REVIEW_TURN))

    def test_only_lines_under_the_kits_heading_count(self):
        install_kit(self.home)
        with open(f'{self.project}/CLAUDE.md', 'w') as f:
            f.write('## Other\n- standin\n\n## Kits\n- pages\n  - standin: x\n\n## After\n- standin\n')
        self.assert_holds(self.run_hook(REVIEW_TURN), self.reason(('standin', self.applies_when)))

    def test_names_only_the_undecided_kit(self):
        install_kit(self.home)
        install_kit(self.home, 'other', applies_when='Other.')
        self.kits_section('- standin: declined')
        self.assert_holds(self.run_hook(REVIEW_TURN), self.reason(('other', 'Other.')))

    def test_names_every_undecided_kit_in_list_order(self):
        install_kit(self.home)
        install_kit(self.home, 'other', applies_when='Other.')
        self.assert_holds(self.run_hook(REVIEW_TURN),
                          self.reason(('other', 'Other.'), ('standin', self.applies_when)))

    def test_reads_the_repo_root_from_a_subfolder(self):
        install_kit(self.home)
        os.makedirs(f'{self.project}/.git')
        os.makedirs(f'{self.project}/web')
        self.kits_section('- standin')
        self.assert_quiet(self.run_hook(REVIEW_TURN, cwd=f'{self.project}/web'))

    def test_without_a_repo_reads_the_cwd_only(self):
        install_kit(self.home)
        self.kits_section('- standin', folder=self.home)
        self.assert_holds(self.run_hook(REVIEW_TURN), self.reason(('standin', self.applies_when)))

    def test_a_plan_start_makes_no_offer(self):
        install_kit(self.home)
        first = user('Background (from the session that started this one):\n'
                     'Implement docs/superpowers/plans/2026-12-18-x.md')
        self.assert_quiet(self.run_hook([first] + REVIEW_TURN[1:]))

    def test_a_handoff_start_makes_no_offer(self):
        install_kit(self.home)
        text = 'Task:\nHandoff 2: carry on.\n\nPath: Full.'
        for first in (user(text), user([{'type': 'text', 'text': text}])):
            with self.subTest(content=type(first['message']['content']).__name__):
                self.assert_quiet(self.run_hook([first] + REVIEW_TURN[1:]))

    def test_a_forks_copied_first_row_exempts_nothing(self):
        install_kit(self.home)
        copied = dict(user('Implement docs/superpowers/plans/2026-12-18-x.md'), sessionId='other')
        rows = [copied] + [dict(row, sessionId='session') for row in REVIEW_TURN]
        self.assert_holds(self.run_hook(rows), self.reason(('standin', self.applies_when)))

    def test_says_nothing_while_a_stop_hook_is_active(self):
        install_kit(self.home)
        self.assert_quiet(self.run_hook(REVIEW_TURN, stop_hook_active=True))

    def test_says_nothing_with_no_kit_installed(self):
        self.assert_quiet(self.run_hook(REVIEW_TURN))

    def test_a_missing_or_failing_kit_script_ends_the_turn(self):
        install_kit(self.home)
        script = f'{self.home}/.claude/scripts/kit.py'
        os.remove(script)
        self.assert_quiet(self.run_hook(REVIEW_TURN))
        for body in ('import sys\nsys.exit(1)\n', "print('not json')\n"):
            with self.subTest(body=body):
                with open(script, 'w') as f:
                    f.write(body)
                self.assert_quiet(self.run_hook(REVIEW_TURN))

    def test_a_broken_line_before_the_path_naming_is_skipped(self):
        install_kit(self.home)
        lines = [json.dumps(row) + '\n' for row in REVIEW_TURN]
        with open(self.path, 'w') as f:
            f.writelines(lines[:1] + ['{"type": "assistant", "Path: Full" not json\n', '["assistant", "Path: Full"]\n']
                         + lines[1:])
        payload = {'transcript_path': self.path, 'cwd': self.project, 'stop_hook_active': False}
        self.assert_holds(self.run_raw(json.dumps(payload)), self.reason(('standin', self.applies_when)))

    def test_an_unreadable_transcript_ends_the_turn(self):
        install_kit(self.home)
        missing = f'{self.home}/missing.jsonl'
        self.assert_quiet(self.run_raw(json.dumps({'transcript_path': missing, 'cwd': self.project,
                                                   'stop_hook_active': False})))
        self.assert_quiet(self.run_raw('not json'))

    def test_a_payload_with_no_string_cwd_ends_the_turn(self):
        install_kit(self.home)
        self.assert_quiet(self.run_hook(REVIEW_TURN, cwd=None))


class ContextCapHook(unittest.TestCase):
    CAP_REASON = ('Context is {}K, past the {}K cap. Before ending this turn, draft the handoff and offer it with a '
                  'button labelled "Hand off": in the next-step box, or in a question where there is no box. A skip '
                  'means not now.')
    COMPACT_REASON = ('Context is {}K, past {}K. Before ending this turn, offer compaction or the handoff, with '
                      'buttons labelled "Compact" and "Hand off": in the next-step box, or in a question where there '
                      'is no box. A skip means not now.')
    COMPACTION = {'type': 'user', 'isCompactSummary': True, 'message': {'role': 'user', 'content': 'summary'}}

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='context-cap-test-')
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.path = os.path.join(self.root, 'session.jsonl')
        self.ids = 0

    def assistant(self, tokens, *content, usage=None, model='claude-opus-5-5'):
        self.ids += 1
        usage = usage or {'input_tokens': tokens, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0,
                          'output_tokens': 1}
        return {'type': 'assistant', 'message': {'id': f'msg_{self.ids}', 'model': model, 'usage': usage,
                                                 'content': list(content)}}

    @staticmethod
    def call(name, **tool_input):
        return {'type': 'tool_use', 'id': f'toolu_{name}', 'name': name, 'input': tool_input}

    def wrap_up(self, *labels, ask='Hand off now?'):
        return self.call('mcp__ccd_turn__wrap_up', recap='r', ask=ask, actions=[{'label': l} for l in labels])

    def write(self, rows):
        with open(self.path, 'w') as f:
            f.writelines(json.dumps(row) + '\n' for row in rows)

    def run_raw(self, stdin):
        p = subprocess.run([PYTHON, '-I', CONTEXT_CAP_HOOK], input=stdin, capture_output=True, text=True,
                           encoding='utf-8', timeout=30, env=CLEAN_ENV)
        return p.returncode, p.stdout

    def run_hook(self, rows, **extra):
        self.write(rows)
        return self.run_raw(json.dumps({'transcript_path': self.path, 'stop_hook_active': False, **extra}))

    def assert_holds(self, result, reason):
        code, out = result
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {'decision': 'block', 'reason': reason})

    def test_says_nothing_under_the_cap(self):
        self.assertEqual(self.run_hook([self.assistant(299_999)]), (0, ''))

    def test_holds_past_the_cap_with_no_offer(self):
        self.assert_holds(self.run_hook([self.assistant(377_400)]), self.CAP_REASON.format(377, 300))

    def test_says_nothing_within_the_step_after_an_offer(self):
        rows = [self.assistant(310_000, self.wrap_up('Yes, hand off')), self.assistant(359_000)]
        self.assertEqual(self.run_hook(rows), (0, ''))

    def test_holds_again_a_step_past_the_last_offer(self):
        rows = [self.assistant(310_000, self.wrap_up('Yes, hand off')), self.assistant(359_000),
                self.assistant(361_000)]
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(361, 300))

    def test_names_compaction_from_450k(self):
        self.assert_holds(self.run_hook([self.assistant(450_000)]), self.COMPACT_REASON.format(450, 450))

    def test_a_question_dialog_offer_counts(self):
        question = self.call('AskUserQuestion', questions=[{'question': 'Next?', 'options': [
            {'label': 'Handoff now'}, {'label': 'Keep going'}]}])
        self.assertEqual(self.run_hook([self.assistant(310_000, question)]), (0, ''))

    def test_a_handoff_call_counts(self):
        start = self.call('mcp__ccd_session__start_session', prompt='Handoff 1: carry on with task 4')
        self.assertEqual(self.run_hook([self.assistant(310_000, start)]), (0, ''))

    LEDGER_EDITS = ({'file_path': '/tmp/run.md', 'old_string': 'Open: x', 'new_string': '- Handoff 1: 12:00'},
                    {'file_path': '/tmp/run.md', 'old_string': 'Open: x', 'new_string': 'Next: plan the handoff'},
                    {'file_path': '/tmp/run.md', 'old_string': '- Handoff 1: 12:00\nOpen: x',
                     'new_string': '- Handoff 1: 12:00\nOpen: y'})

    def test_a_ledger_handoff_line_edit_counts(self):
        self.assertEqual(self.run_hook([self.assistant(310_000, self.call('Edit', **self.LEDGER_EDITS[0]))]), (0, ''))

    def test_a_ledger_handoff_line_echo_counts(self):
        echo = self.call('Bash', command="echo '- Handoff 1: 12:00' >> /tmp/run.md")
        self.assertEqual(self.run_hook([self.assistant(310_000, echo)]), (0, ''))

    def test_holds_when_a_grep_only_reads_a_handoff_line(self):
        grep = self.call('Bash', command="grep -n 'Handoff 1:' ~/.claude/workflow-archive/run.md")
        self.assert_holds(self.run_hook([self.assistant(310_000, grep)]), self.CAP_REASON.format(310, 300))

    def test_holds_when_an_edit_only_mentions_a_handoff_line(self):
        rows = [self.assistant(310_000, self.call('Edit', **self.LEDGER_EDITS[1]))]
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(310, 300))

    def test_holds_when_an_edit_keeps_an_old_handoff_line(self):
        rows = [self.assistant(310_000, self.call('Edit', **self.LEDGER_EDITS[2]))]
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(310, 300))

    def test_holds_when_only_the_question_text_mentions_a_handoff(self):
        rows = [self.assistant(310_000, self.wrap_up('Yes', 'No', ask='Ready for the hand-off?'))]
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(310, 300))

    def test_holds_again_after_a_compaction(self):
        rows = [self.assistant(310_000, self.wrap_up('Hand off')),
                self.COMPACTION,
                self.assistant(120_000), self.assistant(305_000)]
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(305, 300))

    def test_fable_names_compaction_from_650k(self):
        rows = [self.assistant(650_000, model='claude-fable-5-2')]
        self.assert_holds(self.run_hook(rows), self.COMPACT_REASON.format(650, 650))

    def test_a_switch_to_fable_lifts_the_cap(self):
        rows = [self.assistant(350_000), self.assistant(350_000, model='claude-fable-5-2')]
        self.assertEqual(self.run_hook(rows), (0, ''))

    def test_a_switch_from_fable_holds_at_300k(self):
        rows = [self.assistant(400_000, model='claude-fable-5-2'), self.assistant(400_000)]
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(400, 300))

    def test_an_offer_floor_survives_a_switch(self):
        rows = [self.assistant(480_000, self.wrap_up('Hand off')), self.assistant(520_000, model='claude-fable-5-2')]
        self.assertEqual(self.run_hook(rows), (0, ''))
        rows.append(self.assistant(531_000, model='claude-fable-5-2'))
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(531, 500))

    def test_a_compaction_on_fable_returns_to_its_cap(self):
        rows = [self.assistant(600_000, self.wrap_up('Hand off'), model='claude-fable-5-2'),
                self.COMPACTION,
                self.assistant(450_000, model='claude-fable-5-2')]
        self.assertEqual(self.run_hook(rows), (0, ''))
        rows.append(self.assistant(500_001, model='claude-fable-5-2'))
        self.assert_holds(self.run_hook(rows), self.CAP_REASON.format(500, 500))

    def test_a_row_with_no_string_model_takes_300k(self):
        missing = self.assistant(350_000)
        del missing['message']['model']
        for row in (missing, self.assistant(350_000, model=123)):
            self.assert_holds(self.run_hook([row]), self.CAP_REASON.format(350, 300))

    def test_says_nothing_when_already_continuing(self):
        self.assertEqual(self.run_hook([self.assistant(377_400)], stop_hook_active=True), (0, ''))

    def test_the_largest_own_iteration_is_the_context(self):
        def iteration(kind, tokens):
            return {'type': kind, 'input_tokens': tokens, 'cache_read_input_tokens': 0,
                    'cache_creation_input_tokens': 0, 'output_tokens': 1}
        usage = {'input_tokens': 1, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0,
                 'output_tokens': 1, 'iterations': [iteration('message', 100_000), iteration('message', 320_000),
                                                    iteration('advisor_message', 900_000)]}
        self.assert_holds(self.run_hook([self.assistant(0, usage=usage)]), self.CAP_REASON.format(320, 300))

    def test_iterations_with_no_own_message_are_no_context(self):
        usage = {'input_tokens': 400_000, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0,
                 'output_tokens': 1, 'iterations': [{'type': 'advisor_message', 'input_tokens': 400_000,
                                                     'output_tokens': 1}]}
        self.assertEqual(self.run_hook([self.assistant(0, usage=usage)]), (0, ''))

    def test_stays_silent_on_a_broken_or_empty_transcript(self):
        missing = os.path.join(self.root, 'missing.jsonl')
        self.assertEqual(self.run_raw(json.dumps({'stop_hook_active': False})), (0, ''))
        self.assertEqual(self.run_raw(json.dumps({'transcript_path': missing, 'stop_hook_active': False})), (0, ''))
        self.assertEqual(self.run_hook([]), (0, ''))
        with open(self.path, 'w') as f:
            f.write('{"type": "assistant", "message": {"usage": {"input_tokens": 400000\n{"usage"\n')
        self.assertEqual(self.run_raw(json.dumps({'transcript_path': self.path, 'stop_hook_active': False})), (0, ''))
        self.assertEqual(self.run_raw('not json'), (0, ''))

    @unittest.skipUnless(os.path.exists(REPORTER), 'the reporter is not installed beside the hooks')
    def test_the_copies_match_the_reporter(self):
        with open(CONTEXT_CAP_HOOK) as f:
            hook = f.read().splitlines()
        with open(REPORTER) as f:
            reporter = set(f.read().splitlines())
        for name in ('CONTEXT_CAP', 'FABLE_CAP', 'OFFER_STEP', 'COMPACT_AT', 'FABLE_COMPACT_AT', 'OFFER_LABEL',
                     'ASK_USER', 'WRAP_UP', 'START_SESSION', 'HANDOFF_MARKER', 'LEDGER_HANDOFF'):
            lines = [line for line in hook if line.startswith(f'{name} =')]
            self.assertEqual(len(lines), 1, name)
            self.assertIn(lines[0], reporter, name)
        modules = [load(REPORTER), load(CONTEXT_CAP_HOOK)]
        blocks = [self.call('Edit', **edit) for edit in self.LEDGER_EDITS] + [
            self.call('Bash', command="echo '- Handoff 1: 12:00' >> /tmp/run.md"),
            self.call('Bash', command="grep -n 'Handoff 1:' /tmp/run.md")]
        for block in blocks:
            self.assertEqual(modules[0].added_handoffs(block), modules[1].added_handoffs(block), block)
        for row in ({}, {'sessionId': 'abc'}, {'sessionId': 'other'}):
            self.assertEqual(modules[0].own_row(row, '/p/abc.jsonl'), modules[1].own_row(row, '/p/abc.jsonl'), row)
        for model in ('claude-fable-5-2', 'fable', 'claude-opus-5-5', '', '<synthetic>'):
            self.assertEqual(modules[0].on_model(model, 'fable'), modules[1].on_model(model, 'fable'), model)
        for model in ('claude-fable-5-2', 'claude-opus-5-5', '', None, 123):
            self.assertEqual(modules[0].caps(model), modules[1].caps(model), model)

    @unittest.skipUnless(os.path.exists(REPORTER), 'the reporter is not installed beside the hooks')
    def test_the_dispatch_and_kit_hooks_copies_match_the_reporter(self):
        with open(REPORTER, encoding='utf-8') as f:
            reporter = set(f.read().splitlines())
        reporter_module = load(REPORTER)
        for path, names in ((os.path.join(HOOKS_DIR, 'guard-agent-dispatch.py'), ('START_SESSION', 'HANDOFF_MARKER')),
                            (KIT_OFFER_HOOK, ('ASK_USER', 'WRAP_UP', 'HANDOFF_MARKER'))):
            with open(path, encoding='utf-8') as f:
                hook = f.read().splitlines()
            for name in names:
                lines = [line for line in hook if line.startswith(f'{name} =')]
                self.assertEqual(len(lines), 1, (path, name))
                self.assertIn(lines[0], reporter, (path, name))
            module = load(path)
            for row in ({}, {'sessionId': 'abc'}, {'sessionId': 'other'}):
                self.assertEqual(reporter_module.own_row(row, '/p/abc.jsonl'), module.own_row(row, '/p/abc.jsonl'),
                                 (path, row))
            for content in ('text', [{'text': 'a'}, {'type': 'image'}, 'b', {'text': 5}], None, 5):
                self.assertEqual(reporter_module.result_texts(content), module.result_texts(content), (path, content))

    @unittest.skipUnless(os.path.exists(REPORTER), 'the reporter is not installed beside the hooks')
    def test_the_msys_drive_copy_matches_the_reporter(self):
        with open(REPORTER, encoding='utf-8') as f:
            reporter = set(f.read().splitlines())
        for hook in (GUARD, os.path.join(HOOKS_DIR, 'guard-agent-dispatch.py'),
                     os.path.join(HOOKS_DIR, 'remind-context-cap.py'), KIT_OFFER_HOOK):
            with open(hook, encoding='utf-8') as f:
                lines = [line for line in f.read().splitlines() if line.startswith('MSYS_DRIVE = ')]
            self.assertEqual(len(lines), 1, hook)
            self.assertIn(lines[0], reporter, hook)


    def test_the_kit_hooks_copies_match_the_other_hooks(self):
        self.assertEqual(definition('first_user_row', KIT_OFFER_HOOK),
                         definition('first_user_row', os.path.join(HOOKS_DIR, 'guard-agent-dispatch.py')))
        self.assertEqual(definition('offer_labels', KIT_OFFER_HOOK), definition('offer_labels', CONTEXT_CAP_HOOK))

    def test_the_native_drive_copies_match_the_commit_guard(self):
        for hook in ('guard-agent-dispatch.py', 'remind-context-cap.py', 'remind-kit-offer.py'):
            self.assertEqual(definition('native_drive', os.path.join(HOOKS_DIR, hook)),
                             definition('native_drive', GUARD), hook)


if __name__ == '__main__':
    unittest.main()
