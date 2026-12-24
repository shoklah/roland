"""Tests for the summary script. They run the real script against a temp folder standing in for the home.

Run with: /usr/bin/python3 -I tests/test_summary.py
"""
import base64
import hashlib
import importlib.util
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# The script sits in ../scripts in the repo and in .. once installed to ~/.claude/scripts/tests.
SCRIPTS_DIR = os.path.join(HERE, '..', 'scripts') if os.path.isdir(os.path.join(HERE, '..', 'scripts')) else os.path.join(HERE, '..')
SCRIPT = os.path.join(SCRIPTS_DIR, 'summary.py')
PYTHON = sys.executable
CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in ('XDG_STATE_HOME', 'CLAUDE_CODE_ORGANIZATION_UUID')}

RUN_KEY = {'date': '2026-12-20T10:00:00Z', 'project': '/p/app', 'branch': 'feat/x'}
CHANGE_KEY = {'spec': {'project': '/p/app', 'path': 'docs/superpowers/specs/a-design.md'}}
RESUME = '<!-- resume --><pre>/Users/x</pre><!-- /resume -->'
GOOD = '<html><body><p>Done</p>' + RESUME + '</body></html>'
LINK = 'https://claude.ai/a/1'
MAX_BYTES = 4 * 1024 * 1024

# A process holding the side file's lock as the script does, for 2 seconds.
HOLD_LOCK = """import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location('summary', sys.argv[1])
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)
fd = os.open(sys.argv[2], os.O_RDWR | os.O_CREAT)
summary.lock_exclusive(fd)
print('locked', flush=True)
time.sleep(2)
summary.unlock(fd)
"""


# Copied from tests/test_report.py, since tests can't import each other: keep them the same.
def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SummaryBase(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='summary test '))
        self.summaries = os.path.join(self.root, 'summaries.jsonl')
        self.pages = os.path.join(self.root, 'pages')
        self.env = dict(CLEAN_ENV, HOME=self.root, USERPROFILE=self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def process(self, *args, env=None, **options):
        return subprocess.run([PYTHON, '-I', SCRIPT, '--summaries', self.summaries, '--pages', self.pages,
                               '--log', os.path.join(self.root, 'log.jsonl'),
                               '--backfill', os.path.join(self.root, 'backfill.jsonl'), *args], cwd=self.root,
                              capture_output=True, text=True, encoding='utf-8', env=dict(self.env, **(env or {})),
                              timeout=60, **options)

    def call(self, *args, env=None):
        p = self.process(*args, env=env)
        self.assertEqual(p.stderr, '')
        return p.returncode, json.loads(p.stdout)

    def record(self, page, kind='run', key=RUN_KEY, link=LINK, env=None):
        return self.call('record', '--kind', kind, '--key', key if isinstance(key, str) else json.dumps(key),
                         *(() if link is None else ('--link', link)), '--page', page, '--model', 'haiku', env=env)

    def last(self, kind='run', key=RUN_KEY, env=None):
        return self.call('last', '--kind', kind, '--key', json.dumps(key), env=env)

    def page(self, html, **files):
        folder = tempfile.mkdtemp(dir=self.root)
        for name, data in files.items():
            path = os.path.join(folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(data)
        path = os.path.join(folder, 'index.html')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(html)
        return path

    def read(self, name):
        with open(os.path.join(self.root, name), encoding='utf-8') as f:
            return f.read()

    def line(self, **fields):
        return dict({'kind': 'run', 'key': RUN_KEY, 'link': LINK, 'hash': 'a' * 64, 'bytes': 1,
                     'written_at': '2026-12-20T11:00:00Z', 'model': 'haiku', 'account': None}, **fields)

    def append(self, name, *rows):
        with open(os.path.join(self.root, name), 'a', encoding='utf-8') as f:
            f.write(''.join((x if isinstance(x, str) else json.dumps(x)) + '\n' for x in rows))

    def lines(self):
        return [json.loads(line) for line in self.read('summaries.jsonl').splitlines()]

    def kept(self, out):
        """The text of the page a record call kept."""
        return self.read(f"pages/{out['hash']}.html")

    def assert_nothing_written(self):
        self.assertFalse(os.path.isdir(self.pages) and os.listdir(self.pages))
        self.assertFalse(os.path.isfile(self.summaries) and self.read('summaries.jsonl'))


class Record(SummaryBase):
    def test_record_keeps_the_client_copy_by_hash_and_appends_a_line(self):
        code, out = self.record(self.page(GOOD))
        copy = '<html><body><p>Done</p></body></html>'
        digest = hashlib.sha256(copy.encode()).hexdigest()
        self.assertEqual((code, out), (0, {'status': 'ok', 'hash': digest, 'bytes': len(copy.encode())}))
        self.assertEqual(self.read(f'pages/{digest}.html'), copy)
        line, = self.lines()
        self.assertRegex(line.pop('written_at'), r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(line, {'kind': 'run', 'key': RUN_KEY, 'link': LINK, 'hash': digest,
                                'bytes': len(copy.encode()), 'model': 'haiku', 'account': None, 'runs': None})

    def test_record_takes_a_change(self):
        self.assertEqual(self.record(self.page(GOOD), 'change', CHANGE_KEY)[0], 0)
        line, = self.lines()
        self.assertEqual((line['kind'], line['key']), ('change', CHANGE_KEY))

    def test_record_without_a_link_stores_a_null_one(self):
        self.assertEqual(self.record(self.page(GOOD), link=None)[0], 0)
        self.assertIsNone(self.lines()[0]['link'])

    def test_record_stores_the_number_of_runs_the_page_covers(self):
        args = ('record', '--kind', 'change', '--key', json.dumps(CHANGE_KEY), '--link', LINK, '--page',
                self.page(GOOD), '--model', 'sonnet', '--runs')
        self.assertEqual(self.call(*args, '2')[0], 0)
        self.assertEqual(self.lines()[0]['runs'], 2)
        self.assertEqual(self.process(*args, '-1').returncode, 2)

    def test_record_writes_only_the_keys_own_fields(self):
        self.assertEqual(self.record(self.page(GOOD), key=dict(RUN_KEY, headline='h'))[0], 0)
        self.assertEqual(self.lines()[0]['key'], RUN_KEY)

    def test_record_counts_utf8_bytes(self):
        code, out = self.record(self.page('<p>é</p>' + RESUME))
        self.assertEqual((code, out['bytes']), (0, 9))
        self.assertEqual(out['hash'], hashlib.sha256('<p>é</p>'.encode('utf-8')).hexdigest())

    def test_record_stores_the_account_key_never_the_uuid(self):
        self.assertEqual(self.record(self.page(GOOD), env={'CLAUDE_CODE_ORGANIZATION_UUID': 'org-1'})[0], 0)
        self.assertEqual(self.lines()[0]['account'], hashlib.sha256(b'org-1').hexdigest()[:16])
        self.assertNotIn('org-1', self.read('summaries.jsonl'))

    def test_record_inlines_a_relative_image(self):
        uri = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG a').decode()
        for html, copy in (
                ('<p>é</p>\n<img src="shots/a.png"> <b>x</b>', f'<p>é</p>\n<img src="{uri}"> <b>x</b>'),
                ('<IMG\n SRC=shots/a.png>', f'<img src="{uri}">'),
                ("<img alt='src=\"b.png\" &amp; c' src='shots/a.png' hidden />",
                 f'<img alt="src=&quot;b.png&quot; &amp; c" src="{uri}" hidden>'),
                ('<img src="shots/a.png">\n<img src="./shots/a.png">', f'<img src="{uri}">\n<img src="{uri}">')):
            with self.subTest(html):
                code, out = self.record(self.page(html + RESUME, **{'shots/a.png': b'\x89PNG a'}))
                self.assertEqual(code, 0, out)
                self.assertEqual(self.kept(out), copy)

    def test_record_refuses_and_writes_nothing(self):
        with open(os.path.join(self.root, 'out.png'), 'wb') as f:
            f.write(b'x')
        outside = 'loads something from outside'
        blank = 'target="_blank"'
        link = 'a link must be'
        odd = 'not written plainly'
        new_tab = ' target="_blank" rel="noopener">'
        cases = [(html, html + RESUME, reason) for html, reason in (
            ('<script>', '<script'), ('<SCRIPT src=x>', '<script'), ('<!-- <script> -->', '<script'), ('<!-- <b> -->', odd),
            ('<img src="https://x/y.png">', outside), ('<IMG SRC=https://x/y.png>', outside),
            ("<img\n  src\n=\n'https://x/y.png'\n>", outside), ('<img/src=//x/y.png>', odd), ('<img src=//x/y.png>', outside),
            ('<img src="&#104;ttps://x/y.png">', outside),
            ('<!--><img src="https://x/y.png">-->', odd), ('<!-- a --!><img src="https://x/y.png">-->', odd),
            ('<![CDATA[><img src="https://x/y.png">]]>', odd),
            ('<svg><![CDATA[ > <!-- ]]></svg><img src="https://x/y.png">', odd),
            ('</p a="><!-- "><img src="https://x/y.png">', odd), ('</ p>', odd), ('<?a><!-- ?>', odd),
            ("<p a=='><img src=https://x/y.png>'>", odd), ("<img a==' src=https://x/y.png '>", odd),
            ("<img a=\xa0' src=https://x/y.png '>", odd), ('<img alt="a"src="https://x/y.png">', odd),
            ('<p a="><img src=https://x/y.png>', odd),
            ('<link rel="stylesheet" href="https://x">', '<link'), ('<LINK REL=stylesheet HREF=style.css>', '<link'),
            ('<link rel="preload" as="image" imagesrcset="https://x/a.png 1x">', '<link'),
            ('<svg><image><set attributeName="href" to="https://x/a.png"/></image></svg>', '<set'),
            ('<svg><a href="#x"><animate attributeName="href" values="javascript:f()"/></a></svg>', '<animate'),
            ('<a href="https://x" ping="https://y"' + new_tab, 'ping'),
            ('@import "https://x"', outside), ("<style>@IMPORT\n'https://x'</style>", outside),
            ('<style>@import url(https://x)</style>', outside),
            ('url(https://x/f.woff)', outside), ("<style>p{background:URL(\n'https://x/a.png')}</style>", outside),
            ('<p style="background:url(&quot;https://x/a.png&quot;)">', outside),
            ('<img srcset="https://x/a.png 2x">', outside),
            ('<img srcset="data:image/png;base64,AA== 1x, https://x/a.png 2x">', outside),
            ('<svg><image href="https://x/a.png"/></svg>', outside),
            ('<use xlink:href="https://x/s.svg#a"/>', outside),
            ('<video src="a.mp4"></video>', outside),
            ('<a href="https://github.com/o/r/pull/1">', blank), ('<A HREF=https://x>', blank),
            ('<a href="https://x" target="_blank">', blank), ('<a href="https://x" rel="noopener">', blank),
            ('<a href="https://x" target="_self" target="_blank" rel="noopener">', blank),
            ('<svg><a xlink:href="https://x"></a></svg>', blank),
            *(('<title>%s</title><img src="https://x.test/y.png"><a href="https://x.test">l</a>' % text, odd)
              for text in ('Handling <!-- in pages', '</ title><!-- ', '</title\x0b><!-- ', '</title\xa0><!-- ', '<b>')),
            ('<svg><title>a <!-- </title></svg>', odd), ('<title/><!-- </title>', odd), ('<title>a', odd),
            ('<style></style a><!-- </style><img src="https://x.test/y.png">', odd),
            *(('<%s></ %s><!-- </%s><img src="https://x.test/y.png">' % (tag, tag, tag), '<' + tag.lower())
              for tag in ('textarea', 'TextArea', 'xmp', 'noembed', 'noframes', 'noscript', 'plaintext')),
            ('<p onclick="f()">', 'onclick'), ('<svg ONLOAD=f()>', 'onload'), ('<a href="#a" onfocus="f()">', 'onfocus'),
            ('<div srcdoc="&lt;p>">', 'srcdoc'), ('<iframe>', '<iframe'), ('<IFRAME SRC="data:text/html,x">', '<iframe'),
            ('<frame>', '<frame'), ('<object>', '<object'), ('<embed>', '<embed'), ('<base target="_blank">', '<base'),
            ('<meta http-equiv="refresh" content="0;url=https://x">', 'http-equiv'),
            ('<a href="javascript:f()"' + new_tab, link), ('<a href="&#1; JavaScript:f()"' + new_tab, link),
            ('<a href="\x01javascript:f()"' + new_tab, link), ('<a href="java\n\tscript:f()"' + new_tab, link),
            ('<a href="data:text/html,x"' + new_tab, link), ('<a href="other.html"' + new_tab, link),
            ('<svg><a xlink:href="javascript:f()"' + new_tab, link),
            ('<video poster="https://x/a.png">', outside), ('<body background=//x/a.png>', outside),
            ('<form action="https://x">', outside), ('<button formaction="https://x">', outside),
            ('<p data="https://x">', outside),
            *((html, 'image-set(') for html in (
                '<style>p{x:image-set(/*)*/"https://x.test/a.png" 1x)}</style>',
                '<p style="x:image-set(/*)*/&quot;https://x.test/a.png&quot; 1x)">',
                '<style>p{background:-webkit-IMAGE-SET("data:,a" 1x)}</style>',
                '<style>p{background:image\\-set("https://x/a.png" 1x)}</style>')),
            ('<style>p{background:u\\72l(https://x/a.png)}</style>', outside),
            ('<style>p{background:\\000075 rl(https://x/a.png)}</style>', outside),
            ('<style>@\\69mport "https://x"</style>', outside),
            ('<p style="background:\\url(https://x/a.png)">', outside),
            ('<style><b></style>', odd), ('<style>p{}', odd),
            (f'<p>{self.root}/notes.md</p>', 'home folder'),
            ('<p>local_9c86ccf0-eb4e</p>', 'session id'),
            ('<img src="shots/missing.png">', 'shots/missing.png'),
            ('<img src="../out.png">', 'outside the folder'), ('<img src="index.html">', 'not an image'),
            ('<img src="/tmp/a.png">', outside), ('<img src="C:\\a.png">', outside),
            ('x' * (MAX_BYTES + 1), 'bytes'))]
        cases += [
            ('no resume block', '<p>Done</p>', 'resume'),
            ('an open with no close', '<p>Done</p><!-- resume -->', 'resume'),
            ('a close before an open', '<!-- /resume --><p>Done</p><!-- resume -->', 'resume'),
            ('a nested open', '<!-- resume -->' + RESUME, 'resume'),
            ('a second block with no close', RESUME + '<!-- resume -->', 'resume')]
        for label, html, reason in cases:
            shutil.rmtree(self.pages, ignore_errors=True)  # so a case wrongly recorded fails alone
            if os.path.exists(self.summaries):
                os.remove(self.summaries)
            with self.subTest(label[:80]):
                code, out = self.record(self.page(html))
                self.assertEqual((code, out['status'], sorted(out)), (1, 'refused', ['reason', 'status']))
                self.assertIn(reason, out['reason'])
                self.assertLess(len(out['reason']), 500)
                self.assert_nothing_written()

    def test_record_refuses_an_image_in_a_folder_whose_name_starts_like_the_pages(self):
        page = self.page('')
        sibling = os.path.dirname(page) + '-other'
        os.mkdir(sibling)
        for path, text in ((os.path.join(sibling, 'a.png'), 'x'),
                           (page, '<img src="../%s/a.png">%s' % (os.path.basename(sibling), RESUME))):
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        code, out = self.record(page)
        self.assertEqual(code, 1)
        self.assertIn('outside the folder', out['reason'])
        self.assert_nothing_written()

    def test_record_refuses_the_home_folder_with_forward_slashes(self):
        script = load(SCRIPT)
        for text in ('C:\\Users\\me\\a', 'C:/Users/me/a'):
            with self.subTest(text), self.assertRaises(script.Refused):
                script.check_copy(text, 'C:\\Users\\me')

    def test_record_refuses_a_bad_key_or_link(self):
        for label, kind, key, link in (
                ('a run with a change key', 'run', CHANGE_KEY, LINK), ('a change with a run key', 'change', RUN_KEY, LINK),
                ('not JSON', 'run', '{date', LINK), ('a list', 'run', [], LINK),
                ('a missing branch', 'run', {'date': 'd', 'project': 'p'}, LINK),
                ('an empty branch', 'run', dict(RUN_KEY, branch=''), LINK),
                ('a number', 'run', dict(RUN_KEY, date=1), LINK),
                ('a spec that is a path', 'change', {'spec': 'a.md'}, LINK), ('an empty link', 'run', RUN_KEY, '')):
            with self.subTest(label):
                code, out = self.record(self.page(GOOD), kind, key, link)
                self.assertEqual((code, out['status']), (1, 'refused'))
                self.assert_nothing_written()

    def test_record_refuses_a_page_it_cannot_read(self):
        latin = self.page(GOOD)
        with open(latin, 'wb') as f:
            f.write(b'\xe9' + RESUME.encode())
        for label, path in (('missing', os.path.join(self.root, 'none.html')), ('not UTF-8', latin)):
            with self.subTest(label):
                code, out = self.record(path)
                self.assertEqual((code, out['status']), (1, 'refused'))
                self.assert_nothing_written()

    def test_record_refuses_when_a_write_fails(self):
        with self.subTest('the side file'):
            os.mkdir(self.summaries)
            code, out = self.record(self.page(GOOD))
            self.assertEqual((code, out['status']), (1, 'refused'))
            self.assert_nothing_written()
            os.rmdir(self.summaries)
            os.rmdir(self.pages)
        with self.subTest('the pages folder'):
            with open(self.pages, 'w', encoding='utf-8'):
                pass
            code, out = self.record(self.page(GOOD))
            self.assertEqual((code, out['status']), (1, 'refused'))
            self.assert_nothing_written()

    @unittest.skipIf(os.name == 'nt', 'POSIX only: a file size limit')
    def test_an_append_that_fails_partway_changes_nothing(self):
        import resource
        kept = self.record(self.page(GOOD))[1]['hash']
        with open(self.summaries, 'a', encoding='utf-8') as f:
            f.write('x' * 5000)  # with no newline
        before = self.read('summaries.jsonl')
        limit = len(before) + 40
        for label, html in (('a new page', '<p>More</p>' + RESUME), ('a page already kept', GOOD)):
            with self.subTest(label):
                p = self.process('record', '--kind', 'run', '--key', json.dumps(RUN_KEY), '--link', LINK, '--page',
                                 self.page(html), '--model', 'haiku',
                                 preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)))
                self.assertEqual((p.returncode, json.loads(p.stdout)['status']), (1, 'refused'), p.stderr)
                self.assertEqual(self.read('summaries.jsonl'), before)
                self.assertEqual(os.listdir(self.pages), [kept + '.html'])

    def test_record_starts_a_line_of_its_own_after_one_with_no_newline(self):
        self.record(self.page(GOOD))
        whole = self.read('summaries.jsonl')
        for label, before in (('a fragment', whole + '{"kind": "ru'), ('a whole line', whole.rstrip('\n'))):
            with self.subTest(label):
                with open(self.summaries, 'w', encoding='utf-8') as f:
                    f.write(before)
                self.assertEqual(self.record(self.page(GOOD), link='https://claude.ai/a/2')[0], 0)
                self.assertTrue(self.read('summaries.jsonl').startswith(before + '\n{'))
                self.assertEqual(self.last()[1]['link'], 'https://claude.ai/a/2')

    def test_record_accepts_what_a_page_needs(self):
        for html in ('<a href="#top">', '<a name="top">', '<a href="https://x" target="_blank" rel="noopener">',
                     "<A\nHREF='https://x'\nTARGET=_blank REL='noreferrer noopener'>",
                     'url(data:font/woff2;base64,AA==)', "<style>p{background:url( 'data:image/png;base64,AA==')}</style>",
                     '<p style="background:url(&quot;data:image/png;base64,AA==&quot;)">',
                     '<path marker-end="url(#arrow)"/>', '<rect fill="url(#grad)"/>', '<use href="#icon"/>',
                     '<img src="data:image/png;base64,AA==">', '<img srcset="data:image/png;base64,AA== 2x">',
                     '<!DOCTYPE html><!-- the header --><title>a &lt;b&gt; &amp; c</title><p>1 < 2 & 3</p>',
                     '<title id="t">a &lt;!-- b</title><p>a</p>', '<svg><title>a</title></svg>',
                     '<style media="print">p>b{}</style>', '<p title="a -> b < c">', '<br/><hr class=a>',
                     '<!-- a -> b -->',
                     '<meta charset="utf-8"><meta name="viewport" content="width=device-width">',
                     '<a href="mailto:a@x.test" target="_blank" rel="noopener">',
                     '<a href=" HTTP://x" target="_blank" rel="noopener">', '<p data-src="https://x" data-on="x">',
                     '<video poster="data:image/png;base64,AA==">',
                     '<style>q::before{content: "\\201C"} a::after{content:"\\2192\\a"} .sm\\:p{color:red}</style>',
                     '<p>curl(1) reads https://x</p>', 'x' * MAX_BYTES,
                     f'<!-- resume --><pre>{self.root} local_9c86ccf0-eb4e</pre><!-- /resume -->'):
            with self.subTest(html[:80]):
                code, out = self.record(self.page(html + RESUME))
                self.assertEqual(code, 0, out)
        self.assertEqual(self.kept(out), '')  # both resume blocks of the last page are cut

    def test_record_creates_the_pages_folder(self):
        self.pages = os.path.join(self.root, 'archive', 'summaries')
        self.assertEqual(self.record(self.page(GOOD))[0], 0)
        self.assertEqual(len(os.listdir(self.pages)), 1)

    def test_record_twice_appends_two_lines_and_keeps_both_pages(self):
        first = self.record(self.page(GOOD))[1]['hash']
        before = self.read('summaries.jsonl')
        second = self.record(self.page('<p>More</p>' + RESUME))[1]['hash']
        self.assertTrue(self.read('summaries.jsonl').startswith(before))
        self.assertEqual([line['hash'] for line in self.lines()], [first, second])
        self.assertEqual(sorted(os.listdir(self.pages)), sorted([first + '.html', second + '.html']))

    def test_record_waits_for_a_held_lock(self):
        page = self.page(GOOD)
        holder = subprocess.Popen([PYTHON, '-c', HOLD_LOCK, SCRIPT, self.summaries + '.lock'], stdout=subprocess.PIPE,
                                  text=True, encoding='utf-8')
        try:
            self.assertEqual(holder.stdout.readline().strip(), 'locked')
            start = time.monotonic()
            code, _ = self.record(page)
            elapsed = time.monotonic() - start
        finally:
            holder.communicate(timeout=60)
        self.assertEqual(code, 0)
        self.assertGreaterEqual(elapsed, 1.5)
        self.assertEqual(len(self.lines()), 1)

    def test_a_usage_error_exits_2(self):
        for args in ((), ('record',), ('last', '--kind', 'week', '--key', '{}')):
            with self.subTest(args):
                p = self.process(*args)
                self.assertEqual((p.returncode, p.stdout), (2, ''))
                self.assertIn('usage', p.stderr)


class Last(SummaryBase):
    def write_lines(self, *lines):
        with open(self.summaries, 'w', encoding='utf-8'):
            pass
        self.append('summaries.jsonl', *lines)

    def test_last_gives_the_newest_line_of_the_key(self):
        old, new = self.line(link='old'), self.line(link='new', written_at='2026-12-21T09:00:00Z')
        others = [self.line(link='other', key=dict(RUN_KEY, branch='y'), written_at='2026-12-22T09:00:00Z'),
                  self.line(link='change', kind='change', key=CHANGE_KEY, written_at='2026-12-22T09:00:00Z')]
        for label, lines in (('in order', [old, new]), ('out of order', [new, old]),
                             ('one second', [self.line(link='old'), self.line(link='new')])):
            with self.subTest(label):
                self.write_lines(*lines, *others)
                self.assertEqual(self.last(), (0, {'status': 'ok', 'link': 'new', 'same_account': False}))
        self.assertEqual(self.last('change', CHANGE_KEY)[1]['link'], 'change')

    def test_last_says_whether_the_account_is_the_current_one(self):
        org = {'CLAUDE_CODE_ORGANIZATION_UUID': 'org-1'}
        self.record(self.page(GOOD), env=org)
        for label, env, same in (('the same', org, True), ('none set', {}, False),
                                 ('another', {'CLAUDE_CODE_ORGANIZATION_UUID': 'org-2'}, False)):
            with self.subTest(label):
                self.assertEqual(self.last(env=env), (0, {'status': 'ok', 'link': LINK, 'same_account': same}))
        self.write_lines(self.line())
        with self.subTest('none set and none recorded'):
            self.assertEqual(self.last()[1]['same_account'], False)

    def test_last_with_no_line_gives_a_null_link(self):
        self.assertEqual(self.last(), (0, {'status': 'ok', 'link': None}))
        self.write_lines(self.line(key=dict(RUN_KEY, date='2026-12-19')))
        self.assertEqual(self.last(), (0, {'status': 'ok', 'link': None}))

    def test_last_gives_the_null_link_of_a_page_recorded_without_one(self):
        self.write_lines(self.line(), self.line(link=None, written_at='2026-12-21T09:00:00Z'))
        self.assertEqual(self.last(), (0, {'status': 'ok', 'link': None, 'same_account': False}))

    def test_last_refuses_a_bad_key(self):
        code, out = self.last('change', RUN_KEY)
        self.assertEqual((code, out['status']), (1, 'refused'))

    def test_last_skips_a_malformed_line(self):
        later = '2026-12-22T09:00:00Z'
        no_link = self.line(written_at=later)
        del no_link['link']
        bad = ['not json', '[]', no_link]
        bad += (self.line(**dict({'link': 'bad', 'written_at': later}, **fields)) for fields in (
            {'kind': 'week'}, {'kind': ['run']}, {'key': 'x'}, {'key': CHANGE_KEY}, {'key': dict(RUN_KEY, date=None)},
            {'hash': 'A' * 64}, {'hash': 'a' * 63}, {'hash': 'a' * 64 + '\n'}, {'hash': None}, {'bytes': True},
            {'bytes': '1'}, {'link': ''}, {'link': 1}, {'link': False}, {'written_at': 'soon'}, {'written_at': None}))
        self.write_lines(*bad, self.line())
        self.assertEqual(self.last(), (0, {'status': 'ok', 'link': LINK, 'same_account': False}))
        stats = {'skipped': 0}
        kept = load(SCRIPT).read_summaries(self.summaries, stats)
        self.assertEqual(kept, {('run', ('2026-12-20T10:00:00Z', '/p/app', 'feat/x')): self.line()})
        self.assertEqual(stats['skipped'], len(bad))

    def test_an_account_that_is_no_string_reads_as_none(self):
        self.write_lines(self.line(account=5))
        line, = load(SCRIPT).read_summaries(self.summaries, {'skipped': 0}).values()
        self.assertIsNone(line['account'])


class LogBase(SummaryBase):
    """Fixtures for the commands that read the run log."""

    def log(self, *records):
        self.append('log.jsonl', *records)

    def entry(self, day, **fields):
        """A Full run's record, finished at 10:00 on that day of December."""
        return dict({'schema': 8, 'path': 'full', 'date': '2026-12-%02dT10:00:00Z' % day, 'project': '/p/app',
                     'branch': 'feat/%d' % day}, **fields)

    def key(self, record):
        return {name: record[name] for name in ('date', 'project', 'branch')}

    def spec(self, name):
        return {'project': '/p/app', 'path': 'docs/superpowers/specs/%s-design.md' % name}


class Due(LogBase):
    def summary(self, kind, key, written_at, **fields):
        self.append('summaries.jsonl', self.line(kind=kind, key=key, written_at=written_at, **fields))

    def due(self, *args):
        code, out = self.call('due', *args)
        self.assertEqual((code, out['status'], sorted(out)), (0, 'ok', ['changes', 'runs', 'status']))
        return out

    def test_a_run_with_no_summary_is_due_and_one_with_a_line_is_not(self):
        done, small, full = self.entry(1), self.entry(2, path='small'), self.entry(3)
        self.log(done, small, full)
        self.summary('run', self.key(done), '2026-12-01T11:00:00Z')
        self.assertEqual(self.due(), {'status': 'ok', 'changes': [], 'runs': [self.key(full), self.key(small)]})

    def test_a_page_recorded_without_a_link_counts_as_written(self):
        self.log(self.entry(1, spec=self.spec('a')))
        self.summary('run', self.key(self.entry(1)), '2026-12-01T11:00:00Z', link=None)
        self.summary('change', {'spec': self.spec('a')}, '2026-12-01T11:00:00Z', link=None)
        self.assertEqual(self.due(), {'status': 'ok', 'changes': [], 'runs': []})

    def test_plan_records_are_never_due_as_runs(self):
        self.log(self.entry(1, path='plan'), self.entry(2))
        self.assertEqual(self.due()['runs'], [self.key(self.entry(2))])

    def test_runs_come_newest_first_by_parsed_date(self):
        early, late = self.entry(1, date='2026-12-20T10:00:00+01:00'), self.entry(2, date='2026-12-20T09:30:00Z')
        for records in ((early, late), (late, early)):
            with self.subTest(records[0]['date']):
                with open(os.path.join(self.root, 'log.jsonl'), 'w', encoding='utf-8'):
                    pass
                self.log(*records)
                self.assertEqual(self.due()['runs'], [self.key(late), self.key(early)])

    def test_two_records_of_one_key_give_one_run(self):
        self.log(self.entry(1), self.entry(1))
        self.assertEqual(self.due()['runs'], [self.key(self.entry(1))])

    def test_a_change_is_due_when_a_run_of_its_spec_is_newer_than_its_summary(self):
        self.log(self.entry(5, spec=self.spec('a')), self.entry(1, spec=self.spec('a')))
        self.summary('change', {'spec': self.spec('a')}, '2026-12-03T10:00:00Z')
        self.assertEqual(self.due()['changes'], [{'spec': self.spec('a')}])

    def test_a_change_with_a_summary_newer_than_its_last_run_is_not_due(self):
        self.log(self.entry(5, spec=self.spec('a')), self.entry(9, path='plan', spec=self.spec('a')))
        self.summary('change', {'spec': self.spec('a')}, '2026-12-05T10:00:01Z')
        self.assertEqual(self.due()['changes'], [])

    def test_a_change_is_due_when_it_has_more_runs_than_its_page_covers(self):
        key = {'spec': self.spec('a')}
        self.log(self.entry(1, spec=self.spec('a')), self.entry(1, path='plan', spec=self.spec('a')),
                 self.entry(1, date='soon', spec=self.spec('a')))
        runs = json.loads(self.process('records', '--kind', 'change', '--key', json.dumps(key)).stdout)['runs']
        self.assertEqual(runs, 1)
        self.log(self.entry(2, spec=self.spec('a')))  # finished while the page was being written
        for covered, due in ((runs, [key]), (2, []), (True, []), ('1', [])):  # no count: by time, as below
            with self.subTest(covered):
                self.summary('change', key, '2026-12-03T10:00:00Z', runs=covered)
                self.assertEqual(self.due()['changes'], due)

    def test_a_spec_with_only_a_plan_record_is_not_due(self):
        self.log(self.entry(1, path='plan', spec=self.spec('a')))
        self.assertEqual(self.due(), {'status': 'ok', 'changes': [], 'runs': []})

    def test_two_runs_of_one_spec_give_one_change(self):
        self.log(self.entry(1, spec=self.spec('a')), self.entry(2, spec=self.spec('b')),
                 self.entry(3, spec=self.spec('a')))
        self.assertEqual(self.due()['changes'], [{'spec': self.spec('a')}, {'spec': self.spec('b')}])

    def test_changes_come_first_and_the_limit_cuts_the_whole_list(self):
        self.log(*(self.entry(day, spec=self.spec(name)) for day, name in ((1, 'a'), (2, 'b'), (3, 'c'))))
        changes = [{'spec': self.spec(name)} for name in 'cba']
        self.assertEqual(self.due('--limit', '4'),
                         {'status': 'ok', 'changes': changes, 'runs': [self.key(self.entry(3))]})
        self.assertEqual(self.due('--limit', '2'), {'status': 'ok', 'changes': changes[:2], 'runs': []})

    def test_the_default_limit_is_20(self):
        self.log(*(self.entry(day) for day in range(1, 26)))
        self.assertEqual(self.due()['runs'], [self.key(self.entry(day)) for day in range(25, 5, -1)])

    def test_a_negative_limit_is_a_usage_error(self):
        p = self.process('due', '--limit', '-1')
        self.assertEqual((p.returncode, p.stdout), (2, ''))
        self.assertIn('--limit', p.stderr)

    def test_malformed_records_are_skipped(self):
        bad = [self.entry(9, spec=self.spec('bad'), **fields) for fields in (
            {'branch': None}, {'branch': ''}, {'project': 1}, {'date': 5}, {'date': 'soon'}, {'date': None},
            {'path': ['full']}, {'path': 'tiny'})]
        no_branch = self.entry(9)
        del no_branch['branch']
        odd = [self.entry(day, spec=spec) for day, spec in (
            (1, 'a.md'), (2, {'project': '/p/app'}), (3, {'project': '/p/app', 'path': ''}), (4, None),
            (5, {'project': '/p/app', 'path': 1}))]
        self.log('not json', '[]', no_branch, *bad, *odd, self.entry(6, schema='x', spec=self.spec('a')))
        self.assertEqual(self.due(), {'status': 'ok', 'changes': [{'spec': self.spec('a')}],
                                      'runs': [self.key(self.entry(day)) for day in (6, 5, 4, 3, 2, 1)]})

    def test_a_missing_log_or_side_file_gives_empty_lists(self):
        self.assertEqual(self.due(), {'status': 'ok', 'changes': [], 'runs': []})
        self.log(self.entry(1))
        self.assertEqual(self.due()['runs'], [self.key(self.entry(1))])

    def test_an_old_record_takes_its_spec_from_the_backfill_file(self):
        old = self.entry(1)
        del old['schema']
        new, null = self.entry(2), self.entry(4, schema=7, spec=None)
        own = self.entry(3, schema=7, spec=self.spec('own'))
        self.log(old, new, own, null)
        self.append('backfill.jsonl', 'not json', {'spec': self.spec('no key')},
                    dict(self.key(old), spec=self.spec('first')),
                    *(dict(self.key(record), spec=self.spec('filled')) for record in (old, new, own, null)))
        self.assertEqual(self.due()['changes'], [{'spec': self.spec('own')}, {'spec': self.spec('filled')}])
        self.append('backfill.jsonl', dict(self.key(old), headline='h'))  # replaces the line whole, its spec too
        self.assertEqual(self.due()['changes'], [{'spec': self.spec('own')}])


class Records(LogBase):
    def records(self, kind, key):
        code, out = self.call('records', '--kind', kind, '--key', json.dumps(key))
        self.assertEqual((code, out['status'], sorted(out)), (0, 'ok', ['records', 'runs', 'status']))
        return out['records']

    def test_a_run_key_gives_the_records_of_its_project_and_branch(self):
        plan, run = self.entry(1, path='plan', branch='feat/x'), self.entry(2, branch='feat/x')
        self.log(run, plan, self.entry(3), self.entry(4, branch='feat/x', project='/p/other'))
        for key in ({'project': '/p/app', 'branch': 'feat/x'}, self.key(run)):
            with self.subTest(key):
                self.assertEqual([(r['path'], r['date']) for r in self.records('run', key)],
                                 [('plan', plan['date']), ('full', run['date'])])

    def test_a_change_key_gives_every_record_of_the_spec_oldest_first(self):
        spec = self.spec('a')
        self.log(self.entry(3, spec=spec), self.entry(4, spec=self.spec('b')), self.entry(1, path='plan', spec=spec),
                 self.entry(2, schema=3), self.entry(2, branch='late', date='2026-12-03T10:30:00+01:00', spec=spec))
        self.append('backfill.jsonl', dict(self.key(self.entry(2)), spec=spec))
        out = self.records('change', {'spec': spec})
        self.assertEqual([r['branch'] for r in out], ['feat/1', 'feat/2', 'late', 'feat/3'])
        self.assertEqual([r['spec'] for r in out], [spec] * 4)

    def test_records_are_cut_to_the_listed_fields(self):
        went = [{'issue': 'o/r#1'}, {'session': 'local_1'}]
        steps = [{'step': 'task_review', 'findings': [{'id': '1', 'went': went[0]}, {'id': '2'}, {'went': 'x'}, 'x']},
                 'x', {'step': 'simplify'}, {'findings': 'x'},
                 {'step': 'final_review', 'findings': [{'went': went[1]}]}]
        full = self.entry(1, branch='b', archive='/a.md', plan='p.md', spec=self.spec('a'), headline='h')
        self.log(dict(full, steps=steps, goal='g'), {'project': '/p/app', 'branch': 'b', 'steps': 'x', 'plan': 5})
        bare, whole = self.records('run', {'project': '/p/app', 'branch': 'b'})
        del full['schema']
        self.assertEqual(whole, dict(full, went=went))
        self.assertEqual(bare, dict(dict.fromkeys(full), project='/p/app', branch='b', went=[]))

    def test_an_old_record_takes_its_headline_from_the_backfill_file(self):
        records = [self.entry(1, branch='b', schema=7), self.entry(2, branch='b', schema=7, headline='own'),
                   self.entry(3, branch='b', schema=7, headline=None), self.entry(4, branch='b')]
        self.log(*records)
        self.append('backfill.jsonl', *(dict(self.key(record), headline='filled') for record in records))
        self.assertEqual([r['headline'] for r in self.records('run', {'project': '/p/app', 'branch': 'b'})],
                         ['filled', 'own', None, None])

    def test_no_matching_record_gives_an_empty_list(self):
        self.assertEqual(self.records('run', RUN_KEY), [])
        self.log(self.entry(1, spec='a.md'))
        self.assertEqual(self.records('run', RUN_KEY), [])
        self.assertEqual(self.records('change', CHANGE_KEY), [])

    def test_a_bad_key_is_refused(self):
        for kind, key in (('run', '{'), ('run', '[]'), ('run', '{"project": "/p/app"}'), ('run', '{"branch": "b"}'),
                          ('run', '{"project": "/p/app", "branch": ""}'), ('run', json.dumps(CHANGE_KEY)),
                          ('change', json.dumps(RUN_KEY))):
            with self.subTest(kind=kind, key=key):
                code, out = self.call('records', '--kind', kind, '--key', key)
                self.assertEqual((code, out['status'], sorted(out)), (1, 'refused', ['reason', 'status']))


class CopiedDefinitions(unittest.TestCase):
    def test_the_copies_match_the_reporter(self):
        script, report = load(SCRIPT), load(os.path.join(SCRIPTS_DIR, 'workflow-report.py'))
        for name in ('write_atomic', 'lock_exclusive', 'unlock', 'unit_key', 'account_key', 'parse_time', 'read_jsonl',
                     'key_tuple', 'read_summaries', 'field', 'run_ref', 'read_backfill', 'fill_backfill',
                     'read_went'):
            with self.subTest(name):
                self.assertEqual(inspect.getsource(getattr(script, name)), inspect.getsource(getattr(report, name)))


if __name__ == '__main__':
    unittest.main()
