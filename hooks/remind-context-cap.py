"""Stop hook: hold a turn's end once when the session is past the context cap with no handoff offer made.

The rule is scripts/workflow-report.py's cap_slips. Reading the session's transcript in file order, the threshold
starts at CONTEXT_CAP; an offer moves it to the latest context plus OFFER_STEP, but never under the cap, and a
compaction's summary row puts it back to the cap. An offer is a wrap-up action or an AskUserQuestion option whose
label OFFER_LABEL matches, a start_session call whose brief starts with HANDOFF_MARKER, or the session's own
Bash, Edit or Write call that adds a ledger's `Handoff <n>:` line not written earlier in the transcript. When the
latest context is over the threshold, the hook holds the turn and tells the model to make the offer, naming
compaction as well from COMPACT_AT. A turn already continuing because of a Stop hook is never held again, so the hold
happens once.

If the hook itself breaks, or the transcript can't be read, the turn ends: a bug here must not stop sessions ending.
"""
import json
import os
import re
import sys

WINDOWS = os.name == 'nt'
# Copied from scripts/workflow-report.py, since hooks can't import it: keep them the same.
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users

# Copied from scripts/workflow-report.py, since hooks can't import it: keep them the same.
WRAP_UP = 'mcp__ccd_turn__wrap_up'
START_SESSION = 'mcp__ccd_session__start_session'
HANDOFF_MARKER = re.compile(r'^Handoff \d+:')
LEDGER_HANDOFF = re.compile(r'^(?:[-*] )?(Handoff \d+):', re.M)
CONTEXT_CAP = 300_000
OFFER_STEP = 50_000
COMPACT_AT = 450_000
OFFER_LABEL = re.compile(r'hand[ -]?off|compact', re.I)
ASK_USER = 'AskUserQuestion'


def context_tokens(own):
    """The context of a call: the input, cache-read and cache-write tokens of the largest of its own iterations own,
    each of which samples over the whole prefix."""
    return max((sum(num(i.get(name)) for name in ('input_tokens', 'cache_read_input_tokens',
                                                    'cache_creation_input_tokens')) for i in own), default=0)


def num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


# Only lines holding one of these can hold a context, an offer or a compaction.
NEEDLES = (b'"usage"', b'wrap_up', b'AskUserQuestion', b'start_session', b'isCompactSummary')
CAP_REASON = (f'Context is {{}}K, past the {CONTEXT_CAP // 1000}K cap. Before ending this turn, draft the handoff and '
              'offer it with a button labelled "Hand off": in the next-step box, or in a question where there is no '
              'box. A skip means not now.')
COMPACT_REASON = (f'Context is {{}}K, past {COMPACT_AT // 1000}K. Before ending this turn, offer compaction or the '
                  'handoff, with buttons labelled "Compact" and "Hand off": in the next-step box, or in a question '
                  'where there is no box. A skip means not now.')


# Copied from scripts/workflow-report.py: keep them the same.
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


# Copied from scripts/workflow-report.py: keep them the same.
def own_row(row, path):
    """Whether row is the transcript's own: its sessionId is missing or the file's name, so not a fork's copy."""
    sid = row.get('sessionId')
    return sid is None or sid == os.path.basename(path)[:-len('.jsonl')]


def is_offer(block, own, ledgered):
    """Whether block is an offer; a ledger handoff counts in an own row, for a label not in ledgered, the labels
    written earlier, which it adds."""
    inp = block.get('input')
    if block.get('type') != 'tool_use' or not isinstance(inp, dict):
        return False
    new = [label for label in added_handoffs(block) if label not in ledgered] if own else []
    if new:
        ledgered.update(new)
        return True
    if block.get('name') == START_SESSION:
        return isinstance(inp.get('prompt'), str) and bool(HANDOFF_MARKER.match(inp['prompt']))
    if block.get('name') == WRAP_UP:
        choices = inp.get('actions')
    elif block.get('name') == ASK_USER:
        choices = [o for q in inp.get('questions') or [] if isinstance(q, dict) for o in q.get('options') or []]
    else:
        return False
    return any(isinstance(c, dict) and isinstance(c.get('label'), str) and OFFER_LABEL.search(c['label'])
               for c in choices or [])


def latest_and_threshold(path):
    """The latest call's context and the threshold it is compared with, reading the transcript in file order.

    Each assistant row's context is taken as it comes, without the reporter's once-per-message pick by output tokens,
    since a message's rows share their input side."""
    latest, threshold, ledgered = 0, CONTEXT_CAP, set()
    with open(path, 'rb') as transcript:
        for line in transcript:
            if not any(needle in line for needle in NEEDLES):  # Parsing only these keeps a huge transcript fast.
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            if row.get('type') == 'user' and row.get('isCompactSummary') is True:
                threshold = CONTEXT_CAP
            message = row.get('message')
            if row.get('type') != 'assistant' or not isinstance(message, dict):
                continue
            usage = message.get('usage')
            if isinstance(usage, dict):
                iterations = [i for i in usage.get('iterations') or [] if isinstance(i, dict)]
                own = [i for i in iterations if i.get('type') == 'message'] if iterations else [usage]
                latest = context_tokens(own)
            # As in the reporter, a fork's copied ledger write is no offer; every block is read, so each label counts
            # once.
            mine = own_row(row, path)
            offers = [isinstance(block, dict) and is_offer(block, mine, ledgered)
                      for block in message.get('content') or []]
            if any(offers):
                threshold = max(CONTEXT_CAP, latest + OFFER_STEP)
    return latest, threshold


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
        if payload.get('stop_hook_active') is True or not isinstance(payload.get('transcript_path'), str):
            return
        path = payload['transcript_path']
        if WINDOWS:  # C:\x\session.jsonl and /c/x/session.jsonl both read as C:/x/session.jsonl
            path = native_drive(path.replace('\\', '/'))
        latest, threshold = latest_and_threshold(path)
        if latest > threshold:
            reason = (COMPACT_REASON if latest >= COMPACT_AT else CAP_REASON).format(latest // 1000)
            # Unbuffered, so a closed pipe fails here and not as a nonzero exit while Python shuts down.
            os.write(1, json.dumps({'decision': 'block', 'reason': reason}).encode() + b'\n')
    except Exception:  # A broken hook must not stop a session from ending.
        pass


if __name__ == '__main__':
    main()
