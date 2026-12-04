"""Tests for roland's diagram renderer and the glyph outlines it draws text with.

Run with: /usr/bin/python3 -I tests/test_diagrams.py
"""
import importlib.util
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RENDERER = os.path.join(ROOT, 'tools', 'render_diagrams.py')
GLYPHS = os.path.join(ROOT, 'brand', 'fonts', 'glyphs.json')
PYTHON = sys.executable


# Copied from tests/test_report.py: keep them the same.
def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


R = load(RENDERER)
FACES = R.load_glyphs(GLYPHS)
REFERENCE = os.path.join(ROOT, 'brand', 'diagrams', 'choosing-a-path.txt')


def read(path):
    """A committed text file, its line endings as a Windows checkout may have changed them put back to \\n."""
    with open(path, encoding='utf-8') as f:
        return f.read().replace('\r\n', '\n')


class GlyphsTest(unittest.TestCase):
    def test_mono_advance_is_fixed(self):
        for name, face in FACES.items():
            if name.startswith('mono-'):
                for char, (advance, _) in face['glyphs'].items():
                    self.assertEqual(advance, 0.6 * face['upm'], (name, char))

    def test_path_data_has_no_words(self):
        for name, face in FACES.items():
            for char, (_, path) in face['glyphs'].items():
                self.assertRegex(path, r'^[MLHVCSQTAZmlhvcsqtaz0-9 .\-]*$', (name, char))


class LayoutTest(unittest.TestCase):
    def laid(self, text):
        return R.layout(R.parse(text))

    def test_parses_the_reference_source(self):
        d = R.parse(read(REFERENCE))
        self.assertEqual(len(d['nodes']), 6)
        self.assertEqual(len(d['edges']), 8)
        edges = {(e['a'], e['b']): e for e in d['edges']}
        self.assertEqual(edges[('K', 'D')]['label'], 'typo, docs,\ncomment')
        self.assertTrue(edges[('D', 'S')]['dashed'])
        self.assertEqual(edges[('R', 'F')]['route'], 'rr')

    def test_unknown_id_fails_with_its_line(self):
        text = 'diagram t TD\ngrid 200 110\nstep A "A" @0,0\nedge A Z\n'
        with self.assertRaises(R.RenderError) as caught:
            R.parse(text)
        self.assertIn('line 4', str(caught.exception))
        self.assertIn("'Z'", str(caught.exception))
        self.assertTrue(str(caught.exception).startswith('t: '))

    def test_ramp_ends_and_middle(self):
        self.assertEqual(R.ramp(0), '#00d2b8')
        self.assertEqual(R.ramp(1), '#ff3cac')
        self.assertEqual(R.ramp(0.4), '#2b86c5')
        self.assertEqual(R.ramp(0.2), '#16acbf')

    def test_progress_runs_from_the_start(self):
        d = self.laid('diagram t TD\ngrid 200 110\nstart A "A" @0,0\nstep B "B" @0,1\nland C "C" @0,2\n'
                      'step X "X" @1,1\nedge A B\nedge B C\nedge A X dashed\n')
        self.assertEqual([d['nodes'][n]['t'] for n in 'ABC'], [0, 0.5, 1])
        self.assertEqual(d['nodes']['X']['t'], 1)

    def test_group_members_without_incoming_edges_are_roots(self):
        d = self.laid('diagram t TD\ngrid 200 110\nstep A "A" @0,0\nstep B "B" @0,1\nstep C "C" @2,0\n'
                      'step D "D" @2,1\nstep W "W" @1,3\ngroup G1 "one" A B\ngroup G2 "two" C D\n'
                      'edge G1 W\nedge G2 W\n')
        self.assertEqual([d['nodes'][n]['t'] for n in 'ABCD'], [0, 0, 0, 0])
        self.assertEqual(d['nodes']['W']['t'], 1)
        self.assertEqual([d['groups'][g]['t'] for g in ('G1', 'G2')], [0, 0])

    def test_an_edge_from_a_group_starts_at_its_members_depth(self):
        d = self.laid('diagram t TD\ngrid 200 110\nstart S "S" @1,0\nstep A "A" @0,1\nstep B "B" @2,1\n'
                      'step W "W" @1,3\ngroup G "g" A B\nedge S A\nedge S B\nedge G W\n')
        self.assertEqual([d['nodes'][n]['t'] for n in 'SABW'], [0, 0.5, 0.5, 1])
        self.assertEqual(d['groups']['G']['t'], 0.5)

    def test_label_too_long_for_its_segment_fails(self):
        with self.assertRaises(R.RenderError) as caught:
            self.laid('diagram t LR\ngrid 200 110\nstep A "A" @0,0\nstep B "B" @1,0\nedge A B "%s"\n' % ('x' * 30))
        message = str(caught.exception)
        self.assertIn('A->B', message)
        self.assertIn('%.1f' % (30 * 11 * 0.6 + 14 + 8), message)

    def test_overlapping_labels_fail(self):
        with self.assertRaises(R.RenderError) as caught:
            self.laid('diagram t TD\ngrid 200 110\nstep A "A" @0,0\nstep B "B" @0,1\nstep C "C" @0.03,0\n'
                      'step D "D" @0.03,1\nedge A B "one" dashed\nedge C D "two" dashed\n')
        self.assertIn('A->B', str(caught.exception))
        self.assertIn('C->D', str(caught.exception))

    def test_too_wide_fails(self):
        with self.assertRaises(R.RenderError) as caught:
            self.laid('diagram t LR\ngrid 300 110\nstep A "A" @0,0\nstep B "B" @1,0\nstep C "C" @2,0\n'
                      'step D "D" @3,0\n')
        self.assertIn('880', str(caught.exception))
        self.assertRegex(str(caught.exception), r'\b10\d\d\b')

    def test_detour_stays_on_the_card(self):
        d = self.laid('diagram t TD\ngrid 200 110\nstep A "A" @0,0\nstep B "B" @1,1\nedge B A "back" route=rr\n')
        edge = d['edges'][0]
        for x, y in edge['pts']:
            self.assertTrue(40 <= x <= d['W'] - 40, x)
            self.assertTrue(40 <= y <= d['H'] - 40, y)
        lx, ly = edge['label_at']
        half = (4 * 11 * 0.6 + 14) / 2
        self.assertTrue(40 <= lx - half and lx + half <= d['W'] - 40, lx)

    def test_label_sits_on_the_longest_segment(self):
        d = self.laid('diagram t TD\ngrid 200 110\nstep A "A" @0,0\nstep B "B" @1,1\nedge A B "x" route=rt\n')
        pts = d['edges'][0]['pts']
        self.assertEqual(len(pts), 3)
        lengths = [abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1]) for i in range(2)]
        i = 0 if lengths[0] >= lengths[1] else 1
        lx, ly = d['edges'][0]['label_at']
        self.assertAlmostEqual(lx, (pts[i][0] + pts[i + 1][0]) / 2)
        self.assertAlmostEqual(ly, (pts[i][1] + pts[i + 1][1]) / 2)

    def test_group_frame_fits_its_label(self):
        label = 'Configuration: checked by the harness'
        d = self.laid('diagram t TD\ngrid 200 110\nstep A "A" @0,0\ngroup G "%s" A\n' % label)
        g = d['groups']['G']
        self.assertGreaterEqual(g['x1'] - g['x0'], len(label) * 11 * 0.6 + 28)
        self.assertGreaterEqual(g['x0'], 40)
        self.assertLessEqual(g['x1'], d['W'] - 40)

    def fails(self, text, start):
        """Rendering text raises RenderError, its message starting with start."""
        with self.assertRaises(R.RenderError) as caught:
            R.render(text, FACES)
        self.assertTrue(str(caught.exception).startswith(start), str(caught.exception))

    def test_group_without_members_fails_with_its_line(self):
        self.fails('diagram t TD\ngrid 200 110\nstep A "A" @0,0\ngroup G "later"\n', 't: line 4: ')

    def test_source_without_boxes_fails(self):
        self.fails('', '?: ')
        self.fails('diagram t TD\ngrid 200 110\n', 't: ')

    def test_place_that_is_not_finite_fails_with_its_line(self):
        for place in ('@nan,0', '@0,inf', '@-inf,0'):
            self.fails('diagram t TD\ngrid 200 110\nstep A "A" %s\n' % place, 't: line 3: ')

    def test_grid_that_is_not_finite_fails_with_its_line(self):
        for grid in ('nan 110', '200 inf', '-inf 110'):
            self.fails('diagram t TD\ngrid %s\nstep A "A" @0,0\n' % grid, 't: line 2: ')

    def test_unknown_direction_fails_with_its_line(self):
        self.fails('diagram t TB\ngrid 200 110\nstep A "A" @0,0\n', 't: line 1: ')

    def test_unquoted_title_or_note_fails_with_its_line(self):
        for node in ('step A Title @0,0', 'step A "A" note @0,0'):
            self.fails('diagram t TD\ngrid 200 110\n%s\n' % node, 't: line 3: ')

    def test_unquoted_group_label_fails_with_its_line(self):
        self.fails('diagram t TD\ngrid 200 110\nstep A "A" @0,0\ngroup G both A\n', 't: line 4: ')

    def test_duplicate_id_fails_with_its_line(self):
        self.fails('diagram t TD\ngrid 200 110\nstep A "A" @0,0\nstep A "B" @0,1\n', 't: line 4: ')
        self.fails('diagram t TD\ngrid 200 110\nstep A "A" @0,0\ngroup A "g" A\n', 't: line 4: ')

    def test_node_without_title_fails_naming_the_title(self):
        self.fails('diagram t TD\ngrid 200 110\nstep A @0,0\n', 't: line 3: missing title')

    def test_edge_between_abutting_boxes_fails(self):
        for label in ('', ' "x"'):
            self.fails('diagram t LR\ngrid 39.8 110\nstep A "A" @0,0\nstep B "B" @1,0\nedge A B%s\n' % label,
                       't: edge A->B ')


class DrawTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(REFERENCE)
        cls.svg = R.render(cls.source, FACES)

    def test_no_text_elements(self):
        self.assertNotIn('<text', self.svg)
        self.assertNotIn('base64', self.svg)

    def test_carries_its_size_and_title(self):
        root = re.search(r'<svg [^>]*>', self.svg).group(0)
        width = int(re.search(r' width="(\d+)"', root).group(1))
        height = int(re.search(r' height="(\d+)"', root).group(1))
        self.assertLessEqual(width, 880)
        self.assertIn('viewBox="0 0 %d %d"' % (width, height), root)
        title = re.search(r'<title>([^<]*)</title>', self.svg).group(1)
        self.assertTrue(title.startswith('choosing-a-path: '), title)
        d = R.parse(self.source)
        texts = [t for n in d['nodes'].values() for t in [n['title']] + n['note']]
        texts += [e['label'].replace('\n', ' ') for e in d['edges'] if e['label']]
        for t in texts:
            self.assertIn(t, title)

    def test_title_holds_group_labels_and_no_doubled_comma(self):
        svg = R.render('diagram t TD\ngrid 200 110\nstep A "A" "one," @0,0\nstep B "B" @0,1\ngroup G "both" A B\n'
                       'edge A B "go"\n', FACES)
        self.assertEqual(re.search(r'<title>([^<]*)</title>', svg).group(1), 't: A, one, B, both, go')

    def test_missing_glyph_fails(self):
        with self.assertRaises(R.RenderError) as caught:
            R.render('diagram q TD\ngrid 200 110\nstep A "“quoted”" @0,0\n', FACES)
        message = str(caught.exception)
        self.assertTrue(message.startswith('q: '), message)
        self.assertIn('“', message)
        self.assertIn('mono-700', message)

    def test_each_kind_draws_its_mark(self):
        svg = R.render('diagram kinds TD\ngrid 200 110\nstart A "A" @0,0\nstep B "B" @0,1\ngate C "C" @0,2\n'
                       'approve D "D" @0,3\nland E "E" @0,4\nstop F "F" @0,5\n'
                       'edge A B\nedge B C\nedge C D\nedge D E\nedge E F\n', FACES)
        self.assertRegex(svg, r'<circle [^>]*fill="#ff3cac"')
        self.assertRegex(svg, r'<circle [^>]*fill="#00d2b8"')
        self.assertRegex(svg, r'<rect [^>]*width="10" height="10" fill="#ff3cac"/>')
        self.assertRegex(svg, r'<path d="M[\d.]+ [\d.]+l3\.5 3\.5-3\.5 3\.5-3\.5-3\.5z" fill="none" stroke="#00d2b8"')
        self.assertRegex(svg, r'<rect [^>]*fill="none" [^>]*stroke-dasharray="3 3"')


class BrandTest(unittest.TestCase):
    def test_wave_approximates_sine(self):
        for i in range(-40, 41):
            x = i / 10
            self.assertAlmostEqual(R.wave(x), math.sin(x), delta=0.002, msg=x)

    def test_header_matches_its_render(self):
        self.assertEqual(R.header(FACES), read(os.path.join(ROOT, 'brand', 'header.svg')))

    def test_header_has_wordmark_and_tagline(self):
        svg = R.header(FACES)
        self.assertNotIn('<text', svg)
        self.assertNotIn('base64', svg)
        self.assertIn('href="#outfit-300-', svg)
        self.assertIn('href="#outfit-700-', svg)
        self.assertIn('href="#outfit-400-', svg)
        self.assertEqual(re.search(r'<title>([^<]*)</title>', svg).group(1),
                         'roland: An agentic workflow for Claude Code')
        root = re.search(r'<svg [^>]*>', svg).group(0)
        self.assertIn(' width="880"', root)

    def test_mark_svg_matches_mark(self):
        shapes = r'<(?:rect|path|circle) [^>]*/>'
        drawn = re.findall(shapes, read(os.path.join(ROOT, 'brand', 'mark.svg')).replace(' class="ink"', ''))
        self.assertEqual(drawn, re.findall(shapes, ''.join(R.MARK)))


class CommittedTest(unittest.TestCase):
    DIAGRAMS = os.path.join(ROOT, 'brand', 'diagrams')
    NAMES = ['a-finding', 'choosing-a-path', 'the-full-path', 'what-is-checked']

    def stems(self, ext):
        return sorted(f[:-len(ext)] for f in os.listdir(self.DIAGRAMS) if f.endswith(ext))

    def test_every_source_renders_and_matches(self):
        for stem in self.stems('.txt'):
            self.assertEqual(R.render(read(os.path.join(self.DIAGRAMS, stem + '.txt')), FACES).replace('\r\n', '\n'),
                             read(os.path.join(self.DIAGRAMS, stem + '.svg')), stem)

    def test_every_svg_is_under_the_budget(self):
        for stem in self.stems('.svg'):
            self.assertLess(os.path.getsize(os.path.join(self.DIAGRAMS, stem + '.svg')), 150000, stem)

    def test_every_svg_has_a_source(self):
        self.assertEqual(self.stems('.svg'), self.NAMES)
        self.assertEqual(self.stems('.txt'), self.NAMES)

    def test_check_flags_a_stale_svg_and_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(os.path.join(ROOT, 'brand'), os.path.join(tmp, 'brand'))
            os.mkdir(os.path.join(tmp, 'tools'))
            shutil.copy(RENDERER, os.path.join(tmp, 'tools'))
            script = os.path.join(tmp, 'tools', 'render_diagrams.py')

            def check():  # run from elsewhere: brand/ is found from the script's own folder
                return subprocess.run([PYTHON, '-I', script, '--check'], cwd=HERE, capture_output=True,
                                      encoding='utf-8')

            done = check()
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            for stale in (('diagrams', 'a-finding.svg'), ('header.svg',)):
                with open(os.path.join(tmp, 'brand', *stale), 'a', encoding='utf-8', newline='\n') as f:
                    f.write(' ')
            done = check()
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn('a-finding.svg', done.stdout)
            self.assertIn('brand/header.svg', done.stdout)
            self.assertNotIn('choosing-a-path', done.stdout)

    def test_unknown_argument_is_a_usage_error(self):
        done = subprocess.run([PYTHON, '-I', RENDERER, '--bogus'], capture_output=True, encoding='utf-8')
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, '')
        self.assertIn('usage', done.stderr)


class ReadmeTest(unittest.TestCase):
    def test_every_image_exists(self):
        # README.md only: public/README.md becomes README.md in the export, where this test runs too.
        with open(os.path.join(ROOT, 'README.md'), encoding='utf-8') as f:
            sources = re.findall(r'<img src="([^"]+)"', f.read())
        for name in CommittedTest.NAMES:
            self.assertIn('brand/diagrams/%s.svg' % name, sources)
        for src in sources:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, src)), src)


if __name__ == '__main__':
    unittest.main()
