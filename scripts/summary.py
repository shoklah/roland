#!/usr/bin/env python3
"""Record the client summary page of a run or a change, find the last one recorded, and list what has none.

A run's key is {"date", "project", "branch"}, its record's own strings; a change's is {"spec": {"project", "path"}}.

record: keep the client copy of the page and append one line to the side file; print {"status": "ok", "hash",
        "bytes"}. The client copy is the page with each <!-- resume --> to <!-- /resume --> block cut and each
        relative <img src> made a data: URI, kept as <pages>/<hash>.html, hash the SHA-256 of its UTF-8 text. It is
        refused when it has no such block or an unmatched marker, an image it can't inline, a tag no page needs
        (BANNED_TAG, scripts included), markup a browser may read otherwise (ODD_MARKUP), an on*, srcdoc or ping
        attribute, a <meta http-equiv>, anything loaded from outside, any CSS image-set(), a link that is no #
        reference, http:, https: or mailto: URL, one to another site without target="_blank" and rel="noopener", the
        home folder's path, a session id, or more than MAX_BYTES bytes. The line is {"kind", "key", "link", "hash",
        "bytes", "written_at", "model", "account", "runs"}, appended under <summaries>.lock on a line of its own, and
        taken back with a page this call created when the write fails; link is --link, null when not given (a page with
        no artifact), account is the account_key of CLAUDE_CODE_ORGANIZATION_UUID, null when unset, and runs is --runs,
        the number of runs the page covers, null when not given.

last: print {"status": "ok", "link", "same_account"} from the key's newest line, link null when it has none and
      same_account true when the current account recorded it, or {"status": "ok", "link": null} with no line.

due: print {"status": "ok", "changes", "runs"}, the keys that need a summary, newest first and at most --limit in all,
     changes before runs. A change is due when it has no summary, when it has more runs than its newest summary covers,
     or, when that line has no runs, when one of its runs is newer than the line; a run is due when it has none. A run
     is a Small or Full record with a readable date and a run key.

records: print {"status": "ok", "runs", "records"}, runs how many of them are runs, records the log's records of a run's
         project and branch (its key may leave out the date) or of a change's spec, plan records included, oldest first,
         each cut to RECORD_FIELDS, its spec and the went of its findings; a missing field is null.

due and records give a record before schema 8 the headline and spec it leaves out from its --backfill line.

Prints one JSON object. Exit codes: done 0, a page or key it refuses or a read or write that fails 1 ({"status":
"refused", "reason"}), changing nothing, usage error 2 (on stderr, nothing on stdout).

Usage: summary.py [--summaries FILE] [--pages DIR] [--log FILE] record --kind run|change --key JSON
                  [--link URL] --page FILE --model NAME [--runs N]
       summary.py [--summaries FILE] [--pages DIR] [--log FILE] last --kind run|change --key JSON
       summary.py [--summaries FILE] [--log FILE] [--backfill FILE] due [--limit N]
       summary.py [--log FILE] [--backfill FILE] records --kind run|change --key JSON
"""
import argparse
import base64
import datetime
import functools
import hashlib
import html
import html.parser
import json
import mimetypes
import os
import re
import sys
import tempfile
import time

MAX_BYTES = 4 * 1024 * 1024
WINDOWS = os.name == 'nt'
if WINDOWS:
    import msvcrt
else:
    import fcntl

BANNED_TAG = re.compile(r'<(script|(?:iframe|frame|object|embed|base|link|animate|set|textarea|xmp|noembed|noframes|'
                        r'noscript|plaintext)\b)', re.I | re.A)
# The attributes of a start tag, each after a blank, and any markup but a start tag, an end tag with no attributes, a
# doctype, a comment with no < in it, and a whole <title> or <style> with none in its content. Every parser and
# browser reads those alike, so what check_copy reads is what a browser does.
ATTRS = (r'''(?:[ \t\n\f]+[a-z_:@][\w:.-]*(?:[ \t\n\f]*=[ \t\n\f]*(?:"[^"]*"|'[^']*'|[!#-&(-;?-_a-~]+))?)*'''
         r'''[ \t\n\f]*''')
ODD_MARKUP = re.compile(r'<(?=[a-z/!?])(?!(?!title|style)[a-z][\w:-]*' + ATTRS + r'/?>|(title|style)' + ATTRS
                        + r'>[^<]*</\1>|/[a-z][\w:-]*[ \t\n\f]*>|!doctype[^<>]*>|!--[^<]*?-->)', re.I | re.A)
# What CSS loads: group 1 is None unless it is a data: URI or a # reference. An image-set() is never read.
CSS_LOAD = re.compile(r'image-set\(|(?:(?<![\w-])url\(|@import(?:\s*url\()?)[\s"\']*(data:|#)?', re.I)
CSS_ESCAPE = re.compile(r'\\(?:([0-9a-fA-F]{1,6})[ \t\n\f]?|(.))')
URL_ATTRS = ('src', 'href', 'xlink:href', 'poster', 'background', 'action', 'formaction', 'data')
SESSION_ID = re.compile(r'local_[0-9a-f]{8}-')
RECORD_FIELDS = ('path', 'date', 'project', 'branch', 'archive', 'plan', 'headline')


class Refused(Exception):
    pass


def parse_args(argv):
    parser = argparse.ArgumentParser(prog='summary.py', description='Record client summary pages and find them again.')
    parser.add_argument('--summaries', default=os.path.expanduser('~/.claude/workflow-summaries.jsonl'),
                        help='the side file, one line per summary (default: ~/.claude/workflow-summaries.jsonl)')
    parser.add_argument('--pages', default=os.path.expanduser('~/.claude/workflow-archive/summaries'),
                        help='the folder of kept pages (default: ~/.claude/workflow-archive/summaries)')
    parser.add_argument('--log', default=os.path.expanduser('~/.claude/workflow-log.jsonl'),
                        help='the run log (default: ~/.claude/workflow-log.jsonl)')
    parser.add_argument('--backfill', default=os.path.expanduser('~/.claude/workflow-log-backfill.jsonl'),
                        help='facts older records leave out (default: ~/.claude/workflow-log-backfill.jsonl)')
    subs = parser.add_subparsers(dest='command', required=True)
    for name, text in (('record', "keep a page's client copy and append its line"),
                       ('last', "print the link of the key's newest summary"),
                       ('records', "print the log's records of a run or a change")):
        sub = subs.add_parser(name, help=text, description=text)
        sub.add_argument('--kind', required=True, choices=('run', 'change'))
        sub.add_argument('--key', required=True, help='the key, as JSON')
        if name == 'record':
            sub.add_argument('--link', help="the published page's URL, left out for a page with no artifact")
            sub.add_argument('--page', required=True, help='the page, an HTML file with its images beside it')
            sub.add_argument('--model', required=True, help='the model that wrote the page')
            sub.add_argument('--runs', type=int, help='how many runs the page covers, as records printed it')
    text = 'list the changes and runs that need a summary'
    sub = subs.add_parser('due', help=text, description=text)
    sub.add_argument('--limit', type=int, default=20, help='the most keys to list (default: 20)')
    opts = parser.parse_args(argv)
    if opts.command == 'due' and opts.limit < 0:
        sub.error('--limit must be 0 or more')
    if opts.command == 'record' and opts.runs is not None and opts.runs < 0:
        parser.error('--runs must be 0 or more')
    return opts


# write_atomic through read_summaries are copied from scripts/workflow-report.py, since scripts can't import each other:
# keep them the same.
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


def unit_key(text):
    """A unit's stable key: the first 16 hex characters of text's SHA-256."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


@functools.lru_cache(maxsize=None)
def account_key(org):
    """An account's key: unit_key of its organisation, None for none."""
    return None if org is None else unit_key(org)


def parse_time(value):
    """Aware UTC datetime from an ISO 8601 string or YYYY-MM-DD, or None."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace('Z', '+00:00')
    try:
        t = datetime.datetime.fromisoformat(text)
    except ValueError:
        try:
            # Python 3.9's fromisoformat needs the offset's colon: +0100 reads as +01:00.
            t = datetime.datetime.fromisoformat(re.sub(r'([+-]\d\d)(\d\d)$', r'\1:\2', text))
        except ValueError:
            try:
                t = datetime.datetime.strptime(text[:19], '%Y-%m-%dT%H:%M:%S')
            except ValueError:
                return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t.astimezone(datetime.timezone.utc)


def read_jsonl(path, stats):
    """Yield the JSON objects in a file, counting lines that don't parse as objects."""
    try:
        f = open(path, 'rb')
    except OSError:
        return
    with f:
        for raw in f:
            if raw.isspace():
                continue
            try:
                row = json.loads(raw)
            except (ValueError, RecursionError):
                row = None
            if not isinstance(row, dict):
                stats['skipped'] += 1
                continue
            yield row


def field(obj, key, kind, default):
    """obj[key] when it has the expected type, else default. A bool is never an int, as in num."""
    value = obj.get(key)
    return value if isinstance(value, kind) and not (kind is int and isinstance(value, bool)) else default


def run_ref(r):
    """The date, project and branch that name a run record."""
    return {key: field(r, key, str, None) for key in ('date', 'project', 'branch')}


def read_backfill(path, stats):
    """The side file's lines keyed by (date, project, branch), a later line replacing an earlier one; a line whose
    triple is not three strings is skipped and counted like a malformed line."""
    lines = {}
    for row in read_jsonl(path, stats):
        triple = tuple(run_ref(row).values())
        if None in triple:
            stats['skipped'] += 1
            continue
        lines[triple] = row
    return lines


def fill_backfill(rec, backfill):
    """Give a record before schema 8 each fact it leaves out from its backfill line; its own fact always wins."""
    if field(rec, 'schema', int, 1) < 8:
        line = backfill.get(tuple(run_ref(rec).values()), {})
        for key in ('headline', 'spec', 'goal'):
            if key not in rec and key in line:
                rec[key] = line[key]


def read_went(finding):
    """A finding's went when it is a dict whose one key is issue or session, holding a string, else None."""
    went = field(finding, 'went', dict, {})
    return dict(went) if len(went) == 1 and any(isinstance(went.get(k), str) for k in ('issue', 'session')) else None


def key_tuple(kind, key):
    """A key's strings, (date, project, branch) for a run and (project, path) for a change, or None for a bad key."""
    if kind == 'change':
        key = key.get('spec') if isinstance(key, dict) else None
    if not isinstance(key, dict):
        return None
    names = tuple(key.get(n) for n in (('project', 'path') if kind == 'change' else ('date', 'project', 'branch')))
    return names if all(isinstance(n, str) and n for n in names) else None


def read_summaries(path, stats):
    """The side file's newest line per (kind, key_tuple), counting the malformed lines; of two lines written in one
    second the later in the file wins."""
    newest = {}
    for line in read_jsonl(path, stats):
        kind, digest, size, link = (line.get(k, '') for k in ('kind', 'hash', 'bytes', 'link'))
        names = key_tuple(kind, line.get('key')) if kind in ('run', 'change') else None
        written = parse_time(line.get('written_at'))
        if (names is None or written is None or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)
                or not isinstance(size, int) or isinstance(size, bool)
                or link is not None and not (isinstance(link, str) and link)):  # null for a page with no artifact
            stats['skipped'] += 1
            continue
        if (kind, names) not in newest or written >= newest[kind, names][0]:
            account = line.get('account')
            newest[kind, names] = written, dict(line, account=account if isinstance(account, str) else None)
    return {key: line for key, (_, line) in newest.items()}


class Tags(html.parser.HTMLParser):
    """The start tags of a page, as (offset, source, tag, attributes), tag and attribute names in lower case. A page
    with a tag no page needs, or with markup a browser may read otherwise, is refused."""

    def __init__(self, text):
        super().__init__()
        banned = BANNED_TAG.search(text)
        if banned:
            raise Refused('the page holds a <%s: %s' % (banned.group(1).lower(), text[banned.start():][:200]))
        odd = ODD_MARKUP.search(text)
        if odd:
            raise Refused('a tag, comment, title or style that is not written plainly (write a < in text, a title or a '
                          'style as &lt;, and leave tags out of comments): %s' % text[odd.start():][:200])
        self.found = []
        self.starts = [0]
        for line in text.split('\n'):
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        line, column = self.getpos()
        self.found.append((self.starts[line - 1] + column, self.get_starttag_text(), tag, attrs))


def data_uri(folder, src):
    """The image file src names beside the page, as a data: URI."""
    path = os.path.realpath(os.path.join(folder, src))
    if not path.startswith(os.path.realpath(folder) + os.sep):
        raise Refused("the image %s is outside the folder of the page" % src[:200])
    kind = mimetypes.guess_type(path)[0] or ''
    if not kind.startswith('image/'):
        raise Refused('%s is not an image' % src[:200])
    try:
        with open(path, 'rb') as f:
            return 'data:%s;base64,%s' % (kind, base64.b64encode(f.read()).decode('ascii'))
    except (OSError, ValueError) as e:
        raise Refused('could not read the image %s: %s' % (src[:200], e))


def client_copy(page_path):
    """The page's text with its resume blocks cut and its relative images inlined."""
    try:
        with open(page_path, encoding='utf-8') as f:
            text = f.read()
    except (OSError, ValueError) as e:
        raise Refused('could not read the page: %s' % e)
    parts = re.split('<!-- (/?)resume -->', text)  # text, marker, text, marker, text...
    markers = parts[1::2]
    if not markers or markers != ['', '/'] * (len(markers) // 2):
        raise Refused('the page needs a <!-- resume --> block, each closed by its own <!-- /resume -->')
    text = ''.join(parts[::4])

    copy, end = [], 0
    for start, source, tag, attrs in Tags(text).found:
        names = [name for name, _ in attrs]
        if tag != 'img' or 'src' not in names:
            continue
        at = names.index('src')  # the first of two is the one a browser reads
        src = (attrs[at][1] or '').strip()
        if re.match(r'[/\\#]|[a-z][a-z0-9+.-]*:', src, re.I):  # not relative: check_copy judges it
            continue
        attrs[at] = 'src', data_uri(os.path.dirname(os.path.abspath(page_path)), src)
        copy += [text[end:start], '<img%s>' % ''.join(
            ' ' + name if value is None else ' %s="%s"' % (name, html.escape(value)) for name, value in attrs)]
        end = start + len(source)
    return ''.join(copy) + text[end:]


def read_url(value):
    """An attribute's URL as a browser reads it: no control characters or spaces around it, no tab or newline in it."""
    return re.sub(r'[\t\n\r]', '', value or '').strip(''.join(map(chr, range(33))))


def is_local(url):
    """Whether url loads nothing from outside: a data: URI or a # reference."""
    return url.lower().startswith(('data:', '#'))


def css_character(escape):
    """The character a CSS escape stands for."""
    code = int(escape.group(1) or '0', 16)
    return escape.group(2) or (chr(code) if code < 0x110000 else '\ufffd')


def check_copy(text, home):
    """Refuse a client copy that is too large, runs a script, loads or embeds something from outside, holds a link that
    is no web, mail or # one, links to another site without a new tab, or names the home folder or a session."""
    size = len(text.encode('utf-8'))
    if size > MAX_BYTES:
        raise Refused('the page is %d bytes, over the %d allowed: use fewer or smaller images' % (size, MAX_BYTES))
    plain = html.unescape(text)
    if home in plain or home.replace('\\', '/') in plain:
        raise Refused("the page holds the home folder's path outside its resume block")
    session = SESSION_ID.search(plain)
    if session:
        raise Refused('the page holds a session id outside its resume block: %s' % session.group())
    for css in (plain, CSS_ESCAPE.sub(css_character, plain)):  # as written, and with its escapes read
        for load in CSS_LOAD.finditer(css):
            if load.group(1) is None:
                raise Refused('the page loads something from outside, or uses image-set(), in its CSS: %s'
                              % css[load.start():][:200])
    for _, source, tag, attrs in Tags(text).found:
        for name, _ in attrs:
            if name.startswith('on') or name in ('srcdoc', 'ping') or (tag == 'meta' and name == 'http-equiv'):
                raise Refused('the page holds the attribute %s: %s' % (name[:50], source[:200]))
        if tag == 'a':
            first = dict(reversed(attrs))
            links = [url for url in (read_url(value) for name, value in attrs if name in ('href', 'xlink:href'))
                     if not url.startswith('#')]
            if not all(re.match('(https?|mailto):', url, re.I) for url in links):
                raise Refused('a link must be a # reference or an http:, https: or mailto: URL: %s' % source[:200])
            if (links and ((first.get('target') or '').lower() != '_blank'
                           or 'noopener' not in (first.get('rel') or '').lower().split())):
                raise Refused('a link to another site needs target="_blank" and rel="noopener": %s' % source[:200])
            continue
        for name, value in attrs:
            if name == 'srcset':  # its URLs, without their sizes
                urls = [u for u in (value or '').split() if not re.fullmatch(r'[\d.]+[wxh],?|,', u)]
            elif name in URL_ATTRS:
                urls = [read_url(value)]
            else:
                continue
            if not all(map(is_local, urls)):
                raise Refused('the page loads something from outside: %s' % source[:200])


def key_dict(kind, names):
    """The key a key_tuple came from."""
    return ({'spec': dict(zip(('project', 'path'), names))} if kind == 'change'
            else dict(zip(('date', 'project', 'branch'), names)))


def records_tuple(kind, key):
    """What picks the records of a key, and the same of a record: its key_tuple, a run's with its date left out of
    account, or None for a bad key."""
    if kind == 'run' and isinstance(key, dict):
        key = dict(key, date='any')
    return key_tuple(kind, key)


def log_records(log, backfill):
    """The log's records, each filled by fill_backfill."""
    stats = {'skipped': 0}
    lines = read_backfill(backfill, stats)
    records = list(read_jsonl(log, stats))
    for record in records:
        fill_backfill(record, lines)
    return records


def read_key(opts, tuple_of=key_tuple):
    """The --key option as its tuple_of."""
    try:
        names = tuple_of(opts.kind, json.loads(opts.key))
    except (ValueError, RecursionError):
        names = None
    if names is None:
        raise Refused('--key is not the JSON key of a %s' % opts.kind)
    return names


def current_account():
    return account_key(os.environ.get('CLAUDE_CODE_ORGANIZATION_UUID') or None)


def cmd_record(opts):
    names = read_key(opts)
    if opts.link == '':
        raise Refused('--link is empty')
    copy = client_copy(opts.page)
    check_copy(copy, os.path.expanduser('~'))
    data = copy.encode('utf-8')
    digest = hashlib.sha256(data).hexdigest()
    os.makedirs(opts.pages, mode=0o700, exist_ok=True)
    fd = os.open(opts.summaries + '.lock', os.O_RDWR | os.O_CREAT, 0o600)
    locked = False
    try:
        lock_exclusive(fd)
        locked = True
        page = os.path.join(opts.pages, digest + '.html')
        created = not os.path.exists(page)
        # The side file opens before the page is written, so one that can't be opened leaves no page behind. It is
        # unbuffered, so nothing is left to write once a failed line is cut.
        with open(opts.summaries, 'a+b', buffering=0) as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(size - 1, 0))
            start = b'' if f.read(1) in (b'', b'\n') else b'\n'  # a last line cut short keeps to itself
            now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            line = start + json.dumps({'kind': opts.kind, 'key': key_dict(opts.kind, names), 'link': opts.link,
                                       'hash': digest, 'bytes': len(data), 'written_at': now, 'model': opts.model,
                                       'account': current_account(), 'runs': opts.runs}).encode('utf-8') + b'\n'
            try:
                write_atomic(page, copy)
                if f.write(line) != len(line):
                    raise OSError('could not write the whole line to %s' % opts.summaries)
            except OSError:
                try:
                    f.truncate(size)
                finally:
                    if created and os.path.exists(page):
                        os.unlink(page)
                raise
    finally:
        try:
            if locked:
                unlock(fd)
        finally:
            os.close(fd)
    return {'status': 'ok', 'hash': digest, 'bytes': len(data)}


def cmd_last(opts):
    line = read_summaries(opts.summaries, {'skipped': 0}).get((opts.kind, read_key(opts)))
    if line is None:
        return {'status': 'ok', 'link': None}
    account = current_account()
    return {'status': 'ok', 'link': line['link'], 'same_account': account is not None and line['account'] == account}


def is_run(record):
    """Whether a record is a run, one a summary can cover: Small or Full, with a readable date and a run key."""
    return (record.get('path') in ('small', 'full') and parse_time(record.get('date')) is not None
            and key_tuple('run', record) is not None)


def change_due(line, times):
    """Whether a change whose runs finished at times needs a page, line being its newest summary. A run is counted, not
    timed, where line says how many its page covers: one that finished while the page was written is older than line."""
    if line is None:
        return True
    covered = field(line, 'runs', int, None)
    return parse_time(line['written_at']) < max(times) if covered is None else covered < len(times)


def cmd_due(opts):
    summaries = read_summaries(opts.summaries, {'skipped': 0})
    runs, changes = {}, {}  # each run's time, and the times of each change's runs, by key_tuple
    for record in filter(is_run, log_records(opts.log, opts.backfill)):
        finished = parse_time(record['date'])
        runs[key_tuple('run', record)] = finished
        change = key_tuple('change', record)
        if change is not None:
            changes.setdefault(change, []).append(finished)
    due_changes = [names for names in sorted(changes, key=lambda names: max(changes[names]), reverse=True)
                   if change_due(summaries.get(('change', names)), changes[names])][:opts.limit]
    due_runs = [names for names in sorted(runs, key=runs.get, reverse=True)
                if ('run', names) not in summaries][:opts.limit - len(due_changes)]
    return {'status': 'ok', 'changes': [key_dict('change', names) for names in due_changes],
            'runs': [key_dict('run', names) for names in due_runs]}


def cmd_records(opts):
    names = read_key(opts, records_tuple)
    records = [r for r in log_records(opts.log, opts.backfill) if records_tuple(opts.kind, r) == names]
    oldest = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)  # a record with no readable date comes first
    records.sort(key=lambda r: parse_time(r.get('date')) or oldest)
    found = []
    for record in records:
        spec = key_tuple('change', record)
        went = [read_went(finding) for step in field(record, 'steps', list, []) if isinstance(step, dict)
                for finding in field(step, 'findings', list, []) if isinstance(finding, dict)]
        found.append(dict({name: field(record, name, str, None) for name in RECORD_FIELDS},
                          spec=None if spec is None else key_dict('change', spec)['spec'],
                          went=[w for w in went if w is not None]))
    return {'status': 'ok', 'runs': sum(map(is_run, records)), 'records': found}


def main(argv):
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    opts = parse_args(argv)
    try:
        result = {'record': cmd_record, 'last': cmd_last, 'due': cmd_due, 'records': cmd_records}[opts.command](opts)
    except (Refused, OSError) as e:  # an OSError is a write that failed
        print(json.dumps({'status': 'refused', 'reason': str(e)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
