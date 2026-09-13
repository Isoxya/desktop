# WebStudio automation hardening plan

Status: in progress  
Progress: Phases 0, 1, 2, 3A, 3B, 3C, 4, 5, 6, and 7 are complete. Phase 4
now uses lazy `FileValue` variables and dictionary folders, as specified by the
completed `FILE_VARIABLE_OVERHAUL_PLAN.md`; disk paths exist only at
`Load_from_Disk` and `Save_to_Disk`. Phase 5 (browser hardening) was completed
through `BROWSER_HARDENING_PLAN.md` phases B0–B8. Phase 8's headless CLI is in
progress: dry-run, JSON, exit codes, inputs/sets, subflow-library override,
reports, resume, and secret redaction are implemented. Remaining Phase 8 work is
per-run profile staging/cleanup, scheduler documentation, CLI benchmarks, and a
stricter missing-variable check. Bounded undo and scale work are tracked in
`PERFORMANCE_OPTIMIZATION_PLAN.md`, and the template catalog is deferred and
not currently required. Phase 9 waits for Phase 8. The subflow design was revised after Phase 2: subflows are now
normal project files imported into an app-level library, and new project files
are zip archives that also carry flat `files/<sha256>` file values. The older
embedded-subflow and `.wssubflow` plan text below is retained as history.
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
- Headless CLI, subflow import/export, and schema migrations. Bounded undo and
  scale are tracked in `PERFORMANCE_OPTIMIZATION_PLAN.md`; templates are
  deferred.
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
| 8 | Headless CLI (in progress) | 3–5 days |
| 9 | Migration, docs, full verification, release (blocked) | 5 days |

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
  `$XDG_STATE_HOME/webstudio/journals/<sha256(abs project path)[:24]>.json` and are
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

Runtime file operations use ordinary `FileValue` variables. Files can be
copied with `Copy_Variable`, moved with `Move_Variable`, and deleted with
`Delete_Variable`; folders are dictionaries containing files, nested
dictionaries, lists, and scalar values. Workflows never see a synthetic file
tree or a user-visible path.

Only two actions cross the real disk boundary:

- `Load_from_Disk` imports a real file as a `FileValue`, a real folder as a
  dictionary tree, or text/base64 content into a variable.
- `Save_to_Disk` writes a `FileValue` or folder dictionary under the user's
  home directory. Missing folders are created. Existing files are never
  edited, overwritten, or deleted; the action can error, rename, or skip when
  the target exists. Scalar leaves become `.txt`/`.json` files using the
  dictionary key as the name.

Project archives store file bytes as flat `files/<sha256>` members and keep
descriptors in `project.json`. Opening a project reads the index, not every
file. Saving reuses unchanged members without reading them. Old `assets/`
members and tokens are converted from member names.

Browser screenshots, downloads, element downloads, uploads, and API downloads
produce `FileValue`s. The browser or SQLite layer may stage a real temporary
path inside the private run scratch; it is removed immediately and never
becomes a variable value. SQLite actions stage the database in a temporary
directory and save the updated bytes back as a file value.

Legacy path-based file actions remain registered with `legacy=True`, are hidden
from the catalog and snapshot, and use the private run scratch for old
projects. They are not offered to new workflows.

### New actions (implemented)

- `Parse_JSON` (text, variable, or file value; optional path)
- `Parse_CSV` (text, variable, or file value; delimiter, header, encoding)
- `String_Operation` (trim, lower, upper, replace, split, join, substring,
  pad, URL/base64 encode/decode)
- `List_Operation` (length, append, insert, remove, sort, reverse, slice,
  unique, contains, index, sum)
- `Dictionary_Operation` (get, keys, values, merge, has key, length)
- `Date_Time` (now, format, parse, add, subtract, difference)
- `Save_as_JSON` / `Save_as_CSV` (produce `FileValue`s)
- `Write_Text_File`, `Write_Binary_File`, `Append_Text_File`, `File_Info`
- `Copy_Variable`, `Move_Variable`, `Delete_Variable`
- `Load_from_Disk`, `Save_to_Disk`
- `SQLite_Query` and `SQLite_Execute` on a database file value
- `API_Call` v2

`Folder_Count` is folded into dictionary iteration. `Parse_XML`, archive
handling, and hash/UUID helpers are deferred.

### `API_Call` v2

The existing name and fields remain. New optional advanced fields:

- `timeout`
- `response_format` (auto, text, JSON, base64)
- `download_to` (raw response saved as a `FileValue`)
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

- `actions/runtime/vfs.py` remains the private run scratch for old actions and
  for the few browser/SQLite calls that need a real temporary path.
- Files are ordinary lazy `FileValue` variables; folders are dictionaries.
  Only `Load_from_Disk` and `Save_to_Disk` cross the real disk boundary.
- Project archives store flat `files/<sha256>` members and reuse unchanged
  members without reading them.
- Legacy path-based action names keep loading but are hidden with
  `legacy=True`; the catalog exposes the new names.
- SQLite actions stage a database file value in a temporary directory and save
  the updated bytes back as a file value.
- Tests cover lazy blobs, archive round trips, copy/move/delete, path
  confinement, create-only export, scalar export policy, JSON/CSV parsing,
  string/list/dictionary/date operations, SQLite, browser file values, AI
  attachments, journals, and existing action compatibility.

### Acceptance

- A workflow can read JSON/CSV, transform it, call a paginated API, and write a
  result without Python.
- `API_Call` exposes status/headers/cookies and handles retry/timeout.
- All new actions have catalog, dialog, command, palette, and AI tool entries.
- Runtime file operations cannot edit or delete files outside the run.
- Tests do not require network access.

---

## 10. Phase 5 — Browser hardening (implemented)

**Status:** complete. Delivered through `BROWSER_HARDENING_PLAN.md` phases
B0–B8. Remaining deferred browser work is tracked there, and the file-boundary
migration for uploads, downloads, and screenshots is tracked in
`FILE_VARIABLE_OVERHAUL_PLAN.md`. The baseline and acceptance text below is
retained as the original phase record.

### Current baseline

- Browser, profile, and default-selector choices are project-only Configure
  settings. New projects start with the built-in browser and its Default
  profile.
- There are two backends: the embedded WebKitGTK `BuiltinBrowserDriver`, which
  exposes a Selenium-compatible surface, and external Chrome/Chromium/Firefox
  sessions started by Selenium from managed `.wsp` profile copies.
- Locators, waits, frame switching, alerts, cookies, screenshots, upload
  validation, and a plain-URL download helper already exist.
- `Execute_JavaScript` deliberately discards its return value. The built-in
  driver can execute synchronous scripts but explicitly rejects async scripts.
  Waits cover elements, titles, URLs, and page load, not network activity or
  custom conditions.
- Shadow roots are not traversed. The built-in browser rejects file uploads,
  has no download manager, and runs one unnamed driver at a time.

### Outcome

The browser layer can handle modern web apps without immediately falling back
to Python, and both backends behave predictably where their capabilities
overlap.

### Work

- Result-bearing JavaScript:
  - add `Execute_JavaScript.save_to` and store a JSON-safe decoded result;
  - define one result contract for built-in and external drivers, with a clear
    error for values that cannot be represented safely;
  - add `Execute_Async_JavaScript` for external drivers. Keep the built-in
    browser's explicit unsupported error unless a time-boxed WebKit callback
    spike proves reliable; validate backend support before the action runs.
- Add `Wait_for_Network_Idle` and `Wait_for_Condition`:
  - custom JS predicate, poll interval, timeout, and optional save-to result;
  - use WebKit load/resource events for the built-in browser and a documented
    best-effort strategy for external browsers;
  - errors must distinguish a timeout from a predicate/script failure.
- Add open-shadow-root support:
  - `Shadow CSS` and `Shadow Text` locator strategies;
  - centralize strategy mapping so both backends use the same semantics;
  - document that closed shadow roots and cross-origin frame contents remain
    unavailable.
- Complete built-in browser parity:
  - handle the WebKit file chooser so `Upload_File` can select a project asset
    or VFS file;
  - add a run-scoped download manager and `Wait_for_Download` /
    `Save_Download`, with external-driver support where the browser exposes it;
  - keep downloads out of the user's normal Downloads folder unless explicitly
    requested;
  - improve iframe coverage and surface cross-origin limits as actionable
    errors.
- Add a selector tester to the action dialog:
  - run the locator against the active live page;
  - show match count, first match text, and visibility;
  - never start a browser or mutate the page from the tester.
- Add named browser sessions:
  - `Open_Browser_Session`, `Switch_Browser_Session`, and
    `Close_Browser_Session`;
  - keep one active driver at a time, with all sessions closed at run end;
  - leave true parallel sessions out of this phase.
- Extend tests with local HTTP/HTML fixtures:
  - built-in tests skip cleanly when WebKitGTK is unavailable;
  - external-browser tests skip when the browser or driver is absent;
  - no test requires public network access.
- Document CAPTCHA/2FA as manual and show the recommended `User_Prompt`/pause
  pattern.

### Acceptance (completed)

- [x] JavaScript results can be saved and used by expressions.
- [x] Network-idle and custom-condition waits report useful timeouts.
- [x] Open-shadow-root elements can be located by CSS and text in the built-in
      browser. External backends were removed, so "both backends" no longer
      applies.
- [x] The built-in browser can upload a file and wait for a download.
- [x] The selector tester reports match count, first match text, and visibility.
- [x] Session handling is defined: tabs plus built-in profiles are the
      supported model. Named sessions were deliberately deferred and are
      tracked in `BROWSER_HARDENING_PLAN.md`.
- [x] Browser tests run headless where possible; GTK tests skip cleanly.

Remaining browser items are not Phase 5 work:

- Future named sessions, multi-file uploads, cross-origin frame automation,
  native input events, and DevTools/network interception are tracked in
  `BROWSER_HARDENING_PLAN.md`.
- The `FileValue`/blob migration for `Upload_File`, `Wait_for_Download`,
  `Save_Download`, `Save_Element_to_Disk`, and screenshots is tracked in
  `FILE_VARIABLE_OVERHAUL_PLAN.md`.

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
- Reports are JSON in `$XDG_STATE_HOME/webstudio/reports/`, capped at 20 files.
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

## 13. Phase 8 — Headless CLI (in progress)

**Status:** unblocked now that `PERFORMANCE_OPTIMIZATION_PLAN.md` and
`FILE_VARIABLE_OVERHAUL_PLAN.md` are finished. The core CLI is implemented:
GTK-free parsing/help/dry-run, JSON output, documented exit codes, project
inputs and runtime variables, subflow-library override, reports, resume, and
secret redaction. Remaining work is per-run profile staging/cleanup, scheduler
documentation, CLI benchmarks, and a stricter missing-variable check for
dry-run. Bounded undo and scale/performance work are tracked in
`PERFORMANCE_OPTIMIZATION_PLAN.md` (see P1-9 and the scale benchmarks). The
template catalog is deferred and not currently required. The subflow library
command surface is implemented separately. The original scale, template, and
undo text below is retained for context.

### Current baseline

- A project is a zip `.webstudio` archive with `project.json`, embedded assets,
  chat data, and incremental saves. Bundle import/export already carries
  assets, subflows, selected subflow inputs, protection flags, and browser
  profiles between projects.
- Subflows live in the application-level library as ordinary project files.
  The UI and command surface create, import, export, rename, and delete them
  through the library helpers.
- Subflow settings persist `subflow_inputs` and `subflow_protected` at schema
  version 5. A missing input list keeps the legacy “all variables” behavior.
- Undo/redo bounds and scale work are tracked in
  `PERFORMANCE_OPTIMIZATION_PLAN.md`; they are not Phase 8 work here.
- Run reports, durable journals/resume, secret redaction, and environment-backed
  secrets exist. The headless CLI from `BROWSER_HARDENING_PLAN.md` B6 now
  supports `--dry-run`, `--json`, `--input`, `--set`, `--subflow-library`,
  `--report`, and `--resume`; parsing, help, dry-run, and validation stay
  GTK-free, and only a real run loads `HeadlessWindow`.
- The template catalog is deferred and not currently required.

### Outcome

Workflows can run outside the GUI with validation, machine-readable output,
reports, resume, subflow-library resolution, and secret redaction. Scale,
templates, and undo behavior are handled by their own plans.

### Work

- **Moved to `PERFORMANCE_OPTIMIZATION_PLAN.md`:** bounded undo/redo work
  (P1-9) is not part of Phase 8 here. The original scope was:
  - cap both entry count (for example 50) and per-entry serialized size;
  - drop the oldest entries first and mark their command-history rows as no
    longer undoable instead of leaving broken checkpoints;
  - measure snapshots with the project serializer, but never include archive
    file blob bytes or subflow library files; file variables stay descriptors;
  - add a stress test with a 1,000-action project and large variables;
  - keep command-based inverse operations out of this phase unless the snapshot
    cap proves insufficient.
- **Implemented:** keep the subflow library command surface consistent:
  - build create/import/export/rename/delete commands on the existing direct
    helpers and `load_library`, rather than duplicating file operations;
  - define `subflow_protected` semantics before shipping commands (for example,
    whether it blocks delete, overwrite-on-import, or both) and enforce the same
    rule in the UI, command engine, and AI tools;
  - keep library edits outside project undo, but provide clear confirmation and
    failure reporting for destructive operations;
  - refresh the in-memory library after every command, as the Configure UI does
    today.
- **Deferred, not currently required:** a template catalog using the current
  formats. When it returns:
  - templates are normal `.webstudio` project files; use the existing bundle
    machinery to carry assets, subflows, selected inputs, protection flags, and
    browser profiles;
  - do not introduce a second template document format;
  - make template install handle name collisions, missing profiles, and missing
    subflow inputs explicitly;
  - support importing/exporting a project template and standalone subflows.
- **Remaining work — add the headless CLI:**

```text
python -m webstudio.cli run project.webstudio \
  --input env=prod \
  --input tenant=acme \
  --subflow-library ~/.local/share/webstudio/subflows \
  --report report.json \
  --resume
```

- CLI features:
  - **Implemented:** `--dry-run` validates actions, expressions, required
    project inputs, unknown inputs, and subflow references without executing
    or writing project files. Arbitrary missing-variable analysis is still
    pending.
  - **Implemented:** `--json` machine-readable stdout and report output.
  - **Implemented:** exit codes: 0 success, 1 run failure, 2 validation error,
    3 stopped.
  - **Implemented:** `--input` project inputs and `--set` runtime variables,
    with saved variables < input defaults < `--input` < `--set` precedence.
  - **Implemented:** secret values from the existing environment-backed store.
  - **Implemented:** redact secrets and credential-like values from
    stdout/stderr, reports, and structured events.
  - **Implemented:** CLI parsing, help, dry-run, and validation stay free of
    GTK and `webstudio.ui` imports; only the actual browser run loads
    `HeadlessWindow`.
- **Implemented:** resolve subflows from the application library by default,
  with an explicit `--subflow-library` override for CI and scheduled jobs.
  Dry-run reports missing subflow references before execution starts.
- Handle browser and asset lifecycles explicitly:
  - **Implemented:** load project assets through the `FileValue`/blob store
    (the file-variable overhaul is complete);
  - **Implemented:** clean run-scoped directories on exit;
  - **Implemented:** honor the built-in profile and default-selector settings;
  - **Implemented:** use `HeadlessWindow` and offscreen mode; there is no
    external browser fallback;
  - **Remaining:** stage profile data per run and remove temporary copies
    afterwards.
- **Implemented:** `HeadlessWindow` implements the runtime window protocol
  (`check_pause_and_stop`, `ui_queue`, `active_driver`, `active_process`) plus
  the driver and process shutdown hooks used by the GUI runner.
- **Implemented:** `SIGINT`/`SIGTERM` are handled as a normal stop request:
  signal the interpreter, terminate child process groups, quit the driver, and
  finish the run journal before exiting.
- Add scheduler documentation for cron/systemd/Kubernetes; no built-in
  scheduler.
- Add CLI benchmarks:
  - CLI startup time and peak memory;
  - headless run overhead on a small fixture.
- Project-scale benchmarks, large variable snapshots, bounded undo trimming, and
  journal/report throughput are tracked in `PERFORMANCE_OPTIMIZATION_PLAN.md`.
- Keep AI tools and prompts aligned with the CLI and library:
  - expose library commands only through the same permission and redaction
    checks as other tools;
  - template discovery is deferred with the template catalog;
  - keep the existing preference for expressions, subflows, and first-class
    actions; use Python only as a last resort.

### Acceptance

Implemented: headless run and documented exit codes; GTK-free parsing, help,
dry-run, and validation; invalid-action, bad-expression, required-project-input,
unknown-input, and missing-subflow checks; resume with the project-hash check;
secret redaction in output and reports. Remaining: arbitrary missing-variable
analysis for dry-run, per-run profile staging, scheduler documentation, and CLI
startup/memory benchmarks.

- CLI runs a project headlessly with the built-in browser through
  `HeadlessWindow` and returns the documented exit codes.
- CLI parsing, help, dry-run, and validation work without GTK; only the actual
  browser run loads `HeadlessWindow`.
- Dry-run catches invalid actions, bad expressions, unknown project inputs, and
  missing subflows; arbitrary missing-variable analysis remains.
- Resume works from the CLI without bypassing the project-hash check.
- CLI output, reports, and structured events redact secrets and
  credential-like values.
- CLI startup time and peak memory are not yet documented.
- Bounded undo and scale are out of scope here; they are tracked in
  `PERFORMANCE_OPTIMIZATION_PLAN.md`.
- Templates are deferred and not part of this acceptance.

---

## 14. Phase 9 — Migration, documentation, release (blocked)

**Status:** blocked until `PERFORMANCE_OPTIMIZATION_PLAN.md`,
`FILE_VARIABLE_OVERHAUL_PLAN.md`, and the remaining Phase 8 headless CLI work
are finished. It should consolidate migration and documentation for all of
them.

### Current baseline

- `SCHEMA_VERSION = 5` is implemented with ordered migrations from schema 0
  (files without a version field) through project inputs/outputs, expression
  changes, secret variables, Python trusted mode, API optional fields, zip
  archives/assets, subflow input selection, and the reserved protection flag.
- Legacy plain-JSON projects and current zip archives load through the same
  migration entry point. A project written by a newer schema is refused instead
  of downgraded, and archive saves use the atomic archive writer.
- Bundle import/export preserves assets, subflows, selected inputs, protection
  flags, and browser profiles.
- ADRs 0001–0007 cover expressions, control flow, subflow scope, errors/retries
  and journals, secret storage, Python isolation, and project archives.
- There is no migration dry-run command, no release rollback checklist, and
  documentation is split between ADRs and implementation notes.

### Outcome

Existing users upgrade without surprises, every historical schema has a tested
path to the current format, and the new capabilities are discoverable.

### Work

- Audit and harden the existing migration chain:
  - add fixtures for every schema age from 0 through 5, in both legacy JSON and
    archive form;
  - verify project inputs/outputs, expression syntax, secret variables, Python
    trusted mode, API optional fields, asset tokens, `subflow_inputs`, and
    `subflow_protected` at each step;
  - verify bundle import/export of older projects, including assets, profiles,
    and subflow metadata;
  - add a migration dry-run command built on the Phase 8 CLI boundary:
    report source and target versions, planned changes, missing subflows, and
    unsupported files without writing;
  - keep a pre-migration backup before the first rewrite, and never silently
    downgrade a newer schema.
- Consolidate documentation:
  - expression language reference and examples;
  - subflow scope, the app-level library, selected inputs, legacy all-variable
    behavior, and the final `subflow_protected` semantics;
  - error codes, retry policy, durable resume, project-hash checks, and journal
    warnings;
  - secrets, redaction boundaries, environment-backed CLI stores, and keyring
    limitations;
  - Python isolated mode versus Trusted Mode, including network policy status;
  - browser capability matrix covering built-in WebKit, shadow roots,
    uploads/downloads, frames, and Phase 5 limits;
  - project archives, assets, and bundles; template installation is deferred;
  - CLI, scheduler, migration, and rollback examples.
- Update the ADRs:
  - revise ADR 0003 for selected subflow inputs and the protection flag;
  - revise ADR 0007 for current bundle behavior; templates are deferred;
  - add an ADR for the subflow library command surface and protection rules if
    Phase 8 defines new command semantics.
- Update in-app help/tooltips and AI prompts so the UI matches the documented
  behavior, especially for subflow inputs, protection, run mode, and headless
  restrictions.
- Run full verification:
  - `python3 -m unittest discover -s tests -t .`;
  - `ruff check .`;
  - `python3 -m compileall -q webstudio tests`;
  - `git diff --check`;
  - GTK smoke tests;
  - Meson/Flatpak build;
  - CLI smoke tests for dry-run, inputs, reports, exit codes, and resume;
  - bundle round-trips with assets, subflows, profiles, and metadata.
- Produce release notes and a rollback plan:
  - document that schema upgrades are one-way and newer files require a newer
    app;
  - tell users to keep a pre-upgrade project copy or export;
  - list known limitations for the built-in browser, headless CLI, secrets, and
    Trusted Mode.

### Acceptance

- Fixtures from every schema age migrate, save, reload, and run.
- Migration dry-run writes nothing and returns the documented validation exit
  code on failure.
- Full test suite passes.
- GTK/Flatpak verification is green in an environment with working GTK.
- Documentation covers every action, browser limitation, subflow protection
  rule, migration path, and failure mode.
- Release notes and rollback instructions are complete.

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
