# Graph Editor Requirements

Living checklist for the graph-editor re-engineering and UI-refinement work.
Keep this file in sync with the implementation; every requirement here is a
test or a manual check.

Last updated: 2026-12-02

Status key:

- **DONE** — implemented and covered by tests (or a headless repro).
- **PARTIAL** — implemented but not fully verified, or only one path works.
- **TODO** — not implemented.
- **BUG** — implemented but reported broken; fix and add a regression test.

## A. Command engine and graph model

- [x] **A1. DONE — Semantic edits go through commands.**
  Every semantic graph edit (move, reorder, rewire, add/remove action,
  add/remove reference, add/remove variable card, pop) is translated to a
  command and executed through the command engine. Cosmetic edits (card
  position, card copies, port binding) are not commands.
- [x] **A2. DONE — The canvas is derived from the project.**
  The graph UI must never show a wire that is not backed by the project and
  must never hide a real wire. Rebuild from the project; never keep a local
  wire cache that can drift. A transient wire is drawn even when its reader
  appears before its writer in execution order: a transient has exactly one
  producer and no project initial value, so the later writer is its source.
  Declared variables keep their earlier project value at that point instead.
  Regression: `tests/test_transient_values.py`.
- [x] **A3. DONE — Deleting a connection edits one reference.**
  Deleting a connection removes exactly one variable reference from one
  action setting. It must not delete every wire between two nodes.
- [x] **A4. DONE — Adding a connection adds a reference.**
  Adding a connection adds a variable reference to the action setting; a
  transient value is created only when the two sides need one. Dropping a
  result on an action card behaves like dropping it on one of that card's
  inputs: an unbound action output gets a transient instead of writing its
  synthetic `~action:setting` stub as a variable name. A batch that creates
  both ends of a transient wire defers orphan cleanup until the batch ends,
  and the canvas rebuilds from the actions after the drop. When a card has
  several possible input settings, the drop opens its input menu first and the
  canvas waits to rebuild until the user chooses. Regression:
  `tests/test_graph_wiring_ui.py`, `tests/test_command_target_registry.py`.
- [x] **A5. DONE — Connecting to a filled input overrides.**
  Dropping a value on an input that is already filled replaces the matched
  reference (or the whole literal), rather than adding a second reference.
- [x] **A6. DONE — Type compatibility.**
  Inputs and outputs of different types cannot be connected. `ANY` is a
  wildcard and may connect to anything.
- [x] **A7. DONE — Transient values are reusable only after promotion.**
  A generated transient (`__value_N`) is stored in the registry like any
  other used variable, but remains distinct from project data. A transient
  may be read by one setting. When an edit would give it a second reader,
  the user is asked first; accepting runs `variables\promote\<name>`, while
  declining cancels the edit. Promotion is an ordinary undoable command and
  may rename the value with `rename=<new name>`. A declared output may gain
  additional readers without a prompt. A generated `__value_N` registry entry
  with no project value and no block definition is a stale promotion; it heals
  back to transient during reconciliation, so an older archive keeps its wire
  and circle. Deleting a project variable removes its declared registry entry;
  references left behind become transient instead of a stale card. Regression:
  `tests/test_transient_values.py`, `tests/test_graph_commands.py`.

- [x] **A8. DONE — Transient circles are placed and moved like cards.**
  Each transient value has exactly one circle. Auto Arrange puts that
  circle in the variable column after the action that writes the value,
  alongside the variable cards. Every wire for the value is routed through
  the circle. A circle can be dragged; its wires follow, its position is
  cosmetic view state, survives a rebuild, and Auto Arrange clears it.
  Regression: `tests/test_transient_tokens.py`.

- [x] **A9. DONE — Variable columns follow their wires.**
  Cards and transient circles in an automatic variable column are ordered by
  the average height of their connected wire ends, so the wires fan out with
  as few crossings as possible. A hand-placed item freezes its column until
  Auto Arrange clears the position. Regression: `tests/test_variable_cards.py`.

## B. Out-of-tree (popped) actions

- [x] **B1. DONE — Tagged, not moved to a separate list.**
  Out-of-tree actions stay in `target.actions` and carry the structural key
  `out_of_tree` (`True`). They keep their action ids. There is no separate
  `detached_actions` list.
- [x] **B2. DONE — Library rows.**
  Out-of-tree actions appear in the Project Library beside variables and
  files, with the normal row UI, and can be dragged back into the action
  list. Library rows are built with `register_rows=False` so they never
  masquerade as edit-list rows.
- [x] **B3. DONE — Graph shape.**
  An out-of-tree action has **no flow links** in or out of it and **no
  execution-order output pin**. It keeps only its execution-order input pin,
  so it can be wired back into the sequence. Value/data wires stay visible;
  only flow and the follow-on pin are removed.
- [x] **B4. DONE — Returning to the flow clears the tag.**
  `actions\move_above` / `actions\move_under` clear `out_of_tree` when they
  put an action back in order. Wiring the action back into the graph flow
  (`edit.connect_flow` → `_take`) also clears it, including the case where
  the action is already in the desired position.
- [x] **B5. DONE — New graph actions default to popped out.**
  An action created from the graph canvas starts out of the tree, unless it
  was created by dragging an execution-order arrow (then it is wired into
  the flow immediately).
- [x] **B6. DONE — `actions\pop` command.**
  `actions\pop\<action-id>` tags the action and pushes undo. Returning is
  done with `actions\move_above` / `actions\move_under`; no separate
  "unpop" command is needed.
- [x] **B7. DONE — Legacy migration.**
  Old projects with `detached_actions` are migrated on load: entries are
  appended to `actions` with `out_of_tree=True`, then the old list is
  dropped.

## C. Graph canvas UI

- [x] **C1. DONE — One wire style.**
  Execution-order wires and variable-flow wires use the same width and the
  same curve. Variable colours and the carried-value dash are still
  meaningful.
- [x] **C2. DONE — Menu buttons instead of right-click.**
  The graph UI no longer depends on right-click context menus. Cards have a
  painted three-dot menu button. A connection is removed by double-clicking
  its wire; hovering the wire explains that in a tooltip. The redundant
  canvas toolbar menu button has been removed; the always-visible add,
  arrange and zoom tools cover its actions.
- [x] **C3. DONE — Pop item in the card menu.**
  The graph card menu and the action-list row menu both have **"Pop Out of
  Execution Order"** for in-tree action, block and branch cards. It is hidden
  for cards and rows that are already out-of-tree.
- [x] **C4. DONE — No project-variables source card.**
  The graph no longer shows the `@variables` source card. Every named
  variable is represented by variable instance cards, including variables
  that the registry does not describe.
- [x] **C5. DONE — Expandable dictionary/list variable cards.**
  Every instance of a dictionary/list variable (the primary card *and* the
  cards dragged from the sidebar) can be expanded. When expanded it shows
  the whole-value parent input/output plus one input and one output for
  every top-level entry (all children), and wires attach to the entry they
  name. Collapsed shows the whole-value pins plus an expand chevron. Row
  count is capped for very large containers.
- [x] **C6. DONE — Popped cards omit flow-only menu items.**
  Out-of-tree cards do not offer "Add Action After…" or branch-add items.
- [x] **C7. DONE — Pop menu runs `actions\pop`.**
  Verified against a live `MyAppWindow` with real pointer events: choosing
  "Pop Out of Execution Order" records `actions\pop\a1` in
  `command_history`, pushes one undo step, tags the action, and rebuilds the
  scene without its flow edge. `_pop_out` captures the card the menu was
  built for (not a fresh `self.level` lookup), so a scene rebuild while the
  menu is open cannot lose the action. Showing the popover cancels the
  canvas drag; `_cancel_gesture` no longer closes the menu on that
  cancellation, which was swallowing the button click before it ran. The
  old installed Flatpak is stale; verify the current build.
- [x] **C8. DONE — Rebinding a wire to another instance is cosmetic.**
  When an action output is moved from the input of one variable-card
  instance to the input of **another instance of the same variable**, the
  project data is unchanged. Therefore **no command and no undo entry** are
  sent. The change is purely cosmetic: update the view's port binding so
  the wire draws to the new card instance.
  - Detect: both ends are the same variable root (and same path), and the
    source/destination is a different variable-card instance.
  - Writer side (`action OUT -> variable card IN`): do not call
    `detach_input`/`set_output`; update `port_bindings`.
  - Reader side (`variable card OUT -> action IN`) follows the same rule.
  - Persist the binding in `view_state.graph.port_bindings[level]`; rebuild
    the canvas; do not push undo.
  - Bindings are per wire: the key includes the action and port at the
    other end (`wire_binding_key`), so moving one wire to an instance leaves
    every other wire for the same variable/path where it was. The old
    `(side, root, path)` key is still read for existing saved documents.
  - Moving a wire back to the primary card stores an exception for that one
    wire, so it overrides an older variable-wide binding without moving the
    other wires. The variable itself is never rewritten.
- [x] **C9. DONE — Detached action cards use the same card CSS.**
  The Detached Actions tab builds a real `Gtk.ListBox` with `boxed-list`
  (not a plain box), so detached rows get the same row card, radius, shadow
  and first/last-corner CSS as the action list. The list sits in a
  `valign=START` wrapper so it does not stretch into one tall white card.
- [x] **C10. DONE — No "Any" type chip on variable cards.**
  Variable cards no longer paint a type chip. The old fallback chip said
  "Any" for variables without registry type metadata and could crowd the
  title; the card width now reserves only the name and its button.
- [x] **C11. DONE — Variable-card deletion is reliable and guarded.**
  Variable cards have a trash button instead of a menu, painted only while
  no wire ends at that instance. `Delete` also refuses a connected instance
  with a clear toast. Removing a primary card (`v:<name>`) records it in
  view state's per-level `hidden_cards`, so it stays removed instead of
  being rebuilt on the next scene. Saved duplicate cards are removed
  normally;
  stale port bindings to a removed card are cleaned up.

## D. Editor and sidebar UI

- [x] **D1. DONE — Same card styling in the editor.**
  Action rows, variable rows and subflow rows in the editor lists (not the
  graph) share the same card styling: same padding, radius, shadow, hover
  and heading treatment. The `.action-row` class is applied to variable and
  subflow rows alongside their own classes, and library rows also carry
  `.library-card` inside a `.library-list` so variables, subflows and
  detached actions use one raised surface.
- [x] **D2. DONE — Show transient values is an eye toggle beside search.**
  The old "Show hidden" checkbox is gone. A flat eye `Gtk.ToggleButton`
  sits next to the variables search entry, using `view-reveal-symbolic`
  when transient values are hidden and `view-conceal-symbolic` when they
  are shown. Visible transient rows carry a `Transient` tag and a Promote
  action; generated `__value_N` names are not treated differently.
- [x] **D3. DONE — Detached actions have their own tab.**
  The sidebar switcher has three icon-only tabs: Library (variables and
  files), Subflows, and Detached Actions. Detached actions are no longer
  mixed into the variables content. The detached tab has its own status-page
  empty state with a labelled **Add Action** button, and the populated list
  has a plus add button. Either add control creates an action already
  tagged `out_of_tree` in one undoable command. The tab accepts drops (which
  pop the action) and switches to the detached tab after a drop; the
  detached cards themselves have no drop targets.
- [x] **D4. DONE — Delete Unused Subflows button removed.**
  The sidebar's "Delete Unused Subflows" button is gone. The canvas menu
  entry remains available for the same cleanup.
- [x] **D5. DONE — Empty sidebar pages share one pattern.**
  The Actions, Variables, Subflows and Detached Actions pages use an
  `Adw.StatusPage` with an icon, title and description, plus a labelled
  pill add button. Once the Subflows list has rows, its compact plus button
  appears at the end of the list instead.
- [x] **D6. DONE — Subflow and variable cards stay reorderable.**
  Subflow cards have the same drag handle as actions and variables; dropping
  one above or under another reorders the project's subflow list in one undo
  step. Variable rows follow the project's own dictionary order, so a
  drag-to-reorder is visible immediately, and a variable dropped on a
  transient row moves beside the nearest real variable instead of doing
  nothing.

## E. Verification

- [x] **E1. DONE — Full test suite.**
  `python3 -m unittest discover -s tests -q` passes. Current count at last
  run: 1992 tests, 278 skipped.
- [x] **E2. DONE — Headless repros.**
  Headless windows confirm: popped action leaves the edit list, leaves
  `level.units`/flow edges, keeps only its incoming flow pin and its data
  wires, and lands on the shelf; the library detached stack switches from
  `empty` to `list`.
- [x] **E3. DONE — Visual verification after the latest UI changes.**
  Verified against the current tree (not the stale installed Flatpak) with
  rendered `MyAppWindow` widgets and a live GTK session:
  - Action cards show their menu button; the canvas toolbar no longer has
    a menu button. Opening a card menu renders Edit, Add Action After,
    Pop Out of Execution Order, Extract to Subflow, and Delete.
  - Choosing Pop writes `actions\pop\a1` to command history, pushes one
    undo state, tags the action `out_of_tree`, and removes it from the
    execution order while the remaining flow starts at the next action.
  - Dictionary/list variable cards expand on every instance (primary and
    alias) and show the parent plus child inputs/outputs. Variable cards
    paint only the trash button, and only when the instance is unconnected.
  - The variables header shows the eye toggle beside the search field.
  - The sidebar has three icon-only tabs; the detached tab uses the normal
    action-card styling and accepts/returns actions. Its empty state and the
    empty Subflows page match the Actions and Variables pages.
  - Double-clicking a wire removes it; an out-of-tree card draws no
    execution-order output pin.

## Decisions and architecture notes

- `out_of_tree` is a structural key on the action dict (`OUT_OF_TREE` in
  `webstudio/actions/tree.py`), not a second list.
- Out-of-tree cards keep `Card.flows` for their incoming flow anchor and
  keep data wires, but have no `Pin(NEXT)`. They are excluded from
  `level.units` and flow edges and laid out on a shelf below the workflow.
- `actions\pop` only tags and pushes undo. `move_above`/`move_under` clear
  the tag. Undo and redo rebuild the out-of-tree shelf as part of their
  document restore, so a popped or returned action never leaves a stale card.
- Variable drop targets cover the whole entry card, including the margins
  under the header.  A drop in that gap sends `variables\move_under`, while a
  drop on the upper edge still sends `variables\move_above`.
- No new commands beyond `actions\pop`; existing move/edit commands are
  enough for returning to the flow.
- Variable-card expansion uses the view's `expanded` set of variable names,
  keyed by root. Child ports are created for every top-level dictionary key
  or list index, capped in the row layout for very large containers.
- UI graph builds pass `variable_cards=True`; headless tests that build a
  level without a registry keep the legacy `@variables` source card so the
  model-level contract stays testable. The editor never receives that card.

## Key files

- `webstudio/actions/tree.py` — `OUT_OF_TREE`, `is_out_of_tree`, structural
  keys, id helpers.
- `webstudio/command_engine/handlers/actions.py` — `pop_action`, move
  handlers clearing the tag, `find_action`.
- `webstudio/graph/edit.py` — `_take` tag clearing, `connect_flow`,
  `set_position`, `set_variable_card_position`, `set_token_position`.
- `webstudio/graph/level.py` — variable cards, source-card fallback,
  `expand_variable_cards`, `project_variable_cards`, `_chosen_variable_card`.
- `webstudio/graph/layout.py` — `Hit`, `hit_test`, `menu_rect`,
  `open_rect`, shelf layout, variable rows.
- `webstudio/graph/view_state.py` — `port_bindings`, `bindings_for`,
  `expanded_paths`.
- `webstudio/ui/graph/painter.py` — wire styles, card/canvas/menu painting.
- `webstudio/ui/graph/interaction.py` — menus, wire drops, `_pop_out`,
  `_drop_variable`.
- `webstudio/ui/shell/library_panel.py` — pages, empty states, detached tab,
  `refresh_detached_actions`, out-of-tree add flow.
- `webstudio/actions/ui/action_dialogs.py` — add-action chooser and the
  command context (`out_of_tree`) handed to the editor.
- `webstudio/ui/panels/variables.py` — header eye toggle.
- `webstudio/ui/editor/variables.py` — variable rows.
- `webstudio/ui/editor/actions.py` — action rows and row menu.
- `tests/test_detached_actions.py`, `tests/test_variable_cards.py`,
  `tests/test_graph_level.py`, `tests/test_graph_paint.py`.

## Known risks / gotchas

- The installed Flatpak at
  `~/.local/share/flatpak/app/com.github.allaeddineomc.webstudio/...` is a
  2026-11-28 build without `out_of_tree`/pop support. Always verify against
  the GNOME Builder staging build.
- `populate_action_level` writes into shared `action_row_widgets`; library
  rows must keep `register_rows=False`.
- `NEXT` lives in `webstudio/graph/level.py`, not `graph.model`.
- With `variable_cards=True`, a variable referenced by a wire but absent
  from the registry still gets an `ANY` card, so its wires are never lost.
- Port bindings written now are keyed per wire (`wire_binding_key` includes
  the action and port at the other end). The legacy `(side, root, path)`
  key is still read for older saved documents.
