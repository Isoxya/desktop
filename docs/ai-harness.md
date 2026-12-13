# AI harness investigation

This report records the first Section 10 harness round: what was measured,
which failures were reproduced, what changed, and what remains. The work is
evidence-first. No prompt or harness change is described as an improvement
just because it reads better.

## Method

1. Measure the system prompt, tool definitions, action probes, and default
   tool-result limits at `HEAD` and after the changes.
2. Replay short, deterministic model transcripts through the real
   `run_agent()` loop with fake callbacks. The tests do not need GTK, a
   display, a provider, or the public internet.
3. Keep every failing trace as a JSON fixture under
   `tests/ai/fixtures/harness/`.
4. Record structured, redacted events with `isoxya.ai.harness.HarnessTrace`.
   A trace is opt-in, stays in memory, and passes through
   `isoxya.secrets.redact_value()` before an event is stored.

## Measurements

Character counts are the actual encoded request payloads. `CHARS_PER_TOKEN`
is 3, so divide by 3 for the app's conservative token estimate.

| Item | Before | After | Change |
| --- | ---: | ---: | ---: |
| Build system prompt | 13,958 | 17,997 | +4,039 |
| Build tool definitions | 20,715 | 22,337 | +1,622 |
| Agent system prompt | 8,668 | 8,759 | +91 |
| Agent tool definitions | 12,278 | 12,561 | +283 |
| Full action catalog result | 9,752 | 2,555 name list | -73.8% |
| One action, add: catalog + command help | 12,049 | 1,347 for one call | -88.8% |
| Default general tool-result cap | 12,000 | 8,000 | -33.3% |
| Default project overview cap | 12,000 | 8,000 | -33.3% |
| Browser DOM default nodes / depth | 250 / 10 | 160 / 8 | -36% nodes |

The prompt and tool schema grew deliberately: the build loop now contains the
probe-plan-build workflow, `update_plan`, the selector-help rule, a compact
programming mental model, and clearer single-backslash command guidance. The
mental model treats actions as predefined library functions, blocks as control
flow, variables as typed bindings, and subflows as functions the model can
define. Its effect has not yet been separated from the other prompt changes.
The result payloads the model sees after each call are smaller, and a single
action probe no longer needs a second command-help round trip. The unified
surface in WS3.6 replaces the old catalog tools: `help` returns one compact
action settings block or command help, `project` returns the overview or a
search result,
and `inspect` reads one action, variable, file, or subflow.

## Replay results

| Scenario | Before | After |
| --- | --- | --- |
| Repeated identical failing call | up to the step limit (6 in the fixture) | 3 calls, then stop |
| Third selector failure | another guess | one `ask_user` call |
| Add one action | 2 read calls / 12,049 chars | 1 read call / 1,347 chars |
| Parallel calls on replay | one assistant turn per call | one assistant turn for the whole batch |
| Final-round tool call | sent with tools and ignored | tools removed before the request |

These are fixture results, not claims about every model. The fixtures exist so
the same comparison can be rerun after the next harness change.

## Ranked failure modes

### 1. The same failing call was repeated without a new decision

A model can resend the same invalid tool call with a new provider call id.
That burns a round, produces the same error, and can repeat until the step
limit. The old loop had no identity for a call beyond its provider id.

**Fix:** `RepeatFailureGuard` hashes the tool name and normalized arguments.
The second identical failure gets a recovery note in the tool result; the
third stops the run with a clear message. A success or a different call resets
the guard. Selector probes use the selector guard instead, so a repeated
selector failure reaches the user-help path before the generic stop.

**Fixture:** `tests/ai/fixtures/harness/repeated_tool_failure.json` stops at 3
calls even though the fixture allows 6 steps. The failure is classified as
`wrong_action_or_tool`.

### 2. Parallel tool calls were replayed as separate assistant turns

When one model reply contained several tool calls, the old replay added one
assistant message per call. Providers differ in how they accept that shape,
and the transcript no longer matched what the model produced.

**Fix:** all calls from one reply are placed in one assistant `tool_calls`
message, followed by one tool message per call. Saved tool entries also keep a
batch id, so `build_agent_messages()` reconstructs the same group on the next
turn instead of splitting it again. Provider metadata such as Gemini thought
signatures is preserved.

**Fixture:** `tests/ai/fixtures/harness/parallel_tool_calls.json` asserts one
grouped assistant message with two calls and two tool results.

### 3. The final round still offered tools

The last allowed round told the model to stop using tools but still sent the
full tool list. A model could ask for another call, which was then ignored,
wasting the final answer opportunity.

**Fix:** the final request sends `tools=[]` and ignores any tool call in the
reply. The model must answer in words.

**Fixture:** `tests/ai/fixtures/harness/final_step_tools.json` asserts that the
last request has no tools and the ignored call never runs.

### 4. One action probe needed too many calls

The old path was two reads, an action schema lookup, then `run_command`.
The two read results together were 12,049 characters at `HEAD`.

**Fix:** `help` is now the one-call action probe:

- no `id` for a compact command index
- `id=<command>` for syntax, ordered steps, and the argument rule
- `id=<command>` plus `action=<name>` for the action settings that matter and
  one ready-to-run line
- `advanced=true` only when retries or other advanced settings are needed

The result is plain text, so command syntax keeps single backslashes instead
of JSON-escaped `\\`. It no longer repeats the parameter list in both `params`
and the required/defaulted/optional groups. The measured one-action result is
under 1,000 characters. A refused command now names the command, gives a
`Why:` line, and points to the one next call (`help` for the action settings
or command syntax).

### 5. Selector probing had no stop condition

A model could keep guessing selectors with no bounded handoff. Three failed
guesses are enough for a user to identify the element, and more guessing
usually repeats the same page state.

**Fix:** `SelectorProbeGuard` tracks the selector type and value across
`browser_read` and `run_command` calls. After three consecutive failures on the same
selector, the loop automatically asks the user with `ask_user`, naming the
selector and offering short choices. A success resets the guard; a different
selector starts a new count. In a multi-call batch the guard appends the same
instruction instead of interleaving a synthetic question.

**Fixture:** `tests/ai/fixtures/harness/selector_ask.json` proves that the
fourth probe is not run and the answer reaches the next model round.

### 6. Tool context was larger than it needed to be

Large project, DOM, and action results stay in every later request. The
default encoded result cap was 12,000 characters, the DOM tree defaulted to
250 nodes, and the full summarized action catalog was sent for simple
questions.

**Fix:** the default result cap is 8,000 characters for general and project
results, browser results are capped at 8,000, and `browser_read(op=dom)`
defaults to 160 nodes at depth 8. The model can raise these deliberately when a target is
not in the returned tree. The compact action query result is 993 characters
for `query="click"` in the current catalog.

### 7. Compaction could lose the plan and probed selectors

A summary that keeps only prose can drop the current step, the next action,
or a verified selector.

**Fix:** the compaction system prompt now requires these sections:

- `## Goal and constraints`
- `## Plan and progress`
- `## Next step`
- `## Decisions`
- `## Probed context`
- `## Work completed`

The newest `update_plan` result is explicitly carried into the summarizer
transcript even when it sits in the middle of a long tool history.
`update_plan` stores the goal, ordered steps, next step, decisions, and
probed context as a normal tool result, so it survives compaction and is
visible in the saved conversation. The first user message is also pinned
verbatim through repeated compactions, so the original goal and constraints
stay in context.

### 8. Prompt and tool documentation could disagree about backslashes

The command parser accepts exactly one separator. A prompt that renders two
backslashes teaches the wrong syntax.

**Fix:** the prompts and tool descriptions contain single backslashes, and
`tests/ai/test_ai_harness.py` rejects a doubled separator in the rendered
prompt and in every tool description. The help renderer also has a plain-text
path for commands that have no ordered steps. Before that, `help id=edit\undo`
fell back to JSON and showed `edit\\undo`; the model then copied the escape.
Every rendered command now uses the public one-backslash spelling. `help`\nalso recovers a doubled separator, so a model that copies the JSON-escaped\nspelling gets the command instead of a "no such command" error.

### 9. The agent was not told enough about subflows and variable types

Project counts alone do not tell the model which subflow inputs exist or what
type a variable has.

**Fix:** the generated project context now includes a compact variable type
count and each subflow's name, input names and types, and output count. The
build prompt tells the model to use those exact names and types and to read
the paths from `project` or `inspect`.

### 10. JavaScript was too easy to choose

Browser JavaScript is powerful but bypasses the workflow actions that the
user can edit and inspect later.

**Fix:** both prompts say to prefer `browser_read` and a normal action.
`actions\execute` with `Execute_JavaScript` is a last resort, allowed when
the user asks or no catalog action can express the step, with the reason
recorded in the plan; the capability policy denies it by default.

## Thought enforcement

Both default prompts use `thought` as a visible reasoning step, not hidden
chain-of-thought. The harness holds back every `run_command` call when there
is no thought before it in the same reply or since the previous write. Reads still run and the model gets a note to call
`thought` and repeat the action. A thought that fails validation does not
unlock a later write in the same batch; a successful thought does. A second
nudge appears after three tool calls without a thought. The tool description
and prompts explain the gate, so a custom prompt that omits the guidance still
learns the required shape from the note.

## Structured traces

`isoxya.ai.harness.HarnessTrace` records:

- `model_request`: step, final-step flag, redacted messages, and tools
- `model_response`: content, done reason, and tool calls
- `tool_call` and `tool_result`: the call, category, and redacted result
- `guard`: annotate, ask-user and stop effects from the thought,
  repeat, selector and pre-write guards. Pre-write and thought notes are
  advisory; only the repeat, selector and transient guards stop or ask.
- synthetic `ask_user` calls from the selector guard
- `run_end`: answer, cancellation, repeated failure, empty reply, step limit,
  and the serialized guard state

Pass `trace=` to `run_agent()`. Traces are not written to disk by the harness
and are redacted at insertion time. A caller that wants to keep one must
serialize it explicitly with `trace.as_json()`. Both production call sites
now pass a `HarnessTrace` and a `RunContext`; when `trace_persist` is enabled,
`TraceStore` writes a bounded, redacted JSONL file under the app state
directory and keeps only `trace_retain_runs` files. Request events are stored as
roles, counts, and hashes rather than full conversations unless a local caller
asks for `full=True`.

## Golden baseline

The checked-in golden suite is the measurement baseline:

```sh
python3 -m isoxya.ai.eval run --suite golden --fail-on-regression
```

| Item | Value |
| --- | ---: |
| Date | 2026-12-12 |
| Tasks | 15 visible, 4 held out |
| Passed | 15/15 visible (100%); 19/19 with `--held-out` |
| Model turns | 51 visible (63 including held out) |
| Tokens | 0 (the replay scripts do not set provider usage) |
| Typical task latency | harness-only, no network |
| Baseline | `tests/ai/golden/baseline.json` |

Phase 0 started with five seed tasks. The suite now has the full Phase 1
visible set and four held-out cases. The visible suite covers project reads,
action add/edit, a short workflow,
selector repair, command recovery, denied destructive writes, empty model
replies, `ask_user`, plan-first enforcement, browser probing, and stale browser
selectors. Each task uses a scripted model and the in-memory browser fixture,
so the suite runs with no GTK, display, network, provider key, or real project
window. The fake browser models URL, title, DOM, frames, tabs, cookies,
dialogs, downloads, and a fake clock; actions mutate that model and the next
read observes the change. Provider usage is captured in traces when a scripted
turn includes a `usage` object; the checked-in scripts deliberately omit usage,
so token budgets are tested separately by unit fixtures.

## Phase 1 policy foundations

The headless runtime now exposes the policy primitives that the unified tool
surface will use:

- `isoxya/ai/runtime/action_policy.py` derives `ActionCapability` sets from
  action types and settings, walks nested blocks and subflows, denies
  unresolved or cyclic subflows, and returns `allow`, `ask`, or `deny`.
- `isoxya/ai/runtime/page_token.py` records the page identity an AI run expects
  to keep, so a user tab, URL, or frame change can return `STALE_STATE`.
- `isoxya/ai/runtime/approvals.py` keys decisions by command/action/selector,
  binds reusable rules to the arguments hash, and refuses to turn destructive
  or capability-denied calls into reusable allowances.
- `isoxya/ai/runtime/guards.py` defines serializable `GuardState` and typed
  `GuardEffect` records. `isoxya/ai/runtime/checkpoint.py` wraps the state in
  a JSON `GuardCheckpoint` that is written atomically.
- `run_agent()` accepts `guard_state=` on resume and reports the final state
  on every result. Production runs save guard progress into the project's
  unfinished `ai_run` entry, so a resumed run keeps its repeat, selector,
  pre-write and thought counters instead of reopening the probe budget.
- Guard notices are injected as synthetic, first-person `thought` calls after
  the tool results, never appended to the tool output. The model sees them as
  its own reasoning instead of as an outside prompt. A tool set without
  `thought` falls back to a user message. A guard note has an interval rather
  than a hard one-shot limit: the plan and pre-write probe reminders appear
  when the condition starts and then again only after
  `PRE_WRITE_REPEAT_CALLS` (10) new reads in the same stuck phase. The
  transient budget note re-arms after `NUDGE_REPEAT_CALLS` (3) more one-off
  executions, and thought reminders use `THOUGHT_NUDGE_INTERVAL` (10): the
  silent run reminder waits for ten calls, and the write reminder re-arms
  after ten more thoughtless writes. Saving a plan stops
  the plan reminder; writing, answering, or a successful thought starts a
  fresh interval for the other notes. This keeps the model from being
  interrupted on every call without leaving an ignored note unenforced. After
  the user answers `ask_user`, the loop does not stack a synthetic recovery
  thought on top of that answer and leaves the next round quiet, so the model
  responds to the answer in its own voice. A failed thought in a batch adds a
  reminder but does not drop the write; the write still runs. The pre-write
  and thought guards never remove tools or drop calls.
- A transient `retryable=True` failure of a read-only tool retries with a small
  exponential backoff. Writes, browser writes, plans and saved runs never
  retry automatically. Each retry is recorded as a `retry` trace event with the
  attempt, delay, reason and `side_effect=False`; the final `tool_result` event
  reports the number of attempts. The tool retry budget is derived from
  `retry_attempts` and capped, with optional `tool_retry_delay`,
  `tool_retry_backoff` and `tool_retry_max_delay` settings.

The AI settings now include `ai_allow_shell`, `ai_allow_python`,
`ai_allow_api`, `ai_allow_filesystem_write`, `ai_allow_javascript`,
`ai_allow_credentials`, `ai_allow_destructive`, `ai_allow_recursive`,
`ai_action_allowlist`, `ai_action_denylist`, and `ai_action_max_depth`.
Dangerous capabilities remain denied by default; enabling one still asks on
use.

Guard state is now wired into the production run and resume paths. The
capability policy is enforced when `run\action` or `run\document` prepares a
saved action tree:
a disabled shell, code, filesystem-write, network, JavaScript or credential
capability stops the run and names the setting to enable. Prepared runs carry
their derived risk and capability set into the approval service.

AI runs are editor runs. They use the editor's existing `is_running` and
`ai_busy` gates and the editor's cancellation event. Project-manager and
scheduled runs own their own sessions; they are independent and do not share
browser or write ownership with the editor. Each AI run records the selected
tab, URL, and canonical frame path; a user change is reported as `STALE_STATE`
before the next tool, while the AI's own navigation is accepted by syncing the
token after its browser work.

Approval cards now use the session `ApprovalService`. Writes, browser writes
and saved runs ask by default, while a remembered "Always allow" decision
becomes a command/action/selector `ALLOW_COMMAND` rule. The old global
auto-approval flags are gone. Destructive calls and calls that need a disabled
capability can never become reusable allowances. Enabling a capability such as
JavaScript allows the call to reach the card, but it still asks.

The unified surface is now in place. Build mode offers nine tools: `thought`,
`ask_user`, `update_plan`, `project`, `inspect`, `help`, `run_log`,
`run_command`, and `browser_read`. Agent mode offers five: `thought`,
`ask_user`, `help`, `run_command`, and `browser_read`. `run_command` is the
only state-changing tool.

- `project`, `inspect`, `help`, and `run_log` are compact reads.
- `browser_read` is read-only and covers DOM, text, URL, waits, tabs, frames,
  dialogs, downloads, and screenshots. Browser writes use `actions\execute`
  with the matching action. Before a DOM or text element probe, `thought`
  names the element, the candidate selector or visible text, and the expected
  match; a generic "inspect the page" thought is not enough.
- `actions\execute` builds one detached action and runs it once. A run request
  is terminal in a batch, and saved scopes use `run\action` or `run\document`.
  `actions\add` only saves a card; it does not run it. The add help result
  also returns the matching `actions\execute` line as `Run now`. To navigate
  live or test an action before inserting it, use `actions\execute`; these
  commands mutate the project and should be used only when the user asked for
  a project change: `actions\add|edit|delete|parent|unparent|move_*`,
  `variables\*`, `settings\set`, `subflows\new|extract|rename|delete`, and
  `edit\undo|redo|paste|save`.
- `help` is the command and action reference. With no arguments it lists the
  agent commands. With `query=<words>` or `group=<group>` it searches the
  action catalog and returns matching names, groups, and one-line summaries;
  this is the one-call action lookup. With `id=<command>` it returns syntax
  and ordered steps. For `actions\execute` (run now), `actions\add` (save), or
  `actions\edit`, pass the action name too and it returns only the settings
  that matter plus a ready-to-run line; advanced settings such as retries
  appear only with `advanced=true`. `id` is a command id, never an action
  name: an action name in `id` is explained with both the execute and add
  lines instead of failing. Unknown action names return up to three near
  matches and a `help query=` hint.
- `update_plan` takes one flat object, not a JSON string:
  `{"goal": "...", "steps": [{"text": "...", "status": "in_progress"}],
  "next_step": "...", "decisions": ["..."], "context": ["..."]}`. Do not
  wrap the fields under `plan`. Missing or malformed arguments return that
  shape in the error; a nested `plan` object or JSON string is accepted as a
  recovery path.
- `project op=search` searches saved project entries only, not the action
  library. An empty result says so and points to `help query=`.
- A repeated successful read with an unchanged result becomes a synthetic
  first-person thought. Changing the selector or query does not hide the
  repeat: each read-only tool compares its result. After three unchanged
  results the model gets a no-progress nudge; after four it gets a synthetic
  `ask_user` question asking what to target instead, so it asks for help
  rather than probing forever. It is guidance, not a hard stop; all tools
  remain available.
- A message sent while the model is working is delivered on its next request
  with a highest-priority marker, including while an AI test run owns the
  browser. The final tool step leaves it queued for a fresh turn instead of
  letting the step-limit note bury it.
- The command catalog and browser cookbook are documented in
  [Commands for the AI](commands-for-the-ai.md).
- The pre-write guard only counts real writes. A transient execute gets the
  same thought reminder but does not satisfy the build requirement.
- A transient execute budget stops a run after repeated one-off calls or
  consecutive failures. A write or `ask_user` resets the budget.
- AI test runs keep the attached browser driver, so the page, selected tab and
  canonical frame path survive between executes.

## Reproducing the checks

```sh
python3 -m unittest tests.ai.test_ai_harness tests.ai.test_ai_structure -v
python3 -m unittest tests.ai.test_ai_foundations tests.ai.test_ai_eval -v
python3 -m unittest tests.ai.test_action_policy tests.ai.test_ai_page_change \
  tests.ai.test_approvals tests.ai.test_ai_guard_state -v
python3 -m isoxya.ai.eval run --suite golden --fail-on-regression
python3 -m isoxya.ai.eval run --suite golden --held-out
ruff check isoxya tests
```

GTK and display-dependent AI tests skip when the host cannot load GTK. The
harness fixtures are headless and do not need a display.

## Remaining follow-up work

- The unified 9/5 surface, `actions\execute`, command-centric help, the
  transient execute guard, command-scoped approvals, and AI page/tab change
  detection are wired. Model transport retries keep their existing path.
- Add an explicit user-facing action to save the last redacted trace when a
  run fails, with a clear local-file location and a size cap.
- Measure provider-specific tool-call grouping on a real model. The replay
  checks the provider-neutral shape, not every provider adapter.
- Consider a second selector guard for frame paths and shadow-root probes
  that use different arguments but describe the same element.
- Re-measure prompt and tool overhead after the Section 5 template work.
- Run a small A/B that isolates the programming mental model from the other
  prompt changes.
- Run the full GTK suite under Xvfb on a host where GTK and WebKit load.
