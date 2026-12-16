<div align="center">

<img src="assets/build-assets/io.github.isoxya.Isoxya.svg" width="112" alt="Isoxya icon">

# Isoxya

**Build browser automations visually, run them, and keep the projects as files.**

</div>

Isoxya is a desktop app for building browser automations as connected
flows. You arrange actions on a graph, wire data between them, and run the
flow in an embedded browser. Projects are single `.isy` files you can
copy, back up, and share.

It runs on Linux (GTK4, libadwaita, WebKitGTK) and Windows 10/11 x64 (GTK4,
libadwaita, CEF).

## Screenshots

<table>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/graph-dark.png">
        <img src="docs/screenshots/graph-light.png" alt="Isoxya flow graph with connected browser and data actions" width="100%">
      </picture>
      <br>
      <sub>Build the flow on a graph and follow the data between actions.</sub>
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/actions-dark.png">
        <img src="docs/screenshots/actions-light.png" alt="Isoxya action list showing the same flow as compact rows" width="100%">
      </picture>
      <br>
      <sub>Use the compact action list when you do not need the canvas.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/browser-dark.png">
        <img src="docs/screenshots/browser-light.png" alt="Isoxya running an automation with the built-in browser open" width="100%">
      </picture>
      <br>
      <sub>Run the flow in the built-in browser and watch each step.</sub>
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/ai-dark.png">
        <img src="docs/screenshots/ai-light.png" alt="Isoxya AI assistant editing an automation" width="100%">
      </picture>
      <br>
      <sub>Ask the AI assistant to change a flow in plain language.</sub>
    </td>
  </tr>
</table>

## What you can do

- **Build flows visually.** Drag actions onto a canvas, connect outputs to
  inputs, and follow the path a run takes. A compact action list is available
  if you prefer it.
- **Automate the browser.** Navigate, wait, fill forms, click, upload and
  download files, handle dialogs, take screenshots, run JavaScript, and extract
  element or table data. Tabs, named profiles, and incognito windows are built
  in.
- **Record and pick.** Record browser interactions, or use the eyedropper to
  pick an element and fill in its locator.
- **Work with data.** Typed variables (text, numbers, booleans, lists,
  dictionaries, files, secrets), expressions, JSON, CSV, regex, dates, SQLite,
  and about 95 built-in actions in 13 groups.
- **Control the flow.** If/else, loops, try/catch/finally, retries, break,
  continue, and subflows. Reusable subflows can be published as extensions, and
  the Extensions page can browse the official store. Each installed extension
  has an on/off switch.
- **Run several projects.** The project manager runs projects at the same time,
  with pause, stop, retry, and skip. Runs can continue in the background, and
  they notify you when they need attention.
- **Run on a schedule.** Start saved projects on an interval, at a daily time,
  when a file changes, when Isoxya starts, or from a local webhook. Automatic
  runs use the saved project file and need Keep Running in the Background.
  A switch on each project card can pause automatic runs without blocking
  manual runs.
- **Use AI where it helps.** Prompt a model or extract fields with AI as
  ordinary actions. The context ring shows how full the next request is, and
  right-clicking the send button compacts a long conversation early. Local
  Ollama and LM Studio work out of the box, along with OpenAI, Anthropic,
  Gemini, Mistral, and other hosted services. You can add any OpenAI- or
  Anthropic-compatible service with a JSON file.

Secret values are stored in your desktop keyring, not in project files, and
API keys are kept out of the settings file.

## Install

Download the latest build from the
[releases page](https://github.com/Isoxya/desktop/releases).

| Platform | Package | Notes |
| --- | --- | --- |
| Linux x64 | `.flatpak` | Recommended. Uses the GNOME runtime and WebKitGTK. |
| Linux x64 | `.AppImage` | Self-contained; larger than a host-library build. |
| Windows 10/11 x64 | setup `.exe` | Per-user install, Start Menu shortcut, `.isy` file association. |
| Windows 10/11 x64 | portable `.zip` | Keeps settings and profiles beside the launcher. |

Windows needs no separate browser runtime installed. The Windows builds
include their own GTK, Python, and browser runtime. Every release lists
`SHA256SUMS` so you can verify your download.

Platform details and limitations are in
[the platform documentation](docs/README.md).

## AI providers

Isoxya includes provider manifests for Ollama, LM Studio, OpenAI,
Anthropic, Google Gemini, Groq, Mistral AI, xAI, DeepSeek, Cohere, Alibaba
Qwen, Moonshot AI (Kimi), Z.ai (GLM), Perplexity, and Meta Model API.

To add another service, open **Settings → AI → Custom Providers** and choose
**Import Provider JSON…**. See [the AI provider guide](docs/README.md#ai-providers)
for the manifest format and examples.

## Documentation

- [Platform and AI guide](docs/README.md): Windows and Linux behavior and
  limitations, and custom AI providers.
- [Building and developing](BUILD.md): building release artifacts, running a
  development checkout, tests, and the source layout.
- [Architecture decisions](docs/adr.md): why the project format, execution
  model, and browser backends work the way they do.

## Contributing

Issues and pull requests are welcome. Please read [BUILD.md](BUILD.md) for the
development setup and the test commands, and check
[the architecture notes](docs/adr.md) before changing the project format,
execution model, or graph wiring.

## License

Isoxya is free software licensed under the
[GNU General Public License v3.0 or later](COPYING).

The Windows embedded browser uses [CEF](https://bitbucket.org/chromiumembedded/cef)
through [cef2gtk](https://github.com/Isoxya/cef2gtk), which is also free
software. GTK, libadwaita, and WebKitGTK are provided by their respective
projects.
