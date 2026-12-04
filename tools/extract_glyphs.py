"""Writes brand/fonts/glyphs.json, the glyph outlines roland's diagram renderer draws its text with.

Usage: python3 tools/extract_glyphs.py MONO_VARIABLE_TTF OUTFIT_VARIABLE_TTF

The fonts are the variable TTFs of JetBrains Mono (github.com/JetBrains/JetBrainsMono, fonts/variable/) and Outfit
(github.com/Outfitio/Outfit-Fonts, fonts/variable/), both under the SIL Open Font License, whose texts sit beside
glyphs.json. glyphs.json was built from JetBrains Mono 2.305 and Outfit 1.100 (each font's name ID 5). The script
needs fonttools: install it in a throwaway venv outside the repo and run the script with that venv's python. Neither
the fonts nor fonttools are committed, and no test or CI run uses them: only glyphs.json is read.
Exit codes: 0 written, 1 a font lacks a printable ASCII char, 2 usage error.
"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, 'brand', 'fonts', 'glyphs.json')
# Face name: (index of its font in the arguments, weight).
FACES = {'mono-400': (0, 400), 'mono-700': (0, 700), 'outfit-300': (1, 300), 'outfit-400': (1, 400),
         'outfit-700': (1, 700)}
ASCII = [chr(c) for c in range(32, 127)]
SYMBOLS = ['→', '←', '↑', '↓', '·', '×', '✓', '…', '–', '—']  # skipped where a face lacks one


def face_glyphs(path, weight):
    """The face's upm and {char: [advance, path d]} at weight, in font units with y up and integer coordinates."""
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    font = instantiateVariableFont(TTFont(path), {'wght': weight})
    cmap = font.getBestCmap()
    glyph_set = font.getGlyphSet()
    glyphs = {}
    for char in ASCII + SYMBOLS:
        name = cmap.get(ord(char))
        if name is None:
            if char in SYMBOLS:
                continue
            raise LookupError('%s has no glyph for %r' % (path, char))
        pen = SVGPathPen(glyph_set, ntos=lambda v: '%d' % round(v))
        glyph_set[name].draw(pen)
        glyphs[char] = [font['hmtx'][name][0], pen.getCommands()]
    return font['head'].unitsPerEm, glyphs


def main():
    if sys.stdin: sys.stdin.reconfigure(encoding='utf-8', errors=sys.stdin.errors)  # None when closed
    if sys.stdout: sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)  # None when closed
    if sys.stderr: sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)  # None when closed
    fonts = sys.argv[1:]
    if len(fonts) != 2 or not all(os.path.isfile(f) for f in fonts):
        print('usage: extract_glyphs.py MONO_VARIABLE_TTF OUTFIT_VARIABLE_TTF', file=sys.stderr)
        return 2
    faces = {}
    try:
        for face, (index, weight) in FACES.items():
            upm, glyphs = face_glyphs(fonts[index], weight)
            faces[face] = {'upm': upm, 'glyphs': glyphs}
    except LookupError as e:
        print(e, file=sys.stderr)
        return 1
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'faces': faces}, f, indent=None, separators=(',', ':'), sort_keys=True, ensure_ascii=False)
        f.write('\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
