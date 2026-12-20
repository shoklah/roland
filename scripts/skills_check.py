#!/usr/bin/env python3
"""Keep the record of the skills check: when it last ran, what it found, the skill searches, and backups of skills.

list: print {"status": "ok", "skills": [{"name", "source", "source_url", "skill_path", "hash", "installed_at",
      "updated_at", "upstream", "upstream_hash", "dependents": [{"file", "line"}]}], "elsewhere": [{"name", "kind",
      "source", "folder", "dependents"}]}. upstream_hash is the git tree SHA of the skill's folder at its sourceUrl's
      ref (its lock entry's, else HEAD), fetched with git into <home>/skills-check-cache/ (never checked out), and
      upstream whether it differs from the lock's skillFolderHash, both null when it can't be read (upstream also
      when the lock has no skillFolderHash). dependents are the lines naming the skill in
      <home>/CLAUDE.md and under <home>/agents, hooks, docs and scripts, every other skill folder and each kit's
      folder (through kit.py list and show). elsewhere lists the skills of <home>/plugins/installed_plugins.json's
      installs (kind plugin, source <plugin>@<marketplace>) and each folder under <home>/skills holding a SKILL.md
      the lock lacks (kind local, source null). A missing lock lists no lock skills.

diff: print {"status": "ok", "skill", "files": [{"path", "change", "diff"}]}: the skill's folder under <skills>
      against the upstream folder list last fetched, read from the cache, each file added, removed or changed with
      its unified diff. It writes nothing.

cli: print {"status": "ok", "installed", "latest", "newer"}: the version skills --version prints, the one
     npm view skills version prints, and whether the latter is newer, each null when unknown.

due: print {"status": "ok", "due", "last"}: due is true when <home>/skills-check-last.json is missing or unreadable,
     its time is no %Y-%m-%dT%H:%M:%SZ time, or that time is more than DUE_DAYS days old; last is that time, or null.

stamp: read the check's result, a JSON object, on stdin and write it to <home>/skills-check-last.json with the time
       it took as "time"; print {"status": "ok", "time"}.

search-record: read one JSON object on stdin, a search, or a decision when it carries "search" (the time of the
               search it decides on), add "time" and append it as one line to <home>/skills-check-searches.jsonl;
               print {"status": "ok", "time"}. A search's time is its id, so it takes the next second no earlier
               search holds, read and appended under <home>/skills-check-searches.lock.

backup: copy the folder under <skills> of every skill whose lock entry has that source, with those lock entries as
        lock.json, to <home>/skills-check-backups/<%Y%m%dT%H%M%SZ>/; print {"status": "ok", "folder", "skills"}.

restore: put back the named skills (every one when none is named) from a backup folder: each folder under <skills>
         (a link removed without following it) and each lock entry; print {"status": "ok", "skills"}. Every folder
         is copied to a staging folder under <skills> before any is swapped in, so a failed copy changes nothing; the
         lock, which must exist, is read afresh and written through its links while holding <lock>.lock as the
         skills command does. A swap or lock write that fails moves every skill back and writes no lock; when moving
         back fails too, the refusal names the folder holding the old copies, and nothing is deleted.

Prints one JSON object. Exit codes: done 0, a state it doesn't expect (an unreadable lock, a missing lock or a held
<lock>.lock to restore into, a source with no skill, a skill folder that is missing, a skill the backup lacks, a write
that fails, a skill to diff the lock lacks or whose
upstream the cache can't read) 1 ({"status": "refused", "reason"}), changing nothing,
usage error, stdin that is not a JSON object included, 2 (on stderr, nothing on stdout). It never installs or
updates a skill.

Usage: skills_check.py list|cli|due|stamp|search-record [--home DIR] [--lock FILE] [--skills DIR]
       skills_check.py diff SKILL [--home DIR] [--lock FILE] [--skills DIR]
       skills_check.py backup SOURCE [--home DIR] [--lock FILE] [--skills DIR]
       skills_check.py restore FOLDER [SKILL...] [--home DIR] [--lock FILE] [--skills DIR]
"""
import argparse
import datetime
import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

DUE_DAYS = 30
MUTEX_STALE = 5  # seconds: the skills command takes an older <lock>.lock as left by a crash
TIME_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
TIME = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
WINDOWS = os.name == 'nt'
if WINDOWS:
    import msvcrt
else:
    import fcntl


class Refused(Exception):
    pass


class Usage(Exception):
    pass


def parse_args(argv):
    parser = argparse.ArgumentParser(prog='skills_check.py', description='Keep the record of the skills check.')
    subs = parser.add_subparsers(dest='command', required=True)
    for name, text in (('list', 'list the skills with their upstream state and dependents'),
                       ('diff', "show a skill's installed folder against its fetched upstream folder"),
                       ('cli', "print the skills command's installed and latest versions"),
                       ('due', 'say whether the skills check is due'),
                       ('stamp', "write the check's result from stdin, with its time"),
                       ('search-record', 'append a skill search or a decision from stdin'),
                       ('backup', "copy a source's skill folders and lock entries to a backup folder"),
                       ('restore', 'put skills back from a backup folder')):
        sub = subs.add_parser(name, help=text, description=text)
        if name == 'diff':
            sub.add_argument('skill', help='the skill, a name in the lock')
        if name == 'backup':
            sub.add_argument('source', help="the skills' source in the lock, as owner/repo")
        if name == 'restore':
            sub.add_argument('folder', help='the backup folder')
            sub.add_argument('skill', nargs='*', help='the skills to put back (default: every one it holds)')
        sub.add_argument('--home', default=os.path.expanduser('~/.claude'),
                         help='the folder holding the files this script writes (default: ~/.claude)')
        sub.add_argument('--lock', default=default_lock(),
                         help='the skills lock file (default: $XDG_STATE_HOME/skills/.skill-lock.json when '
                              'XDG_STATE_HOME is set, else ~/.agents/.skill-lock.json)')
        sub.add_argument('--skills', default=os.path.expanduser('~/.agents/skills'),
                         help='the folder holding the skills (default: ~/.agents/skills)')
    return parser.parse_args(argv)


# getSkillLockPath in the pinned skills package's dist/_chunks/global.mjs: keep them the same.
def default_lock():
    """The skills lock file where the skills command keeps it: under $XDG_STATE_HOME when set, else ~/.agents."""
    state = os.environ.get('XDG_STATE_HOME')
    if state:
        return os.path.join(state, 'skills', '.skill-lock.json')
    return os.path.join(os.path.expanduser('~'), '.agents', '.skill-lock.json')


def now_text():
    return datetime.datetime.now(datetime.timezone.utc).strftime(TIME_FORMAT)


def parse_time(text):
    """A %Y-%m-%dT%H:%M:%SZ text as an aware UTC datetime, or None for anything else."""
    if not isinstance(text, str) or not TIME.match(text):
        return None
    try:
        return datetime.datetime.strptime(text, TIME_FORMAT).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def due(last_path, now):
    try:
        with open(last_path, encoding='utf-8') as f:
            result = json.load(f)
    except (OSError, ValueError, RecursionError):
        result = None
    last = result.get('time') if isinstance(result, dict) else None
    when = parse_time(last)
    if when is None:
        return {'status': 'ok', 'due': True, 'last': None}
    return {'status': 'ok', 'due': now - when > datetime.timedelta(days=DUE_DAYS), 'last': last}


def read_lock(lock_path):
    if not os.path.lexists(lock_path):
        return {'skills': {}}
    try:
        with open(lock_path, encoding='utf-8') as f:
            lock = json.load(f)
    except (OSError, ValueError) as e:
        raise Refused('could not read %s: %s' % (lock_path, e))
    if not isinstance(lock, dict) or not isinstance(lock.get('skills'), dict):
        raise Refused('%s is not an object with an object "skills"' % lock_path)
    return lock


# Copied from scripts/workflow-report.py, since scripts can't import each other: keep them the same.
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


# lock_exclusive and unlock are copied from scripts/workflow-report.py, since scripts can't import each other: keep
# them the same.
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


# is_junction through remove_link are copied from scripts/wave.py, since scripts can't import each other: keep them
# the same.
def is_junction(path):
    """True for a Windows junction (a directory link mklink /J makes); False elsewhere."""
    return getattr(os.lstat(path), 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1)


def is_link(path):
    """True for a symlink or a Windows junction; False for a missing path."""
    if not os.path.lexists(path):
        return False
    return os.path.islink(path) or is_junction(path)


def remove_link(path):
    """Remove a symlink or junction without following it into its target."""
    if not os.path.lexists(path):
        return
    if is_junction(path):
        os.rmdir(path)
    else:
        os.unlink(path)


def read_stdin_object():
    try:
        value = json.loads(sys.stdin.read())
    except ValueError as e:
        raise Usage('stdin is not JSON: %s' % e)
    if not isinstance(value, dict):
        raise Usage('stdin is not a JSON object')
    return value


def stamp(home):
    result = read_stdin_object()
    when = now_text()
    os.makedirs(home, exist_ok=True)
    write_atomic(os.path.join(home, 'skills-check-last.json'), json.dumps(dict(result, time=when)) + '\n')
    return {'status': 'ok', 'time': when}


def search_record(home):
    line = read_stdin_object()
    path = os.path.join(home, 'skills-check-searches.jsonl')
    os.makedirs(home, exist_ok=True)
    # The read for a free second and the append hold skills-check-searches.lock, so parallel calls take distinct times.
    fd = os.open(os.path.join(home, 'skills-check-searches.lock'), os.O_RDWR | os.O_CREAT, 0o600)
    locked = False
    try:
        lock_exclusive(fd)
        locked = True
        when = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        if 'search' not in line:  # a search line: its time is its id, so it takes a second no earlier search holds
            held = set()
            try:
                with open(path, encoding='utf-8') as f:
                    for text in f:
                        try:
                            earlier = json.loads(text)
                        except ValueError:
                            continue
                        if isinstance(earlier, dict) and 'search' not in earlier:
                            held.add(earlier.get('time'))
            except FileNotFoundError:
                pass
            while when.strftime(TIME_FORMAT) in held:
                when += datetime.timedelta(seconds=1)
        line['time'] = when.strftime(TIME_FORMAT)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(line, ensure_ascii=False) + '\n')
    finally:
        try:
            if locked:
                unlock(fd)
        finally:
            os.close(fd)
    return {'status': 'ok', 'time': line['time']}


def backup(home, lock_path, skills, source):
    lock = read_lock(lock_path)
    names = sorted(name for name, entry in lock['skills'].items()
                   if isinstance(entry, dict) and entry.get('source') == source)
    if not names:
        raise Refused('no skill in %s has source %s' % (lock_path, source))
    for name in names:
        if not os.path.isdir(os.path.join(skills, name)):
            raise Refused('the folder of %s is missing from %s' % (name, skills))
    backups = os.path.join(home, 'skills-check-backups')
    os.makedirs(backups, exist_ok=True)
    base = os.path.join(backups, datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    folder, n = base, 1
    while True:
        try:
            os.mkdir(folder)
            break
        except FileExistsError:
            n += 1
            folder = '%s-%d' % (base, n)
    try:
        for name in names:
            shutil.copytree(os.path.join(skills, name), os.path.join(folder, name), symlinks=True)
        with open(os.path.join(folder, 'lock.json'), 'w', encoding='utf-8') as f:
            f.write(json.dumps({name: lock['skills'][name] for name in names}, indent=2) + '\n')
    except OSError as e:  # shutil.Error included
        shutil.rmtree(folder, ignore_errors=True)
        raise Refused('could not back up %s: %s' % (source, e))
    return {'status': 'ok', 'folder': folder, 'skills': names}


def take_mutex(path):
    """Create path exclusively, as the skills command does around each change to its lock, retrying for about 2
    seconds while another holds it and taking over one older than MUTEX_STALE seconds; Refused when it stays held."""
    for _ in range(20):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            return
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) > MUTEX_STALE:
                    os.unlink(path)
                    continue
            except FileNotFoundError:  # released meanwhile
                continue
            time.sleep(0.1)
    raise Refused('%s is held by another skills command' % path)


def restore(lock_path, skills, folder, names):
    try:
        with open(os.path.join(folder, 'lock.json'), encoding='utf-8') as f:
            entries = json.load(f)
    except (OSError, ValueError) as e:
        raise Refused('%s holds no readable lock.json: %s' % (folder, e))
    if not isinstance(entries, dict):
        raise Refused('lock.json in %s is not a JSON object' % folder)
    names = names or sorted(entries)
    for name in names:
        if name not in entries or not os.path.isdir(os.path.join(folder, name)):
            raise Refused('the backup %s does not hold %s' % (folder, name))

    def existing_lock():  # the skills command writes the lock's version, so a missing lock is never made here
        if not os.path.lexists(lock_path):
            raise Refused('%s is missing: the skills command writes it' % lock_path)
        return read_lock(lock_path)

    existing_lock()
    # Every copy goes to a staging folder beside the skills first, so a failed copy changes nothing; each skill then
    # swaps in by rename, its old folder or link moved aside, and the lock is written under the skills command's mutex.
    # Any failure after the first swap moves every skill back and writes no lock; old folders are removed only once
    # the lock is written, and kept, with the stage named, when moving back fails too.
    os.makedirs(skills, exist_ok=True)
    stage = tempfile.mkdtemp(prefix='.skills-check-restore-', dir=skills)
    keep = False
    try:
        try:
            for name in names:
                shutil.copytree(os.path.join(folder, name), os.path.join(stage, 'new', name), symlinks=True)
        except OSError as e:  # shutil.Error included
            raise Refused('could not copy from the backup %s: %s' % (folder, e))
        os.mkdir(os.path.join(stage, 'old'))
        moved = []
        try:
            for name in names:
                moved.append(name)
                target = os.path.join(skills, name)
                if os.path.lexists(target):
                    os.rename(target, os.path.join(stage, 'old', name))
                os.rename(os.path.join(stage, 'new', name), target)
            mutex = lock_path + '.lock'
            take_mutex(mutex)
            try:
                lock = existing_lock()
                for name in names:
                    lock['skills'][name] = entries[name]
                write_atomic(os.path.realpath(lock_path), json.dumps(lock, indent=2) + '\n')
            finally:
                try:
                    os.unlink(mutex)
                except OSError:  # the skills command takes it as stale after MUTEX_STALE seconds
                    pass
        except (OSError, Refused) as e:
            try:
                for name in reversed(moved):
                    target, old, new = (os.path.join(skills, name), os.path.join(stage, 'old', name),
                                        os.path.join(stage, 'new', name))
                    if not os.path.lexists(new) and os.path.lexists(target):
                        os.rename(target, new)
                    if os.path.lexists(old):
                        os.rename(old, target)
            except OSError as undo:
                keep = True
                raise Refused('could not put back %s: %s; nor move the skills back: %s; their old folders are in %s'
                              % (', '.join(names), e, undo, os.path.join(stage, 'old')))
            raise Refused('could not put back %s: %s; every skill was moved back' % (', '.join(names), e))
    finally:
        if not keep:
            old_folder = os.path.join(stage, 'old')
            for name in os.listdir(old_folder) if os.path.isdir(old_folder) else []:
                if is_link(os.path.join(old_folder, name)):
                    remove_link(os.path.join(old_folder, name))
            shutil.rmtree(stage, ignore_errors=True)
    return {'status': 'ok', 'skills': names}


def name_pattern(name):
    """The pattern that finds a skill named in a line: a name holding - or : as a token, a single word only right after
    a backtick, a quote, a / or a :, so a word in prose is no mention."""
    if '-' in name or ':' in name:
        return re.compile(r'(?<![\w-])%s(?![\w-])' % re.escape(name))
    return re.compile(r'[`\'"/:]%s(?![\w-])' % re.escape(name))


def read_texts(files):
    """{path: its text} for each of files that can be read as UTF-8; any other is left out."""
    texts = {}
    for path in files:
        try:
            with open(path, encoding='utf-8') as f:
                texts[path] = f.read()
        except (OSError, ValueError):  # UnicodeDecodeError included
            continue
    return texts


def dependents(pattern, texts):
    """[{"file", "line"}] for every line of texts ({path: text}, as read_texts gives) that pattern finds, sorted by
    file then line."""
    found = []
    for path, text in texts.items():
        if pattern.search(text):  # a line can match only where the whole text does
            found += [{'file': path, 'line': n} for n, line in enumerate(text.split('\n'), 1) if pattern.search(line)]
    return sorted(found, key=lambda d: (d['file'], d['line']))


# Copied from scripts/wave.py, since scripts can't import each other: keep them the same.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}


def git(repo, *args):
    """git --git-dir=repo args, its stdout as bytes, with no GIT_* variable of the caller's, so it acts on the bare repo
    repo alone; raises OSError or subprocess.SubprocessError (a nonzero exit or a timeout) on failure, and never asks
    for a password."""
    return subprocess.run(['git', '--git-dir=' + repo, *args], capture_output=True, check=True, timeout=120,
                          env=dict(CLEAN_ENV, GIT_TERMINAL_PROMPT='0')).stdout


def upstream_of(entry):
    """(sourceUrl, ref) a lock entry's upstream is fetched at, its ref HEAD unless it names a non-empty one; None when
    either can't be used."""
    url, ref = entry.get('sourceUrl'), entry.get('ref')
    ref = ref if isinstance(ref, str) and ref else 'HEAD'
    if not isinstance(url, str) or url.startswith('-') or ref.startswith('-'):
        return None
    return url, ref


def skill_folder(path):
    """The folder of a lock entry's skillPath: the path with a trailing SKILL.md stripped, as the skills command does."""
    return re.sub(r'/?SKILL\.md$', '', path)


def cache_folder(cache, upstream):
    """The bare repo under cache an upstream_of value is fetched into: one per (sourceUrl, ref), since FETCH_HEAD is
    one per repo."""
    return os.path.join(cache, hashlib.sha256('\n'.join(upstream).encode('utf-8')).hexdigest()[:16])


def upstream_trees(entries, cache):
    """{skill name: the git tree SHA of its skillPath folder at its sourceUrl's ref (HEAD unless the entry names one),
    fetched into a bare repo under cache, or None when it can't be read}, for lock entries that are dicts."""
    by_upstream = {}
    for name, entry in entries.items():
        by_upstream.setdefault(upstream_of(entry), []).append(name)
    trees = {}
    for upstream, names in by_upstream.items():
        folder = None if upstream is None else cache_folder(cache, upstream)
        if folder:
            try:
                if not os.path.isdir(folder):
                    os.makedirs(cache, exist_ok=True)
                    git(folder, 'init', '-q', '--bare')
                git(folder, 'fetch', '-q', '--depth', '1', '--no-tags', *upstream)
            except (OSError, subprocess.SubprocessError):
                folder = None
        for name in names:
            trees[name] = None
            path = entries[name].get('skillPath')
            if folder and isinstance(path, str):
                try:
                    trees[name] = git(folder, 'rev-parse', 'FETCH_HEAD:' + skill_folder(path)).decode().strip()
                except (OSError, subprocess.SubprocessError):
                    pass
    return trees


def skill_folders(top):
    """[(name, folder)] for every folder under top that holds a SKILL.md directly, named by the folder; the walk goes
    no deeper into one."""
    found = []
    for folder, dirs, files in os.walk(top):
        if folder != top and 'SKILL.md' in files:
            found.append((os.path.basename(folder), folder))
            dirs[:] = []
    return found


def plugin_skills(home):
    """[(source, name, folder)] for the skills of every install <home>/plugins/installed_plugins.json names, its source
    the plugin's key (<plugin>@<marketplace>); [] when the file can't be read."""
    try:
        with open(os.path.join(home, 'plugins', 'installed_plugins.json'), encoding='utf-8') as f:
            plugins = json.load(f).get('plugins')
    except (OSError, ValueError, AttributeError):
        return []
    found = []
    for source, installs in plugins.items() if isinstance(plugins, dict) else []:
        for install in installs if isinstance(installs, list) else []:
            path = install.get('installPath') if isinstance(install, dict) else None
            if isinstance(path, str):
                found += [(source, name, folder) for name, folder in skill_folders(os.path.join(path, 'skills'))]
    return found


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


def workflow_files(home, folders):
    """<home>/CLAUDE.md, then every file under <home>/agents, hooks, docs and scripts and under folders, leaving out
    names starting with . and __pycache__, each once."""
    files = [os.path.join(home, 'CLAUDE.md')]
    for top in [os.path.join(home, name) for name in ('agents', 'hooks', 'docs', 'scripts')] + folders:
        for folder, dirs, names in os.walk(top):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d != '__pycache__')
            files += [os.path.join(folder, name) for name in sorted(names) if not name.startswith('.')]
    return list(dict.fromkeys(files))


def list_skills(home, lock_path, skills):
    lock = read_lock(lock_path)
    entries = {name: entry if isinstance(entry, dict) else {} for name, entry in lock['skills'].items()}
    trees = upstream_trees(entries, os.path.join(home, 'skills-check-cache'))
    elsewhere = [{'name': name, 'kind': 'plugin', 'source': source, 'folder': folder}
                 for source, name, folder in plugin_skills(home)]
    elsewhere += [{'name': name, 'kind': 'local', 'source': None, 'folder': folder}
                  for name, folder in skill_folders(os.path.join(home, 'skills')) if name not in entries]
    own = {name: os.path.join(skills, name) for name in entries}
    texts = read_texts(workflow_files(home, list(own.values()) + [e['folder'] for e in elsewhere]
                                      + kit_folders(os.path.join(home, 'kits'))))

    def named(name, folder):  # a skill's own folder is no dependent of it
        return dependents(name_pattern(name), {f: t for f, t in texts.items() if not f.startswith(folder + os.sep)})

    listed = []
    for name in sorted(entries):
        entry, tree = entries[name], trees[name]
        listed.append({'name': name, 'source': entry.get('source'), 'source_url': entry.get('sourceUrl'),
                       'skill_path': entry.get('skillPath'), 'hash': entry.get('skillFolderHash'),
                       'installed_at': entry.get('installedAt'), 'updated_at': entry.get('updatedAt'),
                       'upstream': None if tree is None or not entry.get('skillFolderHash')
                       else tree != entry.get('skillFolderHash'),
                       'upstream_hash': tree, 'dependents': named(name, own[name])})
    for entry in elsewhere:
        entry['dependents'] = named(entry['name'], entry['folder'])
    return {'status': 'ok', 'skills': listed, 'elsewhere': sorted(elsewhere, key=lambda e: (e['name'], e['folder']))}


def text_lines(data):
    """bytes as text lines for difflib, each ending with a newline; [] for None."""
    lines = data.decode('utf-8', 'replace').splitlines(keepends=True) if data is not None else []
    return [line if line.endswith('\n') else line + '\n' for line in lines]


def diff(home, lock_path, skills, name):
    entry = read_lock(lock_path)['skills'].get(name)
    if not isinstance(entry, dict):
        raise Refused('%s holds no skill %s' % (lock_path, name))
    source, path = upstream_of(entry), entry.get('skillPath')
    if source is None or not isinstance(path, str):
        raise Refused('the lock entry of %s has no usable sourceUrl, ref or skillPath' % name)
    folder = cache_folder(os.path.join(home, 'skills-check-cache'), source)
    upstream = {}
    try:
        listing = git(folder, 'ls-tree', '-r', '-z', 'FETCH_HEAD:' + skill_folder(path))
        for item in filter(None, listing.split(b'\0')):
            info, rel = item.split(b'\t', 1)
            _, kind, sha = info.split()
            if kind == b'blob':
                upstream[rel.decode('utf-8', 'replace')] = git(folder, 'cat-file', 'blob', sha.decode())
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused('could not read the upstream of %s from %s (run list first): %s' % (name, folder, e))
    installed, top = {}, os.path.join(skills, name)
    for here, _, files in os.walk(top):
        for file in files:
            with open(os.path.join(here, file), 'rb') as f:
                installed[os.path.relpath(os.path.join(here, file), top).replace(os.sep, '/')] = f.read()
    changes = []
    for rel in sorted(set(installed) | set(upstream)):
        old, new = installed.get(rel), upstream.get(rel)
        if old != new:
            changes.append({'path': rel, 'change': 'added' if old is None else 'removed' if new is None else 'changed',
                            'diff': ''.join(difflib.unified_diff(text_lines(old), text_lines(new), 'installed/' + rel,
                                                                 'upstream/' + rel))})
    return {'status': 'ok', 'skill': name, 'files': changes}


def version_of(command):
    """The first N.N.N in the output of command, run from PATH, or None when it is missing, fails or prints none."""
    path = shutil.which(command[0])
    if path is None:
        return None
    try:
        p = subprocess.run([path, *command[1:]], capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r'\d+\.\d+\.\d+', p.stdout) if p.returncode == 0 else None
    return found.group(0) if found else None


def cli():
    installed, latest = version_of(['skills', '--version']), version_of(['npm', 'view', 'skills', 'version'])
    newer = None
    if installed and latest:
        newer = tuple(map(int, latest.split('.'))) > tuple(map(int, installed.split('.')))
    return {'status': 'ok', 'installed': installed, 'latest': latest, 'newer': newer}


def main(argv):
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    opts = parse_args(argv)
    try:
        if opts.command == 'list':
            result = list_skills(opts.home, opts.lock, opts.skills)
        elif opts.command == 'diff':
            result = diff(opts.home, opts.lock, opts.skills, opts.skill)
        elif opts.command == 'cli':
            result = cli()
        elif opts.command == 'due':
            result = due(os.path.join(opts.home, 'skills-check-last.json'), datetime.datetime.now(datetime.timezone.utc))
        elif opts.command == 'stamp':
            result = stamp(opts.home)
        elif opts.command == 'search-record':
            result = search_record(opts.home)
        elif opts.command == 'backup':
            result = backup(opts.home, opts.lock, opts.skills, opts.source)
        else:
            result = restore(opts.lock, opts.skills, opts.folder, opts.skill)
    except Usage as e:
        print('skills_check.py: %s' % e, file=sys.stderr)
        return 2
    except (Refused, OSError) as e:  # an OSError is a write that failed: shutil.Error included
        print(json.dumps({'status': 'refused', 'reason': str(e)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
