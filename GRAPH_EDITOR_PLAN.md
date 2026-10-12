# Graph Editor Hardening and Variables Plan

- **Date:** 2026-11-29
- **Status:** Implemented in the source tree; current-tree visual review complete; Flatpak verification pending
- **Source:** graph editor crash/hang audit plus the variable-card and hidden-value design
- **Scope:** `webstudio/graph/`, `webstudio/ui/graph/`, `webstudio/ui/panels/`, `webstudio/actions/tree.py`, `webstudio/project/persistence/`, subflow paths, and the graph view state they touch
- **Supersedes:** the previous graph hardening plan and the separate variable-card notes

> **Terminology note:** this plan was written when undeclared values were
> called "hidden".  The implemented model calls them **transient** values,
> stores them in the variable registry like any other referenced name, and
> promotes them through the `variables\promote\<name>` command.  Sections
> below retain the original wording as historical design notes.

## Goal

Make the graph editor survive malformed data, edits that land mid-gesture, and large workflows without crashing, wedging, or blocking the main loop. At the same time, make variables first-class in the graph:

- every top-level variable can have a movable card;
- a variable card can be duplicated as another view instance of the same variable;
- action outputs and inputs can be wired to variable cards;
- an action output can create a hidden value when wired directly to an action input;
- naming a hidden value promotes it into a normal variable with a card and a visible variables-list entry.

## Success criteria

1. A project containing `NaN`, `Infinity`, `1e999`, huge integers, malformed `view_state`, or deeply nested actions opens or fails with one clear message; it never leaves the canvas raising exceptions every frame.
2. Dragging, wiring, deleting, copying a variable card, or rebuilding in any order never produces a `KeyError` from stale card, port, variable, or hidden-token state.
3. A failed graph rebuild never leaves `level`, `layout`, variable cards, and hidden tokens describing different graphs.
4. At 5,000 actions, a selection change repaints in under 16 ms, a zoom repaint stays under 50 ms without a full-graph scan per tile, and `Arrange Cards Automatically` finishes in under 200 ms.
5. Run-step highlights never rebuild the graph. An ordinary edit does not freeze the window for a second; if a full rebuild is still expensive after 2.3, 3.4 moves it off the main loop so the old graph stays interactive.
6. Subflow edits change only the in-memory project and never wait on a separate subflow file.
7. Closing the editor leaves no `GraphView` retained by `Adw.StyleManager` and no pending idle callback that touches disposed widgets.
8. Malformed variable metadata or variable-card view state cannot crash the canvas or make a project unopenable.
9. An action output has at most one destination. A hidden value has exactly one producer and one reader. Variable outputs can feed many inputs. Variable inputs can receive multiple writers.
10. Wiring, hidden-value promotion, and variable renaming are atomic and undoable.
11. Clicking a variable card highlights every instance of that variable in the current level.
12. The copy button creates another view instance of the same variable; it never copies the variable's data.
13. Hidden variables stay out of project inputs, subflow inputs, project outputs, AI tools, and exports unless explicitly shown.
14. Variable cards and hidden-value tokens stay within the large-graph performance budget.

## Non-goals

- No free-form graph edges. The action list remains the execution order.
- No per-write SSA versions for named variables. Named variables still use reaching-definition analysis.
- No generated copy/fork action behind a wire. An action output has one destination; fan-out goes through a variable output.
- No hidden variable cards. A hidden value is represented by a circle on its visible wire.
- No unbounded variable-card child rendering.
- No rework of the action schema beyond the variable metadata and view state described here.
- No changes to the run engine beyond the snapshot/version guard and the existing runtime behavior of variables.

## Constraints

- Source files stay under 1,000 lines; AI files stay under 700.
- `webstudio/app.*` stays GTK-free.
- No bare-key shortcuts; existing `Ctrl`/`Alt`/`Shift` conventions apply.
- No new runtime dependency.
- Do not commit unless asked.
- Headless tests must never present a real window. Check for `present(` and helpers such as `run_app` before enabling GTK tests.
- `ruff check .` and `ruff check --select F821` must stay clean.
- Hidden variables must not leak into subflow inputs, project inputs/outputs, AI tool lists, or exports.
- The graph build must be read-only. ID assignment belongs to load/edit boundaries.

## Priority model

| Priority | Meaning | Merge rule |
|---|---|---|
| P0 | Crash, data loss, permanent wedge, or data-integrity violation | Fix first; each task independently shippable |
| P1 | Measured freeze, main-loop I/O, or required feature surface | Fix after P0; benchmark before/after |
| P2 | Latent, architectural, or pathological | Schedule after P0/P1; may become a follow-up ADR |

## Locked decisions

1. Invalid `graph_pos` or view-state position: drop it, fall back to automatic placement, and log once. Do not reject the project.
2. Action depth limit: `200`; revisit if a real project exceeds it.
3. Selection repaint: partial tile invalidation first; use overlay-based dimming only if measurement shows it is necessary.
4. Async rebuild: deep-copy snapshot first.
5. Subflow I/O: one shared worker.
6. Large-graph targets: arrange under 200 ms, selection under 16 ms, zoom under 50 ms.
7. View state: one `view_state` section. Move existing action card positions and collapse state into it now, alongside variable cards, port bindings, viewport, and expansion state. Read old `graph_pos`/`collapsed` keys for migration; write only the new section.
8. Undo: include semantic variable changes, hidden-value changes, variable-card instances, and variable-card positions. Exclude expansion/collapse state.
9. Arrange: `Arrange Cards Automatically` moves action cards, variable cards and the Start/End terminals back to their automatic places. Variable cards are centred in the columns between actions.
10. Start and End are pill-shaped terminal cards placed from the same row coordinates as action cards: Start shares the first row top, End the final row top and follows that row's last card. The End card has only an incoming flow pin, and both terminals can be dragged; their positions live in the same view-state position map as actions.
11. Hidden tokens: one token per visible projected edge. Naming any token promotes the single hidden value and removes all of its tokens.
12. Variable-card children: show at most 12 child rows, then a `More` row that pages further rows or opens the variables panel.
13. Action output wiring: at most one outgoing data connection. A second connection is refused with a message to name the hidden value first. If the output already writes a named variable, the user must connect from that variable's output instead.
14. Variable wiring: variable outputs fan out to many action inputs. Variable inputs accept multiple action outputs; last writer wins and the graph shows the write order.

## Architecture

### View state

`view_state` is persisted per document (main project and each local subflow), then per graph level.

```text
view_state:
  main:
    actions:
      positions: {action_id: [x, y]}
      collapsed: [action_id]
    graph:
      variable_cards: {level_id: [VariableCard]}
      port_bindings: {level_id: {port_key: card_id}}
      viewports: {level_id: [scale, tx, ty]}
      expanded: {level_id: [path]}
  subflows:
    <subflow-name>: ...
```

`VariableCard` is a view alias:

```text
VariableCard:
  id: str
  variable: name
  x, y
  expanded_paths: [path]
```

- Multiple cards for one variable are aliases of the same data.
- Opening one card instance to show the parts of its variable leaves the other instances closed.
- Deleting a card removes only that instance.
- `graph_pos` and `collapsed` are migrated out of action dictionaries on load.
- `render_state`, journal fingerprints, and semantic comparisons ignore `view_state`.
- `history.py` snapshots the semantic document plus variable-card instances and positions; expansion state is excluded.

### Variable registry

A variable registry becomes the source of truth for variable identity and presentation.

```text
Variable:
  name: str
  scope: project | workflow | subflow:<id>
  hidden: bool
  generated: bool
  type: text | number | bool | list | dict | file | any
  initial: value | missing
```

- The existing `variables` dictionary remains the initial-value store for project variables.
- Named workflow variables may have no initial value; they still appear in the variables panel and can have cards.
- Hidden generated variables are registry entries with `hidden=True`, `generated=True`; they are not added to `variables` until the user gives them an initial value.
- The variables panel is driven by the registry, not only by the `variables` dict.
- Existing projects migrate by creating visible registry entries from `variables`.
- Hidden variables are filtered from project inputs, subflow inputs, project outputs, AI tools, and exports.

### Wiring rules

| Connection | Result |
|---|---|
| Action output → variable input | Bind the output to that variable |
| Variable output → action input | Set the action input to that variable; allowed many times |
| Action output → action input, unbound output | Create one hidden value and bind both sides |
| Action output → action input, output already bound | Refuse; tell the user to name the hidden value or use the variable output |
| Action output → second destination | Refuse; one action output has one destination |
| Variable output → second action input | Allow; variable outputs fan out |
| Variable input ← second action output | Allow; multiple writers, last writer wins |
| Action output → action output | Refuse |
| Variable output → variable input | Refuse |

A hidden value has exactly one producer and one reader. Naming it converts it into a variable and replaces the direct action-to-action wire with action → variable card → consumer. Further consumers connect from the variable output.

### Hidden value promotion

When an action output connects to an action input:

1. Generate a unique hidden name, e.g. `__value_1`.
2. Set the producer output parameter to `@__value_1`.
3. Set the consumer input parameter to `@__value_1`.
4. Add a hidden/generated registry entry.
5. Derive the type from the producer output port.
6. Draw one token on the visible projected edge.

Clicking the token opens a naming dialog. The type is shown read-only and is derived from the producer port; unknown becomes `any`.

On naming:

1. Validate the name and check for collisions.
2. Rewrite every action reference from the hidden name to the new name using the parser/rewriter, not plain string replacement.
3. Clear `hidden` and `generated`.
4. Create a variable card at the token's position.
5. Replace the direct wire with action → card → consumer.
6. Remove all tokens for that hidden value.
7. Make the variable visible in the variables list.

If the hidden name appears in Python code or an extension and cannot be rewritten safely, warn or refuse rather than corrupting the script.

### Variable cards

- Every top-level variable gets at least one card.
- A card has an input side (set/write) and an output side (get/read).
- Child rows expose nested paths; each row has its own in/out pins.
- Child rows are capped at 12 per card, then a `More` row.
- A card has a copy button in its header.
- Clicking any variable card selects the variable group: every instance in the current level gets the accent outline; unrelated cards dim.
- Copying a card creates another alias at an offset, selects the group, and copies the source card's expanded/collapsed child state.
- Deleting a card removes only that instance. Deleting the variable is a separate action.
- Variable cards are portals; they do not execute and do not affect flow order.

### Persistence and migration

- Write schema version 2 with one `variables` record list holding each variable's value and metadata. Read schema version 1 (`variables` plus `variable_meta` and `variable_names`) as migration input.
- Old projects: create registry entries from `variables`; create one visible card per top-level variable; migrate `graph_pos` and `collapsed`; default the viewport.
- Old app versions ignore the new keys. Hidden variables are absent from `variables`, so old apps do not display them.
- Validate metadata and view state on load:
  - variable names, flags, scope, and type;
  - hidden value producer/reader references;
  - action output single-binding invariant;
  - unique variable-card IDs;
  - finite positions;
  - card variables exist;
  - port bindings reference existing cards and variables.
- Invalid entries are dropped or normalized with one warning; they must not make the project unopenable.
- Save only the new sections; do not write both old and new view-state locations.

## Task summary

| ID | Priority | Task | Main files | Outcome |
|---|---|---|---|---|
| 1.1 | P0 | Validate `graph_pos` and `view_state` | `graph/layout.py`, `graph/edit.py`, `project/persistence/project_file.py`, new view-state helper | Bad coordinates cannot crash the painter |
| 1.2 | P0 | Numeric guards at render/transform edges | `ui/graph/painter.py`, `ui/graph/view.py`, `graph/motion.py` | Defense in depth for non-finite values |
| 1.3 | P0 | Reset gesture state on rebuild | `ui/graph/view.py`, `ui/graph/interaction.py` | Drag/wire/copy cannot use a stale card |
| 1.4 | P0 | Atomic scene rebuild | `ui/graph/view.py`, new `graph/scene.py` | No mismatched scene state |
| 1.5 | P0 | Guard edit and idle callbacks | `ui/graph/interaction.py`, `ui/graph/subflows.py`, variable dialogs | Errors become toasts, not tracebacks |
| 1.6 | P0 | Depth limit and `RecursionError` recovery | `actions/tree.py`, `project/persistence/project_file.py`, graph build | Deep files fail clearly |
| 1.7 | P0 | Delete Try with its Catch/Finally | `graph/edit.py` | No orphan blocks |
| 1.8 | P0 | Guard latent card/port/token lookups | `graph/level.py`, `ui/graph/painter.py`, `ui/graph/view.py`, `graph/layout.py` | No `KeyError`/`IndexError` in edge cases |
| 1.9 | P0 | Disconnect StyleManager and cancel idles | `ui/graph/view.py` | No retained views or disposed-widget callbacks |
| 1.10 | P0 | Stable IDs and read-only graph build | `actions/tree.py`, `graph/model.py`, load/edit boundaries | No mutation during graph build or a run |
| 2.1 | P1 | Spatial scene index | new `graph/index.py`, `ui/graph/painter.py`, `graph/layout.py` | Per-tile cost proportional to visible content |
| 2.2 | P1 | Selection repaint without clearing every tile | `ui/graph/view.py`, `ui/graph/painter.py` | Selection changes under 16 ms at 5k |
| 2.3 | P1 | Avoid unnecessary full rebuilds | `ui/panels/actions.py`, `ui/graph/view.py` | Edits and run highlights do not rebuild the world |
| 2.4 | P1 | O(n) `arrange` | `graph/edit.py`, `ui/graph/interaction.py` | 5k arrange under 200 ms |
| 2.5 | P1 | Keep subflow edits in memory | `ui/graph/subflows.py`, `graph/subflow_ops.py` | No file round-trip while editing |
| 2.6 | P1 | Index `unused()` / `calls_of()` | `graph/subflow_ops.py`, `ui/graph/subflows.py` | Right-click menu opens promptly |
| 2.7 | P1 | Hard tile-memory cap and safe prefetch | `ui/graph/view.py` | Large canvases do not exhaust memory |
| 3.1 | P2 | Iterative tree walks and cycle guard | `actions/tree.py`, `graph/level.py`, `graph/model.py` | No recursion or infinite loop on hostile data |
| 3.2 | P2 | Truncate field values and cap text shaping | `graph/level.py`, `ui/graph/painter.py` | Multi-MB values cannot stall Pango |
| 3.3 | P2 | Snapshot or version actions for a run | `ui/graph/model.py`, `runs/runner.py` | No read/write race during a run |
| 3.4 | P2 | Off-main-loop graph rebuild | `ui/graph/view.py`, `graph/scene.py` | Large edits stay responsive |
| 4.1 | P0 | Variable registry and hidden metadata | new variable registry module, variables panel, persistence | One source of truth for variable identity and visibility |
| 4.2 | P0 | Action output single-binding and hidden values | `graph/edit.py`, `ui/graph/interaction.py`, `graph/model.py` | Wiring rules enforced atomically |
| 4.3 | P0 | Hidden-value promotion and rename | `graph/edit.py`, `ui/graph/interaction.py`, new rename helper | Naming a token is safe and undoable |
| 4.4 | P1 | Variable cards, copy button, child rows | `graph/level.py`, `graph/layout.py`, `ui/graph/painter.py`, view state | Movable aliases with copy and paging |
| 4.5 | P1 | Variable group selection and focus | `ui/graph/interaction.py`, `ui/graph/view.py`, `ui/graph/painter.py` | Clicking one instance highlights all |
| 4.6 | P1 | Hidden-value tokens and hit testing | `graph/level.py`, `graph/layout.py`, `graph/index.py`, painter/view | Token on visible projected edge |
| 4.7 | P1 | Variable card edge binding | `graph/level.py`, view state, `ui/graph/interaction.py` | Wires attach to chosen instances and fall back safely |
| 4.8 | P1 | Hidden visibility and filtering | variables panel, action list, subflow/AI/export paths | Hidden toggle and no leaks |

---

## Phase 1 — Crash and wedge fixes (P0)

### 1.1 Validate `graph_pos` and `view_state`

**Problem:** `stored_position` calls `float()` on arbitrary data. `_validate_actions` does not inspect `graph_pos`. `json.loads` accepts `NaN` and `1e999`. The new view state adds more coordinates and card references.

**Change:**

- Add one finite-coordinate parser:
  - accept only a 2-item list/tuple of `int`/`float` (reject `bool`);
  - reject non-finite values with `math.isfinite`;
  - treat values outside `MAX_COORD = 1_000_000.0` as invalid;
  - catch `TypeError`, `ValueError`, `OverflowError` and return `None`.
- `stored_position` returns `None` for invalid data.
- `edit.set_position` and the variable-card position setter validate before `int(round(...))` and raise a clear `GraphEditError`.
- `_validate_actions` validates `graph_pos` when present; invalid values are removed and the project loads normally.
- Validate `view_state`:
  - action positions, variable-card positions, viewports;
  - card IDs unique;
  - card variables exist;
  - port bindings reference existing cards/variables;
  - invalid entries dropped with one warning.
- Keep one debug log line per cleaned item, not one per frame.

**Tests:** `tests/test_graph_position_validation.py` and `tests/test_graph_view_state.py`.

### 1.2 Numeric guards at render and transform boundaries

**Change:**

- `Painter._field_row`: clamp width to a finite, non-negative value before `int()`; skip text if not finite.
- `GraphView.fit`/`reveal`: reset the view if layout dimensions or computed transforms are not finite.
- `_draw` and `_prefetch`: check `math.isfinite` before `round`/`int`; skip the tile.
- `motion.zoom_factor`: clamp the exponent/result so extreme scroll cannot produce `inf`.
- `_draw_live`: cap temporary surface dimensions to cairo's maximum; skip the backdrop if too large.
- Cover variable-card boxes, copy-button geometry, and hidden-token midpoints.

**Tests:** unit tests for `fit`, `reveal`, `zoom_factor`, painter helpers, and token geometry. No window.

### 1.3 Reset gesture state on rebuild

**Problem:** `_build_level` clears only `overlay.hover`. `_mode`, `_source`, `_press`, `_move_box`, `overlay.moving`, and the wire preview survive. Variable cards add copy presses and token clicks.

**Change:**

- Add `GraphView._cancel_gesture()` that clears mode/source/press/move box, overlay moving/wire, and drag anchors.
- Call it at the start of `_build_level` and when `refresh` becomes empty.
- Connect `Gtk.DragSource::cancel` and the drag gesture's `cancel` to `_cancel_gesture`.
- Replace direct indexes with `.get` and early returns in:
  - `_drag_card`, `_target_ok`, `_drop_variable`, `_click`;
  - `_on_context`, `_on_drag_begin`, `_port_tooltip`;
  - variable-card copy press and hidden-token hit paths.
- If a gesture's card disappeared, drop it silently.

**Tests:** `tests/test_graph_gesture_state.py` plus an opt-in GTK drag/delete/release test.

### 1.4 Atomic scene rebuild

**Problem:** `_build_level` assigns `self.level` before `layout_level`. A layout failure leaves a new level with an old layout. `refresh` clears `_dirty` first, so it never retries.

**Change:**

- Add `webstudio/graph/scene.py` (GTK-free) with:
  - `build_scene(actions, variables, container, expanded, view_state)` returning `Scene(graph, level, layout, variable_cards, hidden_tokens)`;
  - the existing `build_graph` + `build_level` + `layout_level` sequence moved there;
  - no widget or host access.
- `GraphView.refresh` builds a local `Scene` and only then assigns `self.graph`, `self.level`, `self.layout`, cards, and tokens.
- On failure, keep the previous consistent scene; show a toast/error page; set `_build_failed` so an immediate idle does not loop forever.
- `_build_level` becomes `_apply_scene(scene)` plus host-specific bits.
- Clear `_dirty` only after a successful apply, or record the failure once.

**Tests:** `tests/test_graph_scene.py` including a layout failure and variable-card/token consistency.

### 1.5 Guard edit and idle callbacks

**Change:**

- Wrap `_place_new`, `_add_branch`, `_menu_chosen`, `_select_new`, subflow idle callbacks, copy, duplicate, naming, promotion, hidden toggle, and variable rename in a small `_idle_guard`/`_try` path that catches `Exception`, logs with `logging.exception`, and shows one toast.
- Keep operations atomic; do not leave a half-open dialog.
- `GraphSubflows._promote` and `copy_into_project`: catch `GraphEditError`, `StateLoadError`, and `OSError`; refresh on success only.

**Tests:** fake host that raises from `set_position`; corrupt subflow record; invalid hidden promotion; one toast, no escaped exception.

### 1.6 Depth limit and `RecursionError` recovery

**Change:**

- Add `MAX_ACTION_DEPTH = 200` in `actions/tree.py`.
- `iter_actions`, `walk_actions`, and `action_path` check depth and raise `ActionTreeError("Actions are nested too deeply.")`.
- `_validate_actions` enforces the same limit.
- `build_scene`/`refresh` catch `RecursionError` as a fallback and show the error page.
- Do not silently flatten or drop deep actions.

**Tests:** depth 200 builds; 201 raises; 800 does not produce a bare `RecursionError`; project load test.

### 1.7 Delete Try with its Catch/Finally

**Change:**

- Use `unit_length(holding, index)` for every role; it returns 1 for ordinary actions.
- Reject deleting a standalone Catch or Finally with `GraphEditError("Catch and Finally stay with their Try. Delete the Try instead.")`.
- Keep undo push and count return.

**Tests:** delete Try with Catch/Finally; undo restores; standalone Catch refused.

### 1.8 Guard latent card/port/token lookups

**Change:**

- `graph/level.py`: skip or map data edges whose source/destination card is absent; never index directly.
- `ui/graph/view.py` `_port_tooltip`: use `.get(reader)`.
- `ui/graph/painter.py` `_start`: skip the flow pin if `card.pins` is empty.
- `graph/layout.py` `hit_test`: use `.get(card_id)` and return `None` if missing.
- `layout_level`: skip or raise a clear error if an id in `order` has no card; never leave a partial layout.
- Guard non-finite `y` before integer division.
- Add guards for missing variable cards, missing port bindings, and missing hidden tokens.

**Tests:** missing-card data edge; card with no pins; stale layout; missing variable card; missing token.

### 1.9 Disconnect StyleManager and cancel idles

**Change:**

- Store the `notify::dark` handler id and disconnect it on destroy.
- Remove `_idle` and `_prefetch_id` with `GLib.source_remove`; set them to `None`.
- Use a weak reference in the StyleManager callback.
- `_prefetch` checks mapped/destroyed; `_restyle` no-ops after destroy.
- Naming dialogs must not retain the view.

**Tests:** opt-in GTK create/destroy handler check; headless idle-cancel helper test.

### 1.10 Stable IDs and read-only graph build

**Problem:** `build_graph` calls `ensure_action_ids` on live actions. A run worker can be iterating the same tree. Hidden values and variable cards reference action outputs, so IDs must be stable before graph build.

**Change:**

- Move `ensure_action_ids` to project load and action-edit boundaries.
- Make `build_graph` read-only; it must not assign, normalize, or delete action data.
- Validate unique IDs on load; duplicate/missing IDs are repaired once at the load boundary.
- Hidden values and variable cards reference stable action output IDs.
- Keep `MAX_ACTION_DEPTH` checks in the read-only walks.

**Tests:** `build_graph` does not mutate actions; duplicate IDs repaired on load; graph build during a worker iteration does not raise.

---

## Phase 2 — Variable data foundation (P0)

### 4.1 Variable registry and hidden metadata

**Change:**

- Add a GTK-free variable registry module:
  - `Variable` with name, scope, hidden, generated, type, initial/missing;
  - lookup, add, rename, delete, hide/show, and migration helpers.
- Add registry metadata to each record in the project's `variables` section.
- Migrate existing `variables` into visible registry entries on load.
- Named workflow variables may have no initial value and still appear in the panel.
- Hidden generated variables are registry entries but not `variables` entries until given an initial value.
- Drive the variables panel from the registry; the `variables` dict supplies initial values.
- Validate names, flags, scope, type, and duplicates; normalize invalid entries with one warning.
- Exclude hidden variables from project inputs, subflow inputs, project outputs, AI tools, and exports.

**Tests:** `tests/test_variable_registry.py` for migration, hidden flags, named workflow variables, invalid metadata, and filtering.

### 4.2 Action output single-binding and hidden values

**Change:**

- Model an action output binding as `none | variable | hidden`.
- Enforce:
  - one action output → one destination;
  - one hidden value → one producer and one reader;
  - variable output → many action inputs;
  - variable input ← many action outputs (last writer wins).
- Add atomic graph edit operations:
  - `connect_action_output` (creates a hidden value when unbound);
  - `bind_output_to_variable`;
  - `bind_variable_output_to_input`;
  - `disconnect_output`.
- Refuse a second action-output connection with a reason; the interaction layer turns it into the naming message.
- If the output already writes a named variable, refuse action→action and point to the variable output.
- Hidden variables are normal variable names for runtime; no copy/fork node is generated.
- Validate the one-output invariant on load and after edits.

**Tests:** `tests/test_variable_wiring.py` for all rules, atomicity, and undo.

### 4.3 Hidden-value promotion and rename

**Change:**

- Add a naming dialog reachable from the hidden token and the action-list hidden chip.
- Derive the type from the producer output port; unknown becomes `any`.
- Validate the new name and collisions.
- Rewrite all references with the parser/rewriter:
  - assignment targets and values;
  - conditions and expressions;
  - output parameters;
  - subflow arguments where applicable.
- If the hidden name appears in Python code or an extension and cannot be rewritten safely, warn or refuse.
- Clear hidden/generated, create a variable card at the token position, replace the direct wire with action → card → consumer, and remove all tokens.
- Make the change one undo step.
- Remove orphaned hidden values when their wire is disconnected.

**Tests:** `tests/test_hidden_values.py` for type derivation, rename, promotion, undo, orphan cleanup, and unsafe code references.

---

## Phase 3 — Rendering and performance foundation (P1)

### 2.4 O(n) `arrange`

- Rewrite `clear_positions` to walk the action tree once, collect dicts, then delete `graph_pos` in a second pass.
- Add a fast path: if no action has a position, return 0 without pushing undo.
- `Arrange Cards Automatically` moves action cards, variable cards and the Start/End terminals; automatic layout produces the same picture until the graph structure changes.
- Automatic instances give each action a short wire to the value it uses, including values inside blocks and branches.
- Tests: one tree walk; undo restores action positions; manual variable positions unchanged; automatic aliases follow their anchor actions.

### 2.1 Spatial scene index

- Add `webstudio/graph/index.py` (GTK-free):
  - uniform grid of card ids, edge records, and hidden-token records;
  - `cards_in`, `edges_in`, `tokens_in`, `card_at`;
  - edge/token bounds from anchors/midpoints with padding;
  - rebuild after layout, not per paint.
- Painter and prefetch query only the tile's graph-space rectangle.
- `layout.card_at` uses the index and exact `Box.contains`; preserve topmost-card behavior.
- Index variable cards and hidden tokens as first-class entries.

**Tests:** `tests/test_graph_index.py` compares against brute force for cards, edges, and tokens.

### 2.2 Selection repaint without clearing every tile

- Split content version from focus version.
- Content changes invalidate all tiles; focus changes invalidate only tiles intersecting old focus, new focus, and incident edges.
- A variable selection is a group: include every instance and every incident edge.
- Keep the tile key on content version only.
- If focus mode changes globally, invalidate all tiles.
- Fall back to overlay dimming only if measurement requires it.

**Tests:** affected-tile computation for an action and a variable group; opt-in visual test; benchmark.

### 2.7 Hard tile-memory cap and safe prefetch

- Compute a byte budget (e.g. 256 MB) and cap tile count by `tile_pixels * 4`; keep `MAX_TILES` as a second cap.
- When the visible set exceeds the cap, cache center tiles and paint the rest with a cheap placeholder.
- `_prefetch` validates finite dimensions and stops at the cap.
- `_draw_live` skips oversized backdrops.
- Include variable cards and tokens in the cap; log once when hit.

**Tests:** cap computation for 1080p/4K/8K; `_prefetch` with `inf`; token/card memory.

---

## Phase 4 — Variable cards (P1)

### 4.4 Variable cards, copy button, child rows

**Change:**

- Remove the single `@variables` source card; create one card per top-level variable.
- Add `Card.variable` and `Card.copyable`.
- Store instances in `view_state`; default one visible card per variable.
- A card has input/output pins and child rows; cap at 12 rows plus a `More` row.
- A setting whose expression reads several variables shows a pin for each,
  stacked on its row with enough room to stay clear of neighbouring rows.
- Add a copy button to the header:
  - creates another alias of the same variable;
  - offsets the new card;
  - copies expanded/collapsed child state;
  - selects the group;
  - is undoable and persisted.
- Delete card removes only the instance; delete variable is separate.
- Variable cards are movable and free-floating; arrange leaves them alone.

**Tests:** `tests/test_variable_cards.py` for aliases, copy, paging, save/load, delete instance, and arrange.

### 4.5 Variable group selection and focus

**Change:**

- Clicking any variable card selects the variable group.
- Every instance in the current level gets the accent outline; unrelated cards dim.
- `focus_for` includes all instances and their incident edges.
- Copy selects the group and highlights the new instance.
- Ctrl+click and Shift+click add to or remove from action multi-selection.
- Instances on other levels are not visible; selection applies to the current level.

**Tests:** selection set contains all instances; focus set includes group edges; repaint benchmark at 5k.

### 4.6 Hidden-value tokens and hit testing

**Change:**

- Add a token per visible projected edge for a hidden value.
- Token position is the midpoint of the visible edge; cross-level projections get their own tokens.
- Add tokens to `Scene`, `Level`, layout, and spatial index.
- Painter draws the circle; hit testing opens the naming dialog.
- Naming any token promotes the one hidden value and removes all its tokens.
- If the token's edge is missing, skip it; do not raise.

**Tests:** `tests/test_hidden_tokens.py` for positions, hit testing, promotion, projection, and missing-edge guards.

### 4.7 Variable card edge binding

**Change:**

- Store per-level port bindings in `view_state`.
- A wire from an action pin to a variable card binds that port to the chosen instance.
- If no binding exists, use the primary instance; if that is gone, use the nearest remaining instance.
- Deleting an instance rebinds or falls back; deleting the variable removes all wires and cards.
- Multiple writers to one variable input are shown in flow order.
- Variable output fan-out draws all consumers.

**Tests:** binding save/load, fallback, deletion, multiple writers, fan-out.

### 4.8 Hidden visibility and filtering

**Change:**

- Variables panel gets a `Show hidden` toggle.
- Hidden variables appear as `unnamed value` rows with a hidden tag when enabled.
- Action list renders hidden references as `unnamed value` chips; clicking opens naming.
- Hidden variables are excluded from project inputs, subflow inputs, project outputs, AI tools, exports, and variable pickers by default.
- Search includes hidden only when the toggle is on.
- Hidden values with no remaining wire are cleaned up.

**Tests:** `tests/test_hidden_visibility.py` for toggle, chips, filters, and orphan cleanup.

---

## Phase 5 — Remaining freeze fixes (P1)

### 2.3 Avoid unnecessary full rebuilds

- Compare new `render_state` with `_rendered_action_state`; skip `graph.invalidate()` for running-highlight or other non-structural changes.
- Add `GraphView.invalidate_selection()` for selection-only changes.
- Debounce content invalidations into one idle.
- Dragging, copying, selecting, or expanding a variable card changes view state only; it must not rebuild the workflow graph.
- Show a lightweight `Updating graph...` indicator on large rebuilds.
- Off-main-loop rebuild remains 3.4.

**Tests:** render-state equality; fake graph records invalidations; run highlight does not rebuild; variable view changes do not rebuild.

### 2.5 Keep subflow edits in memory

- Project subflows live in the project document, so create, rename, move and
  delete do not read or write a separate file.
- Show `GraphEditError` as a toast and leave the project unchanged.
- Hidden variables are excluded from subflow inputs/outputs.

**Tests:** local subflow edits change one undo step; missing calls are reported
without reading the filesystem.

### 2.6 Index `unused()` / `calls_of()`

- Build a call index once per actions version: `{subflow_name: [call_action, ...]}`.
- `unused` is `[name for name in subflows if name not in index]`.
- `calls_of` returns the list directly.
- Invalidate on `command_changed`/`invalidate`.
- Keep GTK-free.

**Tests:** indexed vs scan; cache invalidation after rename/delete; hidden variables absent.

---

## Phase 6 — Robustness and architecture (P2)

### 3.1 Iterative tree walks and cycle guard

- Replace recursion in `iter_actions`, `ensure_action_ids`, `action_path`, `walk_actions`, `_claim`, and model/layout unit walks with explicit stacks.
- Add a visited-id set for cycles/shared dicts; raise `ActionTreeError`.
- Keep `MAX_ACTION_DEPTH` at load.
- Include variable-card child expansion in iterative walks.
- Tests: depth 5,000, cycle, shared action dict.

### 3.2 Truncate field values and cap text shaping

- `level.field_value` truncates to a display limit (e.g. 500 characters) with an ellipsis; never `json.dumps` an unbounded nested value.
- Catch `RecursionError` from `json.dumps`; fall back to `repr`/short label.
- `TextCache` caps key length and entries; multi-MB labels cannot be shaped.
- Apply to variable-card child values and variable metadata labels.
- Tests: huge string, deeply nested dict, huge list.

### 3.3 Snapshot or version actions for a run

- Give the runner an immutable snapshot/version of actions, variables, variable registry, and semantic view state.
- `build_graph` is already read-only (1.10).
- Tests: build while a worker iterates; no mutation-during-iteration error.

### 3.4 Off-main-loop graph rebuild

Only if 2.3 is not enough at 5k actions:

- Build `Scene` in a worker from a snapshot of actions/variables/view state; apply on the main thread with a generation token.
- Measure snapshot cost before committing; add copy-on-write/versioned tree only if needed.
- Keep the old scene interactive until the new one is ready.
- Cancel stale builds on project switch or close.
- Tests: stale generation discarded; worker exception becomes a toast.

---

## Test plan

### New headless tests

| File | Covers |
|---|---|
| `tests/test_graph_position_validation.py` | NaN/Inf/huge/malformed positions, load and edit paths |
| `tests/test_graph_view_state.py` | View-state migration, malformed cards/bindings, fallback |
| `tests/test_graph_scene.py` | Atomic scene build, layout failure recovery, cards/tokens |
| `tests/test_graph_gesture_state.py` | Gesture reset, stale card/port/token lookups |
| `tests/test_graph_edit.py` | Try deletion, arrange linearity, undo |
| `tests/test_graph_index.py` | Spatial index vs brute force for cards/edges/tokens |
| `tests/test_subflow_ops.py` | Local subflow create/rename/move/delete and caller updates |
| `tests/test_graph_perf.py` | Opt-in benchmark, no strict wall-clock assertions in CI |
| `tests/test_variable_registry.py` | Migration, hidden flags, named workflow variables, validation |
| `tests/test_variable_wiring.py` | One output binding, hidden values, fan-out, multiple writers |
| `tests/test_hidden_values.py` | Promotion, type derivation, rename, undo, orphan cleanup |
| `tests/test_variable_cards.py` | Instances, copy, paging, save/load, delete instance |
| `tests/test_hidden_tokens.py` | Token positions, hit testing, projection, promotion |
| `tests/test_hidden_visibility.py` | Variables-list toggle, action chips, filters, cleanup |

### Existing tests to extend

- `tests/test_graph_level.py` — missing-card edges, empty pins, truncated values, variable cards.
- `tests/test_graph_model.py` — depth limit, cycle/shared dict behavior, hidden variable edges, multiple writers.
- `tests/test_graph_fields.py` — huge/deep field values.
- `tests/test_graph_view.py` — opt-in drag/delete/rebuild, variable group selection, copy button; keep `present` behind `WEBSTUDIO_GTK_TESTS=1`.
- `tests/test_projects_library.py` — graph invalidation not triggered by run highlight; hidden variables excluded from subflows/AI.

### Benchmarks

Add `tools/bench_graph.py` to generate 500/1k/2k/5k/10k action trees and report:

- `build_graph`, `build_level`, `layout_level`, `build_scene`;
- one-tile paint, 1080p repaint, 4K repaint;
- selection repaint for an action and a variable group;
- `arrange`;
- `unused` with 100 subflows;
- tile-cache memory;
- scene build with 1/10/50 variable cards and duplicates;
- hidden-token paint and hit test;
- variable-card child paging with large containers.

Record before/after numbers in the PR description or a short follow-up note.

### Manual checks

1. Open a project with a hand-edited `NaN` position; canvas paints; card falls back to automatic position.
2. Start a drag, press Delete, move, release; no traceback; drag cancelled.
3. Start a wire, press Backspace; no traceback.
4. Arrange 5k cards; completes quickly; undo restores; manually positioned variable cards stay put.
5. Select cards and zoom at 5k; no multi-hundred-ms freeze.
6. Select one variable card; all instances highlight.
7. Copy a variable card; new alias appears, survives save/load, undo removes it.
8. Wire an action output to an action input; hidden circle appears; second wire is refused with the naming message.
9. Name the hidden value; type is derived; variable card appears; variable output fans out to several inputs.
10. Connect two action outputs to one variable input; both wires show, last writer wins.
11. Toggle hidden variables in the variables panel; hidden entries appear/disappear.
12. Open/close the editor repeatedly; memory returns to baseline.
13. Promote/copy a subflow from a slow directory; window stays responsive.
14. Close the editor while a graph rebuild is pending; no disposed-widget criticals.
15. Run `product_hunter`; 60 fps.
16. Rebuild the Flatpak and repeat 1–15 in the installed app once SDK 51 is available.

### Verification commands

```bash
flatpak run --command=python3 \
  --env=PYTHONPATH=/var/home/skibidi/Projects/webstudio \
  com.github.allaeddineomc.webstudio \
  -m unittest discover -s tests -t .

# Opt-in GTK tests only after checking for present(/run_app helpers
flatpak run --command=python3 \
  --env=PYTHONPATH=/var/home/skibidi/Projects/webstudio \
  --env=WEBSTUDIO_GTK_TESTS=1 \
  com.github.allaeddineomc.webstudio \
  -m unittest discover -s tests -t .

ruff check .
ruff check --select F821 .
```

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| View-state migration changes undo, render, or save behavior | Migrate on load, write only the new section, compare before/after with tests, keep a one-way fallback reader |
| Invalid variable metadata makes a project unopenable | Normalize/drop invalid entries with one warning; never raise for a bad card or hidden token |
| Hidden-value promotion rewrites a reference incorrectly | Use the parser/rewriter; test assignments, conditions, expressions, outputs; warn/refuse for code/extensions |
| Action-output rule breaks existing drag behavior | Add explicit refusal reasons and tests for every connection combination |
| Variable cards and duplicates make large graphs slow | Land 2.1/2.2/2.7 before or with 4.4; index cards and tokens; cap child rows |
| Multiple writers make the graph confusing | Show write order; keep last-writer semantics; allow disconnect/rebind |
| Hidden variables leak into subflows/AI/exports | Filter at every list/export boundary; test explicitly |
| Cross-level tokens are ambiguous | One token per visible projected edge; naming any token promotes the single value |
| Deep project exceeds 200 | Measure real projects; make configurable or move to iterative walks in 3.1 |
| Atomic scene refactor changes viewport/crumb behavior | Keep `_apply_scene` a thin move of existing code; compare with GTK editing test |
| Spatial index returns a different top card | Preserve layout order in `card_at`; brute-force comparison |
| Per-tile selection invalidation leaves stale dimming | Start with full invalidation after index; add partial invalidation with visual test |
| Async subflow I/O reorders undo or selection | Generation token + disable action while pending |
| Off-main-loop rebuild races with edits | Snapshot/versioned tree; discard stale generation; do not start until 2.3 measured |
| Timing tests are flaky | Assert algorithmic properties and keep wall-clock checks opt-in |
| Flatpak SDK 51 missing | Source-tree tests and benchmarks still run; installed-app verification blocked until GNOME Builder rebuilds |

## Rollout

1. **Stop the reproduced crashes:** 1.1 → 1.3 → 1.4 → 1.10.
2. **Harden malformed data:** 1.5 → 1.2 → 1.6 → 1.7 → 1.8.
3. **Lifecycle:** 1.9.
4. **Variable data foundation:** 4.1 → 4.2 → 4.3.
5. **Easy performance win:** 2.4.
6. **Rendering foundation:** 2.1 → 2.2 → 2.7.
7. **Variable cards:** 4.4 → 4.5 → 4.6 → 4.7 → 4.8.
8. **Remaining freeze fixes:** 2.3 → 2.5 → 2.6.
9. **Only if still needed:** 3.1 → 3.2 → 3.3 → 3.4.

Rules:

- Land P0 tasks one at a time, each with its tests and a full suite run.
- Run the benchmark before and after 2.1/2.2/2.4/4.4/4.5; keep the numbers.
- Do not commit until asked. Group commits by phase, not by file.
- Rebuild the Flatpak only after the source tree passes; verify the installed app separately.
- If 2.1 changes rendering architecture materially, add a short ADR (`docs/adr/0012-graph-scene-index.md`).
- If the variable registry or view-state migration changes the project format materially, add a short ADR (`docs/adr/0013-graph-variables.md`).

## Open follow-ups

1. Measure real project action depth and confirm 200.
2. Decide whether hidden-value rename can safely rewrite Python/extension code, or should always refuse.
3. Decide whether named workflow variables can be given initial values from the variables panel, or remain unset until first run.
4. Decide whether a variable card's `More` row pages in place or opens the variables panel.
5. Revisit per-write SSA versions only if named-variable write ambiguity remains a real problem after hidden values land.
