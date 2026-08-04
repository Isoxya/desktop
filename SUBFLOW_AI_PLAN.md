# Plan: AI-driven subflows — docs, arguments, switching, and settings

This document is the implementation plan for improving subflows for AI.
It covers scope, data model changes, AI tools, command palette switching,
protected-subflow guards, settings-command adaptation, and AI documentation.

## Goals

1. Add an editable **subflow description** field to subflow project settings.
2. Add a **description field per variable** exposed as a call argument (subflow
   input).
3. Give **AI tools** to list subflows and get their documentation.
4. Add **command palette commands** to switch the editor to a subflow and back
   to the main project — only for **unprotected** subflows.
5. Provide **AI documentation** for switching to an unprotected subflow,
   editing it, and returning to the main project.
6. Make **`\set` adapt**: when a subflow is open, allow subflow-project
   settings; on a normal project, behave as now.

## Current state (reference)

- `webstudio/project/subflows.py` — library CRUD (`find_subflow`,
  `create_subflow`, `load_library`, `save_library`, etc.). Entries have `id`,
  `name`, `path`, `description`, `inputs`, `outputs`, `protected`.
- `webstudio/actions/subflows/call.py` — `Call_Subflow` resolves inputs via
  `apply_subflow_inputs` / `call_argument_problems`; validation lists
  subflows via `options_from="subflows"`.
- `webstudio/settings/ui/pages/subflows.py` — `SubflowsPage` lists subflows
  with New/Copy/Edit/Export/Delete; no per-variable description field; subflow
  description not exposed for editing.
- `webstudio/command_engine/` — `\set` is scoped to active project/app
  settings; no subflow-context awareness.
- No dedicated palette command to switch editor to a subflow and back.

## Data model changes

Extend each library entry:

```python
subflow = {
    "id": str,           # existing
    "name": str,         # existing
    "path": str,         # existing
    "description": str,  # NEW: subflow-level description, default ""
    "protected": bool,   # existing (switch guard)
    "inputs": [          # existing call arguments
        {
            "name": str,        # existing
            "type": str,        # existing
            "default": ...,     # existing
            "description": str, # NEW: per-variable description, default ""
        },
    ],
    "outputs": [...],    # existing (unchanged)
}
```

- `save_library`/`load_library` round-trip the new fields; old files keep
  working (defaults to `""`).
- `create_subflow` initializes `description=""` and each input with
  `description=""`.
- Add `subflow_documentation(subflow)` helper: name, description, protected,
  inputs (name/type/default/description), outputs, `Call_Subflow` call notes.
- `call_argument_problems` ignores missing descriptions (backward compatible).

## Settings page (`webstudio/settings/ui/pages/subflows.py`)

- Add multi-line "Subflow description" field bound to
  `subflow["description"]`.
- Add "Description" field per exposed call argument bound to
  `input["description"]`.
- Keep name/type/default/required/exposed behavior.
- Show `protected` as a read-only indicator in this phase.

## AI tools

Following the existing AI tool registration pattern:

1. `list_subflows()` → id, name, description, protected, input/output counts,
   path (read-only).
2. `get_subflow_documentation(subflow_id_or_name)` → full documentation
   including protected flag and whether editing/switching is allowed.

## Command palette switching

Track editor context in window/session state:

- `editor_context` ∈ {`"project"`, `"subflow"`}
- `active_subflow_id` (cleared when back to project)

Commands:

1. `switch_to_subflow <id or name>` — guard: only unprotected subflows.
   Protected → error `"Subflow '<name>' is protected and cannot be opened for
   editing."`. Sets context to subflow, loads the subflow project into the
   editor, updates breadcrumb/settings scope.
2. `switch_back_to_project` — restores main project, sets context to
   `"project"`, clears `active_subflow_id`.

AI docs for switching:

> Use the palette command to switch the editor to an unprotected subflow. The
> editor then shows the subflow's project, and `\set` accepts subflow-project
> settings. Edit the subflow (actions, inputs, outputs, description), save,
> then switch back to the main project. Protected subflows cannot be switched
> into; they can only be called by `Call_Subflow`.

## `\set` adaptation

- Tag setting definitions with `scope`: `"project"`, `"subflow"`, or `"both"`.
- Handler resolves current context (`editor_context`/`active_subflow_id`) and
  filters allowed settings:
  - Subflow open → allow subflow-scoped settings; reject normal-project-only
    settings with a clear message.
  - Normal project → behaves exactly as today.
- `\set <key> <value>` on an open subflow writes to the open subflow project
  file (in-memory + persisted on save), not the main archive.

## Editor integration

- Add active-context state to the window/session that owns `subflows`
  (`parent_window.subflows`).
- Preserve the main project when switching to a subflow so switching back
  restores it (in-memory swap or reload from stored path).
- Settings page title/breadcrumb shows `"Subflow: <name>"` when a subflow is
  open.

## Tests

- Library save/load preserves subflow + per-variable descriptions.
- `get_subflow_documentation` returns correct fields for protected/unprotected
  subflows.
- `switch_to_subflow` refuses protected, accepts unprotected.
- `switch_back_to_project` restores main project.
- `\set` allows subflow settings when subflow open; rejects them on normal
  project; unchanged on normal project otherwise.
- Existing `Call_Subflow` validation unaffected.

## Docs / release notes

- Update `RELEASE_NOTES.md`: subflow descriptions, per-argument descriptions,
  AI list/get-documentation tools, switch palette commands, protected guard,
  adaptive `\set`.
- Add AI guidance section for switch → edit → return flow.

## Suggested implementation order

1. Data model: descriptions + `subflow_documentation` helper in
   `subflows.py`.
2. Settings page: subflow + per-variable description fields.
3. AI tools: `list_subflows`, `get_subflow_documentation`.
4. Editor context tracking + `switch_to_subflow`/`switch_back_to_project`
   commands + protected guard.
5. `\set` scope adaptation.
6. Tests + release notes + AI docs.

## Implementation notes

The plan above describes the intended behavior; the shipped code uses these
concrete names and locations:

- Project fields are `subflow_description` and
  `subflow_input_descriptions`; library records expose them under the same
  names and build readable `inputs` with `input_rows()`.
- The Configure page for an open subflow holds a multi-line description and
  the per-input description fields; the Subflow Library shows the description
  and a "Protected" badge.  Users can still open and edit protected subflows
  from the library; only the command engine and AI are refused.
- `settings\set` and the palette treat the editor as a subflow either when
  `editor_context` is `"subflow"` or when the open file is in the library,
  so a directly loaded library project behaves the same as a switched one.
- Palette commands are `subflows\switch_to\<name>` and
  `subflows\switch_back`; the in-window state also records `editor_context`
  and `active_subflow_id`.
- `settings\set` accepts `subflow_description`, `subflow_protected`,
  `subflow_inputs`, and `subflow_input_description=<variable>=<text>` only
  while a library subflow is open.  `browser` and `profile` stay exclusive to
  normal projects.
- AI tools are `list_subflows` and `get_subflow_documentation`; the build
  prompt documents the switch → edit → save → switch-back flow.
