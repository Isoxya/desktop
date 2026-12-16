# Architecture decisions

These records capture the decisions behind Isoxya's execution model,
project format, browser integration and graph editor.

## ADR 0001: Safe expression language

Status: accepted

### Context

Conditions and math need a predictable, portable grammar. Using `eval` would
let project files execute arbitrary Python and would not be portable or
testable.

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

Block results must carry more than a boolean: `Continue` and `Stop` need to
reach the right level without nested blocks guessing whether a result was
local.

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

- Runaway scripts cannot freeze Isoxya.
- Subprocess mode is slower and cannot use live browser objects directly.
- Projects keep the same visible actions when Python isolation is enabled.

---

## ADR 0008: File values and flat project archives

Status: accepted

### Context

Files and folders must behave as values, not mutable filesystem paths. A
separate folder type and asset-token rewrites would duplicate large project
data and make open/save expensive.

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

Status: accepted

### Context

Shared reusable behavior is published as an extension, while a subflow that
belongs to one project travels inside that project. An application-level
library would leave the project without its own steps and make editing a
helper change every project that called it.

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
  down.  `0`, the default, waits until the user decides.  This setting applies
  only to the Ask behavior; the editor always waits.
- **Retry has a budget.**  When the project chooses `retry`, the whole run
  restarts from its first action automatically until either
  `failure_max_retries` (default `1`, `0` means unlimited) or the optional
  `failure_retry_window` (seconds from the first failure, `0` means no limit)
  is exhausted.  With both at `0` the run restarts until the user stops it.
  Exhaustion ends the run rather than leaving it paused.  The editor and
  headless runs share the same `RetryBudget`; the manual Retry button offered
  by `ask` keeps its action-level recovery, and action-level retry settings
  remain separate.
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

- The manager allows switching projects while a run is active.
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
  what a milestone is and what it says; `isoxya/ui/run/notifier.py` decides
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

The graph painter must serve zoom and selection at 5,000 actions without
walking every card and wire for every cached tile. Variable cards and
transient-value tokens would add more per-tile work.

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

## ADR 0016: Browser backends by platform

- Status: accepted
- Date: 2026-12-07

### Context

Linux and Windows need one predictable automation path each. Two engine
choices on one platform would double the behavior to test and enlarge Linux
packages with a second runtime.

### Decision

Isoxya on Linux uses WebKitGTK 6.0. Windows uses CEF off-screen rendering
through the `cef2gtk` binding and CEF 134 runtime. The `cef2gtk` project keeps
building and documenting its Linux support independently of Isoxya.

### Consequences

- Linux has one browser backend and one automation path; Windows keeps CEF.
- Linux artifacts do not carry a CEF runtime or need X11/XWayland access.
- Browser behavior still has to be tested on each platform; Wine covers the
  GTK core, build tooling and mocked tests only.

### Implementation status

- `isoxya/browser/backends.py` selects WebKitGTK on Linux and CEF on Windows.
- `isoxya/platform/capabilities.py` reports CEF availability only on Windows.
- The Flatpak manifest contains only the Python modules and the Isoxya module.

## ADR 0017: Adopt the Isoxya identity

- Status: accepted
- Date: 2026-12-08

### Context

The desktop application uses one identity across Linux, Windows, packaging,
documentation, settings, and the embedded CEF binding.

### Decision

The product, Python package, executable, Flatpak app ID, Windows installer,
and documentation use **Isoxya**.  The Flatpak app ID is
`io.github.isoxya.Isoxya`, the Python package is `isoxya`, and the project file
extension is `.isy`.

The project archive format identifier is `isoxya-project`; the project schema
and archive versions are both 1.

Settings, profiles, caches, and the desktop keyring use the Isoxya names.  The
Windows CEF build fetches `cef2gtk` from
`https://github.com/Isoxya/cef2gtk` at the same pinned commit, and the local
cef2gtk checkout uses that repository as `origin`.

### Consequences

- Release artifacts, file associations, single-instance names, and the tray
  identity all use Isoxya.
- The CEF dependency is owned under the Isoxya organization while its code
  and pinned revision remain unchanged.

### Implementation status

- The Python package, imports, tests, build files, desktop assets, icons,
  and Windows packaging use the `isoxya` name.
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

---

## ADR 0019: Runs choose end or restart after success

- Date: 2026-12-10
- Status: implemented

### Context

The editor used to keep a successful run open with a Play Again button.  Some
projects are meant to run repeatedly, while others should return to editing as
soon as they finish.  Projects that run unattended also need an opt-in way to
attract attention at the end, without changing the default notice rules.

### Decision

- `on_run_end_success` is a project setting.  `end` leaves run mode, closes the
  run browser, and returns to editing.  `restart` starts the same run again.
- `restart` uses a budget separate from the failure retry budget.
  `success_max_restarts` (default `1`, `0` unlimited) and
  `success_restart_window` (seconds from the first restart, `0` no limit)
  bound the loop.  A new user-started run resets the budget; automatic restarts
  keep it.
- The success setting applies to the editor's visible run.  Manager and
  headless runs continue to end and archive after success through
  `RunRegistry`.  AI test/probe runs keep their forced return to editing.
- `notify_on_success` and `notify_on_failure` are per-project switches, both
  off by default.  When enabled they force a desktop notice even while an
  application window is in front and play the system beep.  Existing notices
  based on window visibility remain unchanged when they are off.
- A failure that automatically ends the run still counts as a failure for the
  notice, even though the internal stop event is what leaves run mode.

### Consequences

- Projects that prefer the previous stay-open behaviour can opt into restart.
- A restart repeats the whole workflow; the Configure view warns that actions
  must be safe to run more than once.
- Alerts are explicit per project, so an unrelated project cannot start making
  noise.

---

## ADR 0020: Automatic runs belong to the application

- Date: 2026-12-11
- Status: implemented

### Context

Projects need to start without the editor being open: on a schedule, after a
file changes, when Isoxya starts, or when another local program calls a
webhook.  Putting those timers in the project manager would stop them as soon
as its window closed, and putting last-fire state in the project file would
make runtime state travel with an exported project.  Trigger definitions still
need to travel with the project, because they describe how the project is
meant to run.

### Decision

- Trigger definitions live in the project's `webdriver_config["triggers"]`.
  They are normalized by `isoxya/settings/triggers.py` and changed through
  `settings\set\triggers=<json>`, so the Configure editor and the command
  engine share one write path.
- The application owns one `TriggerService`, started from `main.py`, not from
  the manager window.  It uses the application's `RunRegistry`, a GLib
  scheduler, Gio file monitors, and the same project-library directory watcher
  used elsewhere.
- Automatic runs are gated by `run_in_background`.  Turning the preference off
  cancels timers, file monitors, and the webhook listener immediately; the
  Configure page explains that triggers will not fire after Isoxya is closed.
- Per-project enablement is a per-machine setting in `app_settings.json` under
  `project_automation.disabled_projects`, not a project setting.  A project
  with no entry is enabled.  The project manager's switch writes the setting
  and asks the trigger service to refresh; manual runs ignore it.  Renaming a
  project migrates its entry, and deleting or removing it forgets the entry.
- `interval` and `daily` use the saved last-fire time in the application state
  file `triggers.json`, not the project.  `app_start` fires once per
  application session.  `file_change` treats a missing path as inactive and
  reports it once.  Starting a project that is already running is ignored
  because the registry already guarantees one run per project.
- Webhooks are inbound `POST /hooks/<secret>` requests handled by a small
  loopback HTTP listener.  The listener binds to `127.0.0.1`, uses an
  application-wide port preference, returns `202 Accepted` before the run is
  dispatched, and exposes the request as `webhook_body`, `webhook_json`,
  `webhook_headers`, and `webhook_received_at` run variables.  Remote callers
  must use a tunnel or reverse proxy; Isoxya does not expose the listener on a
  network interface.
- Automatic runs read the saved project file.  Unsaved editor changes are not
  part of a trigger run, and the Configure editor says so.

### Consequences

- Closing the last window only keeps triggers alive when background mode is
  on.  With background mode off, closing Isoxya stops automatic runs.
- A project's last-fire time is per installation, so copying or importing a
  project does not copy its schedule history or its automatic-run switch.
- A busy or unavailable webhook port is reported without preventing other
  triggers from arming.
- The listener has no remote authentication layer beyond the per-trigger
  secret; putting it on a network requires a reverse proxy that adds one.

### Implementation status

- `isoxya/runs/triggers.py` contains the headless service.
- `isoxya/settings/project_automation.py` stores per-machine enablement.
- `isoxya/runs/trigger_state.py` persists last-fire times in `triggers.json`.
- `isoxya/runs/webhooks.py` contains the loopback listener.
- `isoxya/ui/run/trigger_watchers.py` adapts Gio file monitors.
- `isoxya/ui/settings/forms/browser_profile/triggers.py` is the trigger
  editor; Configure embeds it in its Automatic Runs group.
- `isoxya/main.py` starts, refreshes, and stops the service with the
  application.

---

## ADR 0021: The extension store is the official repository

- Date: 2026-12-11
- Status: implemented

### Context

Extensions add actions that run inside projects.  A store that allowed an
arbitrary catalog URL would let a setting point the application at another
catalog, while a catalog that supplied arbitrary download URLs would let that
catalog choose the host of every file.  Both make the trust boundary harder to
explain, and the project already publishes a community extension repository.

### Decision

- The app reads the catalog from the fixed official location
  `https://raw.githubusercontent.com/Isoxya/extensions/main/index.json`.  There
  is no catalog URL preference.
- The catalog uses schema 1 and names files relative to the official repository,
  such as `extensions/<id>/<id>-<version>.isy`.  The client derives the raw
  download URL itself and rejects paths outside `extensions/`.
- Every catalog entry must provide a SHA-256 digest and a positive size.  A
  download must match both before the existing `parse_extension()` gate sees it.
- Catalog and extension URLs must use HTTPS.  Local `file://` catalogs and
  loopback HTTP test servers are the only exceptions, which keeps tests
  offline and deterministic.
- The last validated catalog is cached in the application cache directory and
  is shown as an offline fallback after a network failure.  A malformed or
  oversized fresh catalog is an error, not a reason to use stale data.
- The store is a Browse view inside the existing Extensions destination.  The
  Installed view keeps the local “Add Extension…” action and the per-extension
  on/off switch.

### Consequences

- Isoxya cannot be pointed at a third-party store through settings.
- If the official repository moves, the application must be updated rather than
  reconfigured by the user.
- Installing from the store uses the same validated installer and rollback path
  as a local `.isy` file; the store adds transport and catalog checks, not a
  second installation mechanism.
- Catalog metadata cannot mark an extension as dangerous because the official
  schema has no such flag.  The client inspects the parsed extension after
  download and asks for confirmation when one of its actions runs code.

### Implementation status

- `isoxya/extensions/catalog.py` parses, caches, checks, and downloads entries.
- `isoxya/ui/settings/pages/extension_store.py` is the Browse view.
- `isoxya/ui/settings/pages/extensions.py` contains the Installed/Browse
  switcher and keeps the local install controls.
- `isoxya/ui/settings/window.py` shows the switcher in the Settings header bar.
