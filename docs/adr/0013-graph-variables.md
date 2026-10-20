# ADR 0013: Graph variables and view state

- Status: accepted
- Date: 2026-11-29

## Context

Variables were only the initial-value dictionary, and graph view state lived in
action dictionaries.  Hidden values created by direct action-to-action wires
had no identity, and variable cards were a single immovable block.

## Decision

- One `view_state` section stores action positions, collapse state, variable
  cards, port bindings and per-level viewports.  Old `graph_pos`/`collapsed`
  keys are migrated on load; only the new section is written.
- A GTK-free variable registry (`webstudio.variables.registry`) is the source
  of truth for variable identity, scope, hidden/generated flags and type.
- An action output has at most one destination.  Direct action-to-action wires
  create one hidden generated value with one producer and one reader.  Naming
  it rewrites references with the parser-aware rewriter, makes it visible, and
  creates a variable card.
- Variable cards are movable aliases.  Copy creates another instance of the
  same variable, never a data copy.  Arrange moves action cards only.

## Consequences

- Old projects open unchanged and gain registry entries on load.
- Invalid cosmetic entries are dropped with one debug warning and never make a
  project unopenable.
- Hidden values stay out of project/subflow boundaries, AI tools and exports.
- Undo includes semantic variable changes and card instances/positions, but
  not expansion state.
