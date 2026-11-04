<div align="center">

<img src="webstudio/build-assets/com.github.allaeddineomc.webstudio.svg" width="112" alt="WebStudio icon">

# WebStudio

**Build browser automations visually, run them reliably, and keep everything on your desktop.**

WebStudio is a native GTK4/libadwaita automation studio with an embedded
browser, a graph editor, typed variables, AI actions, and portable project
files. It runs on Linux with WebKitGTK and on Windows with CEF.

[Documentation](docs/README.md) ·
[Architecture](docs/adr.md) ·
[Windows](docs/README.md#windows-support) ·
[Linux](docs/README.md#linux-support) ·
[AI providers](docs/README.md#ai-providers)

![Platforms](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-6c7ae0?style=flat-square)
![Actions](https://img.shields.io/badge/built--in%20actions-95-2ea043?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue?style=flat-square)

</div>

---

## Why WebStudio

Most browser automation is written as a script, then debugged through log
files. WebStudio keeps the flow, the data, the browser, and the run visible in
one place:

- **See the whole workflow.** Build flows as connected cards in the graph, or
  switch to the action list for a compact view. Variables wire into action
  settings instead of hiding in code.
- **Use the browser you are automating.** Tabs, profiles, downloads, uploads,
  alerts, screenshots, and an element picker live inside the editor.
- **Keep projects portable.** A `.webstudio` file is a zip archive containing
  the flow, variables, and file values. It can be copied, backed up, and
  opened on another machine.
- **Run more than one project.** The project manager can run separate projects
  at the same time, with pause, stop, retry, and skip controls. Runs keep going
  when the window is closed when background mode is enabled.
- **Bring your own AI.** Use local Ollama or LM Studio, or any service that
  speaks the OpenAI or Anthropic API shape. Prompts and AI field extraction are
  ordinary actions in the flow.

## Feature tour

### Visual automation

- **95 built-in actions** across 13 categories: variables and data, files,
  web APIs, SQLite, shell and Python scripting, AI, control flow, subflows,
  browser navigation, cookies, page interaction, extraction, and waits.
- **Graph-first editing.** Drag actions onto the canvas, connect outputs to
  variables and inputs, and follow the execution path without reading a script.
- **Recorder and eyedropper.** Capture browser interactions or pick an element
  on the page to fill in a locator.
- **Subflows and extensions.** Extract part of a flow into a reusable subflow,
  then publish selected subflows as an extension that adds actions to the
  catalog.

### Browser work

- **Embedded browser with tabs and profiles.** Keep separate logins, use
  incognito sessions, and hand a run a named profile.
- **The usual browser jobs.** Navigate, wait for network idle, fill forms,
  click, upload and download files, handle dialogs, take screenshots, run
  JavaScript, and extract element or table data.
- **Built-in automation driver.** Browser actions use WebKitGTK on Linux and
  CEF's DevTools Protocol on Windows. Selenium, Playwright, a WebDriver
  executable, or an external browser is not required.

### Data and execution

- **Typed variables** for text, numbers, booleans, lists, dictionaries, files,
  and secrets. Secret values live in the desktop keyring, not in project files.
- **Expressions and transformations** for conditions and math, plus JSON, CSV,
  regex, date/time, lists, dictionaries, strings, and SQLite.
- **Real control flow:** if/else branches, repeat/while/for-each loops,
  try/catch/finally, retries, break, continue, and rethrow.
- **Durable run state.** Runs continue while the project manager is closed,
  notify you when attention is needed, and can be retried or skipped after a
  failure.

### AI without lock-in

- **First-party provider manifests** for Ollama, LM Studio, OpenAI, Anthropic,
  Gemini, Groq, Mistral, xAI, DeepSeek, Cohere, Qwen, Kimi, GLM, Perplexity,
  and Meta Model API.
- **Custom providers with JSON only.** Import a manifest for any
  OpenAI-compatible or Anthropic-compatible service; no Python code needed.
- **AI in the flow and beside it.** `Prompt_AI` and `Extract_Fields_with_AI`
  are actions, and the assistant can inspect the project, edit actions, and
  query the browser.

## Install

Download the latest build from the
[releases page](https://github.com/allaeddineomc/webstudio/releases).

| Platform | Package | Notes |
| --- | --- | --- |
| Linux x64 | `.flatpak` | Recommended. Uses the GNOME runtime and WebKitGTK. |
| Linux x64 | `.AppImage` | Self-contained; larger than a host-library build. |
| Windows 10/11 x64 | setup `.exe` | Per-user install, Start Menu shortcut, `.webstudio` association. |
| Windows 10/11 x64 | portable `.zip` | Stores settings and profiles beside the launcher. |

No separate WebView2 or Microsoft Edge installation is required on Windows.
The portable Windows build bundles Python, GTK, and the CEF off-screen runtime.

## Build from source

Complete requirements and packaging details are in
[the documentation](docs/README.md#building-webstudio-releases). In short:

### Linux

You need `flatpak`, `flatpak-builder`, the GNOME 51 Platform and SDK, and
`appimagetool` or `linuxdeploy`. Then run:

```sh
tools/build-release.sh
```

Use `--only flatpak` or `--only appimage` to build one artifact. The script
builds from a throw-away snapshot and writes the results to `dist/`.

### Windows

Build natively on Windows 10/11 x64 with MSYS2 UCRT64 and its GTK4,
PyGObject, NSIS, and compiler packages:

```bat
tools\build.bat
```

The script downloads the pinned CEF 134 and
[cef2gtk](https://github.com/allaeddineomc/cef2gtk) sources, stages the GTK and
CEF runtime, and writes the installer, portable ZIP, and `SHA256SUMS` to
`dist\`.

### Run a development checkout

On Linux, install the distribution packages for GTK4, libadwaita, PyGObject,
and WebKitGTK 6.0, then run from the repository root:

```sh
git clone https://github.com/allaeddineomc/webstudio.git
cd webstudio
python3 -m webstudio.main
```

## How it fits together

```text
webstudio/
├── actions/        action catalog, runtime interpreter, browser actions
├── ai/             provider adapters, streaming, agent tools
├── browser/        embedded browser, profiles, recorder, CEF/WebKit drivers
├── graph/          flow graph model, ports, wiring, layout
├── project/        .webstudio archive, schema, persistence
├── projects/       project manager, import/export, recent projects
├── runs/           concurrent run registry and run notices
├── settings/       preferences, AI and browser settings
├── ui/             GTK shell, panels, dialogs, file pickers
└── variables/      typed values, file blobs, references, reconciliation
```

The project format is intentionally simple: a zip archive with `project.json`
at the root and immutable file values under `files/<sha256>`. See
[the architecture decisions](docs/adr.md) for the reasoning behind the archive
format, safe expressions, subflows, concurrent runs, secret storage, and the
Linux browser decision.

## Testing

The test suite is headless by default. GTK and WebKit tests are skipped when
the desktop stack is unavailable:

```sh
python3 -m unittest
```

On a headless Linux machine, opt into the GTK tests and run them under Xvfb:

```sh
WEBSTUDIO_GTK_TESTS=1 xvfb-run -a python3 -m unittest
```

## Contributing

Issues and pull requests are welcome. Before opening a change:

1. Keep platform-specific behavior in its platform layer. Linux uses
   WebKitGTK; Windows uses CEF.
2. Add or update a headless test for behavior that does not need a display.
3. Run the relevant tests, and check the
   [architecture notes](docs/adr.md) before changing the project format,
   execution model, or graph wiring.

## License

WebStudio is free software licensed under the
[GNU General Public License v3.0 or later](COPYING).

The Windows embedded browser uses [CEF](https://bitbucket.org/chromiumembedded/cef)
through [cef2gtk](https://github.com/allaeddineomc/cef2gtk), which is also free
software. GTK, libadwaita, and WebKitGTK are provided by their respective
projects.
