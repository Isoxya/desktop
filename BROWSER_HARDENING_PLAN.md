# WebStudio built-in browser hardening plan

Status: complete (Phases B0-B8 complete)  
Scope: make the embedded WebKitGTK browser the only browser backend  
Related plan: Phase 5 of `AUTOMATION_HARDENING_PLAN.md`

## 1. Objective

Retire external Selenium browser support and make the built-in browser good
enough for every browser action WebStudio offers.

This is not an attempt to reproduce the entire Selenium API. The target is:

1. Every WebStudio browser action works on the built-in browser.
2. The action layer contains no backend-specific branches.
3. Upload, download, async JavaScript, shadow DOM, cookies, screenshots,
   profiles, and headless runs are handled by the built-in browser.
4. Existing projects and bundles continue to load.
5. Selenium, external drivers, and external browser settings can be deleted
   without losing supported workflows.

The built-in browser is a WebKitGTK `WebView` inside the application. It is not
a WebDriver implementation. The plan therefore combines WebKitGTK APIs for
browser-level work with page-side JavaScript for DOM work.

## 2. Why this work is needed

The current built-in browser covers most of the daily action catalog:

- navigation and page state;
- tabs, frames, alerts, and prompts;
- element lookup, extraction, click, typing, key input, hover, double click,
  right click, and drag and drop;
- same-origin iframe traversal;
- synchronous JavaScript;
- cookies with limitations;
- visible-viewport screenshots;
- one embedded browser session with tabs and built-in profiles.

The built-in browser now matches or documents every gap that existed at the
start of this effort:

- file uploads — works from run/project asset scope (B4);
- browser-managed downloads — await, stage, save, cancel (B4);
- asynchronous JavaScript — sync/async with timeout/rejection/cancellation (B2);
- cross-origin iframes — documented as unsupported, precise `NoSuchFrameException`
  (B3);
- open shadow roots — Shadow CSS and Shadow Text strategies (B3);
- network-idle detection — fetch/XHR tracker plus WebKit load state (B2);
- reliable cookie mutation — add/read/delete/delete-all through CookieManager (B4);
- element and full-page screenshots — Visible Viewport, Full Page, Element (B4);
- headless execution — hidden GTK window, CLI entry point, offscreen mode (B6);
- DevTools, logs, network interception, protocol APIs — deferred (out of scope);
- native/trusted input events — synthetic DOM events documented (B3).

Dropping external browsers without closing the important gaps would make
existing automations fail. The hardening work must therefore happen first.

## 3. Definition of done

The external backend can be removed only when all of the following are true:

- `Upload_File` works without Selenium.
- A browser-triggered download can be awaited and saved.
- `Execute_JavaScript` can save sync results.
- `Execute_Async_JavaScript` works on the built-in browser, including timeout
  and rejection handling.
- Open shadow roots can be queried.
- Cookies can be read, added, and deleted through the WebKit cookie manager.
- Same-origin frames remain fully supported.
- Cross-origin frame behavior is either implemented through a supported
  WebKitGTK mechanism or documented as unavailable.
- A selector tester can validate a locator against the live page.
- Headless CLI runs use the built-in browser, not Selenium.
- Every project configured for an external browser migrates to the built-in
  browser on load.
- The application no longer imports `selenium` or creates Selenium drivers.
- The external browser modules, shims, and settings are removed.
- Existing automation, subflow, AI, bundle, and UI tests still pass.

## 3.1 Browser capability matrix

| Capability | Status | Phase delivered | Notes |
|---|---|---|---|
| Navigation (back/forward/refresh) | Existing | B0 | WebKit navigation API |
| Page title / URL / source | Existing | B0 | DOM and WebKit properties |
| CSS / XPath / ID / class / name / tag / link-text locators | Existing | B2 | `webstudio.browser.locators` |
| Typing / key combinations / clear / focus / submit | Existing | B0 | Synthetic DOM events |
| Hover / double click / right click / drag-and-drop | Existing | B0 | Built-in ActionChains |
| Select / checkbox / radio controls | Existing | B0 | Native `<select>` and form elements |
| Alerts / confirms / prompts | Existing | B0 | Dialog broker holds dialogs during runs |
| Same-origin nested frames | Existing | B3 | Frame path traversal |
| Cross-origin frames | Documented limit | B3 | `NoSuchFrameException`; WebKitWebProcessExtension not shipped |
| Open shadow roots | Existing | B3 | Shadow CSS / Shadow Text strategies |
| Closed shadow roots | Documented limit | B3 | Unobservable from page JavaScript |
| Dynamic element waits | Existing | B2 | WebDriverWait + expected conditions |
| Sync JavaScript | Existing | B2 | Result-bearing `execute_script` |
| Async JavaScript | Existing | B2 | `execute_async_script` with promise/callback/timeout/cancellation |
| Network idle | Existing | B2 | fetch/XHR tracker + readyState; best effort |
| File upload | Existing | B4 | File-chooser interception; run/project asset scope |
| File download | Existing | B4 | Native download lifecycle; `__downloads__` staging |
| Cookies (add/read/delete/delete-all) | Existing | B4 | `WebKit.CookieManager` per profile |
| Secure/HttpOnly/sameSite/expiry/domain/path cookies | Existing | B4 | Round-trip through CookieManager |
| Visible Viewport screenshot | Existing | B4 | WebKit snapshot VISIBLE |
| Full Page screenshot | Existing | B4 | WebKit snapshot FULL_DOCUMENT |
| Element screenshot | Existing | B4 | Scroll into view + GdkPixbuf crop |
| Built-in profile isolation | Existing | B4 | Separate NetworkSession, data dir, cookies.sqlite |
| Selector tester | Existing | B5 | Live page probe; no browser start/navigate/mutate |
| Headless / CLI execution | Existing | B6 | Hidden GTK window; `python3 -m webstudio.cli run` |
| Offscreen mode | Existing | B6 | `WEBSTUDIO_HEADLESS_OFFSCREEN=1` |
| External browser (Chrome/Firefox/Selenium) | Removed | B7 | No import, driver, settings, or UI |
| DevTools / logs / network interception | Deferred | — | Out of scope |
| Native / trusted input events | Documented | B3 | Synthetic DOM events; `isTrusted` not guaranteed |

## 4. Architectural principles

### 4.1 One browser contract

Keep the existing Selenium-shaped method names during the transition because
the action modules already use them. Make `BuiltinBrowserDriver` the primary
implementation and slowly stop thinking of it as a Selenium substitute.

After removal:

- no imported `selenium` classes;
- no `HAS_SELENIUM` branches;
- no `IS_BUILTIN` branches in action code;
- no external driver initialization;
- no external browser type in project settings.

### 4.2 Use the right layer for each feature

- **WebKitGTK APIs:** window/tab lifecycle, file chooser, downloads, cookie
  store, data directories, screenshots, page loading, permissions, and
  headless/offscreen operation.
- **Page JavaScript:** locators, DOM queries, shadow-root traversal, element
  properties, synthetic input, text insertion, custom waits, and network
  instrumentation.
- **Application runtime:** cancellation, variable storage, VFS paths,
  redaction, run journals, and action-level errors.

### 4.3 Preserve the GTK main-loop rules

The browser driver currently marshals work onto the GTK main loop with a
job bridge. Keep that model:

- worker threads never touch WebKit or GTK directly;
- wait loops pump or yield to the main loop;
- Stop requests interrupt pending bridge jobs;
- every browser call has a bounded timeout;
- a failed callback cannot leave an action blocked forever.

### 4.4 All downloads and uploads go through VFS

- Uploads use a path explicitly chosen by the user or a project/run asset.
- A page cannot choose an arbitrary local file for upload.
- Downloads write into a run-scoped directory unless the user explicitly
  chooses a Save path.
- Cleanup follows the existing run/VFS lifecycle.
- A page cannot cause a file to be written outside the approved directories.

## 5. Workstreams

The work is ordered so the risky browser APIs are proven before Selenium is
removed.

### Phase B0 — Audit and inventories

Deliverables:

- Complete inventory of Selenium usage:
  - `webstudio/browser/external/`;
  - `HAS_SELENIUM` imports;
  - `IS_BUILTIN` branches in actions;
  - `ActionChains`, `Select`, `WebDriverWait`, and expected-condition users;
  - Selenium-specific settings and profile paths;
  - CLI and packaging references.
- Complete action matrix:
  - action;
  - current built-in support;
  - missing capability;
  - risk;
  - replacement approach.
- Identify tests that currently assume Selenium or mocks.
- Record legacy project keys that must be normalized:
  - `browser`;
  - `browser_type`;
  - `browser_app_id`;
  - `browser_exec`;
  - `builtin_profile`;
  - any CLI/browser-related settings.

Acceptance:

- No browser action is missing from the matrix.
- Every external-only feature has a decision: implement, replace, or document
  as unsupported.

### Phase B1 — Driver contract and core reliability

Work:

- Keep a single `BuiltinBrowserDriver` entry point.
- Move reusable Selenium-like helpers out of `browser/external/shims.py` into an
  internal browser module:
  - `By`;
  - `Keys`;
  - `WebDriverWait`;
  - expected conditions;
  - `Select`;
  - action-chain equivalents used by the action catalog.
- Replace `HAS_SELENIUM` imports in `actions/runtime/browser.py` with the
  internal helpers.
- Remove per-action `IS_BUILTIN` branches:
  - double click;
  - context click;
  - hover;
  - drag and drop;
  - any future backend-specific branch.
- Improve stale-element behavior:
  - navigation invalidates element references predictably;
  - cross-tab references fail with a specific error;
  - removed DOM nodes raise a stale-element error.
- Improve timeout and error mapping:
  - JavaScript failure;
  - load failure;
  - invalid selector;
  - missing frame;
  - blocked file upload;
  - unsupported backend feature.
- Make Stop/cancel reliable while:
  - a page is loading;
  - a wait is polling;
  - a script is running;
  - a dialog is pending.

Acceptance:

- Action code has no Selenium imports.
- Every existing browser action passes its local integration tests on the
  built-in driver.
- Stop and timeout tests do not leave the GTK loop or driver stuck.

### Phase B2 — JavaScript, waits, and locators

Work:

- Result-bearing synchronous JavaScript:
  - add `save_to`;
  - return JSON-safe values;
  - preserve element references where possible;
  - report unsupported values with a clear error.
- Add async JavaScript support:
  - run a page-side async bridge;
  - await promises or poll a script result slot;
  - enforce the action timeout;
  - propagate rejections and cancellation;
  - validate the chosen mechanism with a WebKitGTK spike before building UI
    around it.
- Add `Wait_for_Condition`:
  - JavaScript predicate;
  - poll interval;
  - timeout;
  - optional save-to result.
- Add `Wait_for_Network_Idle`:
  - track fetch/XHR activity with an injected document-start user script;
  - combine with WebKit load state;
  - describe the best-effort nature in the action notes;
  - never claim to observe traffic that bypasses page JavaScript.
- Leave existing element, URL, title, and page-load waits intact.
- Keep all locator strategies in one mapping shared by actions and the browser
  driver.
- Verify select/checkbox/typing behaviour against local HTML forms.

Acceptance:

- Sync JavaScript results can be used by expressions.
- Async scripts time out cleanly on a never-resolving promise.
- A JS exception is reported as an action failure, not a stalled run.
- Network-idle waits complete for local fetch/XHR fixtures.

### Phase B3 — Shadow DOM and frames

Work:

- Add open-shadow-root traversal:
  - recursive query across shadow roots;
  - `Shadow CSS`;
  - `Shadow Text`;
  - optional `Shadow XPath` if it can be made predictable.
- Keep closed shadow roots explicitly unsupported.
- Keep same-origin iframe traversal working.
- Add frame tests for:
  - index;
  - name/id;
  - element target;
  - nested same-origin frames;
  - parent frame;
  - top-level content.
- Investigate cross-origin frame automation:
  - try a supported WebKitGTK mechanism, such as a web-process extension if the
    installed WebKitGTK version provides one;
  - if no supported mechanism exists, keep the current clear error and
    document the limitation;
  - do not route cross-origin frames through a hidden external browser.

This cross-origin decision is a release gate because dropping Selenium makes it
visible to users.

Acceptance:

- Open shadow roots can be queried by CSS and text.
- Same-origin frame traversal is covered by regression tests.
- Cross-origin frames either have a working supported path or a documented
  limitation with a clear action error.

Implementation notes:

- `Shadow CSS` searches a CSS rule across the document and every nested open
  shadow root. `Shadow Text` matches exact normalized visible text across the
  same roots and returns the deepest matching element. Closed shadow roots are
  not observable and are documented as unsupported.
- The live suite covers frame index, name/id, element target, nested frames,
  parent-frame return, top-level content, and cross-origin rejection.
- WebKitGTK 2.54.1 exposes the `WebKitWebProcessExtension` API. WebStudio does
  not ship a native web-process extension, so cross-origin frames still fail
  with the existing precise `NoSuchFrameException`. Adding that native bridge
  is a separate packaging project; no Selenium fallback is used.

### Phase B4 — Browser features

#### File upload

- Handle the WebKitGTK file chooser request.
- Add a driver-level upload API that receives a resolved file path.
- Change `Upload_File` to use that API instead of typing a path into a file
  input.
- Support project assets and VFS paths.
- Ensure the chooser cannot select arbitrary files outside the approved path.
- Cover hidden file inputs and multiple-file inputs if the action supports them.

Implementation notes:

- The built-in driver answers WebKit's `run-file-chooser` request with one
  approved path, so no picker opens during an automation upload. Outside an
  automation upload the same view keeps its normal file chooser.
- `Upload_File` only accepts files inside the run's virtual filesystem or the
  active project's asset cache. Absolute paths outside those roots are rejected
  before the browser runs; use `Load_from_Disk` to stage any other file.
- Hidden file inputs work. The action verifies that WebKit attached the new
  file list before it returns, so the next action cannot race the assignment.
- Single-file inputs are covered now. Multiple-file inputs remain a later
  extension because the action exposes one file variable.

#### Downloads

- Connect to WebKitGTK's download lifecycle.
- Create a run-scoped download directory.
- Add:
  - `Wait_for_Download`;
  - `Save_Download`;
  - completion, failure, and cancellation handling.
- Keep `Save_Element` for simple URL downloads.
- Make browser-triggered downloads available to expressions and run reports.

#### Cookies

- Use the WebKit cookie manager for:
  - `get_cookies`;
  - `get_cookie`;
  - `add_cookie`;
  - `delete_cookie`;
  - `delete_all_cookies`.
- Preserve `httpOnly`, `secure`, `sameSite`, domain, and expiry fields where
  WebKit exposes them.
- Scope all operations to the active profile/session.
- Remove the JavaScript `document.cookie` fallback as the primary path.

#### Screenshots

- Keep visible-viewport screenshots.
- Add element screenshots if WebKitGTK supports region capture.
- Add full-page capture by resizing/stitching only if it is reliable and safe.
- Ensure screenshot paths use VFS and run-report conventions.

#### Profiles and sessions

- Retain the built-in profile library.
- Ensure each profile uses its own WebKit data directory/cookie store.
- Define whether named browser sessions are required:
  - if yes, implement named sessions with one active driver at a time;
  - if no, keep tabs plus profile switching and document the difference.
- Do not add true parallel browser sessions in this phase unless a concrete
  workflow requires it.

Implementation notes:

- Downloads use the profile session's `download-started` signal and a
  run-scoped `__downloads__` staging directory. `Wait_for_Download` copies a
  completed transfer into the run; `Save_Download` moves it to a chosen run
  path. The `decide-destination` filename is applied without racing WebKit's
  data stream, failed transfers map to `download_failed`, and quitting cancels
  pending transfers and removes staging files.
- Cookies go through `WebKit.CookieManager`, including Secure/HttpOnly reads
  that `document.cookie` cannot see. Delete-all iterates the manager so
  HttpOnly cookies no longer survive.
- Screenshots support the visible viewport, the full scrollable document, and
  one element (scrolled into view and cropped from a viewport snapshot).
- Each built-in profile owns a separate `WebKit.NetworkSession`, data
  directory, cache directory, and `cookies.sqlite` store. Named parallel
  sessions remain deferred; one active driver switches tabs and profiles.
- Multiple-file uploads, native HTML5 drag/drop, and true OS-level browser
  windows remain documented limitations rather than B4 blockers.

Acceptance:

- Upload works from local fixtures with no file chooser dialog.
- A click-triggered download can be awaited and saved.
- Cookie flags survive a set/get round-trip where WebKit exposes them.
- A page screenshot and an element screenshot can be written through VFS.
- Switching built-in profiles does not mix cookies or site data.

### Phase B5 — Selector tester and action UI

Work:

- Add a selector tester to the locator editor:
  - run against the active live page;
  - show match count;
  - show first-match text;
  - show visibility;
  - show backend-specific errors.
- Do not start a browser, navigate, or mutate the page from the tester.
- Update action descriptions:
  - remove "requires an external browser";
  - describe same-origin and cross-origin frame limits;
  - describe download/upload scope;
  - describe network-idle limits.
- Update tooltips and error text in Settings and Configure.
- Remove external browser options from normal-project Configure:
  - browser selector;
  - profile-source controls;
  - Flatpak browser helper settings.
- Keep Default Selector and built-in profile controls.
- Normalize legacy project configs on load:
  - external browser choice becomes built-in;
  - unsupported profile fields are ignored safely;
  - no old-project load failure.
- Update subflow Configure if its hidden browser/profile assumptions change.

Acceptance:

- A user can test a locator before running the action.
- A project saved with Chrome or Firefox opens and runs with the built-in
  browser without manual cleanup.
- Subflow Configure remains correct and still hides browser-specific controls.

B5 implementation notes:

* `webstudio.browser.locator_probe` uses an active run driver when one exists
  (including its frame context) and otherwise probes the selected WebView
  directly, so the tester never attaches a temporary driver.
* Locator fields in the schema editor gain a read-only Test button and result
  row showing match count, first-match tag/text, visibility, and the backend's
  selector error.
* `normalize_project_config` runs on project load and save. External browser
  names, `profile`, `browser_app_id`, and `browser_exec` become the built-in
  browser plus its `builtin_profile`; invalid selector names fall back to
  `XPath`.
* Normal-project Configure keeps `Built-in Profile` and `Default Selector`
  only. The browser selector is hidden, external profile import is not offered
  through that page, and the Flatpak helper is no longer added to the page.
* The recorder and eyedropper now use `probe_locator`/`describe_probe` to
  validate locators against the live page: recorded actions show match count
  and visibility (e.g. "Recorded click on #btn (1 match · Visible)"), and the
  eyedropper includes match info in its clipboard toast (e.g. "Copied CSS
  Selector to clipboard: .btn (1 match · Visible)").
* The recorder now has feature parity with the browser action catalog:
  double-click, right-click, hover, drag-and-drop, and file input events are
  all recorded as their corresponding actions (`Double_Click_Element`,
  `Right_Click_Element`, `Hover_Over_Element`, `Drag_and_Drop_Element`,
  `Upload_File`).
* Recorder settings: a new *Recorder* page in Preferences lets the user choose
  which action types the recorder ignores (stored application-wide in
  `recorder_preferences`, never in a project file).  Ignored actions are still
  performed but are not written into the project when recording.
* The project manager runs browser projects headlessly — no browser panel is
  shown in the manager UI.  When a project is played, it runs through a
  hidden `HeadlessWindow` and the run surface shows only the run journal and
  the shared status bar (no duplicate actions list).  The journal is collapsed
  by default, header included, so the bottom bar stays compact; expanding it
  reveals the full timeline.  A failed run keeps the browser session alive and
  shows the same Retry/Skip recovery controls as the editor, while the red
  Stop Automation button remains available to abandon the run.  The running
  project's row pulses with the editor's `.running-action` styling.
  The status bar is built by `webstudio/ui/shell/status_bar.py`, the single
  builder used by both the editor and the manager, so pause/stop/play-again,
  recovery buttons, labels, and CSS cannot drift between the two windows.
  Recorded actions are added through the command engine (`actions\\add`) so
  undo state and validation behave exactly like actions added from the
  palette.

### Phase B6 — Headless and CLI browser path

This phase is required before Selenium can be removed, because the Phase 8 CLI
must not fall back to an external browser.

Work:

- Spike WebKitGTK without the main application window:
  - hidden GTK window;
  - offscreen window;
  - or documented `xvfb-run` execution.
- Add a `HeadlessWindow` implementation that satisfies the runtime protocol:
  - `check_pause_and_stop`;
  - `ui_queue`;
  - `active_driver`;
  - `active_process`;
  - driver shutdown.
- Reuse the same `BuiltinBrowserDriver` implementation.
- Ensure browser tabs, JavaScript, waits, uploads, downloads, cookies,
  screenshots, and profiles work with no visible app panel.
- Handle `SIGINT` and `SIGTERM` as normal stop requests.
- Clean temporary profile data and download directories on exit.
- Keep browser initialization failure messages actionable:
  - missing WebKitGTK;
  - no display and no offscreen support;
  - profile lock/in-use errors.

Acceptance:

- The CLI can run a browser workflow using only the built-in browser.
- `xvfb-run` is either unnecessary or documented as the supported headless
  environment.
- No CLI path imports `webstudio.ui`, GTK application windows, or Selenium.

B6 implementation notes:

* `webstudio.browser.headless.HeadlessWindow` is a hidden GTK window hosting
  one or more WebKit views in an Adw.TabView.  It satisfies the runtime
  protocol (`ui_queue`, `active_driver`, `check_pause_and_stop`,
  `create_browser_tab`, `start`, `stop`) without opening any visible window.
* `webstudio.cli` provides `python3 -m webstudio.cli run <project>` with
  `--var`, `--timeout`, and `--offscreen` options.  GTK-dependent imports are
  lazy so `--help` works without a working GTK stack.
* The headless path reuses `BuiltinBrowserDriver` directly — no new driver
  implementation, no Selenium fallback.
* SIGINT/SIGTERM are treated as stop requests via `install_signal_handlers`.
* GTK offscreen mode (`WEBSTUDIO_HEADLESS_OFFSCREEN=1`) avoids needing a
  display compositor on servers and CI.

### Phase B7 — Remove external browser support

Status: complete.

Work performed:

- Deleted `webstudio/browser/external/` (Selenium driver, shims).
- Deleted `webstudio/browser/profiles/discovery.py` (external browser scanning/profile import).
- Deleted `webstudio/browser/ui/import_from_browser.py` (Import from Browser dialog).
- Deleted `create_host_browser_wrapper()` from `webstudio/utils/host.py` and its export from `webstudio/utils/__init__.py`.
- Removed Selenium fallback from `webstudio/browser/compat.py` (`_selenium_action_chains`, `ActionChains._dispatch`).
- Removed `init_selenium_driver` export from `webstudio/browser/__init__.py`.
- Removed external browser re-exports from `webstudio/browser/profiles/__init__.py`.
- Narrowed `KNOWN_TOKENS` to `{"webstudio"}` in `webstudio/browser/profiles/names.py`.
- Simplified `webstudio/browser/selection.py` to built-in only.
- Removed external driver branch from `webstudio/actions/runtime/browser.py` (`start_driver`).
- Removed `browser_app_id`/`browser_exec` from `webstudio/settings/defaults.py` and `webstudio/settings/execution.py`.
- Removed Flatpak helper UI from `webstudio/settings/ui/forms/browser_profile/layout.py` and `config.py`.
- Removed `IMPORT_BROWSER_ITEM` sentinel and `open_import_from_browser()` from `webstudio/settings/ui/forms/browser_profile/{profiles,dialog}.py`.
- Removed `run_shell_cmd()` from `webstudio/settings/ui/forms/browser_profile/actions.py`.
- Slimmed `webstudio/command_palette/sources/browser.py` to built-in only.
- Simplified `webstudio/command_engine/handlers/settings.py` and `checks/settings.py` (removed `browser_app_id`/`browser_exec`).
- Simplified `webstudio/ui/shell/session.py` (`_apply_profile_choice`) and `webstudio/project/bundle.py` (`set_project_profile`).
- Removed `selenium==4.52.0` from `webstudio/requirements.txt`.
- Removed `python3-selenium` module entry from `webstudio/python-modules.json`.
- Removed `selenium` from `webstudio/build-assets/com.github.allaeddineomc.webstudio.desktop` Keywords.
- Updated `webstudio/com.github.allaeddineomc.webstudio.yml` comments (no Selenium Manager).
- Updated `webstudio/.gitignore` comment (no ChromeDriver).

Acceptance:

- `rg "selenium|browser.external|HAS_SELENIUM"` finds no production code.
- No test requires Selenium.
- A project with legacy external browser settings loads and runs (normalized on load by B5's `normalize_project_config`).
- The built-in browser is the only selectable browser.

### Phase B8 — Documentation, verification, and release

Work:

- Document:
  - supported locator strategies;
  - shadow-root support;
  - frame limitations;
  - upload and download behaviour;
  - JavaScript result semantics;
  - network-idle limits;
  - profile behaviour;
  - headless/CLI requirements;
  - legacy project migration;
  - retired window-only actions and their compatibility path.
- Update the browser capability matrix in the main hardening plan.
- Update ADRs that mention browser choices or external profiles.
- Run:
  - `python3 -m unittest discover -s tests -t .`;
  - `ruff check .`;
  - `python3 -m compileall -q webstudio tests`;
  - `git diff --check`;
  - GTK smoke tests;
  - headless/offscreen browser tests;
  - Meson/Flatpak build.
- Release notes:
  - external browsers removed;
  - projects migrate to built-in;
  - known limitations called out clearly.

Acceptance:

- Full automated suite passes.
- Browser integration fixtures pass on the built-in backend.
- GTK/Flatpak verification is green in an environment with working GTK.
- Documentation matches the actual capabilities and limits.
- No external browser fallback remains.

## 6. Test plan

### Unit tests

- Locator-strategy mapping.
- Element reference encoding/decoding.
- JavaScript result conversion.
- Cookie dictionary normalization.
- Project browser-config migration.
- Error mapping and timeout handling.
- Profile path and data-directory isolation.

### Browser integration tests

Use local HTTP/HTML fixtures only; no public network access.

- Navigation, back, forward, refresh.
- Page title, URL, source.
- CSS, XPath, ID, class, name, tag, link-text locators.
- Typing, key combinations, clear, focus, submit.
- Hover, double click, right click, drag and drop.
- Select, checkbox, and radio controls.
- Alerts, confirms, prompts.
- Same-origin nested frames.
- Shadow roots.
- Dynamic element waits.
- JavaScript sync success, sync error, async success, async timeout.
- Network-idle fixture.
- File upload.
- Click-triggered download and wait.
- Cookie set/get/delete, including flags.
- Tabs, popup tabs, and tab switching.
- Screenshots.
- Profile data isolation.

Tests must skip cleanly when WebKitGTK/GTK is unavailable. Headless CI should
run the same fixtures under the supported offscreen or Xvfb setup.

### Regression tests

- Legacy external-browser projects load and run as built-in projects.
- Imported bundles with profiles and subflows still load.
- Subflow Configure still hides browser/profile controls.
- AI tools and prompts do not reference removed browser options.
- No Selenium import remains.

## 7. Risks and decisions

### Cross-origin frames

Cross-origin frames are the hardest parity gap because one origin cannot read
another frame's DOM through normal JavaScript. The B3 spike found that
WebKitGTK 2.54.1 exposes `WebKitWebProcessExtension`, including the
`set_web_process_extensions_directory()` hook. Using it would require a native
C shared library loaded into every web process plus an automation message
bridge; WebStudio does not ship that component.

The decision is therefore documented rather than silent:

- same-origin frames are fully supported and covered by regression tests;
- cross-origin frames raise a precise `NoSuchFrameException` that says the
  frame cannot be automated because it is cross-origin;
- no external browser or hidden Selenium fallback is used.

If a native extension is packaged later, the frame path can be extended behind
the same action contract without changing projects.

### Trusted input events

Current interaction helpers dispatch synthetic DOM events. Some sites check
`event.isTrusted` or behave differently for synthetic pointer/keyboard input.
A GDK/WebKit event-injection spike should determine whether more native input is
possible. If not, keep synthetic input as the documented built-in behaviour and
provide `Execute_JavaScript` as the workaround.

### Headless WebKit

WebKitGTK may still require a display or compositor. If a hidden/offscreen
window is not reliable, the CLI must run under `xvfb-run` or equivalent. This is
acceptable as long as documentation and tests are explicit and no external
browser is reintroduced.

### Profile compatibility

External browser profiles and built-in `.wsp` profiles are not guaranteed to
be interchangeable. Import should preserve what WebKit can consume and warn
about unsupported data.

### Capability creep

Do not turn this phase into a DevTools clone. Network interception, performance
tracing, browser extensions, and CDP equivalents are out of scope unless a
specific action requires them.

## 8. Migration and compatibility rules

- Keep legacy project files readable.
- Normalize unsupported external browser settings to the built-in browser.
- Bump the project schema if persisted browser fields are removed or renamed,
  and migrate old values without losing the project.
- Preserve subflow metadata, project inputs/outputs, assets, and `subflow_*`
  fields through migration.
- Preserve built-in profile selections where the profile still exists.
- Do not downgrade a project written by a newer schema.
- Do not delete a user's profile or downloaded files while migrating.
- Keep bundle export/import working with assets, subflows, and built-in
  profiles.
- Document that external browser sessions and external-only profiles are no
  longer available.

## 9. Recommended order of implementation

1. B0 audit and B1 driver contract.
2. B2 JavaScript, waits, and locators.
3. B3 shadow DOM and frame decision.
4. B4 upload, download, cookies, screenshots, profiles.
5. B5 selector tester and configuration migration.
6. B6 headless/CLI browser path.
7. B7 remove Selenium and external settings.
8. B8 full verification and release.

B6 must not be skipped. Removing Selenium without a built-in headless path
would leave the CLI unable to run browser automations.

## 10. Deferred work

The following are useful but not required to remove Selenium:

- parallel browser sessions;
- network request interception;
- browser extension support;
- PDF/print generation;
- browser console log capture;
- advanced performance tracing;
- full DevTools/CDP-compatible protocol support;
- cross-browser compatibility testing beyond WebKitGTK.

## 11. Final acceptance checklist

- [x] Every current browser action runs on the built-in browser.
- [x] `Upload_File` works without an external browser.
- [x] Browser downloads can be awaited and saved.
- [x] Synchronous JavaScript can save results.
- [x] Async JavaScript works, including timeout and rejection tests.
- [x] Open shadow roots are supported.
- [x] Cookie mutation uses WebKit's cookie store.
- [x] Same-origin frames are covered by regression tests.
- [x] Cross-origin frames have a documented decision.
- [x] Selector tester works against the live page.
- [x] Headless/CLI browser execution uses the built-in browser.
- [x] External browser settings are removed.
- [x] Legacy projects migrate to built-in.
- [x] Selenium and external browser code are deleted.
- [x] Full tests, Ruff, compileall, GTK/Flatpak smoke checks, and headless tests
      pass.
- [x] Documentation and release notes reflect the new single-browser model.
