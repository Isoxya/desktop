# Architecture decisions

These records capture the decisions behind Isoxya's execution model,
project format, browser integration and graph editor.

## ADR 0001: Safe expression language

Status: accepted

### Context

Conditions and math were limited to one comparison or one of `+`, `-`, `*`.
Extending them with `eval` would make project files execute arbitrary Python
and would not be portable or testable.

### Decision

Isoxya parses a small grammar itself:

```text
expression   := or
or           := and (("or" | "||") and)*
and          := not (("and" | "&&") not)*
not          := ("not" | "!")? comparison
comparison   := additive (("==" | "!=" | ">" | "<" | ">=" | "<=" |
                           "contains" | "startsWith" | "endsWith" |
                           "matches" | "in") additive)?
additive     := multiplicative (("+" | "-") multiplicative)*
multiplicative := unary (("*" | "/" | "%") unary)*
unary        := ("+" | "-")? primary
primary      := literal | reference | function | "(" expression ")"
literal      := number | string | true | false | null
reference    := "@" path
function     := name "(" arguments? ")"
```

Strings are trimmed, numeric strings compare as numbers, and
`"true"`/`"false"` compare as booleans. `+` joins when either side is not a
number. `-`, `/`, and `%` require numbers. `and` and `or` short-circuit and
return booleans. `and`/`or`/`not` keywords are case-insensitive; comparison
words are case-insensitive.

The initial functions are `len`, `lower`, `upper`, `trim`, `int`, `float`,
`str`, `bool`, `contains`, `startsWith`, `endsWith`, `matches`, `json`, and
`now`.

Conditions and math use this grammar only. Text that does not parse is
reported as an error instead of falling back to another evaluator.

### Consequences

- No `eval`/`exec` and no Python syntax in expressions.
- Errors carry a character position and a caret line.
- New syntax is documented and testable without a browser.

---

## ADR 0002: Execution result and control flow

Status: accepted

### Context

Blocks used to return a boolean meaning "a Break happened". That cannot carry
`Continue`, and it made nested blocks guess whether a result was local.

### Decision

`execute_actions()` returns `(driver, flow)`:

- `flow is None` means the list completed normally.
- `flow is ControlFlow.BREAK` leaves the nearest loop.
- `flow is ControlFlow.CONTINUE` starts the next iteration of the nearest
  loop.
- `flow is ControlFlow.STOP` stops the whole run.

Blocks propagate the flow they receive. Loops consume `BREAK` and `CONTINUE`;
all blocks propagate `STOP`. A later phase adds `RETURN` and guaranteed
`Finally` execution for every unwind path.

`Else_If` participates in the same `prev_if` chain as `If_Condition` and
`Else_Block`: it runs only when the chain is false and its own condition is
true, and it keeps the chain closed after a true branch.

### Consequences

- Control flow is explicit and testable.
- Existing callers that ignored the second value keep working.
- `Return` uses the same result type to carry the returned dictionary.

---

## ADR 0003: Subflows are project files

> **Superseded in part.** The application-wide subflow library described here
> was removed. Shared reusable behavior is published as an extension; subflows
> that belong to one project are stored in that project (ADR 0009).


Status: accepted

### Context

The first subflow design stored a second action list inside a project with
explicit typed parameters, outputs, and a `.wssubflow` file type.  That made a
subflow a different kind of document from a project, duplicated the editor,
and made import/export rules diverge.

### Decision

- Every subflow is a normal `.isy` project file.
- Subflows are imported into an application-level library, not stored inside
  the project that calls them.
- A subflow's Configure page chooses which of the imported project file's
  top-level variables are exposed as inputs of `Call_Subflow`.  A project that
  predates this setting exposes every variable, preserving its old contract.
- A subflow also stores a reserved `Protected Subflow` flag.  It currently has
  no runtime effect; later subflow commands will use it to guard library
  operations.
- The call block stores `variable=value` input lines.  A value may be a
  literal or an `@variable`; omitted values keep the project file's defaults.
- The `Return` action sends a dictionary of variable names and their current
  values to the caller.  An empty list means every local variable.
- Literal argument values are checked against the project variable's type
  before the subflow body starts.
- The caller stores that dictionary as one value in the `save_to` output
  variable.  It does not merge the returned names into the caller's
  variables, so a returned name cannot overwrite an unrelated project
  variable.  With no output variable, the returned dictionary is discarded.
- A subflow gets a local `RuntimeScope`; reads fall through to the caller,
  writes stay local, and only returned names cross back.
- Recursion is capped and errors include the call stack.
- A missing subflow project leaves the call block in place, keeps its input and
  output configuration, marks the block in the UI, and names the missing
  subflow when the project is opened.
- The subflow settings page lists and manages library files only.  The open
  subflow's Configure page chooses its exposed input variables; its `Return`
  action still defines the output dictionary.
- Saving a project to the subflow library copies the project file.  The
  original stays where it was and remains available to the project manager.

### Consequences

- One editor, one save format, and one import path serve projects and subflows.
- Subflow projects are shared by every project.
- The library is application state; opening a project does not mutate it.
- Old embedded subflow data is not written by the new schema.
- A call with no output variable discards the returned dictionary instead of
  writing returned names into the caller's variables, so a subflow cannot
  accidentally overwrite an unrelated project variable.

---

## ADR 0004: Errors, retries, and durable runs

Status: accepted for Phase 3; Phases 3A, 3B, and 3C implemented

### Context

Long automations fail for transient and permanent reasons. A string message
is not enough to decide whether to retry, and a crash loses the place in the
workflow.

### Decision

- Wrap action failures in a structured `ActionError` with code, message,
  action id/name, details, retryability, and cause.
- Keep the existing string `save_to` behavior and add optional structured
  fields.
- Retry only when the action is idempotent or the user explicitly opts in.
  Use attempts, delay, exponential backoff, and a maximum delay.
- Run `Finally` on normal completion, error, `Break`, `Continue`, `Return`,
  and Stop. Stop gets a bounded cleanup budget.
- Write a durable journal atomically after top-level actions. Resume is
  opt-in, checks the project hash, and warns about external side effects.
- Expose `run_id` and `attempt` to actions and support idempotency keys in
  HTTP actions.

### Consequences

- Failures become diagnosable and recoverable.
- Unsafe actions are never retried silently.
- Resume cannot promise exactly-once external effects.

### Implementation note

Phase 3A implements structured `ActionError` values, Catch filters by error
code and message pattern, `Rethrow`, structured error variables, and guaranteed
`Finally` execution on normal completion, errors, `Break`, `Continue`, `Return`,
and Stop (with a bounded cleanup budget). Phase 3B adds per-action retries with
backoff, run deadlines, and in-run Retry/Skip recovery. Phase 3C adds the
opt-in durable journal, project-hash-checked resume, and HTTP idempotency keys.
The CLI `--resume` flag ships with the Phase 6 headless CLI.

---

## ADR 0005: Secret storage

Status: proposed for Phase 7

### Context

API keys and passwords must not be written into project JSON, logs, or chat
history. Environment variables are useful for headless runs but not for a
desktop user.

### Decision

- Store secrets in the operating system keyring (libsecret/Secret Service)
  through a small abstraction.
- Use environment variables for CLI/headless runs.
- Use a fake in-memory store in tests.
- Secret variables are marked as secret and are redacted from logs, reports,
  screenshots of variable lists, AI context, and exported templates.
- Project JSON stores only a reference or key name, never the value.

### Consequences

- Project files remain safe to share.
- A missing keyring degrades to an explicit error, not plaintext fallback.
- Redaction has to be applied at every output boundary.

---

## ADR 0006: Python isolation

Status: proposed for Phase 7

### Context

`Run_Python_Code` executes in the app process with full builtins. A long loop
or a crash can freeze the UI, and code can mutate app state.

### Decision

- Run Python in a subprocess by default, with a timeout and captured stdout,
  stderr, and exit code.
- Pass a JSON snapshot of variables in and merge declared outputs back.
- Keep trusted in-process mode as an explicit opt-in with a warning.
- Never claim arbitrary trusted Python is sandboxed.
- Prefer first-class actions; Python remains an escape hatch.

### Consequences

- A runaway script no longer freezes Isoxya.
- Subprocess mode is slower and cannot use live browser objects directly.
- Projects keep the same visible actions when Python isolation is enabled.

---

## ADR 0007: Zip project archives and portable exports

> **Amended.** Bundles no longer carry or install subflow projects. Shared
> behavior travels as an extension; project subflows are part of the project
> file already.


Status: superseded by ADR 0008

### Context

A project is more than JSON.  File and folder variables point at assets that
must travel with it, and a shared flow may also need the subflow projects and
optionally a browser profile it was tested with.

### Decision

- A new `.isy` file is a zip archive containing `project.json` and a
  `manifest.json`.
- A plain JSON `.isy` file is not accepted.  Every project is saved as
  an archive.
- Existing file and folder paths in variables, and in file/folder project
  input defaults, are copied into `assets/` and replaced by tokens in
  `project.json`.  Loading extracts them and writes working paths back.
- Choosing a file or folder copies it into the project's private asset cache
  immediately, before the next save.  The running project therefore uses its
  own copy and the original can be moved or deleted at once.
- Export produces the same archive plus an optional `profile/*.wsp` member.
  Project subflows live in the project file itself.
- A profile can also be exchanged on its own as a `.isy` bundle with
  only `manifest.json` and one `profile/*.wsp` member.  `.wsp` remains the
  internal profile archive format; `.isy` is the exchange format.
- The export dialog asks what to include.  The browser profile is off by
  default because it contains cookies and site sessions.
- If a bundle carries a browser profile, the app asks whether to install it;
  declining asks the user to choose an already-installed profile instead.
  Opening a bundle as a project uses the same prompt before it is loaded.
- Save is atomic and keeps the previous archive as `.bak`.  The backup is a
  hardlink when the filesystem supports it.
- If the assets have not changed, a save clones the archive copy-on-write and
  appends only new `project.json` and `manifest.json` members.  Zip readers use
  the last member with a given name, so the large assets are never read or
  recompressed for an ordinary action edit.
- A full rebuild streams each asset into the archive and stores it without
  deflating it.  Files are never held in memory all at once.
- Export clones a project and appends the selected profile and a new manifest.
  It falls back to a streaming rewrite when an old profile must be removed.
- Extracted assets keep their archived timestamps, so loading and saving a
  project again does not look like an asset change.

### Consequences

- A project can move between machines with its assets and shared flows.
- A browser profile can be shared without a project, using the same
  `.isy` exchange format.
- Every project is read and written in the archive format.
- Asset paths are stable per project file location; importing a bundle
  rewrites them to the new project's asset directory.
- Editing actions on a project with gigabytes of assets is fast and writes
  only a few kilobytes; the archive itself grows slowly as old project
  versions accumulate.
- Filesystems without copy-on-write clones fall back to a normal copy, so the
  optimization is transparent rather than required.

---

## ADR 0008: File values and flat project archives

Status: accepted

### Context

ADR 0007 treated files and folders as filesystem paths.  Choosing a file copied
it into a project asset cache, saves rewrote `assets/` tokens, and every open
extracted the assets again.  That model made files look like mutable paths,
made folders a separate variable type, and duplicated large project data.

### Decision

- A file is an immutable, lazy `FileValue` with a display name, content-hash
  blob id, size, and a blob source.  It is an ordinary variable value and can
  be copied, moved, or deleted with the variable actions.
- A folder is an ordinary dictionary containing files, nested dictionaries,
  lists, and scalar values.  There is no `folder` variable type.
- Variable references use bracket paths such as `@folder[2026][report.pdf]`
  and `@folder[2][1]`.  Dotted paths such as `@user.name` are equivalent.
- A project archive stores file bytes once as flat `files/<sha256>` members.
  `project.json` stores compact descriptors.  Opening a project reads the
  index, not the file bytes.
- Saving reuses unchanged archive members without reading or recompressing
  them.  Removed blobs may remain until an optional compaction pass.
- Only `Load_from_Disk` and `Save_to_Disk` cross the real filesystem boundary.
  Browser and SQLite code may stage a private temporary file when an API
  requires a real path, but no temporary path becomes a variable value.
- The project and archive schema version is 1.

### Consequences

- Large projects open and save without reading every file.
- Copying a variable shares immutable file handles instead of duplicating
  bytes.
- Workflows never depend on user-visible file or folder paths.
- Flat archive members are content-addressed, so repeated saves can leave
  older blobs behind; a future compaction command can remove them.
- Every file action operates on `FileValue` variables; temporary paths exist
  only inside an action that needs one.

---

## ADR 0009: Subflows live inside a project

Status: accepted (extends ADR 0003)

### Context

ADR 0003 made every subflow a project file in an application-wide library.
That library has since been removed: shared reusable behavior is published as
an extension, while a subflow that belongs to one project should travel inside
that project.  A library also made small helpers awkward: the project did not
contain its own steps, editing the helper changed every project that called it,
and making one meant saving and importing a separate file.

### Decision

- A subflow is stored in the project that uses it, under `local_subflows` in
  `project.json`.  It is a normal subflow: inputs in, a `Return` dictionary out,
  and a local scope where reads fall through and writes stay local.
- The in-memory record has `local` set and no `path`.  The runtime, the
  dialogs and the AI tools read these records through `window.subflows`.
- Opening a project subflow shows its actions in the editor in place of the
  workflow, which waits in a stash together with its undo history, and the
  Graph bar offers the way back.  Saving while one is open writes both.
- A project subflow cannot be seen by another project.  Publishing reusable
  behavior uses an extension, which contains the project's subflows and their
  manifests.
- Extracting actions into a subflow keeps the workflow's behaviour: what the
  actions read from before them is passed in; what they set that something
  after them reads, or that existed before, is returned and copied into place
  with `Set Variable` after the call.  Return, and Break or Continue that leave
  the chosen actions, are refused.
- Renaming rewrites every `Call_Subflow` that names the subflow, in the project
  and in its other subflows.  A subflow that is still called cannot be
  deleted.
- Editing a subflow changes only the project document and is part of its undo
  history.  There is no separate library file to copy or move.

### Consequences

- A project file is self-contained: its helpers travel with it and cannot be
  changed from another project.
- One model, one editor and one call action serve every subflow.
- Every code path that reads a project and writes it back has to carry
  `local_subflows` along, or the subflows would be lost; a test covers the
  bundle rewrite.
- Undo covers the workflow and the project's subflows together.

---

## ADR 0010: Projects can run at the same time

Status: accepted

### Context

A run belonged to a window.  The editor kept its variables, browser, pause and
stop flags, journal and report as fields of the window; the project manager
kept its own copy of the same idea (`_run_active`, `_headless_window`, the
failed-run fields) and turned its whole window into the run view.  Both
refused a second run, so only one project could run at a time, and a run could
not outlive the window that showed it.

Scheduled and triggered runs need a run that belongs to the application, not
to a window.  This is the first step towards them.

### Decision

- **Different projects, not the same one.**  Several projects can run at the
  same time.  Starting a project that is already running does not start a
  second run: the manager says so in a toast and flashes that project's card.
- **A run is an object.**  `RunSession` (`isoxya/runs/session.py`) owns one
  run: its hidden browser, variables, status, journal entries, recovery state
  and outcome.  It has no widgets, so it can be tested without a display and
  can later be started by something other than a button.
- **The application owns the runs.**  A `RunRegistry` lives on the application
  object, so closing the project manager does not end its runs.  The manager is
  a view: a list of runs, and the detail of one run with Stop, Pause, Retry and
  Skip.  Leaving the detail does not stop the run.
- **Hidden browsers.**  Every manager run has its own hidden browser.  There is
  no limit on how many run at once.
- **Debugging stays in the editor.**  Runs started from the project manager
  ignore breakpoints and stepping.  The editor keeps its own single, visible
  run, separate from the manager's: it does not appear in the manager and does
  not count against the same-project rule.
- **Profiles are shared, with a warning.**  Two runs using the same named
  profile share its cookies and logins.  Starting the second shows a warning
  that names the other project, then runs, and the run's details record it.
  Incognito is not shared: each run gets its own throwaway session
  (`Incognito:<run id>`, with its own directory and WebKit session), so one run
  ending cannot wipe another's.  The editor and the command line keep the one
  shared Incognito session.
- **A failed run waits, but not for ever.**  A run that failed and is waiting
  for Retry or Skip keeps its browser, so it is listed as needing attention.
  The project setting `failure_wait` ("Wait for a decision", seconds) bounds
  that wait for runs started from the project manager; when it passes the run
  ends as failed and its browser is released, and the card counts the time
  down.  `0`, the default, waits until the user decides.  The editor always
  waits.
- **Closing.**
  - The editor refuses to close while a run is happening in it, and says to
    stop the run first.  Quitting instead offers "Stop and Quit", which stops
    that run along with any manager flows and closes once it has let go of
    its browser.  A run that has finished but is still on screen does not
    count as happening.
  - With no run in the editor it closes.  If the project manager is open, the
    manager stays; if not, the application goes to the background when
    "Keep Running in the Background" is on, and quits when it is off.
  - Closing a window that would end the application while manager flows are
    running asks first ("Stop and Close"), whichever window it is.  With the
    preference on, the flows carry on and nothing is asked.  Quitting
    (Ctrl+Q, the notice's Quit button) always asks, because it always stops
    them.  Cancelling leaves everything as it was.
  - While the application runs in the background its notice says how many
    flows are running and how many need attention, and is sent again when that
    changes.

### Consequences

- The manager no longer blocks switching projects while a run is active.
- Moving run state into `RunSession` removes about a dozen fields from the
  manager window and lets the same object serve a run list, the detail view, a
  notification and, later, triggers.
- The editor's runner is untouched; unifying it with `RunSession` is possible
  later and is not needed for this step.
- `execute_actions` used one module-wide depth counter to decide whether a
  call was the outermost run.  Two concurrent runs shared it, so the second
  one believed it was nested, stopped recording recovery points, and its
  failures ended the run instead of waiting for Retry or Skip.  The depth is
  now per thread.
- Runs share the GTK main thread for browser calls.  A page that blocks it
  slows every run, and there is no limit to prevent that.

### Stages

1. Done: `RunSession` and `RunRegistry`.
2. Done: each project card shows its own run; the manager has no run bar and
   no block on starting or switching; the same-project rule.
3. Done: the shared-profile warning, per-run Incognito, `failure_wait`.
4. Done: the close rules for the manager, the editor and quitting, and the
   background notice that counts flows.

---

## ADR 0011: Flows announce themselves when nobody is looking

Status: accepted

### Context

With runs owned by the application (ADR 0010), a flow can start, finish, fail
or stop while the project manager is closed, hidden behind another window, or
running in the background with no window at all.  A trigger will later start
flows when the user is doing something else entirely.  The project manager's
cards already show every run, but only while it is in front.

### Decision

- **Only when nobody is looking.**  A notice is sent when no application
  window is visible and focused.  While a window is in front the cards are
  enough, so nothing is sent; a notice that is already showing is withdrawn
  when a window comes forward.
- **The moments worth a notice.**  A flow that starts on its own (with a
  trigger; a run started by hand is not news), finishes, fails, is stopped, or
  is waiting for the user.  Ordinary progress is not.  The editor's own run is
  announced the same way; a run an assistant starts to test an edit is a
  probe and stays quiet.
- **One slot per project.**  A project's notice replaces its last one, so a
  finished notice is not left behind when the project runs again, and
  dismissing the result withdraws it.  The editor uses one slot per run and
  clears the previous run's notice when a new one starts.
- **The notice can act.**  A failed run offers Retry and Skip, a run waiting
  for an answer or started on its own offers Stop, and every notice opens the
  application.  They are application actions (`app.run-retry`, `app.run-skip`,
  `app.run-stop`, `app.show`), so they work with no window.
- **Nothing private leaves the application.**  The body is one short line.
  Failure messages are redacted before they are sent, because a message can
  quote a secret value.
- **The policy is testable without GTK.**  `isoxya/runs/notices.py` decides
  what a milestone is and what it says; `isoxya/ui/run_notifier.py` decides
  whether anyone is looking and sends it; `isoxya/ui/shell/run_notice.py`
  does the same for the editor's run.

### Consequences

- Quitting stops every run on purpose, so the registry is `quiet` while it
  does: a quit does not fire one notice per run.
- The notice's buttons act on the registry by project path, so they keep
  working after the window that started the run is gone.
- A run that fails with no window and no `failure_wait` limit still waits for
  ever; the notice asks for attention but nothing ends it.  That is the same
  rule as ADR 0010: the limit is the project's choice.

---

## ADR 0012: Graph scene index

- Status: accepted
- Date: 2026-11-29

### Context

The graph painter used to walk every card and wire for every cached tile.  At
5,000 actions that made zoom and selection expensive, and variable cards and
hidden-value tokens would add more per-tile work.

### Decision

`isoxya.graph.scene.build_scene()` builds a GTK-free `Scene` containing the
graph, level, layout, variable cards, hidden tokens and a uniform-grid
`GraphIndex`.  A view applies the whole scene only after every step succeeds.
Painter/prefetch queries use `GraphIndex.in_box()`; the index includes cards,
projected data edges and hidden tokens.

### Consequences

- A failed layout keeps the previous consistent scene and reports once.
- Per-tile cost is proportional to visible content.
- The index is rebuilt with the scene, not per paint.
- Selection changes use `invalidate_selection()` and do not drop cached tiles.

---

## ADR 0013: Graph variables and view state

- Status: accepted
- Date: 2026-11-29

### Context

Variables were only the initial-value dictionary, and graph view state lived in
action dictionaries.  Hidden values created by direct action-to-action wires
had no identity, and variable cards were a single immovable block.

### Decision

- One `view_state` section stores action positions, collapse state, variable
  cards, port bindings and per-level viewports.  Transient
  `graph_pos`/`collapsed` keys on actions are collected into it; only the new
  section is written.
- A GTK-free variable registry (`isoxya.variables.registry`) is the source
  of truth for variable identity, scope, hidden/generated flags and type.
- An action output has at most one destination.  Direct action-to-action wires
  create one hidden generated value with one producer and one reader.  Naming
  it rewrites references with the parser-aware rewriter, makes it visible, and
  creates a variable card.
- Variable cards are movable aliases.  Copy creates another instance of the
  same variable, never a data copy.  Arrange moves action cards only.

### Consequences

- Projects gain registry entries on load without changing their visible
  actions.
- Invalid cosmetic entries are dropped with one debug warning and never make a
  project unopenable.
- Hidden values stay out of project/subflow boundaries, AI tools and exports.
- Undo includes semantic variable changes and card instances/positions, but
  not expansion state.

---

## ADR 0014: Command-driven graph wiring

- Status: accepted
- Date: 2026-11-30

### Context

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

### Decision

#### One semantic truth

The project's actions and variables are the only semantic truth.  Cards,
ports, wires, transient-value circles and the variable registry are **derived** from
them.  View state holds cosmetics only.

#### All semantic graph edits use existing commands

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

#### Transient values are registry entries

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

#### Wire identity

A connection is `(action id, setting key, reference)`, never a pair of nodes.
Removing one clears the reference in that one setting, leaving every other
connection between the same two cards untouched.

#### Type safety

The source kind comes from the port analysis; the destination constraint from
the setting's `accepts` and `ParamType`.  `ANY` is a wildcard and an empty
`accepts` accepts anything; known mismatches are refused.  The same predicate
decides which drop targets light up.

#### Cosmetics are not commands

Action positions, variable-card instances with permanent IDs, port bindings and
viewports live in view state.  Moving, copying and arranging cards write view
state directly: no command, no `push_undo_state`, no command history.  Card IDs
survive every rebuild; primary cards are `v:<name>`, copies get generated IDs,
and both point at the registry variable.

Token positions are derived from the current edge anchors on demand, never
cached separately.  A drag paints with a transient overlay and writes view
state once on drop.

### Consequences

- Undo, history and AI parity cover graph edits automatically.
- The graph cannot display a wire the project does not imply.
- Orphaned generated values cannot survive a save/load cycle.
- Cosmetic moves are deliberately not undoable.
- Loading moves action positions into view state and rebuilds the
  derived registry; `validate_bindings` becomes the invariant check.

### Implementation status

- Variable wiring, generated values, card cosmetics and wire hit-testing
  follow this decision: `isoxya/graph/commands.py` turns gestures into
  `actions/edit` commands, `isoxya/graph/binding.py` holds the pure rules,
  and `isoxya/variables/library.py` reconciles declared and transient
  entries at load, save and edit boundaries.
- Flow reordering, deleting an If/Catch chain and adding branch actions still
  use the chain-aware helpers in `isoxya/graph/edit.py`.  The command set
  does not yet express those compound edits; they are the remaining gap.

## ADR 0015: Linux CEF compatibility mode

> **Superseded.** This records the removed Linux Compatibility Mode setting.
> ADR 0016 describes the current backend selection.

- Status: superseded by ADR 0016
- Date: 2026-12-07

### Context

Windows uses CEF off-screen rendering for the embedded browser.  Linux used
WebKitGTK only, so the two platforms exercised different browser engines,
automation paths and rendering bugs.  Some sites and workflows behave
differently in WebKitGTK, and users need a way to run the same CEF engine on
Linux without making CEF the default and without turning the setting into a
general backend picker.

CEF is also required to run inside the Flatpak sandbox.  Chromium's zygote and
sandbox cannot start reliably there, and CEF's Linux runtime is large enough
that it must be staged and stripped deliberately.

### Decision

Linux keeps WebKitGTK as its default browser backend.  A boolean application
setting named **Compatibility Mode** selects the CEF off-screen backend
instead.  It is off by default and is shown only on Linux; Windows always uses
CEF and hides the row.

The preference is a UI preference (`compatibility_mode`), validated and saved
with the other browser-profile settings.  `isoxya/browser/backends.py`
caches the selected backend process-wide, and `ApplicationState` refreshes the
cache on load, reset and save.  Changing the preference rebuilds open browser
tabs through the existing verified profile-rebuild path.

Linux CEF uses the same `cef2gtk` C ABI and Python binding as Windows.  The
native host adds `--disable-gpu` and `--no-zygote` on Linux and runs with
CEF's sandbox disabled.  This is a deliberate compatibility choice for
Flatpak and similar sandboxes, not a security improvement.  CEF 134 is pinned
on both platforms; the runtime is fetched from the official CEF builds,
verified, and stripped when packaged.

### Consequences

- Linux users can choose the CEF engine without losing the lighter WebKitGTK
  default.
- The setting is not a general backend selector, so there is no combinatorial
  backend matrix in the UI or tests.
- A missing CEF runtime is reported as unavailable rather than silently
  falling back to WebKitGTK.
- Packaged Linux builds are larger because they carry the CEF runtime.
- CEF on Linux runs without the Chromium sandbox or zygote.  This is required
  for Flatpak and similar sandboxes.
- Browser behavior still has to be tested on each platform; Wine covers the
  GTK core, build tooling and mocked tests only.

### Implementation status

- `isoxya/settings/defaults.py` and `isoxya/ui/settings_preferences.py`
  own the default and validation.
- `isoxya/platform/capabilities.py` selects WebKitGTK or CEF on Linux and
  reports CEF availability.
- `isoxya/browser/backends.py` caches the selection and resolves the
  `cef2gtk` runtime.
- `isoxya/ui/settings/forms/browser_profile/layout.py` shows the Linux-only
  switch; `isoxya/ui/shell/session.py` rebuilds tabs after a change.
- The Flatpak manifest builds `cef2gtk` against CEF 134, installs the Python
  binding into the app's site-packages, and stages the stripped CEF runtime
  under the binding's `runtime/` directory.  AppImage builds reuse that tree.

## ADR 0016: Drop the Linux CEF option

- Status: accepted
- Date: 2026-12-07
- Supersedes: ADR 0015

### Context

ADR 0015 added a Linux-only Compatibility Mode that selected the CEF
off-screen backend as an alternative to WebKitGTK.  In practice the extra
engine increased the Linux package size, added a second browser automation
path to test, and required X11/XWayland access inside the Flatpak.  The
`cef2gtk` library itself remains useful on Linux for other applications.

### Decision

Isoxya on Linux uses WebKitGTK 6.0 only.  The Compatibility Mode preference,
the process-wide backend cache, the Linux CEF capability checks, the settings
row, and the tab rebuild on backend change are removed.  The Flatpak no longer
builds `cef2gtk` or stages a Linux CEF runtime, and the AppImage no longer
carries one.

Windows keeps CEF off-screen rendering through the same `cef2gtk` binding and
CEF 134 runtime.  The `cef2gtk` project keeps building and documenting its
Linux support independently of Isoxya.

### Consequences

- Linux artifacts are smaller and no longer need the CEF runtime or an
  additional X11 permission.
- Linux has one browser backend and one automation path; Windows keeps CEF.
- Users who want CEF on Linux can use the `cef2gtk` library in their own
  applications, but Isoxya does not expose that choice.
- Browser behavior still has to be tested on each platform; Wine covers the
  GTK core, build tooling and mocked tests only.

### Implementation status

- `isoxya/browser/backends.py` selects WebKitGTK on Linux and CEF on
  Windows.
- `isoxya/platform/capabilities.py` reports CEF availability only on
  Windows.
- The `compatibility_mode` UI preference and its settings row are removed.
- The Flatpak manifest contains only the Python modules and the Isoxya
  module; it no longer downloads CEF or `cef2gtk`.

## ADR 0017: Adopt the Isoxya identity

- Status: accepted
- Date: 2026-12-08

### Context

The pre-release project name no longer matched the project and created
avoidable collisions in package registries, search results, and repository
ownership.  The project moved to the `Isoxya/desktop` GitHub repository, and
the desktop application needed a single new identity across Linux, Windows,
packaging, documentation, settings, and the embedded CEF binding.

### Decision

The product, Python package, executable, Flatpak app ID, Windows installer,
and documentation use **Isoxya**.  The Flatpak app ID is
`io.github.isoxya.Isoxya`, the Python package is `isoxya`, and the project file
extension is `.isy`.

The project archive format identifier is `isoxya-project`; the project schema
and archive versions are both 1.  There is no migration or compatibility path
for files written before this identity: earlier builds were never released, so
no project, settings, profile, or keyring data is carried forward.

Settings, profiles, caches, and the desktop keyring use the Isoxya names.  The
Windows CEF build fetches `cef2gtk` from
`https://github.com/Isoxya/cef2gtk` at the same pinned commit, and the local
cef2gtk checkout uses that repository as `origin`.

### Consequences

- The application starts with fresh settings, profiles, and project data.
- Files from earlier pre-release builds are not read.
- Release artifacts, file associations, single-instance names, and the tray
  identity all use Isoxya.
- The CEF dependency is owned under the Isoxya organization while its code
  and pinned revision remain unchanged.

### Implementation status

- `isoxya/` replaces the old Python package, and all imports, tests, build
  files, desktop assets, icons, and Windows packaging use the new name.
- `io.github.isoxya.Isoxya.yml` is the Flatpak manifest.
- `isoxya/projects/core/archive.py` writes and reads only `isoxya-project`.
- `isoxya/projects/core/schema.py` reads and writes only schema version 1.
- `tools/build-windows.ps1` downloads the pinned cef2gtk archive from the new
  repository; the archive hash is unchanged.

## ADR 0018: Generate MCP integrations as extensions

- Status: accepted
- Date: 2026-12-08

### Context

MCP servers expose tools that would be useful as ordinary Isoxya actions, but
putting MCP discovery, transport, credentials, and agent meta-tools into the
core application would add a second integration model and permanent runtime
state.  The extension format already supports custom actions backed by normal
subflows.

### Decision

MCP support lives in a standalone generator outside the Isoxya tree.  The
generator reads MCP server metadata and writes an ordinary `.isy` extension
with one action per MCP tool, plus a launch/health-check action.  Generated
tool actions run a fresh server process per call through a generated
`Run_Python_Code` action that performs initialize, the initialized
notification, and `tools/call` in one block.

The generated extension embeds no secrets.  Environment and header values
become action inputs.  When the generated code runs inside Flatpak and
`/.flatpak-info` exists, commands are prefixed with `flatpak-spawn --host`.
The generator requires zero core Isoxya changes.

### Consequences

- MCP tools appear in the same action catalog as built-in and extension
  actions.
- Each call pays the server startup cost and keeps no persistent session; v1
  does not integrate with agent mode or maintain stateful MCP connections.
- Credentials stay in action inputs or the user's environment rather than in
  the generated extension.
- The core application keeps its existing execution model and has no MCP
  dependency.

### Implementation status

- The generator is a separate project and is not part of this repository.
- Its output is validated by installing the generated extension and running
  the generated actions in Isoxya.
