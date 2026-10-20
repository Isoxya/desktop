# ADR 0012: Graph scene index

- Status: accepted
- Date: 2026-11-29

## Context

The graph painter used to walk every card and wire for every cached tile.  At
5,000 actions that made zoom and selection expensive, and variable cards and
hidden-value tokens would add more per-tile work.

## Decision

`webstudio.graph.scene.build_scene()` builds a GTK-free `Scene` containing the
graph, level, layout, variable cards, hidden tokens and a uniform-grid
`GraphIndex`.  A view applies the whole scene only after every step succeeds.
Painter/prefetch queries use `GraphIndex.in_box()`; the index includes cards,
projected data edges and hidden tokens.

## Consequences

- A failed layout keeps the previous consistent scene and reports once.
- Per-tile cost is proportional to visible content.
- The index is rebuilt with the scene, not per paint.
- Selection changes use `invalidate_selection()` and do not drop cached tiles.
