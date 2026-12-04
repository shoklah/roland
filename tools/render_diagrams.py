"""Draws roland's README diagrams from the short text sources under brand/diagrams/.

A source places its boxes on an explicit grid; `parse` reads it and `layout` places the boxes, routes the edges, sets
each box's progress and checks the rules a diagram must meet: every label fits its edge without touching a box or
another label, and the card is at most MAX_WIDTH px wide. A broken source or rule raises RenderError, its message
starting with the diagram's name. `render` draws the laid-out diagram as an SVG in the "aurora streams" look, each
edge a seeded stream of points, its text drawn from the glyph outlines in glyphs.json.

A source holds one form per line; a line starting with `#` is a comment, and a quoted text may break with `\\n`:

    diagram <name> TD|LR
    grid <column px> <row px>
    <kind> <ID> "<title>" "<note line>"... @<column>,<row>
    edge <from> <to> ["<label>"] [dashed] [route=<from side><to side>]
    group <GID> "<label>" <ID>...

A kind is start, step, gate, approve, land or stop, and a side t, b, l or r. Each box's place is explicit, in grid
columns and rows that may be fractional and are multiplied by the grid's px. An edge may name a group: it leaves or
meets the group's frame. Routes are orthogonal: same-side routes go round outside the two boxes, opposite sides meet
halfway, mixed sides take one corner; with no `route=`, a straight line between aligned boxes, else down (TD) or right
(LR) first.

Usage: /usr/bin/python3 -I tools/render_diagrams.py [--check]

With no argument, renders every brand/diagrams/*.txt to its .svg. --check renders them in memory, prints one line per
stale or failing file and exits 1 if there is one. brand/ is found from this file's folder, never the working directory.
"""
import json
import math
import os
import random
import re
import sys
import zlib
from html import escape

NIGHT, CARD, INK, MUTED, LIGHT_INK = '#15103a', '#1d1650', '#ffffff', '#d9d3ff', '#10162f'
RAMP = ((0, '#00d2b8'), (0.4, '#2b86c5'), (0.7, '#784ba0'), (1, '#ff3cac'))
PINK, TEAL = RAMP[-1][1], RAMP[0][1]  # the landed pair, and the stop and approve marks
MAX_WIDTH = 880
BRAND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'brand')
MARGIN = 40  # px of card round everything drawn
# Box width beyond its text, one entry per kind: angled ends for gate and approve, plus room for the mark before
# the title for approve, land and stop (MARK_ROOM).
PADS = {'start': 32, 'step': 32, 'gate': 44, 'approve': 62, 'land': 50, 'stop': 50}
MARK_ROOM = {'approve': 18, 'land': 18, 'stop': 18}
TITLE, SMALL = ('mono-700', 13), ('mono-400', 11)  # a box title; notes, edge labels and group labels
GROUP_INSET = 14  # px from a group frame's left to its label
STEP, REACH = 4.5, 11  # px between a stream's samples along its route; px a stream point reaches to its neighbours
TOKEN = re.compile(r'"([^"]*)"|(\S+)')  # a quoted string or a bare word


class RenderError(Exception):
    """A source or a layout the renderer refuses; its message starts `<diagram>: `."""


def ramp(t):
    """The progress colour at t in 0..1, linear in RGB between the RAMP stops."""
    for (t0, c0), (t1, c1) in zip(RAMP, RAMP[1:]):
        if t <= t1:
            break
    f = (t - t0) / (t1 - t0)
    a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    return '#' + ''.join('%02x' % int(a[i] + (b[i] - a[i]) * f + 0.5) for i in range(3))


def line_error(d, number, why):
    return RenderError('%s: line %d: %s' % (d['name'], number, why))


def parse(text):
    """The diagram a source describes, as a dict of its nodes, edges and groups in source order."""
    d = {'name': '?', 'dir': 'TD', 'col': 0.0, 'row': 0.0, 'nodes': {}, 'edges': [], 'groups': {}}
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith('#'):
            continue
        tokens = [(m.group(1).replace('\\n', '\n'), True) if m.group(1) is not None else (m.group(2), False)
                  for m in TOKEN.finditer(line)]
        if not tokens:
            continue
        (word, quoted), args = tokens[0], tokens[1:]

        def known(name):
            if name not in d['nodes'] and name not in d['groups']:
                raise line_error(d, number, 'unknown ID %r' % name)
            return name

        def fresh(name):
            if name in d['nodes'] or name in d['groups']:
                raise line_error(d, number, 'duplicate ID %r' % name)
            return name

        def label(arg):
            if not arg[1]:
                raise line_error(d, number, '%s is not quoted' % arg[0])
            return arg[0]

        try:
            if quoted:
                raise line_error(d, number, 'unknown keyword %r' % word)
            elif word == 'diagram':
                d['name'], d['dir'] = args[0][0], args[1][0]
                if d['dir'] not in ('TD', 'LR'):
                    raise line_error(d, number, 'direction %r is not TD or LR' % d['dir'])
            elif word == 'grid':
                d['col'], d['row'] = float(args[0][0]), float(args[1][0])
                if not (math.isfinite(d['col']) and math.isfinite(d['row'])):
                    raise line_error(d, number, 'grid %s %s is not finite' % (args[0][0], args[1][0]))
            elif word in PADS:
                if len(args) < 2 or args[-1][1] or not args[-1][0].startswith('@'):
                    raise line_error(d, number, 'missing @c,r')
                if len(args) < 3:
                    raise line_error(d, number, 'missing title')
                c, r = (float(v) for v in args[-1][0][1:].split(','))
                if not (math.isfinite(c) and math.isfinite(r)):
                    raise line_error(d, number, '%s is not a finite place' % args[-1][0])
                texts = [label(a) for a in args[1:-1]]
                d['nodes'][fresh(args[0][0])] = {'kind': word, 'title': texts[0], 'note': texts[1:], 'c': c, 'r': r}
            elif word == 'edge':
                e = {'a': known(args[0][0]), 'b': known(args[1][0]), 'label': '', 'dashed': False, 'route': None}
                for value, is_label in args[2:]:
                    if is_label:
                        e['label'] = value
                    elif value == 'dashed':
                        e['dashed'] = True
                    elif value.startswith('route='):
                        e['route'] = value[6:]
                        if len(e['route']) != 2 or any(s not in 'tblr' for s in e['route']):
                            raise line_error(d, number, '%s is not two sides of t, b, l, r' % value)
                    else:
                        raise line_error(d, number, 'unknown edge option %r' % value)
                d['edges'].append(e)
            elif word == 'group':
                members = [t for t, _ in args[2:]]
                if not members:
                    raise line_error(d, number, 'group %s has no members' % args[0][0])
                for m in members:
                    if m not in d['nodes']:
                        raise line_error(d, number, 'unknown ID %r' % m)
                d['groups'][fresh(args[0][0])] = {'label': label(args[1]), 'members': members}
            else:
                raise line_error(d, number, 'unknown keyword or kind %r' % word)
        except (IndexError, ValueError):
            raise line_error(d, number, 'cannot read %r' % line.strip())
    if not d['nodes']:
        raise RenderError('%s: no boxes' % d['name'])
    return d


def box(d, name):
    """The node, or the group's frame, as a centre and size."""
    if name in d['nodes']:
        return d['nodes'][name]
    g = d['groups'][name]
    return {'x': (g['x0'] + g['x1']) / 2, 'y': (g['y0'] + g['y1']) / 2, 'w': g['x1'] - g['x0'], 'h': g['y1'] - g['y0']}


def bounds(n, grow=0):
    """The node's box as (x0, y0, x1, y1), grown by grow px on every side."""
    return (n['x'] - n['w'] / 2 - grow, n['y'] - n['h'] / 2 - grow, n['x'] + n['w'] / 2 + grow,
            n['y'] + n['h'] / 2 + grow)


def mono_width(s, size):
    """The line's width in px in JetBrains Mono, whose every advance is 0.6 em."""
    return len(s) * size * 0.6


def seg_lengths(pts):
    return [math.sqrt((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0)) for (x0, y0), (x1, y1) in zip(pts, pts[1:])]


def side(n, s):
    return {'t': (n['x'], n['y'] - n['h'] / 2), 'b': (n['x'], n['y'] + n['h'] / 2),
            'l': (n['x'] - n['w'] / 2, n['y']), 'r': (n['x'] + n['w'] / 2, n['y'])}[s]


def route(d, e):
    """The edge's orthogonal corner points, from its source's side to its target's."""
    a, b = box(d, e['a']), box(d, e['b'])
    r = e['route']
    if not r:
        if abs(a['y'] - b['y']) < 0.01:
            r = 'rl' if b['x'] > a['x'] else 'lr'
        elif abs(a['x'] - b['x']) < 0.01 or d['dir'] == 'TD':
            r = 'bt' if b['y'] > a['y'] else 'tb'
        else:
            r = 'rl' if b['x'] > a['x'] else 'lr'
    p0, p1 = side(a, r[0]), side(b, r[1])
    if r[0] in 'tb' and r[1] in 'tb':
        if r[0] != r[1]:
            my = (p0[1] + p1[1]) / 2
        else:
            my = min(p0[1], p1[1]) - 30 if r[0] == 't' else max(p0[1], p1[1]) + 30
        pts = [p0, (p0[0], my), (p1[0], my), p1]
    elif r[0] in 'lr' and r[1] in 'lr':
        if r[0] != r[1]:
            mx = (p0[0] + p1[0]) / 2
        else:
            mx = max(p0[0], p1[0]) + 34 if r[0] == 'r' else min(p0[0], p1[0]) - 34
        pts = [p0, (mx, p0[1]), (mx, p1[1]), p1]
    elif r[0] in 'tb':
        pts = [p0, (p0[0], p1[1]), p1]
    else:
        pts = [p0, (p1[0], p0[1]), p1]
    out = []
    for p in pts:
        if out and abs(p[0] - out[-1][0]) <= 0.5 and abs(p[1] - out[-1][1]) <= 0.5:
            continue
        if len(out) > 1 and (out[-2][0] == out[-1][0] == p[0] or out[-2][1] == out[-1][1] == p[1]):
            out[-1] = p  # a straight run is one segment
            continue
        out.append(p)
    return out


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def pill_size(label):
    """The label's lines and its pill's width and height."""
    lines = label.split('\n')
    return lines, max(mono_width(t, SMALL[1]) for t in lines) + 14, 8 + 14 * len(lines)


def place_label(d, e, pills):
    """The centre of the edge's label pill, on its longest segment, which it must fit; adds the pill to pills."""
    lines, w, h = pill_size(e['label'])
    pts = e['pts']
    lengths = seg_lengths(pts)
    i = lengths.index(max(lengths))
    (x0, y0), (x1, y1) = pts[i], pts[i + 1]
    name = '%s->%s' % (e['a'], e['b'])
    needed = (w if abs(x1 - x0) >= abs(y1 - y0) else h) + 8
    if lengths[i] <= needed:
        raise RenderError('%s: edge %s label %r needs %.1f px, has %.1f px'
                          % (d['name'], name, lines[0], needed, lengths[i]))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    pill = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    for node_id, n in d['nodes'].items():
        if overlaps(pill, bounds(n, 2)):
            raise RenderError('%s: edge %s label %r overlaps box %s' % (d['name'], name, lines[0], node_id))
    for other, rect in pills:
        if overlaps(pill, rect):
            raise RenderError('%s: edge %s label %r overlaps the label of edge %s' % (d['name'], name, lines[0], other))
    pills.append((name, pill))
    return cx, cy


def progress(d):
    """Sets each node's and group's t: its fewest solid steps from a root over the most in the diagram."""
    nodes, groups = d['nodes'], d['groups']
    targets = {e['b'] for e in d['edges']}
    # A group's own depth is always its members' least, so only nodes are seeded as roots.
    depth = {name: 0 for name in nodes if name not in targets}

    def start(name):  # the depth an edge from name starts at
        if name in nodes:
            return depth.get(name)
        reached = [depth[m] for m in groups[name]['members'] if m in depth]
        return min(reached) if reached else None

    changed = True
    while changed:
        changed = False
        for e in d['edges']:
            at = start(e['a'])
            if not e['dashed'] and at is not None and e['b'] in nodes and depth.get(e['b'], at + 2) > at + 1:
                depth[e['b']] = at + 1
                changed = True
    most = max([depth[name] for name in nodes if name in depth] or [0])
    for name, n in nodes.items():
        n['t'] = 1 if name not in depth else depth[name] / most if most else 0
    for g in groups.values():
        g['t'] = min(nodes[m]['t'] for m in g['members'])


def layout(d):
    """Places d's boxes, group frames, routes and labels on its card, sets progress and the card's W and H."""
    nodes, groups = d['nodes'], d['groups']
    for n in nodes.values():
        widths = [mono_width(n['title'], TITLE[1])] + [mono_width(t, SMALL[1]) for t in n['note']]
        n['w'] = max(widths) + PADS[n['kind']]
        n['h'] = 37 + 16 * len(n['note'])
        n['x'], n['y'] = n['c'] * d['col'], n['r'] * d['row']
    for g in groups.values():
        ms = [nodes[m] for m in g['members']]
        x0, y0, x1, y1 = zip(*[bounds(m) for m in ms])
        g['x0'], g['y0'], g['x1'], g['y1'] = min(x0) - 22, min(y0) - 34, max(x1) + 22, max(y1) + 18
        g['x1'] = max(g['x1'], g['x0'] + mono_width(g['label'], SMALL[1]) + 2 * GROUP_INSET)  # room for its label
    for e in d['edges']:
        e['pts'] = route(d, e)
        if len(e['pts']) < 2:
            raise RenderError('%s: edge %s->%s has no length between its boxes' % (d['name'], e['a'], e['b']))
    pills = []
    for e in d['edges']:
        e['label_at'] = place_label(d, e, pills) if e['label'] else None
    progress(d)
    xs, ys = [], []
    for n in nodes.values():
        x0, y0, x1, y1 = bounds(n)
        xs += [x0, x1]
        ys += [y0, y1]
    for g in groups.values():
        xs += [g['x0'], g['x1']]
        ys += [g['y0'], g['y1']]
    for e in d['edges']:
        xs += [x for x, _ in e['pts']]
        ys += [y for _, y in e['pts']]
    for _, pill in pills:
        xs += [pill[0], pill[2]]
        ys += [pill[1], pill[3]]
    ox, oy = min(xs) - MARGIN, min(ys) - MARGIN
    for n in nodes.values():
        n['x'] -= ox
        n['y'] -= oy
    for g in groups.values():
        g['x0'], g['y0'], g['x1'], g['y1'] = g['x0'] - ox, g['y0'] - oy, g['x1'] - ox, g['y1'] - oy
    for e in d['edges']:
        e['pts'] = [(x - ox, y - oy) for x, y in e['pts']]
        if e['label_at']:
            e['label_at'] = (e['label_at'][0] - ox, e['label_at'][1] - oy)
    d['W'] = int(math.ceil(max(xs) - ox + MARGIN))
    d['H'] = int(math.ceil(max(ys) - oy + MARGIN))
    if d['W'] > MAX_WIDTH:
        raise RenderError('%s: the card is %d px wide, over the %d px budget' % (d['name'], d['W'], MAX_WIDTH))
    return d


def num(v):
    """A coordinate as written: one decimal, and never -0.0."""
    s = '%.1f' % v
    return '0.0' if s == '-0.0' else s


def load_glyphs(path):
    """glyphs.json's faces: {face: {'upm': int, 'glyphs': {char: [advance, path d in font units, y up]}}}."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)['faces']


def glyph(glyphs, face, char):
    if char not in glyphs[face]['glyphs']:
        raise RenderError('%r is not in glyphs.json face %s' % (char, face))
    return glyphs[face]['glyphs'][char]


def text_width(glyphs, s, face, size, tracking=0):
    """The line's advance in px, each glyph's advance changed by tracking (in em)."""
    upm = glyphs[face]['upm']
    return sum(glyph(glyphs, face, c)[0] + tracking * upm for c in s) * size / upm


def draw_text(glyphs, defs, s, face, size, x, y, anchor, fill, tracking=0):
    """One line of text, its baseline at y and its start or middle at x, as a <g> of glyph <use>s; adds the glyphs
    it uses to defs, by id. tracking (in em) changes each glyph's advance."""
    scale = size / glyphs[face]['upm']
    if anchor == 'middle':
        x -= text_width(glyphs, s, face, size, tracking) / 2
    uses, advance = [], 0
    for c in s:
        width, path = glyph(glyphs, face, c)
        if path:  # a space has no outline, only its advance
            gid = '%s-%x' % (face, ord(c))
            defs[gid] = path
            uses.append('<use href="#%s" x="%s"/>' % (gid, num(advance)))
        advance += width + tracking * glyphs[face]['upm']
    return '<g transform="translate(%s %s) scale(%g %g)" fill="%s">%s</g>' % (num(x), num(y), scale, -scale, fill,
                                                                              ''.join(uses))


def spread(rng):
    """A normal-like draw of spread 1 (Irwin-Hall of four), from rng.random() alone so every platform draws the same."""
    return (rng.random() + rng.random() + rng.random() + rng.random() - 2) * 1.7320508


def progress_of(d, name):
    return (d['nodes'].get(name) or d['groups'][name])['t']


def stream(d, e, rng):
    """The edge's stream points as (x, y, colour, dashed): sampled every STEP px along its route, sparse at its source
    and dense at its target, scattered across it, none inside a box."""
    pts = e['pts']
    lengths = seg_lengths(pts)
    total = sum(lengths) or 1
    ta, tb = progress_of(d, e['a']), progress_of(d, e['b'])
    out, done = [], 0
    for ((x0, y0), (x1, y1)), length in zip(zip(pts, pts[1:]), lengths):
        dx, dy = (x1 - x0) / (length or 1), (y1 - y0) / (length or 1)
        n = max(1, int(length / STEP))
        for i in range(n):
            u = (done + length * i / n) / total
            if rng.random() >= 0.25 + 0.75 * u:
                continue
            off = spread(rng) * 4.5 * (0.45 if e['dashed'] else 1) * (0.55 + 0.45 * u)
            x = x0 + (x1 - x0) * i / n - dy * off + spread(rng) * 2
            y = y0 + (y1 - y0) * i / n + dx * off + spread(rng) * 2
            if any(abs(x - m['x']) < m['w'] / 2 + 2 and abs(y - m['y']) < m['h'] / 2 + 2 for m in d['nodes'].values()):
                continue
            out.append((x, y, MUTED if e['dashed'] else ramp(ta + (tb - ta) * u), e['dashed']))
        done += length
    return out


def mesh(points):
    """Lines joining each point to its two nearest later points within REACH px, found through REACH px cells."""
    def cell(x, y):
        return int(math.floor(x / REACH)), int(math.floor(y / REACH))

    cells = {}
    for i, p in enumerate(points):
        cells.setdefault(cell(p[0], p[1]), []).append(i)
    out = []
    for i, (x, y, c, _) in enumerate(points):
        cx, cy = cell(x, y)
        near = []
        for key in [(cx + a, cy + b) for a in (-1, 0, 1) for b in (-1, 0, 1)]:
            for j in cells.get(key, ()):
                if j > i:
                    dx, dy = points[j][0] - x, points[j][1] - y
                    dist = math.sqrt(dx * dx + dy * dy)
                    if dist < REACH:
                        near.append((dist, j))
        for _, j in sorted(near)[:2]:
            out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width=".7" opacity=".6"/>'
                       % (num(x), num(y), num(points[j][0]), num(points[j][1]), c))
    return out


def dot(x, y, c, dashed):
    s, opacity = (2, '.5') if dashed else (2.4, '.85')
    return '<rect x="%s" y="%s" width="%g" height="%g" fill="%s" opacity="%s"/>' % (num(x - s / 2), num(y - s / 2), s, s,
                                                                                    c, opacity)


def head(d, e):
    """A solid triangle with its tip on the target's side, along the last segment."""
    (ax, ay), (bx, by) = e['pts'][-2:]
    if abs(bx - ax) >= abs(by - ay):
        ux, uy = (1 if bx > ax else -1), 0
    else:
        ux, uy = 0, (1 if by > ay else -1)
    cx, cy = bx - ux * 6.3, by - uy * 6.3
    c = MUTED if e['dashed'] else ramp(progress_of(d, e['b']))
    return '<path d="M%s %sL%s %sL%s %sZ" fill="%s"/>' % (num(bx), num(by), num(cx - uy * 3.0), num(cy + ux * 3.0),
                                                          num(cx + uy * 3.0), num(cy - ux * 3.0), c)


def outline(n):
    """The node's box: a hexagon for gate and approve, else a square-cornered rect; dashed and unfilled for start."""
    k = n['kind']
    x0, y0, x1, y1 = bounds(n)
    stroke = INK if k == 'land' else PINK if k == 'stop' else ramp(n['t'])
    if k in ('gate', 'approve'):
        return ('<path d="M%s %sL%s %sH%sL%s %sL%s %sH%sZ" fill="%s" stroke="%s" stroke-width="1.1"/>'
                % (num(x0), num(n['y']), num(x0 + 16), num(y0), num(x1 - 16), num(x1), num(n['y']), num(x1 - 16),
                   num(y1), num(x0 + 16), CARD, stroke))
    return ('<rect x="%s" y="%s" width="%s" height="%s" rx="1" fill="%s" stroke="%s" stroke-width="1.1"%s/>'
            % (num(x0), num(y0), num(n['w']), num(n['h']), 'none' if k == 'start' else CARD, stroke,
               ' stroke-dasharray="3 3"' if k == 'start' else ''))


def mark(kind, x, y):
    """The mark of a kind in MARK_ROOM, centred on x, y: the landed pair, the stop square or the approve diamond."""
    if kind == 'land':
        return ('<circle cx="%s" cy="%s" r="4.5" fill="%s"/><circle cx="%s" cy="%s" r="4.5" fill="%s" opacity=".9"/>'
                % (num(x - 2), num(y - 1.5), PINK, num(x + 2), num(y + 1.5), TEAL))
    if kind == 'stop':
        return '<rect x="%s" y="%s" width="10" height="10" fill="%s"/>' % (num(x - 5), num(y - 5), PINK)
    return ('<path d="M%s %sl3.5 3.5-3.5 3.5-3.5-3.5z" fill="none" stroke="%s" stroke-width="1.3"/>'
            % (num(x), num(y - 3.5), TEAL))  # approve


def draw(d, glyphs):
    """The laid-out diagram as an SVG: card, groups, streams, heads, label pills, boxes, then all text on top."""
    rng = random.Random(zlib.crc32(d['name'].encode('utf-8')))
    defs, body, text = {}, [], []

    def write(s, face, size, x, y, anchor, fill):
        text.append(draw_text(glyphs, defs, s, face, size, x, y, anchor, fill))

    for g in d['groups'].values():
        body.append('<rect x="%s" y="%s" width="%s" height="%s" fill="none" stroke="%s" stroke-dasharray="2 5" '
                    'opacity=".35"/>' % (num(g['x0']), num(g['y0']), num(g['x1'] - g['x0']), num(g['y1'] - g['y0']),
                                         ramp(g['t'])))
        write(g['label'].upper(), *SMALL, x=g['x0'] + GROUP_INSET, y=g['y0'] + 20, anchor='start', fill=MUTED)
    points = []
    for e in d['edges']:
        points += stream(d, e, rng)
    body += mesh(points)
    body += [dot(*p) for p in points]
    body += [head(d, e) for e in d['edges']]
    for e in d['edges']:
        if e['label']:
            lines, w, h = pill_size(e['label'])
            lx, ly = e['label_at']
            body.append('<rect x="%s" y="%s" width="%s" height="%s" fill="%s" opacity=".9"/>'
                        % (num(lx - w / 2), num(ly - h / 2), num(w), num(h), NIGHT))
            for i, t in enumerate(lines):
                write(t, *SMALL, x=lx, y=ly - h / 2 + 15 + i * 14, anchor='middle', fill=MUTED)
    for n in d['nodes'].values():
        k, y0 = n['kind'], n['y'] - n['h'] / 2
        body.append(outline(n))
        tx = n['x'] + MARK_ROOM.get(k, 0) / 2  # the title and notes shift right by half the mark's room
        if k in MARK_ROOM:
            body.append(mark(k, tx - text_width(glyphs, n['title'], *TITLE) / 2 - 14, y0 + 21))
        write(n['title'], *TITLE, x=tx, y=y0 + 26, anchor='middle', fill=INK)
        for i, t in enumerate(n['note']):
            write(t, *SMALL, x=tx, y=y0 + 42 + 16 * i, anchor='middle', fill=MUTED)
    said = [t for n in d['nodes'].values() for t in [n['title']] + n['note']]
    said += [g['label'] for g in d['groups'].values()]
    said += [e['label'].replace('\n', ' ') for e in d['edges'] if e['label']]
    return card(d['W'], d['H'], 7, '%s: %s' % (d['name'], ', '.join(t.rstrip(',') for t in said)), defs, body + text)


def card(W, H, rx, title, defs, parts):
    """A whole SVG: the night card with its dot grid and corner radius rx, the glyph defs, then parts in order."""
    return '\n'.join(
        ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">' % (W, H, W, H),
         '<title>%s</title>' % escape(title, quote=False),
         '<defs><pattern id="g" width="16" height="16" patternUnits="userSpaceOnUse">'
         '<circle cx="8" cy="8" r="1" fill="%s" opacity=".18"/></pattern>' % MUTED]
        + ['<path id="%s" d="%s"/>' % item for item in sorted(defs.items())]
        + ['</defs>', '<rect width="%d" height="%d" rx="%d" fill="%s"/><rect width="%d" height="%d" fill="url(#g)"/>'
           % (W, H, rx, NIGHT, W, H)]
        + parts + ['</svg>']) + '\n'


def wave(x):
    """sin(x) by Bhaskara I's approximation (within 0.002), arithmetic only so every platform draws the same."""
    x %= 2 * math.pi
    sign = 1
    if x > math.pi:
        x, sign = x - math.pi, -1
    p = x * (math.pi - x)
    return sign * 16 * p / (5 * math.pi * math.pi - 4 * p)


# The mark's geometry (the spec's d1) on its 24 unit box: the ink step, line, gate, line, then the landed pair.
# Copied in brand/mark.svg: keep them the same.
MARK = ('<rect x="1.4" y="9.6" width="4.8" height="4.8" rx="1.3"/>'
        '<path d="M6.2 12h2.1M11.6 8.7l3.3 3.3-3.3 3.3-3.3-3.3z M14.9 12h1.2"/>',
        '<circle cx="18.6" cy="11" r="2.9" fill="%s"/><circle cx="20.2" cy="13" r="2.9" fill="%s" opacity=".9"/>'
        % (PINK, TEAL))
HEADER_W, HEADER_H = 880, 220
TAGLINE = 'An agentic workflow for Claude Code'


def band_centre(x):
    return 62 + 20 * wave(2 * math.pi * x / HEADER_W * 2) + 8 * wave(2 * math.pi * x / HEADER_W * 5)


def band_glow(x, y):
    """0..1, highest on the band's centre line and in its brighter stretches."""
    w = wave(2 * math.pi * x / HEADER_W * 3 + 1)
    return max(0, 1 - abs(y - band_centre(x)) / 42) * (0.55 + 0.45 * w * w)


def band_colour(x):
    """The ramp's stops along the band, teal at both ends and pink in the middle."""
    t = x / HEADER_W
    u = t * 2 if t < 0.5 else (1 - t) * 2
    return RAMP[min(3, int(u * 4))][1]


def band_layer(seed, count, k):
    """One depth of the M2b band: count seeded tries at a node in the band, each joined to the first two nodes in
    draw order that lie to its right within 52 px, by lines 0.8 × k px wide, then drawn as a step, gate, landed pair
    or a dot that grows toward the band's centre."""
    rng = random.Random(seed)
    pts = []
    for _ in range(count):
        x = rng.random() * HEADER_W
        y = band_centre(x) + spread(rng) * 11
        if band_glow(x, y) < 0.1 and rng.random() > 0.2:
            continue
        pts.append((x, y, rng.random()))
    out = []
    for x, y, _ in pts:
        near = []
        for a, b, _ in pts:
            dx, dy = a - x, b - y
            if a > x and math.sqrt(dx * dx + dy * dy) < 52:
                near.append((a, b))
                if len(near) == 2:
                    break
        for a, b in near:
            out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="%g" opacity=".35"/>'
                       % (num(x), num(y), num(a), num(b), band_colour(x), 0.8 * k))
    for x, y, r in pts:
        c, glow = band_colour(x), band_glow(x, y)
        op = '%.2f' % (0.45 + glow * 0.5)
        if r < 0.12:
            out.append('<rect x="%s" y="%s" width="%g" height="%g" rx="%g" fill="%s" stroke="%s" opacity="%s"/>'
                       % (num(x - 4 * k), num(y - 3 * k), 8 * k, 6 * k, 1.8 * k, NIGHT, c, op))
        elif r < 0.22:
            out.append('<path d="M%s %sl%g %g-%g %g-%g-%gz" fill="%s" stroke="%s" opacity="%s"/>'
                       % (num(x), num(y - 4 * k), 4 * k, 4 * k, 4 * k, 4 * k, 4 * k, 4 * k, NIGHT, c, op))
        elif r < 0.26:
            out.append('<circle cx="%s" cy="%s" r="%g" fill="%s" opacity=".85"/>'
                       '<circle cx="%s" cy="%s" r="%g" fill="%s" opacity=".8"/>'
                       % (num(x - k), num(y - k), 3 * k, PINK, num(x + k), num(y + k), 3 * k, TEAL))
        else:
            out.append('<circle cx="%s" cy="%s" r="%s" fill="%s" opacity="%s"/>'
                       % (num(x), num(y), num((1.2 + glow * 1.4) * k), c, op))
    return out


def header(glyphs):
    """The README header card: the M2b band across its upper part, then the mark, the wordmark and the tagline."""
    defs = {}
    x, base = 98, 168  # the wordmark's start and baseline
    ro = draw_text(glyphs, defs, 'ro', 'outfit-300', 40, x, base, 'start', INK, -0.025)
    land = draw_text(glyphs, defs, 'land', 'outfit-700', 40, x + text_width(glyphs, 'ro', 'outfit-300', 40, -0.025),
                     base, 'start', INK, -0.025)
    parts = ['<g opacity=".55">'] + band_layer(23, 110, 0.8) + ['</g>'] + band_layer(11, 130, 1)
    parts.append('<g transform="translate(%s %s) scale(2)"><g fill="none" stroke="%s" stroke-width="1.8" '
                 'stroke-linecap="round" stroke-linejoin="round">%s</g>%s</g>'
                 % ((num(40), num(base - 37), INK) + MARK))  # the mark at 48 px, centred on the wordmark
    parts += [ro, land, draw_text(glyphs, defs, TAGLINE, 'outfit-400', 16, 42, base + 32, 'start', MUTED)]
    return card(HEADER_W, HEADER_H, 14, 'roland: ' + TAGLINE, defs, parts)


def render(text, glyphs):
    """The source's diagram as a whole SVG; a character glyphs.json lacks fails, naming it and its face."""
    d = layout(parse(text))
    try:
        return draw(d, glyphs)
    except RenderError as e:
        raise RenderError('%s: %s' % (d['name'], e))


def main(argv):
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    if argv not in ([], ['--check']):
        print('usage: render_diagrams.py [--check]', file=sys.stderr)
        return 2
    glyphs = load_glyphs(os.path.join(BRAND, 'fonts', 'glyphs.json'))
    folder = os.path.join(BRAND, 'diagrams')

    def stale(name, svg):
        """Writes svg to brand/<name>, or with --check says whether the committed one differs."""
        target = os.path.join(BRAND, name)
        if not argv:
            with open(target, 'w', encoding='utf-8', newline='\n') as f:
                f.write(svg)
            return False
        try:
            with open(target, encoding='utf-8') as f:
                if f.read().replace('\r\n', '\n') == svg:
                    return False
        except FileNotFoundError:
            pass
        print('brand/%s is stale: run tools/render_diagrams.py' % name)
        return True

    bad = stale('header.svg', header(glyphs))
    for name in sorted(os.listdir(folder)):
        if not name.endswith('.txt'):
            continue
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            text = f.read()
        try:
            svg = render(text, glyphs)
        except RenderError as e:
            print('brand/diagrams/%s: %s' % (name, e))
            bad = True
            continue
        bad = stale('diagrams/' + name[:-len('.txt')] + '.svg', svg) or bad
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
