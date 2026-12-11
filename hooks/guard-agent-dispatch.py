"""PreToolUse hook on Agent: stop dispatches that would run on the wrong model or skip a simplify.

Denies a dispatch with no model when subagent_type is missing or general-purpose, since it would silently run on
the main session's model. Then two ordering rules, each needing its own unlock per review:
- a final review is denied when the session's transcript shows no simplify call since the last final review that
  launched. A final review is a final-reviewer dispatch, or a general-purpose or untyped one whose description says
  final review.
- a plan review is denied when the transcript shows no launched plan simplify since the last plan review that
  launched. A plan review is a plan-reviewer dispatch, or a general-purpose or untyped one whose description says plan
  review; a plan simplify is a plan-simplifier dispatch, or a general-purpose or untyped one with a model whose
  description says plan simplify.
A dispatch is launched once its tool_result is not an error. A session started by a `Handoff <n>:` brief also reads
its predecessors' transcripts in its own project folder, each up to its handoff call, back along the chain, so an
unlock before a handoff still counts for either rule. The
hook says nothing about every other dispatch, so the normal permission flow carries on.

If the hook itself breaks, or a transcript can't be read, the dispatch goes ahead: a bug here must not stop all
Agent use.
"""
import glob
import heapq
import json
import os
import re
import sys

WINDOWS = os.name == 'nt'
# Copied from scripts/workflow-report.py, since hooks can't import it: keep them the same.
MSYS_DRIVE = re.compile(r'^/([A-Za-z])(?=/|$)')  # a Git Bash path's drive, as /c in /c/Users
UNNAMED_TYPES = {None, '', 'general-purpose'}
# Copied from scripts/workflow-report.py: keep them the same.
HANDOFF_MARKER = re.compile(r'^Handoff \d+:')
START_SESSION = 'mcp__ccd_session__start_session'
# Only lines holding both can hold a handoff's start_session call.
HANDOFF_NEEDLES = (START_SESSION.encode(), b'Handoff ')
SUBAGENT_FOLDER = '/subagents/'
# A typed slash command starts the message with these tags; a message that only quotes them further in does not count.
SIMPLIFY_COMMAND = re.compile(r'\s*(<command-message>.*?</command-message>\s*)?<command-name>/simplify</command-name>', re.S)
UNNAMED_REASON = ("This dispatch has no model and no named agent, so it would silently run on the main session's "
                  'model. Use a named agent (implementer, implementer-copy, implementer-escalated, plan-reviewer, '
                  'plan-simplifier, simplifier, task-reviewer, fix-checker, final-reviewer) or pass a model.')
SIMPLIFY_REASON = ("No simplify since the last final review in this session's transcript. Run the simplify skill, "
                   'then dispatch the final review again.')
PLAN_SIMPLIFY_REASON = ("No plan-simplifier since the last plan review in this session's transcript. Dispatch "
                        'plan-simplifier, apply its findings, then dispatch the plan review again.')
# A general-purpose or untyped dispatch is a final review when its description says so, and is not a fix wave or a
# fix-check of one.
FINAL_REVIEW_DESCRIPTION = re.compile(r'final[ -]review', re.I)
NOT_FINAL_REVIEW = re.compile(r'fix|check', re.I)
# The same for plan reviews and plan simplifies, which NOT_FINAL_REVIEW also excludes: a check that only mentions
# plan-simplifier is not a plan simplify.
PLAN_REVIEW_DESCRIPTION = re.compile(r'plan[ -](re-?)?review', re.I)
PLAN_SIMPLIFY_DESCRIPTION = re.compile(r'plan[ -]simplif', re.I)
# Only lines holding one of these can hold a row that either rule's events come from.
EVENT_NEEDLES = (b'simplify', b'"Agent"')


def is_final_review(tool_input):
    subagent_type = tool_input.get('subagent_type')
    if subagent_type == 'final-reviewer':
        return True
    description = tool_input.get('description')
    return (subagent_type in UNNAMED_TYPES and isinstance(description, str)
            and bool(FINAL_REVIEW_DESCRIPTION.search(description)) and not NOT_FINAL_REVIEW.search(description))


def is_plan_review(tool_input):
    subagent_type = tool_input.get('subagent_type')
    if subagent_type == 'plan-reviewer':
        return True
    description = tool_input.get('description')
    return (subagent_type in UNNAMED_TYPES and isinstance(description, str)
            and bool(PLAN_REVIEW_DESCRIPTION.search(description)) and not NOT_FINAL_REVIEW.search(description))


def is_plan_simplify(tool_input):
    subagent_type = tool_input.get('subagent_type')
    if subagent_type == 'plan-simplifier':
        return True
    description = tool_input.get('description')
    return (subagent_type in UNNAMED_TYPES and bool(tool_input.get('model')) and isinstance(description, str)
            and bool(PLAN_SIMPLIFY_DESCRIPTION.search(description)) and not NOT_FINAL_REVIEW.search(description))


def row_calls_simplify(row):
    content = row.get('message', {}).get('content')
    if row.get('type') == 'user':
        if isinstance(content, str):
            return bool(SIMPLIFY_COMMAND.match(content))
        return any(block.get('type') == 'text' and SIMPLIFY_COMMAND.match(block.get('text', '')) for block in content or [])
    if row.get('type') == 'assistant':
        return any(block.get('type') == 'tool_use' and block.get('name') == 'Skill'
                   and block.get('input', {}).get('skill') == 'simplify' for block in content or [])
    return False


def dispatch_ids(row, is_kind):
    """The tool_use ids of the Agent dispatches in this row whose input is_kind accepts."""
    if row.get('type') != 'assistant':
        return []
    return [block['id'] for block in row.get('message', {}).get('content') or []
            if block.get('type') == 'tool_use' and block.get('name') == 'Agent' and isinstance(block.get('id'), str)
            and isinstance(block.get('input'), dict) and is_kind(block['input'])]


def final_review_events(row):
    """(unlocks, call_id) pairs: a simplify call unlocks with no id to launch, a final review locks."""
    simplify = [(True, None)] if row_calls_simplify(row) else []
    return simplify + [(False, call_id) for call_id in dispatch_ids(row, is_final_review)]


def plan_review_events(row):
    """(unlocks, call_id) pairs: a plan simplify unlocks and a plan review locks, each only once it launched."""
    return ([(True, call_id) for call_id in dispatch_ids(row, is_plan_simplify)]
            + [(False, call_id) for call_id in dispatch_ids(row, is_plan_review)])


def launched_ids(row, ids):
    """The ids, among ids, that this row reports as launched: their tool_result is not an error.

    Only is_error decides this, never the result's text, which may be a review that says "not found" or "denied".
    """
    content = row.get('message', {}).get('content')
    if row.get('type') != 'user' or not isinstance(content, list):
        return []
    return [block['tool_use_id'] for block in content
            if block.get('type') == 'tool_result' and block.get('tool_use_id') in ids and block.get('is_error') is not True]


def ordered_events(path, row_events, until=None):
    """Return (timestamp, unlocks, call_id) in file order, from row_events on each line holding one of EVENT_NEEDLES,
    stopping at the first row after until when it is given.

    A row with no timestamp takes the previous row's, so file order holds when it is merged with another transcript.
    """
    events, timestamp = [], ''
    with open(path, 'rb') as transcript:
        for line in transcript:
            if not any(needle in line for needle in EVENT_NEEDLES):  # Parsing only these keeps a huge transcript fast.
                continue
            try:
                row = json.loads(line)
                if isinstance(row.get('timestamp'), str):
                    timestamp = row['timestamp']
                if until is not None and timestamp > until:  # A predecessor's rows after its handoff stay its own.
                    break
                found = row_events(row)
            except (ValueError, AttributeError, TypeError):  # A torn or odd line says nothing either way.
                continue
            events.extend((timestamp, unlocks, call_id) for unlocks, call_id in found)
    return events


def launched_dispatches(paths, ids):
    needles = [call_id.encode() for call_id in ids]
    launched = set()
    for path in paths:
        with open(path, 'rb') as transcript:
            for line in transcript:
                if not any(needle in line for needle in needles):  # Only lines naming one of the ids can hold its result.
                    continue
                try:
                    launched.update(launched_ids(json.loads(line), ids))
                except (ValueError, AttributeError, TypeError):
                    continue
    return launched


def unlocked_since_last_lock(scans, row_events):
    """True when an unlock comes after the last lock. Raises OSError if a file can't be read.

    An event with a call_id counts once that dispatch launched: it has a tool_result that is not an error, so the
    dispatch being judged, which has none yet, and one that was refused or not found don't count. Rows from several
    transcripts merge by timestamp. scans holds (path, until) pairs, as transcripts_to_scan gives them.
    """
    paths = [path for path, _ in scans]
    per_file = [ordered_events(path, row_events, until) for path, until in scans]
    ids = {call_id for events in per_file for _, _, call_id in events if call_id is not None}
    launched = launched_dispatches(paths, ids) if ids else set()
    since = False
    for _, unlocks, call_id in heapq.merge(*per_file, key=lambda event: event[0]):
        if call_id is None or call_id in launched:
            since = unlocks
    return since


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


def handoff_calls(folder):
    """(timestamp, path, prompt) for each own start_session call in the main transcripts in folder whose prompt starts
    with HANDOFF_MARKER."""
    calls = []
    for path in glob.glob(os.path.join(glob.escape(folder), '*.jsonl')):
        with open(path, 'rb') as transcript:
            for line in transcript:
                if not all(needle in line for needle in HANDOFF_NEEDLES):
                    continue
                try:
                    row = json.loads(line)
                    if row.get('type') != 'assistant' or not own_row(row, path):
                        continue
                    timestamp = row.get('timestamp') if isinstance(row.get('timestamp'), str) else ''
                    calls += [(timestamp, path, block['input']['prompt']) for block in row['message']['content'] or []
                              if block.get('type') == 'tool_use' and block.get('name') == START_SESSION
                              and isinstance(block.get('input'), dict) and isinstance(block['input'].get('prompt'), str)
                              and HANDOFF_MARKER.match(block['input']['prompt'])]
                except (ValueError, AttributeError, TypeError, KeyError):
                    continue
    return calls


def handoff_tie(path, calls):
    """(timestamp, path) of the call that handed off to path: among calls from other transcripts at or before path's
    first own user row, the latest whose prompt that row holds; None when there is none. Like the reporter's
    briefed_map, but within one folder, without reading the call's result, and with no fallback to a later call."""
    brief, first = first_user_row(path)
    ties = [(timestamp, other) for timestamp, other, prompt in calls
            if os.path.basename(other) != os.path.basename(path) and not (first and timestamp > first)
            and prompt in brief]
    return max(ties) if ties else None


def transcripts_to_scan(path):
    """(path, until) pairs: path and, when path is a subagent's, its session's main transcript, each read whole
    (until None); then that transcript's handoff predecessors, each read up to its handoff call."""
    # <session>/subagents/agent-x.jsonl: the session's own record is <session>.jsonl.
    paths = [path, path.rsplit(SUBAGENT_FOLDER, 1)[0] + '.jsonl'] if SUBAGENT_FOLDER in path else [path]
    scans = [(each, None) for each in paths]
    if 'Handoff ' not in first_user_row(paths[-1])[0]:  # Most sessions: no folder read at all.
        return scans
    calls = handoff_calls(os.path.dirname(paths[-1]))
    tie = handoff_tie(paths[-1], calls)
    while tie is not None and tie[1] not in paths:
        paths.append(tie[1])
        scans.append((tie[1], tie[0]))
        tie = handoff_tie(tie[1], calls)
    return scans


# Copied from hooks/guard-main-commit.py: keep them the same.
def native_drive(path):
    """path with a leading Git Bash drive (/c) as C: on Windows, and a bare /c as the root C:/ (C: alone is the
    drive's current folder), so it resolves like the native path; unchanged elsewhere."""
    if not WINDOWS:
        return path
    return MSYS_DRIVE.sub(lambda drive: drive.group(1).upper() + (':' if drive.end() < len(path) else ':/'), path)


def ordering_reason(path, row_events, reason):
    """reason unless an unlock comes after the last lock in the transcripts; None when there is no path or one
    can't be read."""
    if not isinstance(path, str) or not path:
        return None
    if WINDOWS:  # C:\x\session\subagents\agent-x.jsonl and /c/x/... both read as C:/x/..., so SUBAGENT_FOLDER matches
        path = native_drive(path.replace('\\', '/'))
    try:
        return None if unlocked_since_last_lock(transcripts_to_scan(path), row_events) else reason
    except OSError:
        return None


def decide(payload):
    """Return the reason to refuse this dispatch, or None to stay silent."""
    if payload.get('tool_name') != 'Agent' or not isinstance(payload.get('tool_input'), dict):
        return None
    tool_input = payload['tool_input']
    if tool_input.get('subagent_type') in UNNAMED_TYPES and not tool_input.get('model'):
        return UNNAMED_REASON
    if is_final_review(tool_input):
        return ordering_reason(payload.get('transcript_path'), final_review_events, SIMPLIFY_REASON)
    if is_plan_review(tool_input):
        return ordering_reason(payload.get('transcript_path'), plan_review_events, PLAN_SIMPLIFY_REASON)
    return None


def main():
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    try:
        reason = decide(json.load(sys.stdin.buffer))
        if reason:
            output = {'hookSpecificOutput': {
                'hookEventName': 'PreToolUse',
                'permissionDecision': 'deny',
                'permissionDecisionReason': reason,
            }}
            # Unbuffered, so a closed pipe fails here and not as a nonzero exit while Python shuts down.
            os.write(1, json.dumps(output).encode() + b'\n')
    except Exception as error:  # A broken guard must not block Agent.
        print(f'guard-agent-dispatch: {error}', file=sys.stderr)


if __name__ == '__main__':
    main()
