"""Stop hook: hold a turn's end when the session named a Small or Full path with no kit decision and a kit undecided.

The rule: in the message that names a Small or Full path, the session either offers each installed kit that fits and
that the project's `## Kits` neither names nor declines, or, when none fits, writes the line `Kits: none fit`. The
hook holds the turn when all of these are true, checked in this order, the cheap ones first: the first own user row
names no plan (PLAN_START) and holds no line starting HANDOFF_MARKER; an assistant text block matches PATH_NAMED
(Small and Full capitalised, so "the full path of the file" names none); no assistant text has a line starting
`Kits:` or `**Kits:**` and no wrap-up action or AskUserQuestion option has a label KIT_OFFER_LABEL matches, anywhere
in the transcript (a read of kits.md is no decision); and `kit.py list` names a kit that the project's `## Kits`
does not. The project's CLAUDE.md is the one in the nearest folder from `cwd` upward that holds `.git`, else in
`cwd`; under `## Kits`, up to the next heading, each top-level `- <name>` line names <name>, so `- <name> [<stack>]`
and `- <name>: declined` both settle <name>. The hold names each undecided kit with its applies_when. A decision anywhere settles the whole session; a held
turn that ends with none is held again at the next turn's end. A turn already continuing because of a Stop hook is
never held again. Kit names and sentences reach the hook only as values from `kit.py list`.

If the hook itself breaks, or the transcript can't be read, the turn ends: a bug here must not stop sessions ending.
"""
import json
import os
import re
import subprocess
import sys

WINDOWS = os.name == 'nt'
# Copied from scripts/workflow-report.py, since hooks can't import it: keep them the same.
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users

# Copied from scripts/workflow-report.py, since hooks can't import it: keep them the same.
WRAP_UP = 'mcp__ccd_turn__wrap_up'
ASK_USER = 'AskUserQuestion'
HANDOFF_MARKER = re.compile(r'^Handoff \d+:')

PATH_NAMED = re.compile(r'\b[Pp]ath\b[^.\n]{0,20}\b(Small|Full)\b|\b(Small|Full)\b[^.\n]{0,5}\bpath\b')
KITS_LINE = re.compile(r'^(?:\*\*)?Kits:', re.M)
KIT_OFFER_LABEL = re.compile(r'use it|never here', re.I)
PLAN_START = re.compile(r'docs/superpowers/plans/\S+\.md')
KIT_ITEM = re.compile(r'^- ([^\s:]+)', re.M)
KIT_REASON = ("This session named a Small or Full path, and the project's `## Kits` neither names nor declines: {}. "
              'Before ending this turn: if the request fits one, read ~/.claude/docs/kits.md and offer it as '
              '**Suggest** says, with buttons labelled "Use it", "Not now" and "Never here"; if none fits, or the '
              'path is Direct, write the line `Kits: none fit`.')
# Only an assistant row holding one of these can name a path or hold a decision.
NEEDLES = (b'Small', b'Full', b'Kits:', WRAP_UP.encode(), ASK_USER.encode())


# Copied from hooks/remind-context-cap.py: keep them the same.
def offer_labels(block):
    """The string labels of a wrap-up call's actions or an AskUserQuestion call's options; [] for any other block."""
    inp = block.get('input')
    if block.get('type') != 'tool_use' or not isinstance(inp, dict):
        return []
    if block.get('name') == WRAP_UP:
        choices = inp.get('actions')
    elif block.get('name') == ASK_USER:
        choices = [o for q in inp.get('questions') or [] if isinstance(q, dict) for o in q.get('options') or []]
    else:
        return []
    return [c['label'] for c in choices or [] if isinstance(c, dict) and isinstance(c.get('label'), str)]


def scan(path):
    """(named, decided): whether an assistant text block names a Small or Full path, and whether the transcript holds
    a kit decision, a `Kits:` line or a kit offer, reading it in file order up to the first decision."""
    named = False
    with open(path, 'rb') as transcript:
        for line in transcript:
            # Parsing only these keeps a huge transcript fast.
            if b'"assistant"' not in line or not any(needle in line for needle in NEEDLES):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            message = row.get('message')
            if row.get('type') != 'assistant' or not isinstance(message, dict):
                continue
            for block in message.get('content') or []:
                if not isinstance(block, dict):
                    continue
                text = block.get('text') if block.get('type') == 'text' else None
                if (KITS_LINE.search(text) if isinstance(text, str)
                        else any(KIT_OFFER_LABEL.search(label) for label in offer_labels(block))):
                    return named, True  # A decision settles the session, so nothing after it matters.
                named = named or (isinstance(text, str) and bool(PATH_NAMED.search(text)))
    return named, False


# Copied from scripts/workflow-report.py: keep them the same.
def own_row(row, path):
    """Whether row is the transcript's own: its sessionId is missing or the file's name, so not a fork's copy."""
    sid = row.get('sessionId')
    return sid is None or sid == os.path.basename(path)[:-len('.jsonl')]


# Copied from scripts/workflow-report.py: keep them the same.
def result_texts(content):
    """A tool result's texts: its content when it is a string, else its blocks' string texts."""
    if isinstance(content, list):
        return [c['text'] for c in content if isinstance(c, dict) and isinstance(c.get('text'), str)]
    return [content] if isinstance(content, str) else []


# Copied from hooks/guard-agent-dispatch.py: keep them the same.
def first_user_row(path):
    """(texts joined by newlines, timestamp) of the transcript's first own user row holding text, as the reporter's
    first_user_text reads it; ('', '') when it has none."""
    with open(path, 'rb') as transcript:
        for line in transcript:
            try:
                row = json.loads(line)
                msg = row.get('message')
                texts = (result_texts(msg.get('content')) if row.get('type') == 'user' and isinstance(msg, dict)
                         and own_row(row, path) else [])
            except (ValueError, AttributeError, TypeError):
                continue
            if texts:
                return '\n'.join(texts), row.get('timestamp') if isinstance(row.get('timestamp'), str) else ''
    return '', ''


def declared(cwd):
    """The kit names under `## Kits` in the project's CLAUDE.md: the one in the nearest folder from cwd upward that
    holds .git, else in cwd. A missing or unreadable file names none."""
    folder = cwd
    while not os.path.exists(os.path.join(folder, '.git')):
        parent = os.path.dirname(folder)
        if parent == folder:
            folder = cwd
            break
        folder = parent
    try:
        with open(os.path.join(folder, 'CLAUDE.md'), encoding='utf-8') as f:
            text = f.read()
    except (OSError, ValueError):
        return set()
    section = re.search(r'^## Kits[ \t]*$(.*?)(?=^#|\Z)', text, re.M | re.S)
    return set(KIT_ITEM.findall(section.group(1))) if section else set()


def installed():
    """The kits `kit.py list` lists, each a dict with a string name and applies_when; [] when it fails, times out or
    prints anything else."""
    try:
        p = subprocess.run([sys.executable, '-I', os.path.expanduser('~/.claude/scripts/kit.py'), 'list'],
                           capture_output=True, text=True, encoding='utf-8', timeout=5)
        listed = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    kits = listed.get('kits') if isinstance(listed, dict) else None
    if not isinstance(kits, list) or not all(isinstance(k, dict) and isinstance(k.get('name'), str)
                                             and isinstance(k.get('applies_when'), str) for k in kits):
        return []
    return kits


# Copied from hooks/guard-main-commit.py: keep them the same.
def native_drive(path):
    """path with a leading Git Bash drive (/c) as C: on Windows, and a bare /c as the root C:/ (C: alone is the
    drive's current folder), so it resolves like the native path; unchanged elsewhere."""
    if not WINDOWS:
        return path
    return MSYS_DRIVE.sub(lambda drive: drive.group(1).upper() + (':' if drive.end() < len(path) else ':/'), path)


def main():
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    try:
        payload = json.load(sys.stdin.buffer)
        if (payload.get('stop_hook_active') is True or not isinstance(payload.get('transcript_path'), str)
                or not isinstance(payload.get('cwd'), str)):
            return
        path, cwd = payload['transcript_path'], payload['cwd']
        if WINDOWS:  # C:\x\session.jsonl and /c/x/session.jsonl both read as C:/x/session.jsonl
            path, cwd = native_drive(path.replace('\\', '/')), native_drive(cwd)
        first = first_user_row(path)[0]
        if PLAN_START.search(first) or any(HANDOFF_MARKER.match(line) for line in first.splitlines()):
            return
        named, decided = scan(path)
        if not named or decided:
            return
        names = declared(cwd)
        undecided = [kit for kit in installed() if kit['name'] not in names]
        if undecided:
            reason = KIT_REASON.format('; '.join(f"{kit['name']} (applies when: {kit['applies_when']})"
                                                 for kit in undecided))
            # Unbuffered, so a closed pipe fails here and not as a nonzero exit while Python shuts down.
            os.write(1, json.dumps({'decision': 'block', 'reason': reason}).encode() + b'\n')
    except Exception:  # A broken hook must not stop a session from ending.
        pass


if __name__ == '__main__':
    main()
