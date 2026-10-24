# WebStudio documentation

This is the project's user and build documentation. Architecture decisions
are recorded in [`adr.md`](adr.md).

## Contents

- [Building WebStudio releases](#building-webstudio-releases)
- [Windows support](#windows-support)
- [Linux support](#linux-support)
- [AI providers](#ai-providers)
- [Architecture decisions](adr.md)

## Building WebStudio releases

The release output is one directory, `dist/`, containing:

```text
WebStudio-<version>-windows-x64-setup.exe
WebStudio-<version>-windows-x64-portable.zip
WebStudio-<version>-x86_64.flatpak
WebStudio-<version>-x86_64.AppImage
SHA256SUMS
```

Build the Windows artifacts natively on Windows.  Build the Linux artifacts
on Linux.  The Linux script can then collect both sets into one directory.

### Windows

Requirements:

- Windows 10/11 x64.
- MSYS2 at `C:\msys64` (or pass `-Msys2Root DIR` / set `MSYS2_ROOT`).
- The UCRT64 GTK4/PyGObject/NSIS packages.  In an MSYS2 UCRT64 shell:

```sh
pacman -S --needed \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-python-gobject \
  mingw-w64-ucrt-x86_64-gtk4 \
  mingw-w64-ucrt-x86_64-libadwaita \
  mingw-w64-ucrt-x86_64-adwaita-icon-theme \
  mingw-w64-ucrt-x86_64-gdk-pixbuf2 \
  mingw-w64-ucrt-x86_64-librsvg \
  mingw-w64-ucrt-x86_64-shared-mime-info \
  mingw-w64-ucrt-x86_64-hicolor-icon-theme \
  mingw-w64-ucrt-x86_64-nsis \
  mingw-w64-ucrt-x86_64-python-urllib3 \
  mingw-w64-ucrt-x86_64-python-pillow \
  mingw-w64-ucrt-x86_64-cantarell-fonts
```

- The CEF 134 Windows x64 minimal archive.  The build downloads the pinned
  archive automatically, or pass `-CefArchive PATH` to use a local copy.
- The cef2gtk source archive.  The build downloads the pinned commit from
  GitHub automatically, or pass `-Cef2GtkArchive PATH` to use a local copy.
- `g++` from MSYS2 UCRT64, used to compile `cef2gtk.dll` and its helper.

Run from the repository root in `cmd.exe`:

```bat
tools\build.bat
```

Useful options:

```bat
tools\build.bat -Output C:\build\dist
tools\build.bat -Msys2Root D:\msys64
tools\build.bat -CefArchive C:\path\to\cef_binary.tar.bz2
tools\build.bat -Cef2GtkArchive C:\path\to\cef2gtk.tar.gz
tools\build.bat -SkipInstaller
tools\build.bat -SkipPortable
tools\build.bat -Tests
tools\build.bat -KeepWork
```

The script stages the runtime in `%TEMP%`, removes it on exit, and writes the
installer, portable ZIP and `SHA256SUMS` to `dist\`.  The cef2gtk source is
fetched from GitHub at a pinned commit, so no local cef2gtk checkout is needed.

For Python-only development on an existing checkout, install the binding
separately:

```sh
python -m pip install "git+https://github.com/allaeddineomc/cef2gtk.git#subdirectory=python"
```

### Linux

Requirements:

- `flatpak` and `flatpak-builder`.
- `org.gnome.Platform//51` and `org.gnome.Sdk//51` from Flathub.
- `appimagetool` (preferred) or `linuxdeploy`.  The AppImage stage copies the
  complete GNOME runtime into the AppDir, so it does not need linuxdeploy's
  dependency-deployment pass.

The Flatpak build downloads the CEF 134 Linux archive and the pinned `cef2gtk`
source, then strips the staged CEF libraries.  The first build therefore needs
network access and roughly 2 GB of temporary space.

Build both Linux artifacts (Windows is skipped by default):

```sh
tools/build-release.sh
```

#### Fedora container

Flatpak-builder needs a nested mount namespace.  In a rootless Podman
container that means running the build container with `--privileged`:

```sh
podman run --rm -it --privileged \
  -v "$PWD:/work:Z" -w /work \
  registry.fedoraproject.org/fedora-toolbox:45 bash

dnf install -y flatpak flatpak-builder python3 which tar gzip
flatpak remote-add --if-not-exists flathub \
  https://flathub.org/repo/flathub.flatpakrepo
flatpak install -y --noninteractive flathub \
  org.gnome.Platform//51 org.gnome.Sdk//51

curl -fL -o /usr/local/bin/appimagetool \
  https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x /usr/local/bin/appimagetool

APPIMAGE_EXTRACT_AND_RUN=1 tools/build-release.sh
```

`APPIMAGE_EXTRACT_AND_RUN=1` lets appimagetool run without FUSE in the
container.  The same environment variable is needed if the host cannot mount
AppImages.

Collect artifacts built on Windows too (copy the Windows `dist\` folder to the
Linux machine first):

```sh
tools/build-release.sh --windows-artifacts /path/to/windows/dist
```

Other options:

```sh
tools/build-release.sh --only flatpak
tools/build-release.sh --only appimage
tools/build-release.sh --output /tmp/webstudio-dist
tools/build-release.sh --keep-work
```

The script builds from a throw-away source snapshot, keeps Flatpak state in its
work directory, stages artifacts first, and removes the work directory on
success or failure.

### Notes

- The Flatpak and AppImage include the CEF 134 off-screen runtime used by
  Linux Compatibility Mode.  The CEF libraries are stripped during packaging.
- The AppImage is assembled from the GNOME Flatpak runtime plus the app's
  Flatpak build tree.  It is self-contained, but larger than an AppImage built
  against host libraries.
- The Windows portable ZIP bundles the UCRT64 GTK/Python runtime and the CEF
  off-screen runtime.  No separate WebView2 or Microsoft Edge installation is
  needed.
- A portable build stores settings, profiles, cache and CEF data in the
  `portable/` folder beside the launcher.  The installer does not ship
  `portable.flag`, so installed copies use normal Windows AppData folders.
- The installer registers `.webstudio` files for the current user.  Opening a
  project file launches the editor and loads that project.  If WebStudio is
  already running, the second process forwards the file through a local named
  pipe and exits, so only one editor window opens.  Uninstalling removes only
  the file type and ProgID values that WebStudio added.
- The Windows browser is CEF in off-screen rendering mode.  It does not use a
  child HWND, so GTK owns clipping, stacking, overview and window handling.
- Linux uses WebKitGTK by default.  Turning on **Compatibility Mode** in
  Preferences switches Linux to the bundled CEF backend; it is off by default
  and the row is hidden on Windows.  Switching backends reloads open browser
  tabs through the normal profile-rebuild path.
- Wine is only for the GTK core, build tooling and mocked tests.  CEF browser
  behavior must be tested on Windows.  Native Windows builds should use
  `tools/build.bat`.

## Windows support

WebStudio for Windows targets Windows 10 and Windows 11 on x64.  The desktop
application is native GTK4/libadwaita, and the embedded browser uses CEF in
off-screen rendering (OSR) mode through the bundled `cef2gtk` library.

### Requirements

- Windows 10 or Windows 11, x64.
- The installer or portable ZIP from the release build.  Both bundle the
  Python, GTK4, libadwaita, and CEF runtime files they need.
- No separate WebView2 or Microsoft Edge runtime installation is required.

### What works

- The project manager, editor, project files, settings and browser profiles.
- The embedded browser, tabs, named profiles, incognito windows, navigation,
  downloads, uploads, alerts, screenshots and the recorder/eyedropper.
- Browser automation through the CEF DevTools Protocol driver.  Selenium,
  Playwright, `msedgedriver` and an external browser process are not used.
- Per-user installation under `%LOCALAPPDATA%\Programs\WebStudio`, Start Menu
  and desktop shortcuts, `.webstudio` file association, and uninstall that
  keeps user data under AppData.
- Single-instance file forwarding.  Opening a `.webstudio` file while
  WebStudio is already running sends it to the existing process instead of
  starting a second editor.
- Background mode through a native notification-area icon.  The icon's menu
  opens or quits WebStudio, and flow/background notices use balloon/toast
  notifications from the same icon.

### Limitations

- Wine is supported only for the GTK core, build tooling and mocked tests.  It
  cannot run the CEF browser reliably, so Windows browser behavior must be
  tested on Windows.
- Windows 7/8, 32-bit Windows, code signing and SmartScreen reputation are out
  of scope.
- CEF updates are shipped with WebStudio; the browser runtime is not managed by
  a system-wide installer.
- Flow notifications on Windows use the notification-area balloon.  Opening
  the notification or choosing Open from the tray menu brings WebStudio back;
  the current flow's Stop/Retry/Skip actions are in the same tray menu.
- If Windows refuses to create the notification-area icon, background mode
  quits instead of leaving a windowless process that cannot be reached.

## Linux support

WebStudio for Linux is a native GTK4/libadwaita application.  The embedded
browser uses WebKitGTK 6.0 by default.  A Linux-only **Compatibility Mode**
preference selects the bundled CEF off-screen backend instead.  The setting is
off by default and is not shown on Windows, where CEF is always used.

### Requirements

- A Linux x64 desktop with GTK 4 and WebKitGTK 6.0 for the default backend.
- The Flatpak or AppImage from the release build for the bundled CEF runtime.
  Source checkouts can stage `cef2gtk` and the CEF Linux runtime manually; see
  the cef2gtk documentation.
- CEF needs NSS, ATK/AT-SPI, Xcomposite, and the usual X11/EGL desktop
  libraries at runtime.  The Flatpak and AppImage carry the runtime they need.

### Compatibility Mode

- **Preferences → Browser Profile → Compatibility Mode** enables CEF on Linux.
- Turning it on or off saves immediately and rebuilds open browser tabs.
- If the CEF runtime is missing, the preference stays visible but the browser
  panel reports that the CEF off-screen runtime is unavailable instead of
  silently falling back to WebKitGTK.
- CEF runs in software off-screen rendering and launches helpers without the
  Chromium zygote, so it works inside the Flatpak sandbox.  WebKitGTK remains
  the lighter default for normal Linux use.

### What works

- Project manager, editor, projects, settings, runs, notifications, tray
  behavior, and single-instance forwarding.
- WebKitGTK browser tabs with the existing profile, download, upload, alert,
  screenshot, recorder, eyedropper and automation behavior.
- CEF browser tabs when Compatibility Mode is enabled, including named
  profiles, incognito windows, navigation, DevTools automation, downloads,
  uploads, alerts, screenshots, and the recorder/eyedropper.
- Flatpak and AppImage builds include the CEF runtime and do not require a
  separate system Chromium or Microsoft Edge installation.

### Limitations

- Compatibility Mode is a Linux fallback, not a general backend picker.
  Windows always uses CEF.
- CEF's Linux runtime is large; packaged builds strip it, but the artifacts
  are still noticeably bigger than WebKitGTK-only builds.
- CEF runs without Chromium's sandbox and zygote in the packaged Linux build.
  This is required for Flatpak and similar sandboxes.

## AI providers

WebStudio ships with first-party manifests for:

- **Local:** Ollama and LM Studio.
- **Hosted:** OpenAI, Anthropic, Google Gemini, Groq, Mistral AI, xAI
  (Grok), DeepSeek, Cohere, Alibaba Qwen, Moonshot AI (Kimi), Z.ai (GLM),
  Perplexity, and Meta Model API.

Every hosted provider uses its own official API.  Aggregators and resellers
such as OpenRouter, Together, Fireworks, DeepInfra, Cerebras, and GitHub
Models are not bundled; add one yourself only if you trust it.  Cloud
deployment products that need per-deployment URLs or cloud signing (Azure
OpenAI, Amazon Bedrock, Google Vertex AI) also need a custom manifest or a
small adapter.

You can add any other service that speaks the **OpenAI** or **Anthropic** API
shape by giving the application a JSON manifest — no Python code is required.

Open **Settings → AI → Custom Providers** and choose **Import Provider JSON…**.
The file is validated, copied into the provider folder shown on that page, and
selected immediately.  You can also place `.json` files in:

```text
$XDG_CONFIG_HOME/webstudio/ai_providers
```

and press the reload button next to the folder path.  `$XDG_CONFIG_HOME`
defaults to `~/.config`.

### Local OpenAI-compatible server

LM Studio and Ollama both expose an OpenAI-compatible server on localhost.
The bundled LM Studio manifest uses the default address
`http://localhost:1234/v1`, no API key, and the usual `/models` and
`/chat/completions` paths.  Start the server in LM Studio's Developer tab,
then press **Fetch Models** in AI Settings.  If you enabled LM Studio's
server authentication, add a key with a custom manifest that uses
`{"type": "bearer"}`.

### OpenAI-compatible service

This example is for a hosted service that uses a bearer token.  Change the
URLs, labels and optional headers to match the service.

```json
{
  "id": "openrouter",
  "label": "OpenRouter",
  "order": 1000,
  "protocol": "openai",
  "default_url": "https://openrouter.ai/api/v1",
  "description": "OpenRouter's OpenAI-compatible API.",
  "api_key": true,
  "api_key_env": ["OPENROUTER_API_KEY"],
  "api_key_label": "OpenRouter API Key",
  "api_key_tooltip": "Stored securely in the system keyring.",
  "auth": {"type": "bearer"},
  "url_label": "API Base URL",
  "url_tooltip": "Usually https://openrouter.ai/api/v1",
  "headers": {
    "HTTP-Referer": "https://github.com/allaeddineomc/webstudio",
    "X-Title": "WebStudio"
  },
  "models": {"path": "/models"},
  "model": {"path": "/models/{model}"},
  "chat": {"path": "/chat/completions"},
  "generate": {"path": "/chat/completions"},
  "options": {
    "top_k": false,
    "max_tokens": true
  }
}
```

### Anthropic-compatible service

Anthropic uses `x-api-key` authentication and a required
`anthropic-version` header.  The protocol adapter adds the version header
automatically when it is not listed, and translates tool calls and tool
results to Anthropic content blocks.

```json
{
  "id": "custom-anthropic",
  "label": "Custom Anthropic",
  "order": 1000,
  "protocol": "anthropic",
  "default_url": "https://api.anthropic.com/v1",
  "description": "An Anthropic-compatible Messages API.",
  "api_key": true,
  "api_key_env": ["ANTHROPIC_API_KEY"],
  "api_key_label": "Anthropic API Key",
  "api_key_tooltip": "Stored securely in the system keyring.",
  "auth": {"type": "header", "name": "x-api-key"},
  "headers": {"anthropic-version": "2023-06-01"},
  "url_label": "API Base URL",
  "url_tooltip": "Usually https://api.anthropic.com/v1",
  "models": {"path": "/models"},
  "model": {"path": "/models/{model}"},
  "chat": {"path": "/messages"},
  "generate": {"path": "/messages"},
  "default_max_tokens": 4096,
  "options": {
    "top_k": true,
    "max_tokens": true
  }
}
```

### Manifest fields

| Field | Meaning |
| --- | --- |
| `id` | Unique provider id. Letters, digits, `.`, `_` and `-`; cannot replace a built-in id. |
| `label` | Name shown in the provider dropdown. |
| `order` | Sort order; built-ins use 10–140, and user providers default to 1000. |
| `protocol` | `openai` or `anthropic` for the two compatible API shapes. |
| `default_url` | Base URL used until the user edits the Server URL. |
| `api_key` | `true` when the service needs a key. |
| `api_key_env` | Optional environment variables checked when no key is saved in the keyring. |
| `auth` | `{"type": "bearer"}`, `{"type": "header", "name": "x-api-key"}`, or `{"type": "none"}`. |
| `headers` | Optional fixed HTTP headers. |
| `system_role` | Optional OpenAI-protocol role used for system messages. Defaults to `system`; Cohere uses `developer`. |
| `models` | Endpoint returning the model list. |
| `model` | Optional endpoint for one model, e.g. `/models/{model}`. |
| `details` | Optional native endpoint for one model's metadata. It accepts `path`, `method` (`GET` or `POST`), `base_suffix` (for APIs whose root is above the chat base URL), `model_field` (the POST field that carries the model id), and `flatten` (nested response objects to merge into the model entry). Ollama uses this for `/api/show` and its `model_info` context length. |
| `chat` | Endpoint used for streamed chat and agent tool calls. |
| `generate` | Endpoint used for single prompts. |
| `default_max_tokens` | Anthropic `max_tokens` fallback when Max Tokens is not set. |
| `options` | Which request-option rows apply; currently `top_k` and `max_tokens`. Use `false` to hide an unsupported option. |

A service that needs no authentication can use `"api_key": false` and
`"auth": {"type": "none"}`.  Its model endpoint must return a list in the
provider's native shape (`{"data": [...]}` for OpenAI/Anthropic compatibles,
or a plain list).

Each provider's API key is stored in the desktop keyring under its own
provider id. Switching providers loads only that provider's key; the key is
never written to the application settings file.
