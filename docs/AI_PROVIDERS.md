# AI providers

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

## Local OpenAI-compatible server

LM Studio and Ollama both expose an OpenAI-compatible server on localhost.
The bundled LM Studio manifest uses the default address
`http://localhost:1234/v1`, no API key, and the usual `/models` and
`/chat/completions` paths.  Start the server in LM Studio's Developer tab,
then press **Fetch Models** in AI Settings.  If you enabled LM Studio's
server authentication, add a key with a custom manifest that uses
`{"type": "bearer"}`.

## OpenAI-compatible service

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

## Anthropic-compatible service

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

## Manifest fields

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
