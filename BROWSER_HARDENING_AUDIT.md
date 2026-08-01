# WebStudio browser hardening audit

Status: complete (Phases B0-B8 complete)  
Date: 2026-11-05  
Related: `BROWSER_HARDENING_PLAN.md`

This audit records the current Selenium surface, the browser-action matrix,
legacy project keys, and the tests that still assume an external browser.  It
is the B0 deliverable and the baseline for phases B1-B7.

## 1. Selenium usage inventory — removed in B7

The entire Selenium surface has been removed from the project tree:

* `webstudio/browser/external/` (package marker, Selenium driver, shims) — deleted.
* `webstudio/browser/profiles/discovery.py` (external browser scanning, profile import) — deleted.
* `webstudio/browser/ui/import_from_browser.py` (Import from Browser dialog) — deleted.
* `create_host_browser_wrapper()` from `webstudio/utils/host.py` — deleted.
* `selenium==4.52.0` from `webstudio/requirements.txt` — removed.
* `python3-selenium` module from `webstudio/python-modules.json` — removed.
* `selenium` from `.desktop` Keywords — removed.
* `selenium` from `compat.py` `ActionChains` fallback — removed.
* `init_selenium_driver` from `webstudio/browser/__init__.py` — removed.

No production code imports `selenium` or references `webstudio.browser.external`.

### Backend-neutral helpers kept

`webstudio/browser/compat.py` owns `By`, `Keys`, `WebDriverWait`, expected
conditions, `Select`, mouse `ActionChains`, and the shared exception types.
These are implemented without Selenium and are used by all action modules.

### B1 reliability semantics

* Navigation replaces the page's JavaScript element registry, so references
  from the previous document raise `StaleElementReferenceException`.
* Element references carry their tab handle.  Using one after switching tabs
  fails immediately with a dedicated stale-element message.
* Removed DOM nodes are rejected by `isConnected` in the page-side registry.
* Browser failures map to stable action codes: `javascript_error`,
  `load_failed`, `invalid_selector`, `no_such_frame`, `no_such_window`,
  `no_alert`, `unexpected_tag`, `file_upload_blocked`,
  `unsupported_feature`, and `stale_element`.
* Stop is checked while navigating, polling waits, evaluating scripts, and
  waiting for dialogs.  `driver.quit()` remains non-interruptible so closing
  tabs and resolving a pending dialog finishes cleanly.

### B2 JavaScript, waits and locators

* `Execute_JavaScript` returns JSON-safe values and stores them with
  `save_to`.  Returned DOM nodes are materialized as `BuiltinElement`
  references, including nodes nested in arrays and objects.
* `Execute_Async_JavaScript` uses `WebKit.WebView.call_async_javascript_function`
  on the GTK main loop.  It accepts a returned promise/value or the classic
  callback passed as the last argument, propagates rejections, enforces the
  project script timeout, and cancels the pending WebKit call on timeout or
  Stop.
* `Wait_for_Condition` polls a JavaScript predicate with an action interval
  and timeout, stores the first truthy result, and fails with the normal
  `timeout` action error.
* `Wait_for_Network_Idle` combines `document.readyState`, WebKit's
  `is_loading`, and a document-start tracker for page `fetch` and
  `XMLHttpRequest` activity.  The action notes state that WebSocket,
  EventSource, beacon, service-worker, and non-JavaScript traffic is not
  observed.
* Locator names and wire values live in `webstudio/browser/locators.py`.
  Actions resolve settings through that mapping and the built-in driver
  rejects any strategy outside the same set.

The live WebKit suite (`tests/test_browser_b2_live.py`) covers synchronous
results and element references, JavaScript failures, async promise/callback/
rejection/timeout/cancellation, local fetch/XHR network-idle waits, and form
typing/checkbox/select behavior.

### B3 shadow DOM and frames

* `Shadow CSS` and `Shadow Text` are action locator strategies, mapped through
  `webstudio/browser/locators.py` like every other strategy. Drag and drop
  offers them too.
* `Shadow CSS` searches the document and every nested open shadow root.
  `Shadow Text` matches exact normalized visible text across those roots and
  keeps the deepest matching element, so a button's internal text span is
  selected instead of a larger wrapper.
* Closed shadow roots are unobservable from page JavaScript. They are
  documented as unsupported and simply produce no match.
* Same-origin frame traversal is unchanged and now has regression coverage for
  index, name/id, element target, nested frames, one-level parent return, and
  top-level content after leaving frames.
* Cross-origin frames fail with a precise `no_such_frame` action error whose
  message says the frame is cross-origin. The frame path is left unchanged.
  WebKitGTK 2.54.1 exposes the `WebKitWebProcessExtension` API, but WebStudio
  does not ship a native web-process extension; and no Selenium fallback is
  used. This is the B3 release-gate decision.

The live WebKit suite (`tests/test_browser_b3_live.py`) covers recursive open
shadow-root lookup, shadow text, closed-root rejection, all same-origin frame
targets, parent/top-level return, and cross-origin error reporting.

### B4 file upload

* `BuiltinUploadMixin` hooks WebKit's `run-file-chooser` request on each view.
  While an automation upload is pending it selects the one approved path and
  returns `True`; otherwise it leaves the normal GTK file picker alone.
* `Upload_File` resolves the variable through the run VFS or the active
  project's asset cache. Absolute paths outside either root are rejected before
  the browser is touched. Other files must be staged with `Load_from_Disk`.
* The action waits until the input's `files` list contains the new file, so a
  following action cannot race WebKit's asynchronous assignment.
* Hidden file inputs work. Multiple-file inputs remain out of scope because the
  action accepts one file variable.
* Headless contract tests live in `tests/test_browser_b4.py`; the GTK suite
  `tests/test_browser_b4_live.py` covers visible and hidden inputs with no
  picker dialog.

### B4 downloads

* `BuiltinDownloadMixin` connects each view's `WebKit.NetworkSession`
  `download-started` signal. A run-scoped `__downloads__` staging folder is
  selected through `WebKit.Download.set_destination`; `decide-destination`
  supplies the final `Content-Disposition` filename.
* `Wait_for_Download` waits for the next completed transfer, copies it into
  the run's `downloads/` folder (or the chosen folder), and stores the run
  path. `Save_Download` moves it to another run path or folder. Both actions
  are expression-safe: the path is a normal variable and optional metadata
  holds the name, URL, MIME type, and size.
* Failed and cancelled transfers raise `DownloadException`, mapped to the
  stable `download_failed` action code. Quitting the browser cancels pending
  transfers and removes staging files.
* `Save_Element_to_Disk` stays as the simple URL-to-run download action; it
  still uses a plain HTTP request without browser session cookies.

### B4 cookies

* `get_cookies`, `get_cookie`, `add_cookie`, `delete_cookie`, and
  `delete_all_cookies` use the active profile's
  `WebKit.CookieManager`.
* `httpOnly`, `secure`, `sameSite`, domain, path, and expiry survive a
  manager round-trip. Secure and HttpOnly cookies are read through the
  manager's all-cookie list because `get_cookies(uri)` hides Secure cookies
  on an HTTP page.
* Delete-all iterates the manager, so HttpOnly cookies no longer survive.
  The old `document.cookie` path remains only as a fallback for a WebKit build
  without a cookie manager.

### B4 screenshots

* `Take_Screenshot` captures the visible viewport, the full scrollable
  document, or one element. Element capture scrolls the target into view,
  snapshots the viewport, and crops it with GdkPixbuf; an element larger than
  the viewport is captured only in its visible portion.
* All screenshot paths remain virtual run paths, so `Save_to_Disk` is the
  only way to copy them to the user's home folder.

### B4 profiles

* `network_session` opens a separate `WebKit.NetworkSession` for each named
  built-in profile, with its own data directory, cache directory, and
  `cookies.sqlite` persistent store. No shared-session fallback is allowed.
* Named browser sessions are not required: one active driver can switch
  between tabs and built-in profiles, matching the current UI and profile
  library. Parallel sessions remain deferred.

### B5 selector tester, action UI and config migration

* Locator value fields in the schema editor now have a read-only Test button.
  `webstudio.browser.locator_probe` uses an existing active driver when one is
  present, so its current frame context and backend exceptions are preserved.
  Without a driver it evaluates the same page-side helper script directly on
  the selected WebView; it never starts a browser, attaches a temporary driver,
  navigates, or changes the page.
* The result row reports the match count, the first match's tag and visible
  text, visibility, and the backend's exact selector error. Variable locators
  are not resolved at edit time and get an explanatory result instead.
* Action text now spells out built-in browser limits: same-origin frame
  traversal, unavailable cross-origin frames and OS windows, one-file uploads,
  browser-triggered download scope, and best-effort network-idle tracking.
* Normal-project Configure shows only `Built-in Profile` and
  `Default Selector`. The browser selector, external profile import flow, and
  Flatpak override helper are no longer placed on that page.
* `normalize_project_config` is applied by `load_app_state`,
  `load_project_config`, and `save_app_state`. Legacy Chrome/Firefox/Flatpak
  choices become `Builtin`; `profile`, `browser_app_id`, and `browser_exec` are
  dropped; a valid `builtin_profile` is kept and otherwise `Default` is used;
  selector names fall back to `XPath` when unknown. The normalizer never
  writes a profile name that is not already a project profile setting.
* The recorder and eyedropper (`webstudio.browser.ui.recorder`) now use
  `probe_locator`/`describe_probe` to validate locators against the live page.
  Recorded actions show match count and visibility in their log messages, and
  the eyedropper includes match info in its clipboard toast.
* The recorder now records all browser action types: double-click,
  right-click, hover, drag-and-drop, and file input events are recorded as
  their corresponding actions (`Double_Click_Element`, `Right_Click_Element`,
  `Hover_Over_Element`, `Drag_and_Drop_Element`, `Upload_File`).
* Recorder settings: a new *Recorder* page in Preferences lets the user choose
  which action types the recorder ignores (stored as
  `recorder_ignore_actions` in project config).

The headless suite `tests/test_browser_b5.py` covers normalization, legacy
project loading, the probe result/error contract, and UI structure. The live
suite `tests/test_browser_b5_live.py` covers raw-WebView probing, active-driver
probing, no mutation/navigation, backend selector errors, and the editor's
Test button/result row.

### B6 headless browser and CLI

* `webstudio.browser.headless.HeadlessWindow` is a hidden GTK window hosting
  one or more WebKit views in an Adw.TabView.  It satisfies the runtime
  protocol (`ui_queue`, `active_driver`, `check_pause_and_stop`,
  `create_browser_tab`, `start`, `stop`) without opening any visible window.
  SIGINT/SIGTERM are treated as stop requests.
* `webstudio.cli` provides `python3 -m webstudio.cli run <project>` with
  `--var`, `--timeout`, and `--offscreen` options.  GTK-dependent imports are
  lazy so `--help` works without a working GTK stack.
* The headless path reuses `BuiltinBrowserDriver` directly — no new driver
  implementation, no Selenium fallback.
* GTK offscreen mode (`WEBSTUDIO_HEADLESS_OFFSCREEN=1`) avoids needing a
  display compositor on servers and CI.
* The headless suite `tests/test_browser_b6.py` covers CLI argument parsing
  without GTK.  The live suite `tests/test_browser_b6_live.py` covers page
  navigation, element interaction, waits, runtime variables, and failure
  exit codes through the headless window.

### Helper users

`By`, `Keys`, `EC`, `WebDriverWait`, `Select`, and `ActionChains` are used by
the action catalog and its runtime helper:

* `webstudio/actions/runtime/browser.py` (re-exports the helpers);
* all `webstudio/actions/web/**` modules that wait for elements or read page
  state;
* double click, right click, hover, drag and drop, and select dropdown;
* `wait_for_page_to_load`, `wait_for_page_title`, `wait_for_url_to_contain`,
  `wait_for_element_stale`, and `assert_element_exists`.

## 2. Settings, profile and persistence inventory

| Area | Files | Current behavior | Removal/normalization |
| --- | --- | --- | --- |
| Project defaults | `webstudio/settings/defaults.py` | `browser=Builtin`, `browser_type=builtin`, `builtin_profile=Default` | External keys (`browser_app_id`, `browser_exec`) removed in B7 |
| App settings | `webstudio/settings/execution.py`, `webstudio/settings/storage.py` | Browser/profile keys stripped from app settings | `browser_app_id`, `browser_exec` removed from `BROWSER_SETTING_KEYS` in B7 |
| Browser selection | `webstudio/browser/selection.py` | Resolves to built-in browser only | Simplified in B7 |
| Profile library | `webstudio/browser/profiles/{names,library,sync,archive}.py` | Built-in profile tokens only | `discovery.py` removed in B7; `KNOWN_TOKENS` narrowed to `webstudio` |
| Project persistence | `webstudio/project/persistence/project_file.py` | Normalizes `webdriver_config` on load and save | Normalizer keeps legacy projects loading |
| Project bundles | `webstudio/project/bundle.py` | Carries `profile` and `builtin_profile` keys | Built-in profile bundles only |
| Command engine | `webstudio/command_engine/{checks,handlers}/settings.py` | Sets browser/type/profile | Simplified to built-in in B7 |
| Browser/profile UI | `webstudio/settings/ui/forms/browser_profile/**` | Built-in profile and selector only | Flatpak helper and Import from Browser removed in B7 |
| Command palette | `webstudio/command_palette/sources/browser.py` | Built-in browser and profiles | Slimmed to built-in in B7 |

Legacy keys that load without data loss:

* `browser`, `browser_type` — normalized to built-in on load (B5).
* `browser_app_id`, `browser_exec` — stripped on load/save (B5/B7).
* `builtin_profile` — preserved on load/save.
* `profile` (old external profile spelling) — stripped on load/save (B5).

Normalization decision (implemented in B5): force `browser`/`browser_type` to
the built-in identity, drop `browser_app_id`, `browser_exec`, and the legacy
external `profile` key, keep `builtin_profile` when present, and use `Default`
otherwise.  An unknown `default_selector` becomes `XPath`.  No old key may
make a project fail to load.

## 3. CLI, packaging and headless inventory

* `webstudio.cli` provides `python3 -m webstudio.cli run <project>` for
  headless execution using only the built-in browser (implemented in B6).
* `webstudio/command_engine` edits project data and is headless-safe; it does
  not run actions.
* No Selenium dependency remains in `requirements.txt`, `python-modules.json`,
  or packaging metadata.
* The headless path uses GTK offscreen mode
  (`WEBSTUDIO_HEADLESS_OFFSCREEN=1`) or `xvfb-run` when a display/compositor
  is unavailable.  No CLI path imports `webstudio.ui`, GTK application
  windows, or Selenium.

## 4. Action matrix

Status values:

* **Existing** — works through the built-in driver today.
* **Partial** — works with a documented limitation.
* **Missing** — currently blocked or unsupported.

| Action | Status | Missing capability | Risk | Replacement |
| --- | --- | --- | --- | --- |
| Accept_Alert | Existing | — | Dialog lifetime races | Built-in dialog broker |
| Assert_Element_Exists | Existing | — | Timeout-only assertion | Built-in waits |
| Dismiss_Alert | Existing | — | Dialog lifetime races | Built-in dialog broker |
| Execute_Async_JavaScript | Existing | — | A never-resolving promise reaches the action timeout | WebKit async function runner with cancellation |
| Execute_JavaScript | Existing | — | Page exceptions and long scripts | Result-bearing sync JS with `save_to` and element references |
| Extract_Table_Data | Existing | — | Dynamic rows need separate wait | DOM queries |
| Get_Current_URL | Existing | — | Pending redirects | WebKit URI |
| Get_Element_Attribute | Existing | — | Live vs. content attributes | DOM property/attribute helper |
| Get_Element_Text | Existing | — | Hidden elements return empty text | DOM text helper |
| Get_Page_Title | Existing | — | — | `document.title` |
| Save_Element_to_Disk | Existing | Plain HTTP request has no browser cookies/headers | Protected downloads fail | Keep for simple URLs; use Wait_for_Download for session-aware browser downloads |
| Wait_for_Download | New | — | A popup or denied transfer fails the wait | WebKit download lifecycle + run VFS |
| Save_Download | New | — | Moves the staged file to the chosen run path | Run VFS |
| Wait_for_Element_Clickable | Existing | — | Synthetic hit testing | Built-in clickability wait |
| Wait_for_Element_Invisible | Existing | — | Absent element also passes | Expected condition |
| Wait_for_Element_Stale | Existing | — | Navigation/tab invalidation | B1 stale registry and tab scope |
| Wait_for_Element_Visible | Existing | — | — | Expected condition |
| Wait_for_Condition | Existing | — | A continuously changing page may never satisfy the predicate | JavaScript predicate polling |
| Wait_for_Network_Idle | Existing | Page JavaScript fetch/XHR only; WebSocket, EventSource, beacon and service workers are invisible | Polling pages may never become idle | Document-start tracker plus WebKit load state |
| Wait_for_Page_Title | Existing | — | — | `document.title` polling |
| Wait_for_Page_to_Load | Existing | — | Does not wait for late network | `readyState` polling |
| Wait_for_URL_to_Contain | Existing | — | — | URI polling |
| Check_Box | Existing | — | Custom controls are not native checkboxes | Click + `is_selected` |
| Double_Click_Element | Existing | — | Synthetic events | Built-in mouse sequence |
| Drag_and_Drop_Element | Partial | Synthetic HTML5 drag data | Sites requiring native drag/drop may ignore it | B4: native drag spike or document limitation |
| Hover_Over_Element | Existing | — | Synthetic events | Built-in mouse sequence |
| Press_Element | Existing | — | Synthetic events | Built-in click |
| Press_Key | Existing | — | Synthetic key events | Built-in key sequence |
| Right_Click_Element | Existing | — | Native context menu is outside the page | Built-in context-menu event |
| Scroll_by_Pixels | Existing | — | — | `window.scrollBy` |
| Scroll_to_Element | Existing | — | Smooth scroll may still be moving | `scrollIntoView` |
| Select_Dropdown_Option | Existing | — | Custom div menus are not native selects | Internal `Select` helper |
| Type_Text | Existing | — | Synthetic key/input events | Built-in text insertion |
| Upload_File | Existing | Single-file inputs only | An unapproved path must fail before the browser runs | B4: WebKit file chooser with run/VFS and project-asset scope |
| Add_Cookie | Existing | — | Domain/Secure policy is enforced by WebKit | WebKit cookie manager |
| Close_Browser | Existing | — | Only closes automation-created tabs | Built-in `quit` |
| Close_Tab | Existing | — | Closing the last tab | Built-in `close` |
| Delete_All_Cookies | Existing | — | Clears every cookie in the active profile | WebKit cookie-manager iteration |
| Delete_Cookie | Existing | — | Matching is scoped to the current host | WebKit cookie-manager delete |
| Fullscreen_Window | Existing | — | Window-manager dependent | Host/detached window call |
| Go_Back | Existing | — | No-op at history start | WebKit history |
| Go_Forward | Existing | — | No-op at history end | WebKit history |
| Maximize_Window | Existing | — | Window-manager dependent | Host/detached window call |
| Minimize_Window | Existing | — | Window-manager dependent | Host/detached window call |
| Open_New_Tab | Existing | — | — | Embedded tab strip |
| Open_New_Window | Partial | Opens a tab, not an OS window | Workflows expecting separate windows | B4: document tab fallback |
| Open_URL | Existing | — | Load errors | WebKit navigation |
| Refresh_Page | Existing | — | — | WebKit reload |
| Set_Window_Size | Existing | — | Affects whole app/detached window | Host window resize |
| Switch_Tab | Existing | — | Index order is tab-strip order | Embedded tab list |
| Switch_to_Frame | Partial | Same-origin frames only | Cross-origin frame workflows fail with a clear error | B3 decision: no native web-process extension shipped; limitation documented |
| Switch_to_Parent_Frame | Existing | — | — | Frame path pop |
| Take_Screenshot | Existing | Element larger than viewport is cropped to its visible portion | Very tall elements need manual scrolling | WebKit visible/full-document snapshot plus element crop |

All 51 actions in `webstudio/actions/web/**` are represented above.

## 5. Tests that assume Selenium or external-browser layout

| Test | Assumption | B1/B7 action |
| --- | --- | --- |
| `tests/test_browser_structure.py` | `browser/external/shims.py` exists | Update when external package is removed in B7 |
| `tests/test_browser_structure.py` | `BuiltinBrowserDriver.IS_BUILTIN` exists | Keep as capability marker; action branches are gone |
| `tests/test_import_boundaries.py` | External modules are importable headless | Remove external names in B7; `browser.compat` added in B1 |
| `tests/test_browser_compat.py` | New B1 guard: action modules do not import Selenium; compat does not import GTK/Selenium | Keep and extend |
| `tests/test_browser_b2.py` | Headless B2 result, async, wait, network-idle fallback and locator-mapping contracts | Keep |
| `tests/test_browser_b2_live.py` | GTK-gated live sync/async/fetch/XHR/form checks | Run with `WEBSTUDIO_GTK_TESTS=1` |
| `tests/test_browser_b3_live.py` | GTK-gated open shadow roots, closed-root rejection, frame targets, and cross-origin error | Run with `WEBSTUDIO_GTK_TESTS=1` |
| `tests/test_browser_b4.py` | Headless upload-source approval and action registration | Keep |
| `tests/test_browser_b4_live.py` | GTK-gated visible and hidden file-input uploads | Run with `WEBSTUDIO_GTK_TESTS=1` |
| `tests/test_project_roundtrip.py`, `tests/test_projects_library.py`, `tests/test_subflows.py` | Legacy `profile`/browser keys round-trip | Add legacy normalization cases in B7 |
| `tests/test_settings_storage.py`, `tests/test_application_state.py` | Browser keys stripped from app settings | Keep; retire external key list in B7 |

There are no Selenium mocks in the action tests.  UI/runtime smoke tests use
the Flatpak Python environment and a custom application ID, as documented in
the project test notes.

## 6. Decisions carried into later phases

* **Cross-origin frames** — B3 decision: WebKitGTK 2.54.1 exposes
  `WebKitWebProcessExtension`, but WebStudio does not ship the required native
  extension and message bridge.  Keep the precise `NoSuchFrameException` and
  the documented limitation.  Do not add a hidden external browser.
* **Trusted input** — synthetic DOM events remain the documented built-in
  behavior unless the GDK/WebKit event-injection spike proves more is possible.
  `Execute_JavaScript` remains the documented workaround.
* **Headless** — the built-in browser is the only backend.  If WebKitGTK needs
  a display, document `xvfb-run`; do not restore Selenium for headless runs.
* **Manager run surface** — the project manager runs headlessly and shows only
  the run journal plus the shared status bar.  The journal is collapsed by
  default (header included) and the running project row pulses.  Retry/Skip
  recovery is the same widget set as the editor because both windows use
  `webstudio/ui/shell/status_bar.py`; the red Stop button remains available
  after a failure.  The manager has no browser panel and no duplicate actions
  list.
* **Profile migration** — preserve built-in profile names; map legacy
  `profile` only when the built-in library has it; otherwise use `Default`.
* **Downloads/uploads** — must stay inside the run/VFS-scoped directories and
  require explicit user/run assets.  A page must never choose an arbitrary
  local file.
