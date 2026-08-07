# WebStudio Release Notes — Single Built-in Browser

## Overview

This release completes the browser hardening effort (phases B0–B8). WebStudio
now uses the embedded WebKitGTK browser as its only browser backend. All
external Selenium browser support has been removed from the project tree.

## What changed

### XDG paths and a stricter Flatpak sandbox

- Application settings, projects, subflows, browser profiles, caches, run
  reports, journals and run scratch files now follow the XDG Base Directory
  specification instead of hard-coded `~/.config` and `~/.cache` paths.
- The first launch copies durable data from the old `~/.config/webstudio`
  tree into the new locations and rewrites recent-project paths.  The old
  files stay in place as a backup.  Large files use copy-on-write clones where
  the filesystem supports them, so the copy is nearly instant on btrfs and
  XFS.  Browser working copies, project asset caches and run scratch files are
  rebuilt instead of copied.
- The Flatpak manifest no longer grants full host filesystem access.  Desktop,
  Documents and Downloads remain available to the `Save_to_Disk` and
  `Load_from_Disk` actions, and a read-only transitional permission lets the
  first launch import the old configuration.
- Removed the unused GeckoDriver module and binary, the old app-directory
  permission, and the unnecessary NetworkManager system-bus permission.

### External browser support removed (B7)

- Deleted `webstudio/browser/external/` — the Selenium Chrome/Firefox driver
  and compatibility shims are gone.
- Deleted `webstudio/browser/profiles/discovery.py` — external browser
  scanning and profile import are gone.
- Deleted `webstudio/browser/ui/import_from_browser.py` — the "Import from
  Browser" dialog is gone.
- Removed `init_selenium_driver` from `webstudio/browser/__init__.py`.
- Removed the Selenium fallback from `webstudio/browser/compat.py`
  (`ActionChains` now uses only built-in driver methods).
- Removed `create_host_browser_wrapper()` from `webstudio/utils/host.py`.
- Removed `selenium==4.52.0` from `webstudio/requirements.txt`.
- Removed the `python3-selenium` module from
  `webstudio/python-modules.json` (Flatpak manifest).
- Removed `selenium` from the `.desktop` Keywords.

### Normal-project Configure now built-in only (B5/B7)

- The Configure dialog shows only `Built-in Profile` and `Default Selector`.
- The browser selector, external profile import flow, and Flatpak override
  helper are no longer on the page.
- Projects still keep their profile and default locator method choices.

### Legacy project migration (B5)

- Projects saved with Chrome, Firefox, or Flatpak browser choices load and run
  with the built-in browser automatically.
- External-only fields (`browser_app_id`, `browser_exec`, `profile`) are
  stripped on load and save; `builtin_profile` and `default_selector` are
  preserved or fall back to `Default`/`XPath`.

### Headless / CLI execution (B6)

- `python3 -m webstudio.cli run <project>` runs a project headlessly using
  only the built-in WebKitGTK browser.
- `--var NAME=VALUE` sets runtime variables; `--timeout SECONDS` sets a run
  deadline; `--offscreen` uses GTK offscreen mode for systems without a
  display compositor.
- GTK-dependent imports are lazy, so `--help` works without GTK.

### Recorder feature parity (B5/B8)

- Recorded actions now show match count and visibility in log messages and
  toasts (e.g. "Recorded click on #btn (1 match · Visible)").
- The eyedropper clipboard toast includes match info (e.g. "Copied CSS
  Selector to clipboard: .btn (1 match · Visible)").
- Recorder feature parity with the browser action catalog:
  - Double-click → `Double_Click_Element`
  - Right-click → `Right_Click_Element`
  - Hover → `Hover_Over_Element`
  - Drag-and-drop (dragstart + drop) → `Drag_and_Drop_Element`
  - File input → `Upload_File` (with placeholder `@upload_file`)

### Recorder settings (B8)

- A new *Recorder* page in Preferences lets users choose which action types
  the recorder ignores (stored as `recorder_ignore_actions` in project
  config).  Ignored actions are still performed when recording but are not
  written into the project.
- Recorded actions are added through the command engine
  (`actions\\add`), so undo state and validation behave exactly like actions
  added from the palette.

### Action catalog cleanup

- Removed `Open_New_Window`: the built-in browser uses tabs, and old projects
  are migrated to `Open_New_Tab` automatically.
- `Maximize_Window`, `Minimize_Window`, `Fullscreen_Window`, and
  `Set_Window_Size` are no longer offered in the catalog.  They remain
  runtime-only so existing projects still open and run.
- The remaining cookie actions now live in the **Browser - Cookies** group.

### Headless project runs (B8)

- The project manager no longer has a browser panel.  Projects run
  headlessly through a hidden `HeadlessWindow`.
- The manager run surface shows only the run journal and the shared status
  bar.  There is no duplicate actions list.
- The journal is collapsed by default, header included, so the bottom bar
  stays compact; the expand button reveals the full timeline.
- A failed run keeps the browser session alive and offers the same Retry and
  Skip controls as the editor.  The red Stop Automation button stays available
  so the run can still be abandoned.  The status bar is built once in
  `webstudio/ui/shell/status_bar.py` and reused by both windows.
- The project row that is currently running pulses with the editor's
  `.running-action` styling.

### Subflow documentation and AI editing

- Subflow projects now carry a description and an optional description for
  every exposed input.  Both appear in Configure and in the Subflow Library,
  and are saved in the project archive (schema version 6).  The subflow
  description is a multi-line editor, so it can explain a whole workflow.
- Configure still chooses which variables `Call_Subflow` exposes; each exposed
  variable now has its own description field.
- Protected subflows show a "Protected" badge in the Subflow Library.  Users
  can still open and edit them there; protection only stops the command engine
  and AI from opening them.
- New AI tools:
  - `list_subflows` lists installed subflows with descriptions, protection
    state, and documented inputs.
  - `get_subflow_documentation` returns a subflow's description, documented
    inputs and defaults, outputs, action count, and whether it can be edited.
- New palette and AI commands:
  - `subflows\switch_to\<name>` opens an unprotected subflow in the editor.
  - `subflows\switch_back` returns to the project the subflow was opened from.
  - Protected subflows are refused by the switch command.
- While a subflow is open, `settings\set` also accepts
  `subflow_description`, `subflow_protected`, `subflow_inputs`, and
  `subflow_input_description`.  On a normal project these keys are refused,
  so existing `settings\set` behavior is unchanged.

## What still works

All browser actions run on the built-in browser:

- Navigation, tabs, page state (title, URL, source)
- Element lookup: CSS, XPath, ID, class, name, tag, link text, partial link
  text
- Shadow DOM: Shadow CSS and Shadow Text across open shadow roots
- Same-origin frames: full traversal; cross-origin frames raise a documented
  error
- Click, type, key input, hover, double-click, right-click, drag-and-drop
- Select, checkbox, and radio controls
- Alerts, confirms, prompts
- File upload from run/project asset scope
- Browser-triggered downloads: wait, stage, save, cancel
- Cookies: add/read/delete/delete-all through WebKit's CookieManager
- Screenshots: visible viewport, full page, element
- Built-in profile isolation: separate cookies and site data per profile
- JavaScript: sync results, async promises, timeouts, rejections, cancellation
- Network idle: best-effort fetch/XHR tracking

## What is intentionally not supported

- Cross-origin frame automation (WebKitGTK does not expose a supported
  mechanism; documented as a limit)
- Multiple-file uploads (one file per input)
- Native HTML5 drag-and-drop data transfer
- OS-level browser windows (built-in browser uses the panel's tab strip)
- DevTools, console logs, network interception, CDP
- Parallel browser sessions

## Migration

No user action is required. Existing projects open with the built-in browser
regardless of the browser they were last configured with. Profile bundles
(`.wsp` / `.webstudio` with `profile/*.wsp`) continue to work as built-in
profiles.

### No more Selenium anywhere

- No production module imports `selenium`.
- No test requires Selenium.
- `rg "selenium|browser.external|HAS_SELENIUM"` finds no production code.
