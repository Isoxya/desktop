# ADR 0014: Command-driven graph wiring

- Status: accepted
- Date: 2026-11-30

## Context

The graph editor accumulated a set of direct-mutation helpers (`wiring.py`,
`edit.py`) that bypass the command engine.  Every gesture edits action
dictionaries, the variable registry and view state in place.  This has drifted
from the rule that every project edit is a command: undo, command history, the
AI and the palette do not see graph changes, and the same connection can be
represented in several places.

The result is a stream of edge cases: an output that looks empty but is bound
to a schema default, hidden values written without readers, circles that do not
follow their wire, and a "remove connection" action that deletes every wire
between two nodes instead of one.

## Decision

### One semantic truth

The project's actions and variables are the only semantic truth.  Cards,
ports, wires, transient-value circles and the variable registry are **derived** from
them.  View state holds cosmetics only.

### All semantic graph edits use existing commands

No new commands are introduced.  Binding and unbinding a wire is an edit of the
variable reference in one action setting, carried out with `actions/edit` via
`engine.carry_out()`.  Command lines are built with `action_command()` from a
copy of the action with exactly the affected setting changed, so untouched
settings are preserved.

- bind: insert or replace a reference in the named setting;
- unbind: remove only the matched reference from that one setting;
- an assignment keeps its target; a literal value is replaced with `@source`;
- a generated value may be created when an unbound action output is wired.

The UI adapter funnels every semantic gesture through one command call.

### Transient values are registry entries

Every referenced value is in the variable registry.  A name with project data
is declared; a typed, wired or generated `__value_N` name without project data
is transient.  Transient entries are excluded from the project's initial-value
dictionary, subflow boundaries, exports and AI tools.  Reconciliation runs at
load, save and edit boundaries, not while painting the graph.

A transient has one circle, not one per wire, and every wire for that value
is routed through the circle.  Auto Arrange puts it in the variable column
after its writer, like a variable card, and a dragged circle keeps a
view-only position until Auto Arrange clears it.

A transient may be read by one setting.  When an edit would add a second
reader, the command preflight asks the user.  Accepting runs the ordinary
`variables/promote\<name>` command (optionally with `rename=`) before the edit
commits, so promotion is undoable and appears in command history.  Declining
refuses the edit.  Generated values have no special naming dialog; they use
the same promote command as any other transient.

### Wire identity

A connection is `(action id, setting key, reference)`, never a pair of nodes.
Removing one clears the reference in that one setting, leaving every other
connection between the same two cards untouched.

### Type safety

The source kind comes from the port analysis; the destination constraint from
the setting's `accepts` and `ParamType`.  `ANY` is a wildcard and an empty
`accepts` accepts anything; known mismatches are refused.  The same predicate
decides which drop targets light up.

### Cosmetics are not commands

Action positions, variable-card instances with permanent IDs, port bindings and
viewports live in view state.  Moving, copying and arranging cards write view
state directly: no command, no `push_undo_state`, no command history.  Card IDs
survive every rebuild; primary cards are `v:<name>`, copies get generated IDs,
and both point at the registry variable.

Token positions are derived from the current edge anchors on demand, never
cached separately.  A drag paints with a transient overlay and writes view
state once on drop.

## Consequences

- Undo, history and AI parity cover graph edits automatically.
- The graph cannot display a wire the project does not imply.
- Orphaned generated values cannot survive a save/load cycle.
- Cosmetic moves are deliberately not undoable.
- Load migration moves legacy positions into view state and rebuilds the
  derived registry; `validate_bindings` becomes the invariant check.

## Implementation status

- Variable wiring, generated values, card cosmetics and wire hit-testing
  follow this decision: `webstudio/graph/commands.py` turns gestures into
  `actions/edit` commands, `webstudio/graph/binding.py` holds the pure rules,
  and `webstudio/variables/library.py` reconciles declared and transient
  entries at load, save and edit boundaries.
- Flow reordering, deleting an If/Catch chain and adding branch actions still
  use the chain-aware helpers in `webstudio/graph/edit.py`.  The command set
  does not yet express those compound edits; they are the remaining gap.
