# Isoxya documentation

User documentation for the Windows and Linux builds and the AI provider
system. Build instructions are in [`../BUILD.md`](../BUILD.md). Architecture
decisions are recorded in [`adr.md`](adr.md).

## Contents

- [Windows support](#windows-support)
- [Linux support](#linux-support)
- [AI providers](#ai-providers)
- [AI conversation context](#ai-conversation-context)
- [AI harness investigation](ai-harness.md)
- [Commands for the AI](commands-for-the-ai.md)
- [Architecture decisions](adr.md)
- [Building from source](../BUILD.md)

## Windows support

Isoxya for Windows targets Windows 10 and Windows 11 on x64.  The desktop
application is native GTK4/libadwaita, and the embedded browser uses CEF in
off-screen rendering (OSR) mode through the bundled `cef2gtk` library.

### Requirements

- Windows 10 or Windows 11, x64.
- The installer or portable ZIP from the release build.  Both bundle the
  Python, GTK4, libadwaita, and CEF runtime files they need.
- No separate browser runtime installation is required.

### What works

- The project manager, editor, project files, settings and browser profiles.
- The embedded browser, tabs, named profiles, incognito windows, navigation,
  downloads, uploads, alerts, screenshots and the recorder/eyedropper.
- Browser automation through the CEF DevTools Protocol driver.  Selenium,
  Playwright, `msedgedriver` and an external browser process are not used.
- Per-user installation under `%LOCALAPPDATA%\Programs\Isoxya`, Start Menu
  and desktop shortcuts, `.isy` file association, and uninstall that
  keeps user data under AppData.
- Single-instance file forwarding.  Opening a `.isy` file while
  Isoxya is already running sends it to the existing process instead of
  starting a second editor.
- Background mode through a native notification-area icon.  The icon's menu
  opens or quits Isoxya, and flow/background notices use balloon/toast
  notifications from the same icon.

### Limitations

- Wine is supported only for the GTK core, build tooling and mocked tests.  It
  cannot run the CEF browser reliably, so Windows browser behavior must be
  tested on Windows.
- Windows 7/8, 32-bit Windows, code signing and SmartScreen reputation are out
  of scope.
- CEF updates are shipped with Isoxya; the browser runtime is not managed by
  a system-wide installer.
- Flow notifications on Windows use the notification-area balloon.  Opening
  the notification or choosing Open from the tray menu brings Isoxya back;
  the current flow's Stop/Retry/Skip actions are in the same tray menu.
- If Windows refuses to create the notification-area icon, background mode
  quits instead of leaving a windowless process that cannot be reached.

## Linux support

Isoxya for Linux is a native GTK4/libadwaita application.  The embedded
browser uses WebKitGTK 6.0.  Windows uses CEF in off-screen rendering mode.
The `cef2gtk` library keeps its Linux support for other applications, but
Isoxya does not select it on Linux.

### Requirements

- A Linux x64 desktop with GTK 4 and WebKitGTK 6.0.
- The Flatpak or AppImage from the release build, or a source checkout with
  the distribution's WebKitGTK 6.0 package installed.

### What works

- Project manager, editor, projects, settings, runs, notifications, tray
  behavior, and single-instance forwarding.
- WebKitGTK browser tabs with the existing profile, download, upload, alert,
  screenshot, recorder, eyedropper and automation behavior.

### Limitations

- Linux always uses WebKitGTK in Isoxya.  There is no CEF backend option.
- Browser behavior still has to be tested on Linux and Windows separately;
  Wine covers the GTK core, build tooling and mocked tests only.

## AI providers

Isoxya ships with first-party manifests for:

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
$XDG_CONFIG_HOME/isoxya/ai_providers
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
    "HTTP-Referer": "https://github.com/Isoxya/desktop",
    "X-Title": "Isoxya"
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

## AI conversation context

The ring around the AI send button shows how much of the selected model's
context window the next request will use. Older messages compact automatically
when the next request would use more than 80% of a known window.

To compact sooner, right-click the send button and choose **Compact conversation
now**. A normal left-click still sends, queues, or stops exactly as before.
Compaction runs in the background, and the send button and status line show
when a summary is in progress. If there is no conversation or a summary is
already running, the menu item is unavailable. If the conversation is already
compact enough, Isoxya reports that instead of dropping messages.

The build agent keeps a structured plan, repeated-failure guard, selector
help, and compact action probes. The measurements and replay fixtures are in
[`ai-harness.md`](ai-harness.md).
