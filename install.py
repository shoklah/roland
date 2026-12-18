"""Installs this repo's workflow files into $HOME/.claude, one step at a time, and rolls them back.

Usage: /usr/bin/python3 -I install.py {snapshot|agents|section|scripts|docs|skills|hooks|rollback SNAPSHOT_DIR}

  snapshot   Copies settings.json, CLAUDE.md and hooks/ from ~/.claude into a new folder,
             ~/.agents/backups/<YYYY-MM-DD-HHMM>-workflow/, and prints its path. Missing files are
             noted, not copied. If that folder already exists, a suffix -2, -3... is added; an
             existing folder is never written into.
  agents     Copies agents/*.md into ~/.claude/agents/.
  section    Puts claude-md/agentic-workflow.md between the agentic-workflow markers in
             ~/.claude/CLAUDE.md, appending the markers at the end when they are absent.
  scripts    Copies scripts/*.py into ~/.claude/scripts/.
  docs       Copies claude-md/kits.md, claude-md/plan-pairs.md and claude-md/replay.md into ~/.claude/docs/.
  skills     Copies skills/<name>/SKILL.md into ~/.claude/skills/<name>/.
  hooks      Copies hooks/* into ~/.claude/hooks/ and the hook tests into ~/.claude/hooks/tests/,
             then adds the Agent dispatch hook and the two Stop hooks (context cap, kit offer) to ~/.claude/settings.json,
             each once. On Windows it also sets env.CLAUDE_CODE_USE_POWERSHELL_TOOL to "0" unless already set.
  rollback   Restores what the snapshot holds, removes settings.json or CLAUDE.md if the snapshot
             found none, and removes every file install copies that the snapshot doesn't hold.
             Other files stay.

Every write goes through a temp file in the same folder and a rename. Invalid input stops with
exit 2 before anything is written.
"""
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time

WINDOWS = os.name == 'nt'
# Copied from scripts/workflow-report.py, since install.py can't import it: keep them the same.
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users


# Copied from scripts/workflow-report.py, since install.py can't import it: keep them the same.
def norm_path(path, windows=WINDOWS):
    """path as this OS compares it: unchanged off Windows; on Windows with each \\ as /, a leading Git Bash drive
    (/c) as c: and casefolded. For comparing only: output prints a path as read."""
    if not windows:
        return path
    return MSYS_DRIVE.sub(r'\1:', path.replace('\\', '/')).casefold()


def python_word(executable=None, windows=WINDOWS):
    """The interpreter as a shell word for a command Git Bash runs: /usr/bin/python3 off Windows; on Windows the
    running Python (sys.executable when executable is None) with each \\ as /, in double quotes when it holds a space."""
    if not windows:
        return '/usr/bin/python3'
    word = (sys.executable if executable is None else executable).replace('\\', '/')
    return '"%s"' % word if ' ' in word else word


REPO = os.path.dirname(os.path.abspath(__file__))
START = '<!-- agentic-workflow:start -->'
END = '<!-- agentic-workflow:end -->'
DISPATCH_COMMAND = python_word() + ' -I "$HOME/.claude/hooks/guard-agent-dispatch.py"'
DISPATCH_GROUP = {'matcher': 'Agent', 'hooks': [{'type': 'command', 'command': DISPATCH_COMMAND, 'timeout': 10}]}
CONTEXT_CAP_COMMAND = python_word() + ' -I "$HOME/.claude/hooks/remind-context-cap.py"'
CONTEXT_CAP_GROUP = {'hooks': [{'type': 'command', 'command': CONTEXT_CAP_COMMAND, 'timeout': 10}]}
KIT_OFFER_COMMAND = python_word() + ' -I "$HOME/.claude/hooks/remind-kit-offer.py"'
KIT_OFFER_GROUP = {'hooks': [{'type': 'command', 'command': KIT_OFFER_COMMAND, 'timeout': 10}]}
HOOK_GROUPS = (('PreToolUse', 'guard-agent-dispatch.py', DISPATCH_GROUP),
               ('Stop', 'remind-context-cap.py', CONTEXT_CAP_GROUP),
               ('Stop', 'remind-kit-offer.py', KIT_OFFER_GROUP))
HOOK_TESTS = ['test_hooks.py', 'test_dispatch.py', 'settings-snippet.json']
SNAPSHOT_MARK = 'snapshot.json'
SNAPSHOT_ITEMS = ['settings.json', 'CLAUDE.md', 'hooks']
POWERSHELL_TOOL = 'CLAUDE_CODE_USE_POWERSHELL_TOOL'
USAGE = 'usage: install.py {snapshot|agents|section|scripts|docs|skills|hooks|rollback SNAPSHOT_DIR}'


class Stop(Exception):
    """Invalid input: report it and exit 2 without writing anything."""


def home_folder(environ, windows=WINDOWS, profile=None):
    """The home folder install writes under: HOME off Windows, which must be absolute; on Windows the profile folder
    Claude Code uses, refusing a HOME that names another folder, where Git Bash's ~ would lead elsewhere."""
    if not windows:
        home = environ.get('HOME', '')
        if not home or not os.path.isabs(home):
            raise Stop('HOME must be an absolute path')
        return home
    profile = os.path.expanduser('~') if profile is None else profile
    if 'HOME' in environ and norm_path(environ['HOME'], True) != norm_path(profile, True):
        raise Stop('HOME (%s) and USERPROFILE (%s) name different folders' % (environ['HOME'], profile))
    return profile


def local_text(data, windows=WINDOWS):
    """Copied text as this machine runs it: unchanged off Windows; on Windows with /usr/bin/python3 as python_word."""
    if not windows:
        return data
    return data.replace(b'/usr/bin/python3', python_word(windows=windows).encode('utf-8'))


def repo_files(folder, suffix='', dirs=False):
    path = os.path.join(REPO, folder)
    kind = os.path.isdir if dirs else os.path.isfile
    return sorted(f for f in os.listdir(path)
                  if f.endswith(suffix) and not f.startswith('.') and kind(os.path.join(path, f)))


def install_plan():
    """For each copying step, its (repo source, target relative to ~/.claude) pairs."""
    def pairs(source_folder, names, target_folder):
        return [(os.path.join(REPO, source_folder, f), os.path.join(target_folder, f)) for f in names]
    return {
        'agents': pairs('agents', repo_files('agents', '.md'), 'agents'),
        'scripts': pairs('scripts', repo_files('scripts', '.py'), 'scripts'),
        'docs': pairs('claude-md', ['kits.md', 'plan-pairs.md', 'replay.md'], 'docs'),
        'skills': pairs('skills', [os.path.join(n, 'SKILL.md') for n in repo_files('skills', dirs=True)], 'skills'),
        'hooks': (pairs('hooks', repo_files('hooks'), 'hooks')
                  + pairs('tests', HOOK_TESTS, os.path.join('hooks', 'tests'))),
    }


def write_atomic(path, data, mode):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=folder, prefix='.' + os.path.basename(path) + '.')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def copy_atomic(source, target, transform=None):
    with open(source, 'rb') as f:
        data = f.read()
    if transform:
        data = transform(data)
    write_atomic(target, data, stat.S_IMODE(os.stat(source).st_mode))


def write_text(path, text):
    mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else 0o644
    write_atomic(path, text.encode('utf-8'), mode)


def rewrites(step, source):
    """Whether step copies source through local_text. Python files stay bytes: their /usr/bin/python3 is docstring
    text, not a command this machine runs."""
    return step in ('agents', 'docs', 'skills') or source.endswith('.sh')


def copy_into(claude, step):
    for source, relative in install_plan()[step]:
        target = os.path.join(claude, relative)
        copy_atomic(source, target, local_text if rewrites(step, source) else None)
        print('installed ' + os.path.join(claude, relative))


def snapshot(home, claude):
    backups = os.path.join(home, '.agents', 'backups')
    os.makedirs(backups, exist_ok=True)
    base = os.path.join(backups, time.strftime('%Y-%m-%d-%H%M') + '-workflow')
    folder, n = base, 1
    while True:
        try:
            os.mkdir(folder)
            break
        except FileExistsError:
            n += 1
            folder = '%s-%d' % (base, n)
    had = {}
    for item in SNAPSHOT_ITEMS:
        source = os.path.join(claude, item)
        had[item] = os.path.exists(source)
        if os.path.isdir(source):
            shutil.copytree(source, os.path.join(folder, item), symlinks=True)
        elif had[item]:
            shutil.copy2(source, os.path.join(folder, item))
    mark = {'had': had, 'taken': time.strftime('%Y-%m-%dT%H:%M:%S')}
    with open(os.path.join(folder, SNAPSHOT_MARK), 'w', encoding='utf-8') as f:
        f.write(json.dumps(mark, indent=2) + '\n')
    print(folder)


def section(claude):
    path = os.path.join(claude, 'CLAUDE.md')
    with open(os.path.join(REPO, 'claude-md', 'agentic-workflow.md'), encoding='utf-8') as f:
        body = local_text(f.read().encode('utf-8')).decode('utf-8')
    if not body.endswith('\n'):
        body += '\n'
    block = START + '\n' + body + END
    text = ''
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            text = f.read()
    starts, ends = text.count(START), text.count(END)
    if starts == 0 and ends == 0:
        if text and not text.endswith('\n'):
            text += '\n'
        text = text + ('\n' if text else '') + block + '\n'
    elif starts == 1 and ends == 1 and text.index(START) < text.index(END):
        before, rest = text.split(START, 1)
        text = before + block + rest.split(END, 1)[1]
    else:
        raise Stop('%s: expected one %s marker before one %s marker, found %d start and %d end markers'
                   % (path, START, END, starts, ends))
    write_text(path, text)
    print('updated ' + path)


def load_settings(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding='utf-8') as f:
            settings = json.load(f)
    except (ValueError, UnicodeDecodeError) as e:
        raise Stop('%s is not valid JSON: %s' % (path, e))
    if not isinstance(settings, dict):
        raise Stop('%s does not hold a JSON object' % path)
    hooks = settings.get('hooks', {})
    if not isinstance(hooks, dict):
        raise Stop('%s: "hooks" is not an object' % path)
    for event, _, _ in HOOK_GROUPS:
        if not isinstance(hooks.get(event, []), list):
            raise Stop('%s: "hooks.%s" is not a list' % (path, event))
    return settings


def has_hook(groups, script, matcher=None):
    # A group running the script counts even after the owner edits its timeout, path or quoting.
    for group in groups:
        if isinstance(group, dict) and group.get('matcher') == matcher and isinstance(group.get('hooks'), list):
            for hook in group['hooks']:
                if isinstance(hook, dict) and script in str(hook.get('command', '')):
                    return True
    return False


def hooks(claude):
    path = os.path.join(claude, 'settings.json')
    settings = load_settings(path)
    if WINDOWS and not isinstance(settings.get('env', {}), dict):
        raise Stop('%s: "env" is not an object' % path)
    copy_into(claude, 'hooks')
    events = settings.setdefault('hooks', {})
    missing = [(event, group) for event, script, group in HOOK_GROUPS
               if not has_hook(events.get(event, []), script, group.get('matcher'))]
    changed = bool(missing)
    if WINDOWS:
        # Claude Code on Windows would otherwise run commands in PowerShell, which can't run the workflow's commands.
        env = settings.setdefault('env', {})
        changed = changed or POWERSHELL_TOOL not in env
        env.setdefault(POWERSHELL_TOOL, '0')
    if not changed:
        print('unchanged ' + path + ' (Agent and Stop hooks already present)')
        return
    for event, group in missing:
        events.setdefault(event, []).append(group)
    write_text(path, json.dumps(settings, indent=2, ensure_ascii=False) + '\n')
    print('updated ' + path)


def rollback(claude, folder):
    folder = os.path.abspath(folder)
    try:
        with open(os.path.join(folder, SNAPSHOT_MARK), encoding='utf-8') as f:
            had = json.load(f)['had']
        missing = [item for item in SNAPSHOT_ITEMS
                   if not isinstance(had.get(item), bool) or (had[item] and not os.path.exists(os.path.join(folder, item)))]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Stop('%s is not a snapshot made by install.py snapshot: %s' % (folder, e))
    if missing:
        raise Stop('%s is not a complete snapshot: missing %s' % (folder, ', '.join(missing)))
    kept = set()
    for item in ('settings.json', 'CLAUDE.md'):
        target = os.path.join(claude, item)
        if had[item]:
            copy_atomic(os.path.join(folder, item), target)
            print('restored ' + target)
        elif os.path.exists(target):
            os.unlink(target)
            print('removed ' + target)
    if had['hooks']:
        saved = os.path.join(folder, 'hooks')
        for dirpath, _, files in os.walk(saved):
            for name in files:
                relative = os.path.join('hooks', os.path.relpath(os.path.join(dirpath, name), saved))
                copy_atomic(os.path.join(dirpath, name), os.path.join(claude, relative))
                kept.add(relative)
                print('restored ' + os.path.join(claude, relative))
    for relative in (rel for step in install_plan().values() for _, rel in step):
        target = os.path.join(claude, relative)
        if relative not in kept and os.path.lexists(target):
            os.unlink(target)
            print('removed ' + target)


def main(argv):
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    commands = {'snapshot': 0, 'agents': 0, 'section': 0, 'scripts': 0, 'docs': 0, 'skills': 0, 'hooks': 0, 'rollback': 1}
    if not argv or argv[0] not in commands or len(argv) != 1 + commands[argv[0]]:
        print(USAGE, file=sys.stderr)
        return 2
    command = argv[0]
    try:
        home = home_folder(os.environ)
        claude = os.path.join(home, '.claude')
        if command == 'snapshot':
            snapshot(home, claude)
        elif command in ('agents', 'scripts', 'docs', 'skills'):
            copy_into(claude, command)
        elif command == 'section':
            section(claude)
        elif command == 'hooks':
            hooks(claude)
        else:
            rollback(claude, argv[1])
    except Stop as e:
        print('install.py: ' + str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
