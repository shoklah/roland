"""Stop hook: hold a turn's end once when the session is past the context cap with no handoff offer made.

The rule is scripts/workflow-report.py's cap_slips. Reading the session's transcript in file order, the threshold is
the larger of the latest call's own model's cap (FABLE_CAP on Fable, else CONTEXT_CAP) and an offer floor, which
starts at 0, becomes the latest context plus OFFER_STEP at an offer, and returns to 0 at a compaction's summary row,
so a model switch moves the cap but keeps the floor. An offer is a wrap-up action or an AskUserQuestion option whose
label OFFER_LABEL matches, a start_session call whose brief starts with HANDOFF_MARKER, or the session's own
Bash, Edit or Write call that adds a ledger's `Handoff <n>:` line not written earlier in the transcript. When the
latest context is over the threshold, the hook holds the turn and tells the model to make the offer, naming
compaction as well from the latest model's compaction point (FABLE_COMPACT_AT on Fable, else COMPACT_AT). Unlike the
reporter, the hook judges live sessions only, so it applies the Fable cap with no date check. A turn already
continuing because of a Stop hook is never held again, so the hold happens once.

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
FABLE_CAP = 500_000
OFFER_STEP = 50_000
COMPACT_AT = 450_000
FABLE_COMPACT_AT = 650_000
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
# Each takes the latest context and the cap or compaction point that applied, in K.
CAP_REASON = ('Context is {}K, past the {}K cap. Before ending this turn, draft the handoff and offer it with a button '
              'labelled "Hand off": in the next-step box, or in a question where there is no box. A skip means not '
              'now.')
COMPACT_REASON = ('Context is {}K, past {}K. Before ending this turn, offer compaction or the handoff, with buttons '
                  'labelled "Compact" and "Hand off": in the next-step box, or in a question where there is no box. A '
                  'skip means not now.')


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
def on_model(model, alias):
    """Whether the model ID is the one alias names, as an alias such as "opus" or as a model ID."""
    return model.startswith(alias) or model.startswith('claude-' + alias)


# Copied from scripts/workflow-report.py: keep them the same.
def caps(model):
    """The context cap and compaction point of a call by model: Fable's, else the default ones for any other model or
    none."""
    if isinstance(model, str) and on_model(model, 'fable'):
        return FABLE_CAP, FABLE_COMPACT_AT
    return CONTEXT_CAP, COMPACT_AT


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
    return any(OFFER_LABEL.search(label) for label in offer_labels(block))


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


def latest_and_floor(path):
    """The latest call's context, the offer floor and the latest call's model, reading the transcript in file order.

    Each assistant row's context is taken as it comes, without the reporter's once-per-message pick by output tokens,
    since a message's rows share their input side."""
    latest, model, floor, ledgered = 0, None, 0, set()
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
                floor = 0
            message = row.get('message')
            if row.get('type') != 'assistant' or not isinstance(message, dict):
                continue
            usage = message.get('usage')
            if isinstance(usage, dict):
                iterations = [i for i in usage.get('iterations') or [] if isinstance(i, dict)]
                own = [i for i in iterations if i.get('type') == 'message'] if iterations else [usage]
                latest = context_tokens(own)
                model = message.get('model')
            # As in the reporter, a fork's copied ledger write is no offer; every block is read, so each label counts
            # once.
            mine = own_row(row, path)
            offers = [isinstance(block, dict) and is_offer(block, mine, ledgered)
                      for block in message.get('content') or []]
            if any(offers):
                floor = latest + OFFER_STEP
    return latest, floor, model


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
        latest, floor, model = latest_and_floor(path)
        cap, compact_at = caps(model)
        if latest > max(cap, floor):
            reason = (COMPACT_REASON.format(latest // 1000, compact_at // 1000) if latest >= compact_at
                      else CAP_REASON.format(latest // 1000, cap // 1000))
            # Unbuffered, so a closed pipe fails here and not as a nonzero exit while Python shuts down.
            os.write(1, json.dumps({'decision': 'block', 'reason': reason}).encode() + b'\n')
    except Exception:  # A broken hook must not stop a session from ending.
        pass


if __name__ == '__main__':
    main()
