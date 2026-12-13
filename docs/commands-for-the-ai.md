# Commands for the AI

The AI assistant reads the project with four compact read tools and changes
it through one command tool.  A command line uses backslashes between its
parts:

```text
kind\verb\argument\setting=value
```

The assistant never needs a separate browser-control or test-run tool.
Browser work is an action, and running browser work uses the same command
language as the editor.

## Read and do

```text
Read: project, inspect, help, run_log, browser_read
Do:   run_command
      writes:   actions\add|edit|delete, variables\*, settings\*, edit\*
      executes: actions\execute (transient), run\action (saved), run\document
```

- `run_command` is the only state-changing tool.  It accepts one or more
  command lines.
- `browser_read` is read-only.  It never changes the page, the project, or
  browser state.
- A run request must be the last command in a `run_command` batch.
- `actions\execute` builds one detached action and runs it once.  The project
  is not changed and no undo entry is created. `actions\add` only saves a
  card; it does not run it.  To navigate, click, or type now, use
  `actions\execute`.
- `run\action` and `run\document` run saved work and do not change the
  project.
- `run\stop` is optional and stops the current run without changing project
  data.

## Live runs vs project writes

To navigate the live browser or test an action before inserting it, use
`actions\execute`.  It runs once, saves no card, and does not mutate the
project; the browser state does change.  Do not use `actions\add` for this:
`actions\add` only inserts a card and never runs it.

These commands mutate the project immediately:

- Actions: `actions\add`, `actions\edit`, `actions\delete`, `actions\pop`,
  `actions\parent`, `actions\unparent`, `actions\move_above`,
  `actions\move_under`.
- Variables: `variables\add`, `variables\edit`, `variables\delete`,
  `variables\parent`, `variables\unparent`, `variables\move_above`,
  `variables\move_under`, `variables\promote`.
- Settings and subflows: `settings\set`, `subflows\new`,
  `subflows\extract`, `subflows\rename`, `subflows\delete`.
- Editor history: `edit\undo`, `edit\redo`, `edit\paste`, `edit\save`.

`subflows\switch_to` and `subflows\switch_back` change the open subflow, not
project data.  `edit\copy_to_clipboard` copies an action but does not change
the project.

## Command catalog

### Actions

| Command | Syntax | What it does |
| --- | --- | --- |
| `actions\add` | `actions\add\<action name>\<setting>=<value>` | Add an action to the end of the workflow, inside a block, or beside another action with `parent=`, `under=`, or `above=`. |
| `actions\execute` | `actions\execute\<action name>\<setting>=<value>` | Build one action without saving it and run it in the current browser. |
| `actions\edit` | `actions\edit\<id>\<setting>=<value>` | Change what a saved action does. |
| `actions\delete` | `actions\delete\<id>` | Take an action out of the workflow. |
| `actions\pop` | `actions\pop\<id>` | Keep the action in the project library without running it. |
| `actions\parent` | `actions\parent\<child id>\<parent id>` | Put an action inside another one. |
| `actions\unparent` | `actions\unparent\<id>` | Take an action out of the one that holds it. |
| `actions\move_above` | `actions\move_above\<id>\<target id>` | Put an action just above another one, in the same block. |
| `actions\move_under` | `actions\move_under\<id>\<target id>` | Put an action just under another one, in the same block. |

### Variables

| Command | Syntax | What it does |
| --- | --- | --- |
| `variables\add` | `variables\add\path=<path>\type=<type>\value=<value>` | Add a variable or container item at a path. |
| `variables\edit` | `variables\edit\<name>\value=<value>\rename=<new name>` | Give a variable another value or name. |
| `variables\delete` | `variables\delete\<name>` | Take a variable out of the project. |
| `variables\parent` | `variables\parent\<name>\<parent variable>` | Put a variable inside a dictionary or list variable. |
| `variables\unparent` | `variables\unparent\<name>` | Take a variable out of the one that holds it. |
| `variables\move_above` | `variables\move_above\<name>\<target name>` | Put a variable just above another one. |
| `variables\move_under` | `variables\move_under\<name>\<target name>` | Put a variable just under another one. |
| `variables\promote` | `variables\promote\<name>\rename=<new name>` | Make a transient value a normal reusable variable. |

### Edit

| Command | Syntax | What it does |
| --- | --- | --- |
| `edit\undo` | `edit\undo` | Undo the last action or variable change. |
| `edit\redo` | `edit\redo` | Put back the last change that was undone. |
| `edit\save` | `edit\save` | Write the current project to disk. |
| `edit\copy_to_clipboard` | `edit\copy_to_clipboard\<id>` | Copy an action and everything inside it. |
| `edit\paste` | `edit\paste`, `edit\paste\parent=<id>`, `edit\paste\under=<id>`, or `above=<id>` | Paste the copied action at the end, inside a block, or above or under another action. |

### Settings

| Command | Syntax | What it does |
| --- | --- | --- |
| `settings\set` | `settings\set\<setting>=<value>` | Set the project name, lock, browser, profile, default selector, automatic runs, failure behavior, or subflow call behavior. |

### Subflows

| Command | Syntax | What it does |
| --- | --- | --- |
| `subflows\switch_to` | `subflows\switch_to\<subflow>` | Open one of this project's subflows in the editor. |
| `subflows\switch_back` | `subflows\switch_back` | Leave the open subflow and return to the project. |
| `subflows\new` | `subflows\new\<name>` | Add an empty subflow to this project. |
| `subflows\extract` | `subflows\extract\<name>\<first id>[\<last id>]` | Move actions into a new subflow and put a call to it in their place. |
| `subflows\rename` | `subflows\rename\<subflow>\<new name>` | Give one of this project's subflows another name. |
| `subflows\delete` | `subflows\delete\<subflow>` | Remove one of this project's subflows. |

### Run

| Command | Syntax | What it does |
| --- | --- | --- |
| `run\action` | `run\action\<action or block id>` | Run a saved action or block without changing the project. |
| `run\document` | `run\document` | Run the open project or subflow from the top. |
| `run\stop` | `run\stop` | Stop the current run without changing the project. |

## Knowing the exact settings

Call `help` with no arguments to list the command groups.  Call
`help(query="click")` or `help(group="Browser")` to search the action catalog
for names, groups, and one-line summaries.  Call `help(id=...)` for a
command's syntax, ordered steps, settings, examples, and a ready-to-run line.

`id` is a command id, not an action name.  For the three action commands,
pass the action name in `action`:

```json
{"id": "actions\\execute", "action": "Press_Element"}
```

In a JSON tool argument the command id is a JSON string, so its one backslash
is written as `\\` in the JSON source. The parsed value is
`actions\execute`. Command lines and help text always show the parsed value
with one backslash; never type two backslashes into a command line.

Use `id=actions\execute` to run the action now, `id=actions\add` to save it,
or `id=actions\edit` with an action id.  An action name passed as `id` (for
example `Wait` or `Open_URL`) is explained as an action and shown with both
the execute and add command lines; it is never run as a command.  The result
is generated from the action registry, so the settings and the example
command cannot drift from the editor.

Element actions accept the canonical keys:

```text
locator_strategy=CSS Selector
locator_value=#submit
```

The shorthand `by=css` and `selector=#submit` means the same thing.  Other
strategy spellings such as `by=xpath`, `by=id`, or `by=name` are accepted too.

## Browser action cookbook

Use `actions\execute` for transient browser work.  Add the same action with
`actions\add` to save it in the project.

| Goal | Action | Example line |
| --- | --- | --- |
| Open a page | `Open_URL` | `actions\execute\Open_URL\url=https://example.com` |
| Click an element | `Press_Element` | `actions\execute\Press_Element\by=css\selector=#submit` |
| Type text | `Type_Text` | `actions\execute\Type_Text\by=id\selector=email\text=me@example.com` |
| Select an option | `Select_Dropdown_Option` | `actions\execute\Select_Dropdown_Option\by=id\selector=country\option=Canada` |
| Hover | `Hover_Over_Element` | `actions\execute\Hover_Over_Element\by=css\selector=.menu` |
| Double-click | `Double_Click_Element` | `actions\execute\Double_Click_Element\by=css\selector=.row` |
| Right-click | `Right_Click_Element` | `actions\execute\Right_Click_Element\by=css\selector=.row` |
| Press a key | `Press_Key` | `actions\execute\Press_Key\by=css\selector=#search\key=ENTER` |
| Wait for an element | `Wait_for_Element_Visible` | `actions\execute\Wait_for_Element_Visible\by=css\selector=#result` |
| Switch into a frame | `Switch_to_Frame` | `actions\execute\Switch_to_Frame\frame=0` |
| Leave a frame | `Switch_to_Parent_Frame` | `actions\execute\Switch_to_Parent_Frame` |
| Accept a dialog | `Accept_Alert` | `actions\execute\Accept_Alert` |
| Dismiss a dialog | `Dismiss_Alert` | `actions\execute\Dismiss_Alert` |
| Open a tab | `Open_New_Tab` | `actions\execute\Open_New_Tab` |
| Switch tabs | `Switch_Tab` | `actions\execute\Switch_Tab\index=1` |

Read the page before acting when the target is not obvious.  Before a
`dom` or `text` element probe, call `thought` with the element name, the
candidate selector or visible text, and the match you expect; do not probe
silently or with a generic "inspect the page" thought.

```json
{"op": "dom"}
{"op": "dom", "selector": "#submit", "selector_type": "css"}
{"op": "text"}
{"op": "frames"}
{"op": "dialog"}
```

`browser_read` also supports `url`, `wait`, `tabs`, `downloads`, and
`screenshot`.  When the DOM or visible text does not identify the target, take
a screenshot; if the model can see images, the screenshot is the fastest way
to choose or confirm a selector on a heavily obfuscated page.  Use `run_log`
after a failed run to see the failed action id and its error.

## Transient versus saved

Transient: check one interaction without touching the project.

```text
actions\execute\Press_Element\by=css\selector=#submit
```

Saved: add the interaction, then verify the saved work.

```text
actions\add\Press_Element\by=css\selector=#submit
run\action\<new action id>
run\document
```

`actions\execute` does not assign an action id, insert into the project, or
create undo history.  It also cannot place an action, so `parent=`, `under=`,
and `above=` are refused.  Blocks and structural actions must use
`actions\add` and then `run\action`.

## Errors and recovery

- Unknown command or action: read the nearest name and the `help query=` hint.
  If an action name was passed as `id`, help explains it and gives the exact
  execute and add lines. After two failed lookups, call `ask_user` instead of
  guessing again.
- Unknown setting: read the allowed settings and the action schema from
  `help`.
- `project search` is project-only. If it finds nothing, use `help query=` to
  search the action library.
- Missing required value: follow the ordered steps in `help`. An `add` or
  `edit` may still create an unfinished card; the result names the missing
  required keys and points to `help(id="actions\edit")`.
- Failed run: read `run_log`, then inspect the failed action id.
- A transient execute that cannot make progress stops the run.  Call
  `ask_user` when the page state and the target are still ambiguous.

## Safety

- `run_command` is thought-reminded: the assistant states what it is about to
  do before a state-changing command. A missing or failed thought returns a
  reminder but does not drop the command.
- Dangerous actions (shell, Python, API, JavaScript, and filesystem writes)
  are denied by default.  Enabling a capability still asks before a run.
- A capability approval is per command, action, and selector.  It never turns
  into a blanket auto-approval.
