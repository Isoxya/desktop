# WebStudio automation hardening plan

Status: in progress  
Progress: Phases 0, 1, and 2 are implemented and tested. Phase 3A
(structured errors, Catch filters, `Rethrow`, and guaranteed `Finally`),
Phase 3B (per-action retries with backoff, run deadlines, and in-run
Retry/Skip recovery), and Phase 3C (durable run journals, opt-in resume,
project-hash checks, and HTTP idempotency keys) are implemented. Phase 6
(structured run events, breakpoints and step controls, bounded run reports,
the report dialog, and opt-in failure screenshots/DOM snapshots) is also
implemented. Phase 7 (secret variables and stores, centralized redaction for
projects/history/AI/reports, argv-by-default shell execution, and isolated
Python with an explicit Trusted Mode) is also implemented; the optional Python
network policy and CLI-output redaction wait for the Phase 8 CLI. The CLI
`--resume` flag waits for the Phase 8 headless CLI. Phase 4 (virtual file
runtime, disk bridges, JSON/CSV/string/list/dictionary/date actions, HTTP v2,
and SQLite) is implemented. Phases 5, 8, and 9 remain open. The subflow design
was revised after Phase 2:
subflows are now normal project files imported into an app-level library, and
new project files are zip archives that also carry file/folder variable assets.
The older embedded-subflow and `.wssubflow` plan text below is retained as
history.  
Goal: remove the architectural roadblocks that stop WebStudio from handling
large, long-running, multi-site automations, without turning the visual editor
into a thin wrapper around Python.

This plan covers the issues found in the current action language, runtime,
data layer, browser layer, security model, debugging tools, and delivery path.
It is deliberately phased so every phase can ship with the app still working
and old projects still loading.

---

## 1. Principles

1. **Backward compatibility is mandatory.** Existing project files, action
   names, aliases, and saved settings must keep working. New syntax is added
   beside old syntax, then old syntax is migrated on load.
2. **The runtime stays headless.** No `gi.repository` imports in actions,
   expressions, execution, project, secrets, or CLI code. GTK stays in UI and
   the built-in WebKit browser.
3. **One action per module, except the block/control-flow home.** New leaf
   actions get their own module. New blocks go into `core_actions.py` while it
   stays under the 1000-line cap; if it grows past that, split blocks into
   `actions/flow/` and update the registry manifest.
4. **Every action has a complete contract.** Catalog summary, run function,
   validation, defaults, dialog hints, command-engine definition, palette
   entry, and tests.
5. **No `eval`/`exec` for the expression language.** Parse and evaluate a small
   grammar ourselves so expressions are safe, testable, and portable.
6. **Durable execution is opt-in.** Resume after a crash cannot magically undo
   external side effects. It must warn, use idempotency keys where possible,
   and be explicitly enabled by the user.
7. **Python is an escape hatch, not the foundation.** New first-class actions
   should cover the common cases so complex workflows do not drift into
   unreviewable inline code.

---

## 2. Scope

### In scope

- Expression language: boolean logic, comparisons, string/list operations,
  arithmetic, parentheses.
- Control flow: `Else If`, `Continue`, `For Each`, value assertions, optional
  switch-style branching.
- Reusable subflows, project inputs/outputs, local scopes, return values.
- Structured errors, retries, guaranteed cleanup, run timeouts, loop limits.
- Durable run journal and resume.
- JSON/CSV/string/list/dictionary/file actions.
- A stronger `API_Call` with status, headers, cookies, timeout, retry, auth,
  and multipart support.
- Browser hardening: JS results into variables, async JS, shadow DOM locators,
  network-idle/custom waits, built-in file uploads, download handling,
  selector testing.
- Debugging: structured run events, breakpoints, step controls, run reports,
  failure screenshots/DOM snapshots, log redaction.
- Secrets: secret variables, OS keyring storage, redaction.
- Shell and Python hardening: timeouts, isolation, captured stderr/exit code.
- Headless CLI, dry-run, resume, JSON reports, scheduler guidance.
- Bounded undo, template/subflow import/export, schema migrations.
- Tests, documentation, and migration tooling.

### Out of scope for this plan

- CAPTCHA solving or anti-bot evasion.
- A built-in distributed scheduler. Use the CLI with cron/systemd/Kubernetes.
- A full Git UI or real-time collaboration. Keep project JSON diff-friendly.
- Native mobile automation.
- A guarantee that arbitrary trusted Python is sandboxed. Isolated mode is the
  default; trusted mode remains an explicit opt-in.
- Native PostgreSQL/MySQL drivers in the first pass. SQLite is in core; other
  databases can be added as connectors later.

---

## 3. Decisions to confirm before implementation

Recommended defaults are listed first.

| Decision | Recommendation | Why |
| --- | --- | --- |
| Backward compatibility | Keep old syntax and migrate on load | Users already have projects |
| Subflow scope | Isolated locals + explicit inputs/outputs | Reuse without hidden global mutation |
| Stop + `Finally` | Run `Finally` on error/break/continue/return; on Stop run it with a bounded cleanup budget | Cleanup should not silently disappear |
| Python default | Subprocess isolation; trusted in-process mode opt-in | Prevent hangs/crashes and accidental app-state mutation |
| Secret storage | libsecret/OS keyring primary; environment variables for CLI; fake store for tests | No plaintext secrets in project JSON |
| Parallel execution | Sequential first; add parallel headless branches later | Browser and UI thread safety is a separate project |
| External databases | SQLite in core; connectors later | Keeps dependencies and Flatpak simple |
| Collaboration | Git-friendly JSON, no built-in merge UI | Avoid a second version-control system |

---

## 4. Roadmap at a glance

| Phase | Outcome | Rough effort |
| --- | --- | --- |
| 0 | Baseline, ADRs, legacy fixtures, schema version | 2–3 days |
| 1 | Expression engine and richer control flow | 8–10 days |
| 2 | Subflows, parameters, local scopes, returns | 8–10 days |
| 3 | Structured errors, retries, cleanup, durable runs | 10–15 days |
| 4 | Data, file, and HTTP actions | 8–10 days |
| 5 | Browser hardening | 12–15 days |
| 6 | Debugger, run reports, observability | 8–10 days |
| 7 | Secrets, shell hardening, Python isolation | 8–10 days |
| 8 | Scale, templates, headless CLI, bounded undo | 8–10 days |
| 9 | Migration, docs, full verification, release | 5 days |

Estimates assume one senior engineer and no major platform surprises. Add
30–50% contingency. Phases 4, 5, and 7 can run in parallel with the critical
path. A two- or three-person team can compress the calendar substantially.

Critical path:

```text
0 -> 1 -> 2 -> 3 -> 6 -> 8 -> 9
              \-> 4
              \-> 5
              \-> 7
```

---

## 5. Phase 0 — Baseline and contracts

### Outcome

A stable baseline and written decisions so later phases do not break existing
projects or accidentally violate the module boundaries.

### Work

- Add ADRs under `docs/adr/`:
  - expression grammar and coercion rules;
  - execution result/control-flow model;
  - subflow scope and parameter model;
  - error/retry/journal model;
  - secret storage;
  - Python isolation.
- Add `tests/fixtures/legacy/` projects covering:
  - old single-comparison conditions;
  - old `Math_Operation` expressions;
  - `Try/Catch/Finally`;
  - list/dictionary legacy actions;
  - `Run_Python_Code` with `variables` and `driver`;
  - variable references, including renamed/missing references.
- Add golden tests that assert current behavior before changing it.
- Add a project schema version and a migration entry point.
- Add a “complex reference workflow” fixture used as the end-to-end target:
  login, pagination, JSON/CSV parsing, subflow call, retry, failure recovery,
  secret use, resume, headless run.
- Confirm the current test command and CI shape:
  `python3 -m unittest discover -s tests -t .`.

### Acceptance

- All existing tests pass.
- Legacy fixtures load and run.
- ADRs are reviewed.
- No source file grows past 1000 lines.

---

## 6. Phase 1 — Expression engine and control flow

### Outcome

Users can express real conditions and arithmetic without nesting `If` blocks or
dropping into Python.

### New runtime package

```text
webstudio/actions/runtime/expressions/
    __init__.py
    lexer.py
    parser.py
    nodes.py
    evaluator.py
    functions.py
    errors.py
```

### Grammar

Start with a small, documented grammar:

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

Initial functions: `len`, `lower`, `upper`, `trim`, `int`, `float`, `str`,
`bool`, `contains`, `startsWith`, `endsWith`, `matches`, `json`, `now`.
Keep the list intentionally small and documented.

### Work

- Implement tokenizer, parser, AST nodes, evaluator, and typed errors.
- Reuse `variables.references` for `@path` parsing so list/dictionary indexing
  and folder paths behave exactly as they do today.
- Keep `evaluate_condition()` and `run_math()` as compatibility wrappers over
  the new engine.
- Add `Evaluate_Expression` leaf action under `actions/logic/`.
- Extend `Math_Operation` to support `/`, `%`, parentheses, and unary signs.
- Add `Else_If` block to `core_actions.py` (or `actions/flow/` if the file
  exceeds the cap).
- Add `Continue` control flow. Introduce a `FlowResult`/`ControlFlow.CONTINUE`
  path in the interpreter and handle it in every loop.
- Add `Assert_Value` leaf action with expression and message.
- Add `For_Each` block:
  - source: list, dictionary keys/values, folder, or numeric range;
  - `item_var`, optional `index_var`/`key_var`;
  - iteration limit from application-wide execution settings.
- Add app-wide execution settings: `max_loop_iterations`, `run_timeout`.
- Update action dialogs: expression editor with live validation, operator
  hints, examples, and errors that point at the bad token.
- Update command engine definitions/checks/handlers and palette entries.
- Update AI action/tool descriptions so the agent prefers expressions over
  Python.

### Acceptance

- Old conditions and math still parse and behave identically.
- New tests cover precedence, short-circuiting, parentheses, coercion,
  missing variables, regex, list/dict access, and division by zero.
- `Else_If`, `Continue`, `For_Each`, and `Assert_Value` have interpreter tests.
- Infinite-loop guard works and is configurable.
- All new actions appear in the catalog, palette, command engine, and AI tools.

---

## 7. Phase 2 — Subflows, parameters, and scopes

### Outcome

A user can define a reusable block once, pass inputs, get outputs, and call it
from multiple places without copy-paste.

### Project model

Add to the project file:

```json
{
  "schema_version": 2,
  "inputs": [],
  "outputs": [],
  "subflows": [
    {
      "id": "s1",
      "name": "Log in",
      "params": [
        {"name": "url", "type": "text", "required": true, "default": ""}
      ],
      "outputs": ["user_id"],
      "body": []
    }
  ]
}
```

### Work

- Add `webstudio/project/subflows.py` for validation, defaults, and migration.
- Introduce `RuntimeScope` in `actions/runtime/scope.py`:
  - top-level run uses the global scope;
  - a subflow gets a local scope containing parameters;
  - reads fall through to parent scopes;
  - writes go to the local scope unless explicitly global;
  - outputs are returned explicitly.
- Add `Call_Subflow` leaf action under `actions/subflows/call.py`:
  - select subflow;
  - map arguments;
  - save return value;
  - validate required parameters and types before the run.
- Add `Return_Value` control-flow action.
- Add recursion depth limit and call-stack information to errors.
- Add project inputs/outputs for CLI and headless runs.
- Add UI:
  - subflow list/panel;
  - subflow editor reusing the action-list editor;
  - parameter/output editors;
  - call dialog with mapping and validation;
  - “extract selection to subflow” command.
- Add command-engine definitions/handlers for create/rename/delete/call.
- Add import/export of a subflow as a `.wssubflow` JSON file.
- Update AI tools/prompts to create and call subflows instead of duplicating
  actions.

### Acceptance

- Subflow calls work, return values work, and locals do not leak.
- Missing/extra/wrong-type arguments fail before execution with clear errors.
- Recursion is capped.
- Project round-trip and migration tests pass.
- Old projects load with empty `subflows`, `inputs`, and `outputs`.

---

## 8. Phase 3 — Structured errors, retries, cleanup, durable runs

### Outcome

Long-running workflows fail predictably, retry transient problems, always run
cleanup, and can resume after a crash.

### Error model

Add `webstudio/actions/runtime/execution/errors.py`:

```python
@dataclass
class ActionError(Exception):
    code: str              # http_status, element_timeout, assertion, ...
    message: str
    action_id: str
    action_name: str
    details: dict
    retryable: bool
    cause: BaseException | None
```

Keep the existing string `save_to` behavior for compatibility. Add optional
structured fields (`save_error`, `save_error_code`, `save_error_details`).

### Work

- Wrap every action exception at the interpreter boundary. Preserve the cause
  and action path.
- Add `Catch` filters by error code/pattern and a `Rethrow` action.
- Refactor block execution so `Finally` is guaranteed on:
  - normal completion;
  - error;
  - `Break`;
  - `Continue`;
  - `Return`;
  - Stop, with a bounded cleanup budget.
- Add generic per-action retry settings:
  - attempts, delay, exponential backoff, max delay;
  - retry-on error codes;
  - explicit opt-in for non-idempotent actions.
- Mark actions with an `idempotent` hint. Read-only actions can retry by
  default; POST/click/shell/Python actions require opt-in.
- Add `RunJournal` in `actions/runtime/execution/journal.py`:
  - run id, project hash, action path, completed action ids;
  - runtime variable snapshot;
  - status, error, timestamps;
  - atomic writes after each top-level action.
- Add resume:
  - UI prompt explaining side-effect risk;
  - CLI `--resume`;
  - hash check to refuse resuming a changed project;
  - `run_id` and `attempt` variables available to actions;
  - idempotency-key support in HTTP actions.
- Add run deadline, per-action deadline, loop iteration cap, and cancellation
  checks.
- Add tests using a fake clock and a failing action.

### Acceptance

- `Finally` runs on every unwind path, including Stop (bounded).
- Retry works with backoff and does not retry unsafe actions by default.
- A failed run writes a journal; resume continues at the right action.
- A changed project refuses resume with a clear message.
- Infinite loops and timed-out runs stop with structured errors.

### Phase 3C implementation notes

- Journals are opt-in application-wide through the `run_journal` Execution
  setting in Preferences (default off).
- Journals live in
  `~/.config/webstudio/journals/<sha256(abs project path)[:24]>.json` and are
  written atomically after every completed top-level action.
- Statuses are `running`, `failed`, `success`, and `stopped`. Success and stop
  remove the file; running and failed journals stay resumable.
- The journal is the only execution record. Its timeline shows a `Run started`
  status, the action rows, and a terminal `Run ended successfully`, `Run
  failed`, or `Run interrupted` status.
- The project hash is canonical JSON over actions, variables,
  execution-relevant config, inputs, outputs, and normalized subflows. Chat
  and `run_journal` itself do not invalidate a journal.
- Pressing Run with a resumable journal shows a side-effect warning. A changed
  project disables Resume and offers Start Over. A failed journal re-enters the
  existing failure-pending Retry/Skip/Stop state; a running journal continues
  from `next_index`.
- `API_Call` sends an `Idempotency-Key` for unsafe methods using `run_id` and
  the action id/index unless the user supplies a key or header.
- The CLI `--resume` flag remains part of the Phase 6 headless CLI.

---

## 9. Phase 4 — Data, file, and HTTP actions (implemented)

### Outcome

Common data work is visual and deterministic; Python is no longer required for
JSON, CSV, string cleanup, list processing, or ordinary REST calls.

### Virtual filesystem model

Runtime file operations never touch the user's disk or the project's loaded
files. They read and write `vfs:///` paths in a scratch directory owned by the
current run (`~/.config/webstudio/run_tmp/<run-id>`). The scratch tree is
removed when the next run starts, at the end of one-off calls, or after it
becomes stale (24 hours), so a crash cannot leave a permanent working tree.

Only two bridge actions may resolve a real path:

- `Save_to_Disk` copies a run file or folder to the user's computer. Paths are
  rooted at the home directory (`/` means the home folder). Missing folders are
  created. Existing files are never edited, overwritten or deleted; the action
  can error, rename, or skip when the target exists.
- `Load_from_Disk` explicitly imports a real file or folder into the run, or
  reads its text/base64 content into a variable.

Project assets (`~/.config/webstudio/project_assets/...`) are read-only inputs.
Runtime actions may copy from them but never edit or delete them; a write,
append, move or delete aimed at a real asset operates on a run copy. The legacy
`Open_File` name is a hidden compatibility action that reads a home file.
`Save_Variable` is retained as a hidden legacy action; new workflows use
`Save_as_JSON` / `Save_as_CSV`. Both write only inside the run.

Browser artifacts are redirected into the run: screenshots,
`Save_Element_to_Disk` downloads, and API downloads save virtual paths and are
copied out with `Save_to_Disk`.

### New actions (implemented)

- `Parse_JSON` (text, variable, or run/imported file; optional path)
- `Parse_CSV` (text, variable, or file; delimiter, header, encoding)
- `String_Operation` (trim, lower, upper, replace, split, join, substring,
  pad, URL/base64 encode/decode)
- `List_Operation` (length, append, insert, remove, sort, reverse, slice,
  unique, contains, index, sum)
- `Dictionary_Operation` (get, keys, values, merge, has key, length)
- `Date_Time` (now, format, parse, add, subtract, difference)
- `Save_as_JSON` / `Save_as_CSV`
- `Write_Text_File`, `Write_Binary_File`, `Append_Text_File`
- `Copy_File`, `Move_File`, `Delete_File`, `Create_Folder`
- `List_Folder` (pattern, recursive, optional count), `File_Info`
- `Path_Operation` (join, basename, dirname, extension, stem)
- `Load_from_Disk`, `Save_to_Disk`
- `SQLite_Query` and `SQLite_Execute` on a database in the run
- `API_Call` v2

`Folder_Count` is folded into `List_Folder` (its optional `count_to` variable).
`Parse_XML`, archive handling, and hash/UUID helpers are deferred.

### `API_Call` v2

The existing name and fields remain. New optional advanced fields:

- `timeout`
- `response_format` (auto, text, JSON, base64)
- `download_to` (raw response into the run)
- `auth_type`, `token`, `username`, `password` (none/bearer/basic)
- `follow_redirects`
- `files` (`field=@file_variable` multipart lines)
- `save_response_to`, `save_status_to`, `save_headers_to`,
  `save_cookies_to`
- `idempotency_key` and the generic retry settings

Return the body as before by default; optionally save a full response object
with status, headers, cookies, body, URL and elapsed time. Pagination stays
workflow-level: `List_Operation`/`For_Each` plus URL expressions are enough.

### Work completed

- `actions/runtime/vfs.py` owns the run sandbox, virtual path rules, home-rooted
  bridges, atomic writes, artifact redirection, and stale cleanup.
- Every writable file action uses the virtual filesystem; only the bridge
  actions (and the hidden `Open_File` compatibility action) resolve real paths.
- Legacy action names keep loading; the catalog exposes the new names.
- SQLite databases live in the run and are exported with `Save_to_Disk`.
- Tests cover path confinement, copy-in isolation, create-only export, JSON/CSV
  parsing, string/list/dictionary/date operations, SQLite, and existing action
  compatibility.

### Acceptance

- A workflow can read JSON/CSV, transform it, call a paginated API, and write a
  result without Python.
- `API_Call` exposes status/headers/cookies and handles retry/timeout.
- All new actions have catalog, dialog, command, palette, and AI tool entries.
- Runtime file operations cannot edit or delete files outside the run.
- Tests do not require network access.

---

## 10. Phase 5 — Browser hardening

### Outcome

The browser layer can handle modern web apps without immediately falling back
to Python.

### Work

- `Execute_JavaScript`:
  - add `save_to` and save JSON-serializable results;
  - add `Execute_Async_JavaScript` for external browsers;
  - clear errors for non-serializable results.
- Add `Wait_for_Network_Idle` and `Wait_for_Condition` (custom JS predicate,
  poll interval, timeout).
- Add shadow-DOM locator strategies:
  - `Shadow CSS`;
  - `Shadow Text`;
  - implement traversal through open shadow roots for built-in and external
    browsers.
- Built-in browser:
  - handle the WebKit file chooser so `Upload_File` works;
  - add a download manager with `Wait_for_Download`/`Save_Download`;
  - improve iframe handling and document cross-origin limits;
  - add network-idle detection based on WebKit load/resource events.
- Add a selector tester in the action dialog: run the selector against the live
  page and show match count, first match text, and visibility.
- Add named browser sessions:
  - `Open_Browser_Session`, `Switch_Browser_Session`, `Close_Browser_Session`;
  - one active driver at a time first;
  - true parallel sessions deferred to a later phase.
- Add browser profile/session tests with local HTML fixtures.
- Document CAPTCHA/2FA as manual; add a clear `User_Prompt`/pause pattern.

### Acceptance

- JS results can be saved and used in expressions.
- Shadow-DOM elements can be located by at least CSS and text.
- Built-in browser can upload a file and wait for a download.
- Selector tester reports useful results.
- Browser tests run headless where possible; GTK tests skip cleanly.

---

## 11. Phase 6 — Debugger, run reports, observability

### Outcome

A user can debug a 200-action workflow without reading a wall of logs.

### Work

- Add structured run events in `app/events.py` or a new `app/run_events.py`:
  - `RunStarted`, `ActionStarted`, `ActionFinished`, `ActionFailed`,
    `VariableChanged`, `RunPaused`, `RunFinished`.
- Include action id/path, attempt, duration, error code, and a redacted
  variable snapshot.
- Add breakpoints:
  - toggle on an action row;
  - pause before the action;
  - step over / step into subflow / step out / continue.
- Add a run report JSON:
  - summary, per-action timings, retries, errors;
  - failure screenshot and DOM snapshot when configured;
  - redacted variables.
- Add a run report dialog with “retry failed action”, “resume”, and “open
  project folder”.
- Persist a bounded run history (last N runs) in app data, not in the project.
- Add log redaction hooks (full implementation in Phase 7).
- Add tests for event order, durations, breakpoints, step behavior, and report
  serialization.

### Acceptance

- Breakpoints pause at the right action.
- Step into enters a subflow; step out returns.
- Run report opens and contains useful failure context.
- Logs and reports never include secret values.

### Phase 6 implementation notes

- Breakpoints live on action ids and are session state, not project data. They
  can be toggled from every action row, including while a run is paused or
  running, and the controller is updated live.
- Dotted paths (`2`, `2.0`, `2.0.1`) identify nested actions and subflow
  frames. Pausing is handled before the action runs, so Continue can execute
  the paused action and stop at the next one.
- The debug toolbar has Continue, Step Over, Step Into, and Step Out, with
  F5/F10/F11/Shift+F11 shortcuts while paused. The toolbar is hidden outside a
  paused run.
- Reports are JSON in `~/.config/webstudio/reports/`, capped at 20 files.
  Nested actions and repeated loop iterations each get their own record, with
  paths, durations, retries, and structured errors. Secret-looking variable and
  detail names are replaced by `***`.
- Failure snapshots are opt-in through the `failure_snapshots` Execution
  setting in Preferences. When enabled, a failed run writes
  `<run-id>.failure.png` and
  `<run-id>.failure.html` beside its report; pruning removes both with the
  report. The report dialog offers to open either artifact.
- The application-wide **Debug Options** preference (Configuration & Settings →
  Debugging) shows or hides all of this UI: action-row breakpoints, the paused
  step toolbar, and the run-report button. Turning it off also disables
  breakpoints for later runs and stops writing new run reports. It defaults to
  on and is stored in `ui_preferences`, not in project files.
- Browser, profile and default-selector choices are project-only. Preferences
  no longer exposes or stores them, and each new project starts with the
  built-in browser and its Default profile.
- Report, command-history, and AI transcript redaction is completed in
  Phase 7; CLI-output redaction remains part of Phase 8.

---

## 12. Phase 7 — Secrets, shell hardening, Python isolation

### Outcome

Credentials are not stored in project JSON or printed in logs, and the two
unsafe escape hatches are contained.

### Secrets

- Add `webstudio/secrets/`:
  - `store.py` protocol;
  - `libsecret.py` backend;
  - `env.py` backend for CLI/headless;
  - `memory.py` fake for tests;
  - `redaction.py`.
- Add a `Secret` variable kind/flag. Project JSON stores only a reference and
  metadata, never the value.
- Add secret pickers in action dialogs; values are masked.
- Add a central redaction filter for:
  - run reports;
  - command history;
  - AI chat/tool output;
  - CLI output.
- Add tests proving secrets never appear in serialized projects or logs.

### Shell action

- Replace `shell=True` as the default with an argv mode using `shlex.split`.
- Add explicit `shell` mode for users who need pipes/redirection.
- Add `cwd`, `env`, `stdin`, `timeout`, `save_stderr`, `save_exit_code`.
- Kill the process group on timeout/stop.
- Add tests for argv quoting, timeout, stderr, exit code, and injection
  resistance.

### Python action

- Default to a subprocess:
  - variables in/out as JSON;
  - timeout and memory limit;
  - no app/GTK objects;
  - optional network policy;
  - structured errors and stdout/stderr capture.
- Keep an explicit `trusted` mode for driver/app access, with a warning and a
  project-level opt-in.
- Migrate existing projects that use `driver` to trusted mode with a clear
  warning, or fail validation with instructions.
- Add tests for timeout, isolation, variable round-trip, and trusted-mode
  gating.

### Acceptance

- Secrets are absent from project files, logs, reports, and AI transcripts.
- Shell commands can run without a shell and report exit code/stderr.
- Python code cannot hang the worker indefinitely in isolated mode.
- Trusted mode is explicit and documented.

### Phase 7 implementation notes

- Secret variables store a `SecretRef` in project data and resolve to a
  masked `SecretStr` only for the duration of a run. The OS keyring is the
  primary backend; CLI/headless runs can read environment-backed secrets, and
  tests use an in-memory store.
- Secret values are encoded out of project archives, journals, reports,
  command history, AI prompts/transcripts, and tool arguments. Credential-like
  names are redacted even when the value was not registered as a secret.
- The shell action keeps its name and defaults to argv execution via
  `shlex.split`. `shell=True` remains available for pipes and redirection.
  `cwd`, `env`, `stdin`, `timeout`, `save_stderr`, and `save_exit_code` are
  supported, and timeout/Stop terminates the process group.
- `Run_Python_Code` defaults to an isolated subprocess with JSON variable
  round-tripping, a timeout, a memory limit, and captured stdout/stderr.
  `Trusted Mode` keeps the old in-process driver access and is an explicit
  warning-level opt-in. Old projects that referenced `driver` are migrated to
  trusted mode on load; old shell commands that need shell syntax are migrated
  to `shell=True`.
- A Python network policy is not implemented yet; isolated code can use the
  network through the Python standard library. CLI-output redaction waits for
  the Phase 8 CLI boundary.

---

## 13. Phase 8 — Scale, templates, headless CLI, bounded undo

### Outcome

Workflows can be reused, run outside the GUI, and edited without memory blowups.

### Work

- Bound undo:
  - cap the stack (e.g. 50 entries);
  - cap per-entry size;
  - skip/summarize snapshots above the cap with a warning;
  - long term, move to command-based inverse operations.
- Add subflow/template import/export and a small built-in template library.
- Add headless CLI:

```text
python -m webstudio.cli run project.webstudio \
  --input env=prod \
  --input tenant=acme \
  --report report.json \
  --resume
```

- CLI features:
  - `--dry-run` validates the tree and variables without executing;
  - `--json` machine-readable output;
  - exit codes: 0 success, 1 run failure, 2 validation error, 3 stopped;
  - `--set`/`--input` project inputs;
  - secret values from environment variables;
  - no GTK imports.
- Add a `HeadlessWindow` implementing the runtime’s window protocol
  (`check_pause_and_stop`, `ui_queue`, `active_driver`, `active_process`).
- Add scheduler documentation for cron/systemd/Kubernetes; no built-in
  scheduler.
- Add performance benchmarks:
  - 1,000-action project load/edit/save;
  - large variable snapshots;
  - run event throughput.
- Update AI tools/prompts to prefer expressions, subflows, and first-class
  actions; use Python only as a last resort.

### Acceptance

- CLI runs a project headlessly and returns correct exit codes.
- Dry-run catches invalid actions, missing variables, and bad expressions.
- Resume works from the CLI.
- Undo memory is bounded.
- Template export/import round-trips.
- Benchmarks are documented and within agreed budgets.

---

## 14. Phase 9 — Migration, documentation, release

### Outcome

Existing users upgrade without surprises, and the new capabilities are
discoverable.

### Work

- Add project migrations:
  - schema version 2;
  - empty subflows/inputs/outputs;
  - expression syntax upgrades;
  - secret variable conversion;
  - Python trusted-mode migration;
  - API_Call new optional fields.
- Add a migration dry-run command and a backup before migration.
- Write documentation:
  - expression language reference and examples;
  - subflows and scoping;
  - error codes and retry policy;
  - durable resume semantics and warnings;
  - secrets and redaction;
  - CLI and scheduler examples;
  - browser capability matrix (built-in vs external);
  - migration notes.
- Update in-app help/tooltips and AI prompts.
- Run full verification:
  - `python3 -m unittest discover -s tests -t .`;
  - `ruff check .`;
  - `python3 -m compileall -q webstudio tests`;
  - `git diff --check`;
  - GTK smoke tests;
  - Meson/Flatpak build.
- Produce release notes and a rollback plan.

### Acceptance

- Legacy fixtures migrate and run.
- Full test suite passes.
- GTK/Flatpak verification is green in an environment with working GTK.
- Documentation covers every new action and failure mode.

---

## 15. Test strategy

- **Unit tests:** expression lexer/parser/evaluator, coercion, error codes,
  retry/backoff with fake clock, scope rules, journal round-trip.
- **Interpreter tests:** every new block/control-flow path, including
  `Finally` on break/continue/return/stop.
- **Action tests:** one test module per new action; validation, defaults,
  success, and failure.
- **Integration tests:** local HTTP server, temporary files, SQLite, fake
  browser driver, local HTML fixtures.
- **Migration tests:** legacy project fixtures load, migrate, save, and rerun.
- **UI tests:** GTK smoke tests for new dialogs, subflow editor, breakpoints,
  secret fields, run report.
- **CLI tests:** headless run, inputs, dry-run, report, exit codes, resume.
- **Security tests:** secrets absent from JSON/logs/reports; shell injection;
  Python timeout/isolation.
- **Performance tests:** large action tree, large variables, event throughput.

Tests must remain runnable with `python3 -m unittest` because pytest is not
installed in the current environment.

---

## 16. Compatibility and migration rules

- Never remove an action name or alias without a migration.
- Keep old single-comparison conditions working through the compatibility
  wrapper.
- Keep old `Math_Operation` strings working; add operators without changing
  existing results.
- Keep `Try/Catch` string `save_to` behavior; add structured fields beside it.
- Keep `API_Call` defaults; new fields are optional.
- Add `schema_version`; migrate on load and save only after a backup.
- Refuse to resume a journal if the project hash changed.
- Keep project JSON stable and diff-friendly: stable IDs, sorted keys where
  practical, no timestamps in the action tree.

---

## 17. Risk register

| Risk | Mitigation |
| --- | --- |
| Expression engine changes old behavior | Compatibility wrappers + legacy golden tests |
| Subflow scope refactor touches every action | Introduce `RuntimeScope` behind the existing `runtime_vars` interface; migrate incrementally |
| Durable resume duplicates side effects | Opt-in, warnings, idempotency keys, project hash check |
| Python isolation breaks driver access | Keep trusted mode explicit; migrate with warnings |
| Built-in file upload/network features depend on WebKit APIs | Time-box a spike in Phase 5 before committing UI |
| libsecret unavailable in Flatpak/headless | Backend protocol; env fallback; fake tests |
| Parallel execution destabilizes browser/UI | Defer true parallelism; sequential named sessions first |
| Scope creep | Ship phases independently; keep the “out of scope” list |

---

## 18. First sprint backlog

1. Write ADRs 001–003: expression grammar, execution result model, subflow
   scope.
2. Add legacy project fixtures and golden tests.
3. Implement expression lexer/parser/evaluator skeleton with tests for
   `&&`, `||`, `!`, `contains`, parentheses, arithmetic, and `@` references.
4. Wire `evaluate_condition()` and `run_math()` to the new engine while keeping
   old tests green.
5. Add `Evaluate_Expression` action and dialog.
6. Add `Else_If` and `Continue` with interpreter tests.
7. Add application-wide `max_loop_iterations` setting and guard.
8. Update catalog, command engine, palette, and AI tool descriptions.

Deliverable: a shippable expression/control-flow slice with old projects still
working.

---

## 19. Definition of done

A phase is done only when:

- the new behavior is covered by unit/integration tests;
- old fixtures still load and run;
- new actions are registered with catalog text, defaults, validation, dialog
  hints, command definitions, palette entries, and AI tool descriptions;
- headless code has no GTK imports;
- source files stay under 1000 lines, or are split with the registry manifest
  updated;
- documentation and migration notes are updated;
- `unittest`, `ruff`, `compileall`, and `git diff --check` pass;
- GTK/Flatpak checks pass in a working environment.
