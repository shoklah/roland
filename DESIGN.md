---
version: alpha
name: roland
description: >-
  A night card lit by an aurora drawn as a node graph: points scattered in a wavy band, joined to their neighbours and
  coloured along a teal-blue-violet-pink ramp. Diagrams keep square, hairline boxes in monospace type and draw every
  arrow as a stream of that aurora graph, so work reads teal where it starts and pink where it lands.
colors:
  night: "#15103a"
  card: "#1d1650"
  ink: "#ffffff"
  muted: "#d9d3ff"
  grid-dot: "#d9d3ff"  # opacity 0.18: 1px dots on a 16px grid
  aurora-teal: "#00d2b8"
  aurora-blue: "#2b86c5"
  aurora-violet: "#784ba0"
  aurora-pink: "#ff3cac"
  mark-pink: "#ff3cac"
  mark-teal: "#00d2b8"
  light-ink: "#10162f"
typography:
  family: "Outfit"
  mono: "JetBrains Mono"
  wordmark: { size: 40px, weight: 300, land-weight: 700, tracking: -0.025em }
  tagline: { family: Outfit, size: 16px, weight: 400, color: muted }
  diagram-title: { family: JetBrains Mono, size: 13px, weight: 700, color: ink }
  diagram-note: { family: JetBrains Mono, size: 11px, weight: 400, color: muted }
  diagram-label: { family: JetBrains Mono, size: 11px, weight: 400, color: muted }
rounded:
  header: 14px
  diagram-card: 7px
  box: 1px
aurora:
  ramp: { 0: aurora-teal, 0.4: aurora-blue, 0.7: aurora-violet, 1: aurora-pink }  # linear in RGB between stops
  band:
    centre: 62px + 20px × sin(2 waves across the card) + 8px × sin(5 waves)
    spread: 11px  # a node's normal scatter across the centre line
    glow: 1 - distance from the centre / 42px, times 0.55 to 1 along the band (3 waves)
    colour: the ramp's stops along the band, teal at both ends and pink in the middle
    links: each node to the first two nodes in draw order that lie to its right within 52px, lines 0.8px × the depth's scale (far 0.64px) at 0.35 opacity
    depths: { far: 110 tries at scale 0.8 and opacity 0.55, near: 130 tries at scale 1 }
  node-mix: { step: 12%, gate: 10%, landed-pair: 4%, dot: 74% }  # dots grow from 1.2px to 2.6px and opacity 0.45 to 0.95 toward the centre
  motion:
    drift: two depths slide sideways, each tiled twice and moving one tile; far 140s, near 80s, linear, looping
    pulse: a landed pair scales 1 → 1.35 → 1, every 6s, staggered
    properties: transform only
    reduced-motion: still under prefers-reduced-motion reduce
  stream:
    spacing: 4.5px  # between samples along an edge's route
    spread: 4.5px  # normal, plus 2px jitter; dashed edges 45%
    taper: kept with probability 0.25 + 0.75u, spread × (0.55 + 0.45u), u from 0 at the source to 1 at the target
    links: each point to its two nearest later points (in draw order) within 11px, 0.7px lines at 0.6 opacity
    point: 2.4px squares at 0.85 opacity; dashed 2px at 0.5, muted
---

# roland

## Overview

roland is a workflow that routes work, stops at gates and lands it, and its look is drawn from that. It shares edward's night and aurora hues, so the two read as one family, but where edward lights its night with soft orbs behind glass, roland draws its aurora as a graph: nodes scattered in a band and joined to their neighbours, some of them the mark's own steps, gates and landed pairs. Everything roland shows is a night card, dark in both GitHub modes.

## Colors

**Ground.** Every card is flat night `#15103a` under a dot grid: 1px `#d9d3ff` dots at 0.18 opacity, 16px apart. Boxes fill with card `#1d1650`.

**Ink.** Titles and the mark's outline are white; notes, edge labels, group labels and dashed edges are muted `#d9d3ff`. On light GitHub the mark's outline turns to light ink `#10162f`; nothing else changes with the mode.

**Aurora.** The ramp runs teal `#00d2b8` (0), blue `#2b86c5` (0.4), violet `#784ba0` (0.7), pink `#ff3cac` (1), linear in RGB between stops. These are edward's orb colours. Pink and teal together, the landed pair, mark where work is done.

## Typography

Two open-licence families, drawn as glyph outlines since an SVG shown as an image can't load a font.

| Role | Family | Size | Weight |
|---|---|---|---|
| Wordmark | Outfit | 40px | 300, "land" in 700, tracking -0.025em |
| Tagline | Outfit | 16px | 400, muted |
| Diagram title | JetBrains Mono | 13px | 700, ink |
| Diagram note | JetBrains Mono | 11px | 400, muted |
| Edge and group label | JetBrains Mono | 11px | 400, muted |

Monospace makes every diagram label's width exact (characters × 0.6em), which the label-fit rule relies on.

## The mark

"Step, gate, landed": the shortest workflow, read left to right. A rounded step, a short line, a diamond gate, a short line, then edward's pink and teal pair overlapping where the work lands. On a 24 unit box, the step, lines and gate are a 1.8 ink outline with round caps and joins; the pair is solid, teal at 0.9 over pink. `brand/mark.svg` draws the ink white by default and `#10162f` under `prefers-color-scheme: light`; the pair keeps its colours in both.

## The header

`brand/header.svg`, 880 × 220 with 14px corners: the night card and dot grid, the aurora band across its upper part in two depths, then the mark at 48px beside the wordmark, `ro` in 300 and `land` in 700, and the tagline "An agentic workflow for Claude Code" in muted Outfit under it. The header ships still; the motion tokens are for the portfolio and a later animated header.

## The diagrams

Every diagram is a night card with 7px corners and the dot grid, at most 880px wide so GitHub's README column shows it near full size.

- **Boxes:** square corners (1px), a 1.1px outline in the box's progress colour, card fill, title and notes centred. Each kind is a part of the mark: `start` dashed and unfilled; `step` the plain box; `gate` with angled ends, for a question; `approve` a gate with a small teal diamond before its title, for the owner's approvals; `land` an ink outline with the landed pair before its title; `stop` a pink outline with a solid pink square before its title.
- **Edges:** no line. Each edge is a stream of aurora graph along its route, light at its source and dense at its target, so the flow reads without the heads; a solid triangular head at the target in the target's colour. Dashed edges are thinner, muted streams with a muted head.
- **Progress colour:** a node takes the ramp at its fewest solid steps from a root over the most in the diagram, so a diagram runs teal where work starts and pink where it lands; an edge blends from its source's colour to its target's.
- **Labels:** on a night pill at 0.9 opacity, on the edge's longest segment. A label that doesn't fit its segment, or touches a box or another label, fails the render.
- **Groups:** a dashed frame in the group's colour at 0.35 opacity, its label in small capitals at the top left.

`tools/render_diagrams.py` draws each diagram from its `brand/diagrams/*.txt` source, and the header too; the committed SVGs are never edited by hand.

## The pair with edward

edward is the dashboard, roland the workflow it reads. They share the night, the aurora's four hues and the landed pink-teal pair, and both set their wordmark in Outfit 300 with the second half in 700. edward keeps its refracting glass panels and soft orbs; roland never copies them, and edward never draws roland's graph. roland's night is a shade under edward's `#1a1240`.

## Do's and Don'ts

Do:
- Keep the aurora to the header's band and the diagrams' streams.
- Lay a diagram out so every label sits clear, branches read in order and a catch-all branch comes last.

Don't:
- Draw text as `<text>` or embed a font: text is glyph outlines.
- Add eye or watcher imagery, or glass panels.
- Scale a diagram down to fit: lay it out top to bottom or shorten its notes.
