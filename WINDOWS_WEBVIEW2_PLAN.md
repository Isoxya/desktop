# Windows WebView2 Plan

Status: execution started, 2026-11-29

Progress: the platform abstraction and GTK core are complete, including the
native Windows notification-area icon, background mode, and single-instance
file forwarding.  Windows path, process, result-channel, shell, secret,
file/Downloads, profile cleanup, notifications, and single-instance layers are
covered by mocked and Wine tests.  The WebView2
foundation is implemented: backend selection, Evergreen Runtime detection,
user-data options, a null/placeholder path, WebKit import guards,
`WebView2Loader.dll` discovery/binding, the COM environment/controller
binding, and a GTK host that keeps controller bounds, DPI, focus, and teardown
in sync.  Named profiles/incognito, new-window/process-failure/permission
events, the recorder/eyedropper bridge, and the CDP action driver are wired in.
AI browser tools use the host's CDP evaluation, dialog, download, and
screenshot paths.  The native PowerShell build and NSIS installer are written,
and the installer stub has been compiled and exercised under Wine, including
file association and clean uninstall.

Outstanding work is validation, not missing design: the borrowed-Windows
Phase 0 spike, native PowerShell build and installer run, real WebView2 driver
and integration tests, and native performance measurement.  A full Windows
artifact build under Wine is still blocked by the Wine/MSYS2 fork failures;
Flatpak/AppImage verification also needs the missing host build tools.  The
Linux test suite's GTK/Gdk failures are a host-library mismatch, not a
regression in this work.

This plan is separate from `GRAPH_EDITOR_PLAN.md`. It covers the Windows port,
the embedded WebView2 browser, and the Windows installer. It does not change
the graph-editor plan.

## 1. Goal

Build and ship WebStudio for Windows 10/11 x64 with:

- The GTK4/libadwaita application running natively on Windows.
- A fully embedded Microsoft Edge WebView2 browser inside the GTK tab view.
- Browser automation for the existing action catalog, without Selenium.
- Named browser profiles, incognito, downloads, dialogs, uploads, screenshots,
  recorder, eyedropper, and AI browser tools.
- Hidden WebView2 browsers for manager runs.
- A Windows installer and portable ZIP built natively on Windows with MSYS2
  and NSIS.  The Wine build script remains a Linux fallback.
- Linux/Flatpak behavior unchanged.

Wine is used for the GTK core and the fallback build environment. Wine is not a
gate for WebView2. The WebView2 spike and browser integration tests run on a
borrowed Windows machine.

## 2. Decisions

- **Embedded engine:** Microsoft Edge WebView2.
- **Binding:** in-house `ctypes`/`comtypes` binding against the official
  `WebView2Loader.dll`.
- **Automation:** direct WebView2 CDP through
  `CallDevToolsProtocolMethod` and `GetDevToolsProtocolEventReceiver`.
- **No Selenium:** no `selenium`, no `msedgedriver`, no WebDriver session
  process, no driver-version matching.
- **Driver scope:** only the operations the WebStudio action catalog,
  recorder, eyedropper, and AI browser tools actually use.
- **Build:** native Windows `tools/windows/build.bat` with MSYS2 UCRT64;
  the Wine + MSYS2 path remains a Linux fallback.
- **Installer:** NSIS, built natively on Windows; the Wine fallback can also
  build it.
- **Test point:** borrow a Windows machine early for the WebView2 spike.
- **Target:** Windows 10/11 x64 only. Windows 7/8 are out of scope.
- **Fallback:** if HWND embedding fails, use a separate WebView2 window or
  evaluate CEF. Do not silently claim full embedded support.

## 3. Why this shape

WebView2 provides the pieces the app needs:

- A child-window controller that can be parented to a Win32 `HWND`.
- Named profiles and incognito under one user-data folder.
- Navigation, title, source, new-window, download, dialog, permission,
  process-failure, and web-message events.
- Script injection and web-message bridges.
- `CallDevToolsProtocolMethod` for CDP commands.
- `GetDevToolsProtocolEventReceiver` for CDP events.

That means automation can stay in the same embedded browser instance. There is
no external browser, no attach port, and no separate driver process.

GTK4 on Windows exposes a Win32 surface handle. A GTK host widget can create a
WebView2 controller as a child of that `HWND`, then resize and focus it with the
widget.

Wine cannot run WebView2. The app must still launch under Wine, show a clear
browser-unavailable state, and keep the editor usable.

## 4. Current findings and constraints

### 4.1 Toolchain

MSYS2 UCRT64 currently provides:

- `mingw-w64-ucrt-x86_64-gtk4` 4.24.x
- `mingw-w64-ucrt-x86_64-libadwaita` 1.10.x
- `mingw-w64-ucrt-x86_64-python-gobject` 3.58.x
- `mingw-w64-ucrt-x86_64-python` 3.14.x
- `mingw-w64-ucrt-x86_64-adwaita-icon-theme` 51.x
- `mingw-w64-ucrt-x86_64-nsis` 3.13.x

Under Flatpak Wine 11.0 the MSYS2 installer's final `bash.exe --login` check
hangs, but `pacman.exe` works directly. `tools/windows/setup-msys2-wine.sh`
therefore drives pacman without a shell and uses an unsigned local package
database for this disposable test prefix. The exact package snapshot is in
`tools/windows/ucrt64-packages.txt`.

Release packaging has a native Windows path: `tools/windows/build.bat` copies
the installed UCRT64 runtime, builds the portable ZIP and NSIS installer, and
does not use Wine. `tools/build-release.sh --windows-artifacts DIR` collects
those files together with the Flatpak and AppImage builds. The older
`tools/windows/build.sh` remains a Wine fallback for Linux CI.

Wine's default UI font is bitmap Tahoma 8, which GTK renders blocky and
clipped. `tools/windows/run-webstudio.py` selects scalable Arial 11 for the
test run, and the Windows stylesheet maps `monospace` to Courier New. Wine
also paints GTK's client-side shadow as an opaque black border; that is a
Wine-only artifact and is not worked around. Real Windows keeps its native
font and shadow.

MSYS2 has no WebKitGTK package. WebKitGTK is not a supported Windows stack for
this app.

MSYS2 is rolling. Pin package versions or cache the installed prefix so a
build does not change because Python or GTK moved.

### 4.2 Existing WebKit coupling

The app has roughly 136 WebKit references across the browser UI, driver,
recorder, eyedropper, AI tools, profiles, downloads, dialogs, and network-idle
tracking.

Important files:

- `webstudio/browser/ui/tabs.py`
- `webstudio/browser/ui/panel.py`
- `webstudio/browser/ui/session.py`
- `webstudio/browser/ui/embedded.py`
- `webstudio/browser/ui/frame_scripts.py`
- `webstudio/browser/builtin/factory.py`
- `webstudio/browser/builtin/driver.py`
- `webstudio/browser/headless.py`
- `webstudio/browser/selection.py`
- `webstudio/browser/compat.py`
- `webstudio/browser/profiles/paths.py`

`webstudio/browser/compat.py` is already backend-neutral and should remain the
action-facing compatibility layer.

### 4.3 POSIX assumptions

The Windows port needs a platform layer for:

- XDG paths in `webstudio/app/paths.py`.
- `os.getuid()` and `os.kill(pid, 0)` in
  `webstudio/browser/profiles/paths.py`.
- `os.killpg()` and `SIGKILL` in
  `webstudio/actions/runtime/process.py`.
- `start_new_session=True` in the shell and Python action runners.
- `shlex.split(..., posix=True)` in the shell action.
- `pass_fds` and `os.pipe` in `webstudio/actions/scripting/run_python_code.py`.
- `pwd` in `webstudio/ai/labels.py`.
- libsecret in `webstudio/secrets/libsecret.py`.
- DBus background portal in `webstudio/ui/background_portal.py`.
- XDG Downloads in `webstudio/app/reset.py`.
- `GTK_USE_PORTAL=1` in `webstudio/main.py`.
- `os.link` and `st_ino` assumptions in `webstudio/project/archive.py`.
- `os.chmod` behavior in `webstudio/utils/files.py`.

### 4.4 Browser import behavior

The GUI guards WebKit imports enough to show a fallback panel, but
`webstudio/browser/headless.py` imports WebKit unconditionally. On Windows:

- The editor must launch without WebKit.
- Manager and CLI browser runs must fail with a clear message when WebView2 is
  unavailable.
- No module may import `gi.repository.WebKit` on Windows.

### 4.5 Third-party binding

`webview2-for-python` supports `parent_hwnd`, but it has no license file. Do not
vendor or redistribute it. Use it only as a reference. The in-house binding
must be written for this project, using the official WebView2 SDK and
`WebView2Loader.dll`.

## 5. Target architecture

### 5.1 New modules

```text
webstudio/browser/backends.py

webstudio/browser/webview2/
    __init__.py
    runtime.py
    environment.py
    events.py
    loader.py
    com.py
    controller.py
    host.py
    cdp.py
    driver.py
    elements.py
    navigation.py
    scripts.py
    events.py
    downloads.py
    dialogs.py
    uploads.py
    screenshots.py
    profiles.py
```

New source files stay under the existing size limits and are split by
responsibility.

### 5.2 Backend selection

`webstudio/browser/backends.py` selects the implementation:

- Linux: existing WebKitGTK backend.
- Windows: WebView2 backend.
- No WebKit/WebView2: null backend with a clear capability report.

The project format keeps the existing `builtin` browser token for
compatibility. The UI label can say `Built-in Browser (WebView2)` on Windows.

### 5.3 WebView2 host

`host.py` owns a GTK widget and an injected WebView2 controller.

- Create a `Gtk.Box` with a `Gtk.DrawingArea` host.
- On realize, get the toplevel `Gdk.Surface`.
- On Windows, get the `HWND` through `Gdk.Win32Surface.get_handle()` when
  PyGObject exposes it. MSYS2's PyGObject does not, so the host reads the
  `__gpointer__` capsule and calls `gdk_win32_surface_get_handle` from
  `libgtk-4-1.dll` through `ctypes`.
- Create the WebView2 controller with that `HWND` as parent.
- Set bounds from the widget size multiplied by the GTK scale factor. GTK4
  has no width/height notify property on `Gtk.Widget`; the host uses the
  `resize` signal and `notify::scale-factor`. The first realize can report a
  zero-sized allocation, so bounds are refreshed as soon as layout lands.
- Move focus into the controller when the host is focused.
- Close the controller on unrealize/destroy.
- Provide a hidden-host mode for manager runs.
- Provide a placeholder when the WebView2 runtime is missing.

The host is testable with a fake controller. The smoke script
`tools/windows/webview2-host-smoke.py` verifies the HWND, resize, navigation,
and teardown under Wine.

### 5.4 Environment and profiles

`environment.py` and `profiles.py` manage:

- WebView2 Evergreen Runtime detection.
- User-data folder under `%LOCALAPPDATA%\WebStudio\WebView2`.
- Named profiles through `ProfileName`.
- Incognito through `IsInPrivateModeEnabled`.
- Profile path lookup through `CoreWebView2Profile.ProfilePath`.
- Mapping existing WebStudio profiles to WebView2 profiles.
- Import/export of profile archives.
- Profile locks and cleanup.

Start with one WebView2 environment per user-data folder. Use named profiles
inside it. If profile isolation or archive behavior requires it, allow one
environment per profile.

### 5.5 CDP client

`cdp.py` is a synchronous facade over WebView2 CDP.

- Commands: `CallDevToolsProtocolMethod(method, params_json, handler)`.
- Events: `GetDevToolsProtocolEventReceiver(event_name)`.
- A per-call completion handler resolves a `Future` or `threading.Event`.
- Calls from worker threads marshal onto the GTK main loop with `GLib.idle_add`.
- The main loop continues while the worker waits.
- Calls already on the main thread are queued and pumped without deadlock.
- Per-call timeouts and cancellation are supported.
- Event receivers dispatch to registered Python callbacks.
- Unknown methods and malformed responses become typed errors.

No WebSocket client is needed.

### 5.6 Driver

`driver.py` implements the action-facing browser API over CDP. It is not a full
WebDriver implementation.

Initial catalog:

- Navigation: `Page.navigate`, `Page.reload`, history.
- DOM: `DOM.getDocument`, `DOM.querySelectorAll`, `DOM.resolveNode`,
  `Runtime.callFunctionOn`.
- Input: `Input.dispatchMouseEvent`, `Input.dispatchKeyEvent`,
  `Input.insertText`.
- Frames: `Page.getFrameTree`, isolated worlds, execution contexts.
- Alerts: `Page.javascriptDialogOpening`,
  `Page.handleJavaScriptDialog`.
- Screenshots: `Page.captureScreenshot`.
- Cookies: `Network.getCookies`, `Network.setCookie`,
  `Network.clearBrowserCookies`.
- Uploads: `DOM.setFileInputFiles`.
- Tabs/windows: `Target.*`.
- Downloads: WebView2 `DownloadStarting` event.
- Waits: CDP events plus the existing `compat.py` wait helpers.
- Network idle: `Network.*` events or the existing injected script.

Elements need stable handles. Use `DOM.resolveNode` object IDs or backend node
IDs, and report stale-element errors when a handle no longer resolves.

Unsupported operations fail with a clear `UnsupportedOperation` error. Do not
silently approximate a WebDriver behavior the app depends on.

### 5.7 JavaScript bridge

The existing recorder, eyedropper, and network-idle scripts use
`window.webkit.messageHandlers.*`.

- Inject a small shim with
  `AddScriptToExecuteOnDocumentCreated`.
- Map `window.webkit.messageHandlers.<name>.postMessage(payload)` to
  `window.chrome.webview.postMessage({name, payload})`.
- Handle `WebMessageReceived` and dispatch to the existing Python handlers.
- Keep the original scripts where possible.
- Use the same bridge for AI browser tools.

This keeps the WebKit-specific JavaScript surface small.

### 5.8 UI integration

`BrowserTabsMixin` gets a backend factory instead of constructing
`WebKit.WebView` directly.

- `create_browser_webview()` returns a backend host.
- `create_browser_tab()` connects backend events to the existing handlers.
- Title, URI, load state, new window, download, dialog, and script messages
  map to the current callbacks.
- Profile switches recreate hosts with the requested profile.
- The browser panel shows a clear unavailable state when WebView2 is missing.
- Manager runs create hidden hosts.

### 5.9 Platform layer

Add a GTK-free platform layer under `webstudio/platform/`:

- `paths.py`: `%APPDATA%`, `%LOCALAPPDATA%`, `%TEMP%`, Downloads, overrides.
- `process.py`: Windows process groups, Job Objects, `taskkill` fallback,
  liveness checks.
- `ipc.py`: Windows-safe result channel for Python actions.
- `shell.py`: Windows command parsing and `cmd.exe` semantics.
- `secrets.py`: DPAPI file store or environment-only fallback with a warning.
- `notifications.py`: platform notification/background selection.
- `windows_tray.py`: native notification-area icon, balloon notices,
  Open/Quit menu, flow actions, and Explorer-restart recovery without DBus.
- `files.py`: file opening, Downloads, archive links, chmod behavior.
- `single_instance.py`: named mutex plus a named-pipe forwarder for file
  arguments; Linux keeps GApplication's D-Bus behavior.

Linux keeps the existing XDG, libsecret, portal, and process behavior.

## 6. Work breakdown

### Phase 0: Windows WebView2 spike

- [ ] W0.1 Arrange the borrowed Windows 10/11 x64 machine.
- [ ] W0.2 Run a minimal GTK4/libadwaita/PyGObject window.
- [x] W0.3 Create a GTK host widget and obtain its Win32 `HWND`.
  `WebView2Host` reads the toplevel GDK surface and calls
  `gdk_win32_surface_get_handle` through `ctypes`; validated under Flatpak
  Wine with the host smoke test. Re-check on real Windows.
- [ ] W0.4 Create a WebView2 controller parented to that `HWND`.
  The in-house environment/controller binding is implemented; it still needs
  the real-Windows spike to prove the COM vtable and parenting work.
- [ ] W0.5 Navigate to a local test page and resize the window.
- [ ] W0.6 Inject a script and receive a web message.
- [ ] W0.7 Call CDP `Page.navigate`, `Runtime.evaluate`, and
  `Page.captureScreenshot`.
- [ ] W0.8 Subscribe to one CDP event with
  `GetDevToolsProtocolEventReceiver`.
- [ ] W0.9 Test a hidden host with no visible window.
- [ ] W0.10 Record the go/no-go result.

Gate: if embedding or the COM/CDP bridge fails, stop and choose a fallback
(separate WebView2 window or CEF) before building the full backend.

### Phase 1: Wine/MSYS2 build environment

- [x] W1.1 Install Wine and create a dedicated 64-bit prefix.
- [x] W1.2 Install MSYS2 UCRT64 in the prefix.
- [x] W1.3 Install GTK4, libadwaita, PyGObject, Python, Adwaita icons,
  NSIS, and build tools.
- [x] W1.4 Prove a minimal GTK4 window runs under Wine.
- [x] W1.5 Launch the WebStudio core under Wine.
- [x] W1.6 Script the environment setup and record package versions.
- [x] W1.7 Add a WebView2-unavailable placeholder path.

Gate: the core app launches under Wine. WebView2 is not required for this gate.
Satisfied under Flatpak Wine 11.0 on 2026-12-03; the browser is still absent.

### Phase 2: Platform abstraction

- [x] W2.1 Add Windows path helpers and overrides.
- [x] W2.2 Add Windows process control and liveness checks.
- [x] W2.3 Replace `pass_fds`/`os.pipe` with a Windows-safe result channel.
- [x] W2.4 Add Windows shell parsing and command semantics.
- [x] W2.5 Add the Windows secret backend or environment fallback.
- [x] W2.6 Add Windows notifications/background/tray behavior. A native
  notification-area icon (`Shell_NotifyIconW`) provides balloon/toast notices,
  an Open/Quit menu with the current flow's actions, and background mode; if
  the icon cannot be created, the app quits rather than leaving an unreachable
  windowless process.
- [x] W2.7 Add Windows file opening and Downloads lookup.
- [x] W2.8 Add single-instance behavior. A named mutex keeps one process; a
  named pipe forwards later `.webstudio` paths (or an activation request) to
  the running instance, which opens them through the GApplication open path.
- [x] W2.9 Add platform unit tests with mocked `sys.platform`.

### Phase 3: Core GTK port

- [x] W3.1 Make `GTK_USE_PORTAL` Linux-only. `webstudio/main.py` sets it only
  when `sys.platform` starts with `linux`.
- [x] W3.2 Route all app paths through the platform layer. The Windows
  `%APPDATA%`, `%LOCALAPPDATA%`, runtime, Downloads and override helpers live
  in `webstudio/platform/paths.py`; `webstudio/app/paths.py` selects them.
- [x] W3.3 Fix profile liveness and ownership checks. Incognito cleanup uses
  `current_uid()`/`process_alive()` and tests cover live scopes and stale
  owners.
- [x] W3.4 Guard all WebKit imports. The panel, tab view, headless window,
  and action driver now select a backend before touching WebKit; the remaining
  WebKit imports are lazy and only reached by the WebKit backend.
- [x] W3.5 Make manager/CLI browser runs fail gracefully without a backend.
  `HeadlessWindow` constructs without a browser and only reports the missing
  backend when a browser action asks for a driver.
- [x] W3.6 Launch the app under Wine.
- [x] W3.7 Open, edit, save, and reopen a project. Project round-trip tests
  pass under Flatpak Wine.
- [x] W3.8 Run the graph editor and settings. Graph view and settings tests
  pass under Flatpak Wine.
- [x] W3.9 Add Windows core smoke tests. Platform tests, the GTK smoke test,
  project round-trip, graph, and settings tests run under the MSYS2 UCRT64
  Python/Wine combination; real Windows coverage remains in Phase 0/8.

### Phase 4: WebView2 host and UI

- [x] W4.1 Add the in-house WebView2 binding. Loader discovery, typed
  `CreateCoreWebView2EnvironmentWithOptions`, COM callbacks, environment
  creation, controller creation, bounds, visibility, focus, navigation,
  history, source, title, and load-state events are in `webview2/loader.py`,
  `com.py`, and `controller.py`. Real-Windows validation is still pending.
- [x] W4.2 Add `WebView2Host` with HWND parenting, resize, DPI, focus,
  and teardown. The host owns the GTK widget, toplevel HWND, bounds, scale,
  focus, teardown, and the asynchronous controller request.
- [x] W4.3 Add backend selection and the null backend. `browser/backends.py`
  reports WebKitGTK, WebView2, or no backend without importing GTK.
- [x] W4.4 Wire tabs, navigation, title, and load state. The editor creates a
  `WebView2Host`, connects URI/title/load signals, and the controller forwards
  title, source, content-loading, and navigation-completed events.
- [x] W4.5 Wire new-window, download, dialog, permission, and process-failure
  events. New-window requests become editor tabs; process failures and
  permission requests are surfaced in the browser log; script dialogs keep
  WebView2's native UI for manual browsing and use CDP while automation is
  attached; downloads use the WebView2 default UI for manual browsing and CDP
  download events for the action driver. Real-Windows validation is pending.
- [x] W4.6 Add named profiles and incognito. The WebView2 user-data folder,
  named-profile mapping, `ICoreWebView2Environment10` controller options,
  profile name, and private-mode flag are implemented and covered by mocked
  tests.
- [x] W4.7 Add hidden hosts for manager runs. `HeadlessWindow` creates WebView2
  tabs and maps a transparent, non-presented window only when the controller
  needs a Win32 HWND; the normal headless path remains invisible.
- [x] W4.8 Add WebView2 runtime detection and the placeholder. Evergreen
  detection checks the environment override, the EdgeUpdate registry, and the
  Program Files and per-user LocalAppData layouts; the panel and tab view show
  the runtime/host state.
- [x] W4.9 Add host/UI tests. `tests/test_webview2_host.py` covers the host
  lifecycle under Wine with a fake controller; the tab/driver wiring tests
  remain with W4.4 and Phase 5.

### Phase 5: CDP driver

- [x] W5.1 Inventory the action catalog's browser operations. Navigation,
  elements/frames, windows, screenshots, cookies, downloads, uploads, waits and
  dialogs are all represented by the driver mixins and the shared builtin
  element/window layer.
- [x] W5.2 Implement the CDP command/event client. `cdp.py` queues commands on
  the GTK main loop, waits with per-call timeouts/cancellation, decodes JSON
  results and typed protocol errors, and manages `GetDevToolsProtocolEventReceiver`
  subscriptions. The controller exposes the raw CDP vtable entry points.
- [x] W5.3 Implement navigation and history. `webview2/navigation.py` validates
  URLs, drives navigation/history/reload, waits for load-state events, and
  exposes title, current URL, and page source.
- [x] W5.4 Implement DOM lookup and element handles. The driver reuses the
  builtin page-side token registry and `BuiltinElement`.
- [x] W5.5 Implement click, type, clear, and submit. The shared builtin element
  action layer runs over CDP `Runtime.evaluate`.
- [x] W5.6 Implement text, attribute, property, displayed, enabled, and
  selected reads.
- [x] W5.7 Implement frames and execution contexts. Frame paths are threaded
  through the shared `wsCtx` helpers; async scripts use an async IIFE because
  CDP does not accept top-level `await`.
- [x] W5.8 Implement alerts. Dialogs are held from `Page.javascriptDialogOpening`
  and answered with `Page.handleJavaScriptDialog`.
- [x] W5.9 Implement screenshots. Viewport, full-page, and element clips use
  `Page.captureScreenshot`.
- [x] W5.10 Implement cookies through the Network CDP domain.
- [x] W5.11 Implement uploads and downloads. Uploads use
  `DOM.setFileInputFiles`; downloads use CDP download behavior/events with
  wait/save/consume/cancel support.
- [x] W5.12 Implement waits and network idle.
- [x] W5.13 Add unsupported-operation errors for missing CDP clients and
  closed sessions.
- [ ] W5.14 Add driver tests against a local test page. Fake-host CDP coverage
  is in `tests/test_webview2_driver.py`; a real controller run still needs a
  Windows machine.

### Phase 6: Recorder, eyedropper, AI tools

- [x] W6.1 Add the WebView2 JavaScript bridge shim. `webview2/bridge.py`
  installs `window.webkit.messageHandlers` over a CDP binding and dispatches
  `Runtime.bindingCalled` payloads.
- [x] W6.2 Wire recorder events.
- [x] W6.3 Wire the eyedropper.
- [x] W6.4 Wire network-idle tracking.
- [x] W6.5 Wire AI browser tools to the driver/bridge. The AI bridge uses the
  host's synchronous CDP evaluation path, and WebView2-specific dialog,
  download, and screenshot adapters cover the AI tools. Fake-host coverage is
  in `tests/test_webview2_ai.py`.
- [ ] W6.6 Add integration tests. Fake transport tests exist; real WebView2
  integration remains pending.

### Phase 7: Installer

- [x] W7.1 Add the NSIS installer script.
- [x] W7.2 Build a per-user install under `%LOCALAPPDATA%\Programs\WebStudio`.
- [x] W7.3 Include the app, Python, GTK/Adwaita DLLs, schemas, icons, and
  WebView2 loader.
- [x] W7.4 Detect the WebView2 Evergreen Runtime.
- [x] W7.5 Run the Evergreen bootstrapper when the runtime is missing. The
  installer checks the standard runtime locations and silently runs a bundled
  `MicrosoftEdgeWebView2Setup.exe` when supplied; otherwise it offers
  Microsoft's download page.
- [x] W7.6 Add Start Menu shortcut and `.webstudio` association. The
  installer registers the project ProgID under `HKCU\Software\Classes` and
  passes the selected file to the GApplication open handler.
- [x] W7.7 Add an uninstaller that preserves user data by default.
- [ ] W7.8 Test the installer on a clean Windows machine.
- [ ] W7.9 Test the build under Wine.

The NSIS script has been compiled and exercised under Wine with a stub payload:
install, `portable.flag` exclusion, shortcut creation, `.webstudio` ProgID
registration, and uninstall while preserving AppData all work.  Silent install
also skips the runtime prompt.  A full runtime build still depends on the
Wine/MSYS2 fork issue.

Start with the Evergreen bootstrapper. Add a fully offline fixed-version
WebView2 runtime only if the installer must work without network access.

### Phase 8: Verification

- [ ] W8.1 Keep the Linux test suite green.
- [x] W8.2 Run the Wine core smoke tests.  `GTK_SMOKE_OK` under Flatpak Wine
  11.0; the browser remains unavailable there as expected.
- [ ] W8.3 Run the Windows WebView2 integration tests.
- [ ] W8.4 Test the installer on a clean Windows machine.
- [ ] W8.5 Measure native Windows performance; do not use Wine as a proxy.
- [x] W8.6 Document Windows limitations and the WebView2 requirement.
  `docs/WINDOWS.md` covers the supported versions, Runtime requirement,
  installer behavior and out-of-scope platforms.

## 7. Acceptance criteria

- The installer installs and launches on Windows 10/11 x64.
- The project manager and editor open, save, and reopen projects.
- The embedded WebView2 browser opens and navigates.
- Tabs, named profiles, and incognito work.
- The recorder and eyedropper work.
- A sample flow runs browser actions, downloads, uploads, alerts, and
  screenshots.
- Manager runs use hidden WebView2 browsers.
- Linux/Flatpak behavior is unchanged.
- Wine runs the core app and shows a clear browser-unavailable state.
- No Selenium, no `msedgedriver`, and no unlicensed vendored binding.
- No Windows code imports WebKit.

## 8. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| HWND embedding fails | Phase 0 spike; fallback to separate WebView2 window or CEF |
| COM callbacks and GTK threading deadlock | Main-loop marshalling, per-call timeouts, event dispatch tests |
| CDP element/frame semantics are incomplete | Scope to the action catalog; add tests for each action |
| Multi-tab or multi-profile controllers misbehave | Test early; one host per tab; named profiles; fallback to one environment per profile |
| WebView2 Runtime missing | Detect and install the Evergreen bootstrapper |
| Wine cannot run WebView2 | Core-only Wine gate; browser tests on Windows |
| Third-party binding license | In-house binding; use only as reference |
| Installer is large or needs network | Bootstrapper first; fixed-version runtime only if required |
| Hidden manager host is not truly hidden | Hidden HWND test in Phase 0; fallback to offscreen host |
| DPI/focus issues | Scale-factor bounds and explicit focus tests |
| Driver session lifecycle | No Selenium session; direct WebView2/CDP calls |

## 9. Out of scope

- CEF as the primary backend.
- WebKitGTK on Windows.
- Selenium or `msedgedriver`.
- Windows 7/8.
- Code signing and SmartScreen reputation.
- Auto-update.
- A full WebDriver-compatible driver.
- 60 fps under Wine.
- Replacing Linux WebKitGTK.

## 10. Open items

- Confirm the borrowed Windows machine schedule for the Phase 0 spike.
- Choose `comtypes` first or `ctypes` first for the binding. Prefer
  `comtypes` for interface definitions and `ctypes` for anything it cannot
  express.
- Decide whether the first installer uses the Evergreen bootstrapper or a
  fixed-version runtime. Recommendation: bootstrapper first.
- Confirm whether AI browser tools need any CDP methods outside the initial
  action catalog.
- Confirm whether existing profile archives need migration for WebView2.

## 11. First implementation step

Start with Phase 0 on the borrowed Windows machine:

1. Minimal GTK4 window.
2. `WebView2Host` with a child `HWND`.
3. Navigate and resize.
4. Inject script and receive a web message.
5. CDP navigate, evaluate, and screenshot.
6. One CDP event receiver.
7. Hidden host test.

Do not start the full port until the spike passes.
