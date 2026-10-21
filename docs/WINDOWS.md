# Windows support

WebStudio for Windows targets Windows 10 and Windows 11 on x64.  The desktop
application is native GTK4/libadwaita, and the embedded browser uses the
Microsoft Edge WebView2 Evergreen Runtime.

## Requirements

- Windows 10 or Windows 11, x64.
- The Microsoft Edge WebView2 Evergreen Runtime.  It is normally installed
  with Windows 10/11 and Microsoft Edge; the browser panel reports a clear
  unavailable state if it is missing.
- The installer or portable ZIP from the release build.  The portable ZIP
  includes Python, GTK4, libadwaita and `WebView2Loader.dll`; it does not
  include the WebView2 Runtime itself.

The installer checks for the Runtime in both machine-wide and per-user
locations and can run a bundled `MicrosoftEdgeWebView2Setup.exe` when the
build supplied one.  Otherwise it offers Microsoft's WebView2 download page.
See `BUILDING.md` for build options.

## What works

- The project manager, editor, project files, settings and browser profiles.
- The embedded browser, tabs, named profiles, incognito windows, navigation,
  downloads, uploads, alerts, screenshots and the recorder/eyedropper.
- Browser automation through the WebView2 CDP driver.  Selenium and
  `msedgedriver` are not used.
- Per-user installation under `%LOCALAPPDATA%\Programs\WebStudio`, Start Menu
  and desktop shortcuts, `.webstudio` file association, and uninstall that
  keeps user data under AppData.
- Single-instance file forwarding.  Opening a `.webstudio` file while
  WebStudio is already running sends it to the existing process instead of
  starting a second editor.
- Background mode through a native notification-area icon.  The icon's menu
  opens or quits WebStudio, and flow/background notices use balloon/toast
  notifications from the same icon.

## Limitations

- Wine is supported only for the GTK core and fallback build tooling.  It
  cannot run WebView2, so Windows browser behavior must be tested on Windows.
- Windows 7/8, 32-bit Windows, code signing and SmartScreen reputation are out
  of scope.
- WebView2 Runtime updates are managed by Microsoft, not by WebStudio.
- Flow notifications on Windows use the notification-area balloon.  Opening
  the notification or choosing Open from the tray menu brings WebStudio back;
  the current flow's Stop/Retry/Skip actions are in the same tray menu.
- If Windows refuses to create the notification-area icon, background mode
  quits instead of leaving a windowless process that cannot be reached.
