"""PreToolUse hook: stop Bash commands that would commit directly to main or master.

Answers "ask", so you approve or refuse in the permission prompt. Nothing Claude can type skips that
prompt. In bypassPermissions mode, where the docs don't promise a prompt, it answers "deny".
It says nothing about every other command, so the normal permission flow and any other hooks carry on.

It only reads the command text, so it can't see commits made inside scripts or other programs.
If the hook itself breaks, the command goes ahead: a bug here must not stop all Bash use.
"""
import json
import os
import re
import shlex
import subprocess
import sys

WINDOWS = os.name == 'nt'
# Copied from scripts/workflow-report.py, since hooks can't import it: keep them the same.
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users
PROTECTED = {'main', 'master'}
OPERATORS = set(';&|()\n')
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh'}
SHELL_WORDS = {'if', 'then', 'elif', 'else', 'fi', 'do', 'done', 'while', 'until', '{', '}', '!'}
OPENERS = {'if', 'do', '{'}
CLOSERS = {'fi', 'done', '}'}
PREFIX_COMMANDS = {'command', 'builtin', 'exec', 'nohup', 'time', 'sudo'}
GIT_LOCATION_VARS = {'GIT_DIR', 'GIT_WORK_TREE'}
GIT_OPTIONS_WITH_VALUE = {'-c', '--namespace', '--config-env', '--super-prefix'}
# A # comment with the blank, operator or line continuation before it that makes # start a word, a single- or
# double-quoted string, an escaped character, or the >& or <& of a redirect, read left to right.
SHELL_TEXT = re.compile(r'''(?:^|[\s;&|()])(?:\\\n)*#[^\n]*|'[^']*'|"(?:[^"\\]|\\.)*"|\\.|[<>]&''', re.S)
HEREDOC = re.compile(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1")
ASSIGNMENT = re.compile(r'^([A-Za-z_]\w*)=')
VARIABLE = re.compile(r'\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))')
DECLARATIONS = {'export', 'readonly', 'declare', 'typeset', 'local'}
MENTIONS_GIT_COMMIT = re.compile(r'\bgit\b.*\bcommit\b', re.S)
UNKNOWN = object()  # A folder or branch that can't be worked out from the command text.


def strip_heredoc_bodies(command):
    lines = command.split('\n')
    kept = []
    i = 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        for match in HEREDOC.finditer(line):
            for j in range(i, len(lines)):
                if lines[j].lstrip('\t') == match.group(2):
                    i = j + 1
                    break
    return '\n'.join(kept)


def drop_continuations_and_redirect_ands(match):
    """The shell drops a backslash-newline outside single quotes before it reads words. The & of an unescaped >& or <&
    redirect (2>&1) neither ends the command nor sends it to the background; &> keeps its &, as dash reads `cmd &>f`
    as `cmd &`. A comment is dropped up to its newline, keeping the character before it."""
    text = match.group()
    if '#' in text and text[0] not in '\'"' and text != '\\#':
        return '' if text[0] in '#\\' else text[0]
    if text[0] == "'":
        return text
    if text[0] == '"':
        return re.sub(r'\\.', drop_continuations_and_redirect_ands, text, flags=re.S)
    if text[0] in '<>':
        return text[0]
    return '' if text == '\\\n' else text


def split_commands(command):
    """Yield one word list per simple command, '(' and ')' for subshells, and the other operator characters between
    them as one string, such as '&&', '|' or ';\n'."""
    command = SHELL_TEXT.sub(drop_continuations_and_redirect_ands, command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|()\n')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    lexer.commenters = ''
    words, operator = [], ''
    for token in lexer:
        if token and set(token) <= OPERATORS:
            if words:
                yield words
                words = []
            # Blanks split `&& \n` into two tokens, but the shell reads one operator.
            for part in re.split(r'([()])', token):
                if part in ('(', ')'):
                    if operator:
                        yield operator
                        operator = ''
                    yield part
                else:
                    operator += part
        else:
            if operator:
                yield operator
                operator = ''
            words.append(token)
    if words:
        yield words
    if operator:
        yield operator


def command_name(word):
    """The base name a command word runs, on Windows without a trailing .exe, since git.exe runs git there."""
    name = os.path.basename(word)
    return name[:-4] if WINDOWS and name.lower().endswith('.exe') else name


def strip_prefixes(words):
    """Drop what can sit before the real command. Returns (words, git_location_was_overridden)."""
    overridden = False
    i = 0
    while i < len(words):
        word = words[i]
        base = command_name(word)
        assignment = ASSIGNMENT.match(word)
        if word in SHELL_WORDS:
            i += 1
        elif assignment:
            overridden = overridden or assignment.group(1) in GIT_LOCATION_VARS
            i += 1
        elif base == 'env':
            i += 1
            while i < len(words) and words[i].startswith('-'):
                i += 2 if words[i] == '-u' else 1
        elif base in PREFIX_COMMANDS:
            i += 1
            while i < len(words) and words[i].startswith('-'):
                i += 1
        elif base == 'timeout':
            i += 1
            while i < len(words) and words[i].startswith('-'):
                i += 1
            i += 1  # The duration.
        else:
            break
    return words[i:], overridden


def expand(text, variables):
    """Fill in $NAME and ${NAME} from earlier in this command. Returns UNKNOWN if any value can't be worked out."""
    known = True

    def fill(match):
        nonlocal known
        name = match.group(1) or match.group(2)
        value = os.path.expanduser('~') if name == 'HOME' else variables.get(name, UNKNOWN)
        if value is UNKNOWN:
            known = False
            return ''
        return value

    filled = VARIABLE.sub(fill, text)
    return filled if known and not re.search(r'[$`]', filled) else UNKNOWN


def record_assignments(words, variables):
    for word in words:
        assignment = ASSIGNMENT.match(word)
        if assignment:
            variables[assignment.group(1)] = expand(word[assignment.end():], variables)


def native_drive(path):
    """path with a leading Git Bash drive (/c) as C: on Windows, and a bare /c as the root C:/ (C: alone is the
    drive's current folder), so it resolves like the native path; unchanged elsewhere."""
    if not WINDOWS:
        return path
    return MSYS_DRIVE.sub(lambda drive: drive.group(1).upper() + (':' if drive.end() < len(path) else ':/'), path)


def resolve(base, path, variables, physical=False):
    path = expand(path, variables)
    if path is UNKNOWN:
        return UNKNOWN
    path = native_drive(path)
    if path == '~' or path.startswith('~/'):
        path = os.path.expanduser('~') + path[1:]
    # On Windows a path still rooted at / is a Git Bash mount (/tmp), which native Python can't find.
    if re.search(r'[*?]', path) or path == '-' or (WINDOWS and path.startswith('/')):
        return UNKNOWN
    if not os.path.isabs(path):
        if base is UNKNOWN:
            return UNKNOWN
        path = os.path.join(base, path)
    # Bash fails a cd to a folder that isn't there and stays put, and a folder the command makes later may be on any branch.
    # It also fails when a `..` follows a missing folder or a file, so each folder before a `..` must exist too.
    seps = re.escape(os.sep + (os.altsep or ''))
    for end in [m.start() for m in re.finditer(rf'(?<=[{seps}])\.\.(?=[{seps}]|$)', path)] + [len(path)]:
        folder = os.path.normpath(path[:end])
        if not (os.path.isdir(folder) and os.access(folder, os.X_OK)):
            return UNKNOWN
    # git's -C changes folder physically, so a `..` after a symlink leaves the link's target; on Windows realpath collapses `..` first, as Windows does.
    if physical:
        path = os.path.realpath(path)
        return path if os.path.isdir(path) and os.access(path, os.X_OK) else UNKNOWN
    return os.path.normpath(path)


def run_git(folder, *args):
    # Git variables inherited from the harness must not redirect these lookups.
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        return subprocess.run(['git', '-C', folder, *args], capture_output=True, text=True, encoding='utf-8', timeout=5, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


def git_output(folder, *args):
    result = run_git(folder, *args)
    return result.stdout.strip() if result and result.returncode == 0 else None


def parse_git(args, folder, variables):
    """Returns (folder, subcommand, rest). The folder is UNKNOWN when options move git elsewhere."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == '-C' and i + 1 < len(args):
            folder = resolve(folder, args[i + 1], variables, physical=True)
            i += 2
        elif arg in ('--git-dir', '--work-tree'):
            folder = UNKNOWN
            i += 2
        elif arg.startswith(('--git-dir=', '--work-tree=')):
            folder = UNKNOWN
            i += 1
        elif arg in GIT_OPTIONS_WITH_VALUE:
            i += 2
        elif arg.startswith('-'):
            i += 1
        else:
            return folder, arg, args[i + 1:]
    return folder, None, []


def switch_target(subcommand, rest, folder):
    """The branch a checkout or switch lands on, or None if it stays on the current one."""
    creating = {'checkout': ('-b', '-B', '--orphan'), 'switch': ('-c', '-C', '--create', '--force-create', '--orphan')}
    for i, arg in enumerate(rest):
        if arg in creating[subcommand] and i + 1 < len(rest):
            return rest[i + 1]
    if '--' in rest:
        return None  # "git checkout main -- file" restores a file and stays put.
    names = [arg for arg in rest if not arg.startswith('-')]
    if not names:
        return None
    is_branch = run_git(folder, 'rev-parse', '-q', '--verify', f'refs/heads/{names[0]}')
    return names[0] if is_branch and is_branch.returncode == 0 else None


def stop_reason(command, folder, switched=None, variables=None):
    """Returns why this command should stop, or None if it is fine."""
    switched = {} if switched is None else switched
    variables = {} if variables is None else variables
    return walk(command, folder, switched, variables)[0]


def walk(command, folder, switched, variables):
    """Returns why this command should stop (or None) and the folder it ends in."""
    stack = []
    # after: the operator before this command means it may not run or may run in a subshell. moved: the last command
    # changed the folder. depth: the if, do and { } open around this command. listed: the folder and the switched
    # branches the && / || list holding this command started with, since bash sends a whole list behind a & to the
    # background. unsure: a checkout after &&, || or a pipe, or inside if, do or { }, which counts only while its &&
    # chain goes on.
    after, moved, depth, listed, unsure = False, False, 0, (folder, dict(switched)), False
    for item in split_commands(strip_heredoc_bodies(command)):
        if item == '(':
            # A branch is repository state, so a checkout in the subshell stays after it. A $( ) sits inside a command,
            # so the command's after and moved carry over it.
            stack.append((folder, dict(variables), moved, listed))
            continue
        if item == ')':
            if stack:
                # In place, since an eval shares this dict with the shell that runs it.
                folder, saved, moved, listed = stack.pop()
                variables.clear()
                variables.update(saved)
            if unsure:
                switched[UNKNOWN] = UNKNOWN
            continue
        if isinstance(item, str):
            # A | left once newlines, && and || are gone is a pipe (|, |&): a folder change before one ran in a
            # subshell. Any other & is a background job (&, zsh's &| and &;), its list's folder changes in a subshell.
            # After a pipe, && or || the next command may run in a subshell or not at all; after a background & it runs
            # here. A list ends at a background &, a ; or a newline, but not inside a block, which ends it at its close.
            # A checkout in a list may not be done yet behind a & or before a pipe, and has failed after a ||.
            ops = item.replace('\n', '')
            rest = ops.replace('&&', '').replace('||', '')
            background = '&' in rest.replace('|&', '')
            if (moved and '|' in rest) or (background and folder != listed[0]):
                folder = UNKNOWN
            if (('|' in ops or background) and switched != listed[1]) or (unsure and ops != '&&'):
                switched[UNKNOWN] = UNKNOWN
            if not depth and (background or ';' in ops or not ops):
                listed = (folder, dict(switched))
            after = '|' in item or '&&' in item
            moved = False
            continue
        words, overridden = strip_prefixes(item)
        # Counted before the assignments-only skip, since an opener on a line of its own is an item with no command. A
        # shell word after an assignment or a prefix command other than time (`command -v fi`) is an argument, and
        # `function f {` and `coproc p {` hide their { behind the command's name.
        for word in item[:len(item) - len(words)]:
            if word not in SHELL_WORDS and word != 'time' and not word.startswith('-'):
                break
            depth += (word in OPENERS) - (word in CLOSERS)
        if words[:1] in (['function'], ['coproc']) and '{' in words:
            depth += 1
        before, before_switched = folder, dict(switched)
        if not words:
            # Only assignments, so they set shell variables. Before a command they would apply to that
            # command alone, after the shell has already expanded its arguments.
            record_assignments(item, variables)
            continue
        name = command_name(words[0])
        if name in DECLARATIONS:
            record_assignments(words[1:], variables)
        elif name in ('popd', 'chdir'):
            folder = UNKNOWN
        elif name in ('cd', 'pushd'):
            # A redirect or a comment ends the arguments; quotes are gone by now, so a cut that leaves no path may have
            # cut a quoted folder name, and the folder is unknown.
            args = words[1:]
            for i, word in enumerate(args):
                if re.search('[<>]', word) or word.startswith('#'):
                    args = args[:i]
                    break
            paths = [w for w in args if not w.startswith('-') or w == '-']
            options = [w for w in args if w.startswith('-') and w != '-']
            # No directory stack is kept; a pushd option or +N doesn't move to a path, bash and zsh disagree on a bare
            # pushd, on two paths (zsh's string substitution) and on a cd +N, and of a cd's options only -L and -- move
            # to the path as read (both fail `cd -1`, and -P reads a `..` after a symlink physically).
            if (len(paths) > 1 or (paths and paths[0].startswith('+')) or (not paths and len(args) < len(words) - 1)
                    or (name == 'pushd' and (options or not paths))
                    or (name == 'cd' and any(o not in ('-L', '--') for o in options))):
                folder = UNKNOWN
            else:
                folder = resolve(folder, paths[0], variables) if paths else os.path.expanduser('~')
        elif name == 'eval':
            # eval runs its text in this shell, so its folder stays. Text still holding a $ or a ` once the known
            # variables are filled in can do anything, so it is walked as written with the folder and branch unknown.
            text = expand(' '.join(words[1:]), variables)
            if text is UNKNOWN:
                text, folder, switched[UNKNOWN] = ' '.join(words[1:]), UNKNOWN, UNKNOWN
            reason, folder = walk(text, folder, switched, variables)
            if reason:
                return reason, folder
        elif name in SHELLS:
            for i, word in enumerate(words[1:-1], start=1):
                if re.match(r'^-[A-Za-z]*c$', word):
                    # A child shell doesn't see this shell's unexported variables, and its folder is its own.
                    reason, _ = walk(words[i + 1], folder, switched, {})
                    if reason:
                        return reason, folder
                    break
        elif name == 'git':
            target, subcommand, rest = parse_git(words[1:], folder, variables)
            if overridden:
                target = UNKNOWN
            if subcommand in ('checkout', 'switch') and target is UNKNOWN:
                switched[UNKNOWN] = UNKNOWN  # It may have moved any repository, so every later commit asks.
            elif subcommand in ('checkout', 'switch'):
                top = git_output(target, 'rev-parse', '--show-toplevel')
                branch = switch_target(subcommand, rest, target) if top else None
                if branch:
                    switched[top] = branch
            elif subcommand == 'commit':
                reason = commit_reason(target, switched)
                if reason:
                    return reason, folder
        if folder != before and (depth or after):
            folder = UNKNOWN  # The shell may not make this change, or may make it in a subshell.
        moved = folder != before
        unsure = unsure or (switched != before_switched and (depth or after))
    if unsure:
        switched[UNKNOWN] = UNKNOWN  # An eval's or a child shell's text ends here.
    if stack:
        # A ( left open is a syntax error: zsh runs none of the text, bash the lines before the error.
        raise ValueError('unclosed (')
    return None, folder


def commit_reason(folder, switched):
    if folder is UNKNOWN or UNKNOWN in switched:
        return ("This command commits, but the guard can't tell which branch it would land on. "
                'Approve it only if that branch is not main or master.')
    top = git_output(folder, 'rev-parse', '--show-toplevel')
    if not top:
        return None  # Not a repository, so git will refuse anyway.
    branch = switched.get(top)
    if branch is None:
        branch = git_output(folder, 'symbolic-ref', '--short', '-q', 'HEAD')
        if not branch:
            return None  # Detached HEAD.
        if not git_output(folder, 'rev-parse', '-q', '--verify', 'HEAD'):
            return None  # A repository's first commit has nothing on the branch to protect.
    if branch in PROTECTED:
        return f"This commits directly to '{branch}' in {top}. Approve it only if you want this commit on '{branch}'."
    return None


def decide(payload):
    if payload.get('tool_name') != 'Bash':
        return None
    command = payload['tool_input']['command']
    if not isinstance(command, str) or 'commit' not in command:
        return None
    folder = native_drive(payload.get('cwd') or os.getcwd())
    try:
        return stop_reason(command, folder)
    except ValueError:  # Quotes shlex can't balance, or a ( left open.
        if MENTIONS_GIT_COMMIT.search(strip_heredoc_bodies(command)):
            return "The guard can't parse this command and it mentions a git commit. Approve it only if that is safe."
        return None


def main():
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    try:
        payload = json.load(sys.stdin)
        reason = decide(payload)
    except Exception as error:  # A broken guard must not block Bash.
        print(f'guard-main-commit: {error}', file=sys.stderr)
        return
    if reason:
        decision = 'deny' if payload.get('permission_mode') == 'bypassPermissions' else 'ask'
        print(json.dumps({'hookSpecificOutput': {
            'hookEventName': 'PreToolUse',
            'permissionDecision': decision,
            'permissionDecisionReason': reason,
        }}))


if __name__ == '__main__':
    main()
