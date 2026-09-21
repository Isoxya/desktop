# AI Improvement Plan

## Goal

Make the built-in AI understand WebStudio and its workflow, navigate the built-in
browser reliably, and expose the system prompts in AI Settings so they can be
viewed, edited, and reset.

The current problem is not one missing sentence. The AI starts without live
context, gets a wall of prohibitions instead of a workflow, and lacks waits and
common browser operations.

## Decisions

- Build mode and Agent mode each get their own editable prompt.
- An empty prompt override means "use the built-in default".
- The old `system_prompt` is no longer appended to Build or Agent.
- `system_prompt` is kept for AI actions (`Prompt_AI` and
  `Extract_Fields_with_AI`) under a clearly named **AI Actions** setting.
- Prompts are edited in a full dialog modeled on the Python/Bash action editor.
- Reset clears the override so future app updates flow through.
- Pass 1 and Pass 2 browser tools are implemented: waits, richer pointer
  actions and selectors, iframe switching, dialogs, screenshots, downloads,
  drag and drop, key modifiers, and JavaScript evaluation.

## Prompt Architecture

The final prompt is:

```text
<editable base prompt for the mode>

<generated current-context block>
```

Defaults live in `webstudio/ai/agent/default_prompts.py` so the settings UI can
show and reset them without importing the tool registry.

`build_system_prompt(window, mode, base=None)` keeps the existing callers
working. It uses the mode override when present, otherwise the built-in default,
then appends the generated context block.

### Build Prompt Sections

1. Role and scope.
2. How WebStudio works: action tree, variables, subflows, commands, browser.
3. Working loop: inspect, plan, ask if ambiguous, write, verify, summarize.
4. Discovery: exact IDs, paths, settings, catalogs, journals.
5. Commands and placement: `parent=`, `under=`, `above=`.
6. Browser automation recipe: inspect the live page, choose stable locators,
   add waits, then create actions.
7. Variables and data: paths, `@references`, types, file values.
8. Logic and control flow: conditions, loops, expressions, Python fallback.
9. Subflows: documentation, calls, editing, protected subflows.
10. Debugging: execution journal, failed action, targeted fix, rerun.
11. Safety and output style.
12. Current context.

### Agent Prompt Sections

1. Role and scope: browser only, no project edits.
2. Browser model: tabs, profiles, loading, DOM, selectors, shadow DOM,
   same-origin iframes, and JavaScript dialogs.
3. Working loop: observe, wait, act, verify.
4. Navigation.
5. Element discovery and selector choice.
6. Forms: click, type, clear, select, press keys.
7. Dynamic pages and waits.
8. Tabs.
9. Shadow DOM and iframes.
10. Alerts and dialogs.
11. Failure recovery.
12. Safety and output style.
13. Current context.

### Current Context Block

Generated at request time:

- mode, project name, lock/running state, editor context
- action, variable, and subflow counts
- browser visible/hidden, selected tab, title, URL, loading state, profile
- whether writes go through `run_command` or `browser_action`

The context block is not editable and is not shown in the prompt editor. It is
appended when the request is built.

## Settings UI

The Prompt group contains two rows:

- **Build Mode Prompt**: subtitle "Default" or "Customized".
- **Agent Mode Prompt**: subtitle "Default" or "Customized".

Each row is activatable and has an edit icon. The old single-line System Prompt
row is removed from the agent prompt group.

The AI Actions group contains **Default System Prompt**, used by `Prompt_AI` and
`Extract_Fields_with_AI` when the action does not set its own.

### Prompt Editor Dialog

Modeled on the action editor:

- `Adw.Window`, `Adw.ToolbarView`, `Adw.HeaderBar`
- scrolled content with a large `Gtk.TextView`
- word-wrapped prose by default
- footer with **Reset to Default**, **Cancel**, **Save**
- no separate preview page; the dialog edits the base prompt only

Reset behavior:

- **Reset to Default** puts the built-in prompt into the editor.
- **Save** clears the stored override when the text equals the default.
- The row shows "Default" again after reset.

## Config

The AI settings are application-wide. Provider metadata comes from JSON
manifests: built-ins under `webstudio/ai/providers/manifests` and user files
under `$XDG_CONFIG_HOME/webstudio/ai_providers`.

New keys:

```text
system_prompt_build
system_prompt_agent
```

Empty means use the current built-in default.

`system_prompt` remains for AI actions. It is no longer appended to Build or
Agent. Existing values are preserved.

## Custom AI Providers

- Users can import a provider JSON from AI Settings or place it in the provider
  folder shown there, then press Reload.
- `openai` and `anthropic` are the supported protocols. The OpenAI adapter
  covers Ollama, Google Gemini, Groq and other OpenAI-compatible services; the
  Anthropic adapter translates system prompts, tool calls, tool results,
  streaming deltas and usage.
- Manifests can add fixed HTTP headers and choose bearer, header-name or no
  authentication.
- Invalid user manifests are reported in AI Settings and skipped rather than
  preventing the app from starting; built-in manifests remain trusted.
- All built-in providers are JSON manifests. Ollama uses
  `http://localhost:11434/v1`; Gemini uses its `v1beta/openai` endpoint. The
  native Gemini and Ollama adapters and their provider-only options were
  removed.

## Browser Tools: Pass 1

- `browser_wait`: wait for ready state, selector, visible text, URL/title text,
  or a fixed time.
- New `browser_action` operations: `hover`, `double_click`, `right_click`.
- New selector strategies: `shadow_css`, `shadow_text`, `id`, `name`,
  `class_name`, `tag_name`, `link_text`, `partial_link_text`.
- Better DOM output: `in_viewport`, element rectangle, selected state, select
  options, and more stable selector generation.
- Better `browser_url`: back/forward availability, ready state, viewport and
  scroll position.
- `search_project`: search actions, variables, settings, and subflows by name or
  value.
- Shorter, action-oriented tool descriptions and better error messages.

## Browser Tools: Pass 2

Implemented in the same tool family:

- `browser_frame_action`: list, switch into, leave (`parent`), or return to the
  top page (`main`) for same-origin iframes. The AI remembers one frame path per
  tab, so DOM reads, waits, actions, and JavaScript run in the current frame.
  Screenshot selectors resolve there, while the PNG captures the browser window.
- `browser_dialog`: read, wait for, accept, or dismiss JavaScript
  alert/confirm/prompt dialogs. A page action that hits a dialog returns
  `blocked` with the dialog details; the shared dialog broker holds it for the
  AI with a safety timeout.
- `browser_screenshot`: capture the visible viewport or full document to a PNG
  in a private temporary folder, optionally scrolling an element into view.
- `browser_download`: list AI-browser downloads or wait for the next finished
  one, using the built-in staging directory and filename rules.
- `browser_action op="drag"`: drag `selector` onto `target_selector` with real
  pointer and drag events.
- Key modifiers: `modifiers` on key, click, hover, and context actions, plus
  combinations such as `Ctrl+A` and `Control+Shift+Enter`.
- `browser_action op="evaluate"`: run a JavaScript function body in the current
  frame and return a small JSON-serializable value.

## Tests

- Prompt composition: default vs override, mode separation, context block, no
  legacy append.
- Config: new keys, reset-to-empty behavior, preserved `system_prompt`.
- Tool specs: new tools/ops/selector strategies only appear in the right modes.
- Browser wait: condition matching, timeout, page/tab state.
- Settings UI source checks: two prompt rows, dialog, reset, no preview page.
- Pass 2: frame path helpers, key-combination normalization, dialog
  descriptions, download tracking, preparation validation, and source checks
  for the new tools/parameters/prompts.
- Custom providers: user manifest loading and validation, fixed headers,
  install/reload paths, Anthropic request shape, streaming deltas and usage.
- Keep the existing AI file-size limits in mind.

## Implementation Checklist

- [x] Add default prompt module.
- [x] Rewrite prompt composition and current-context block.
- [x] Add prompt config keys and normalization.
- [x] Add prompt editor dialog.
- [x] Update AI Settings prompt rows and AI Actions setting.
- [x] Add `browser_wait`.
- [x] Add hover, double-click, and right-click browser actions.
- [x] Expand selector strategies and DOM output.
- [x] Improve `browser_url` state.
- [x] Add `search_project`.
- [x] Update tool descriptions and tests.
- [x] Run the test suite.
- [x] Add iframe/frame switching.
- [x] Add JavaScript alert/confirm/prompt handling.
- [x] Add screenshots.
- [x] Add download tracking.
- [x] Add drag and drop.
- [x] Add key modifiers such as Ctrl+A / Ctrl+Enter.
- [x] Add arbitrary JavaScript evaluation.
- [x] Add Pass 2 tool specs, routing, prompts, and regression tests.
- [x] Load user provider manifests from the app config directory.
- [x] Import and reload provider JSON from AI Settings.
- [x] Add the Anthropic-compatible request and stream adapter.
- [x] Add fixed manifest headers and user-manifest validation tests.
- [x] Move Ollama and Gemini to OpenAI-compatible manifests.
- [x] Remove the native provider adapters and their unused options.
