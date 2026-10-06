# Custom AI providers

WebStudio ships with Ollama, Google Gemini and Groq.  All three use their
OpenAI-compatible endpoints.  You can add any other service that speaks the
**OpenAI** or **Anthropic** API shape by giving the application a JSON
manifest — no Python code is required.

Open **Settings → AI → Custom Providers** and choose **Import Provider JSON…**.
The file is validated, copied into the provider folder shown on that page, and
selected immediately.  You can also place `.json` files in:

```text
$XDG_CONFIG_HOME/webstudio/ai_providers
```

and press the reload button next to the folder path.  `$XDG_CONFIG_HOME`
defaults to `~/.config`.

## OpenAI-compatible service

This example is for a hosted service that uses a bearer token.  Change the
URLs, labels and optional headers to match the service.

```json
{
  "id": "openrouter",
  "label": "OpenRouter",
  "order": 40,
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
  "id": "anthropic",
  "label": "Anthropic",
  "order": 50,
  "protocol": "anthropic",
  "default_url": "https://api.anthropic.com/v1",
  "description": "Anthropic's Messages API.",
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
| `order` | Sort order; built-ins use 10, 20 and 30, and user providers default to 1000. |
| `protocol` | `openai` or `anthropic` for the two compatible API shapes. Every built-in uses `openai`. |
| `default_url` | Base URL used until the user edits the Server URL. |
| `api_key` | `true` when the service needs a key. |
| `api_key_env` | Optional environment variables checked when no key is saved in the keyring. |
| `auth` | `{"type": "bearer"}`, `{"type": "header", "name": "x-api-key"}`, or `{"type": "none"}`. |
| `headers` | Optional fixed HTTP headers. |
| `models` | Endpoint returning the model list. |
| `model` | Optional endpoint for one model, e.g. `/models/{model}`. |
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
