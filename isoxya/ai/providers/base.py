# -*- coding: utf-8 -*-
"""HTTP, SSE and request-shape helpers shared by every provider."""

import json
import os
import urllib.error
import urllib.request

from isoxya import __version__
from isoxya.ai.config import DEFAULT_AI_CONFIG, OPTION_SPECS
from isoxya.ai.providers.registry import provider_info

# Cloudflare (used by Groq) rejects urllib's default signature with HTTP 403
# error 1010.  A stable application user agent is accepted and also makes
# provider logs identify Isoxya rather than a generic Python client.
USER_AGENT = f"Isoxya/{__version__}"


def _base_url(config):
    return str(config.get("url") or "").strip().rstrip("/")

def _timeout(config):
    try:
        value = float(config.get("timeout", DEFAULT_AI_CONFIG["timeout"]))
    except (TypeError, ValueError):
        value = float(DEFAULT_AI_CONFIG["timeout"])
    return max(1.0, value)

def _provider_info(config):
    return provider_info((config or {}).get("provider"))

def _api_key(config):
    """The key for a hosted provider, from the keyring or the environment."""
    info = _provider_info(config)
    key = str(config.get("api_key") or "").strip()
    if not key:
        try:
            from isoxya.ai.provider_keys import get_provider_api_key
            key = get_provider_api_key((config or {}).get("provider"))
        except Exception:
            # A missing keyring must not turn into a missing-key message for
            # an environment-backed setup, so fall through to the variables.
            key = ""
    if not key:
        for name in info.get("api_key_env") or []:
            key = str(os.environ.get(name) or "").strip()
            if key:
                break
    if not key and info.get("api_key"):
        label = str(info.get("label") or "AI provider")
        raise RuntimeError(
            f"No {label} API key is set. Add one in AI Settings.")
    return key

def _request_headers(config, stream=False):
    headers = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    info = _provider_info(config)
    auth = info.get("auth") if isinstance(info.get("auth"), dict) else {}
    kind = str(auth.get("type") or "none").strip().lower()
    if kind == "bearer":
        headers["Authorization"] = f"Bearer {_api_key(config)}"
    elif kind == "header":
        name = str(auth.get("name") or "Authorization").strip()
        headers[name] = _api_key(config)
    # A manifest can add fixed protocol headers (for example Anthropic's
    # ``anthropic-version`` or an OpenRouter attribution header).  Never let
    # them silently replace the authentication header built above.
    for name, value in (info.get("headers") or {}).items():
        if not any(existing.lower() == str(name).lower()
                   for existing in headers):
            headers[str(name)] = str(value)
    if (info.get("protocol") == "anthropic"
            and not any(name.lower() == "anthropic-version"
                        for name in headers)):
        headers["anthropic-version"] = "2023-06-01"
    return headers

def provider_endpoint_url(config, info, endpoint, **values):
    """Build one provider URL from its manifest endpoint description."""
    spec = info.get(endpoint) if isinstance(info.get(endpoint), dict) else {}
    path = str(spec.get("path") or "").strip()
    if not path:
        label = str((info or {}).get("label") or "This provider")
        raise RuntimeError(f"{label} does not define the {endpoint} endpoint.")
    try:
        path = path.format(**values)
    except KeyError as exc:
        raise RuntimeError(
            f"The {endpoint} endpoint for "
            f"{info.get('label') or 'this provider'} needs {exc}.") from exc
    base = _base_url(config)
    suffix = str(spec.get("base_suffix") or "").strip()
    if suffix and base.endswith(suffix):
        base = base[:-len(suffix)].rstrip("/")
    return f"{base}/{path.lstrip('/')}" if path else base

def _response_error(data):
    """The readable error a provider put in a JSON response, if any."""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("status")
                   or error).strip()
    return str(error or "").strip()

def _http_error_message(exc):
    """Turn an HTTPError into one line, preferring the provider's message."""
    try:
        raw = exc.read().decode("utf-8", "replace")
    except Exception:
        raw = ""
    detail = raw[:500]
    try:
        data = json.loads(raw)
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            detail = str(error.get("message") or error.get("status")
                         or detail)
        elif error:
            detail = str(error)
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    return f"HTTP {exc.code} {exc.reason}: {detail[:500]}"

def build_options(config):
    """The shared request options built from the stored settings."""
    options = {}
    for key, kind in OPTION_SPECS.items():
        if key not in config:
            continue
        raw = config.get(key)
        if raw is None or raw == "":
            continue
        try:
            options[key] = kind(raw)
        except (TypeError, ValueError):
            continue
    return options

def _iter_sse_json(response, done_marker=None):
    """Yield the JSON objects of a Server-Sent Events response.

    ``done_marker`` lets OpenAI-compatible streams signal completion with a
    plain ``[DONE]`` data line; callers then receive a single ``None``.
    """
    data_lines = []
    for raw in response:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines = []
                if done_marker and payload.strip() == done_marker:
                    yield None
                    return
                try:
                    yield json.loads(payload)
                except json.JSONDecodeError:
                    continue
            continue
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif line.startswith(("event:", "id:", "retry:")):
            continue
        else:
            # Some servers send one JSON object per line without SSE framing.
            data_lines.append(line)
    if data_lines:
        payload = "\n".join(data_lines)
        if done_marker and payload.strip() == done_marker:
            yield None
            return
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            pass

def positive_int(value):
    """A positive whole number from a provider metadata value, or ``None``."""
    if value is None or value == "":
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def request_json(config, url, data=None, method=None, stream=False):
    """Send one provider request and return its decoded JSON payload.

    All providers share the same transport error handling: HTTP and URL
    failures become messages that name the endpoint, and a provider-reported
    error in the payload is raised before the caller interprets the response.
    """
    request = urllib.request.Request(
        url, data=data, headers=_request_headers(config, stream=stream),
        method=method,
    )
    try:
        with urllib.request.urlopen(
                request, timeout=_timeout(config)) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"{_http_error_message(exc)} (from {url})") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{url} did not return JSON: {body[:200]}") from exc
    error = _response_error(payload)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    return payload


def normalize_tool_calls(calls):
    """Turn provider tool calls into the small shape the agent loop uses.

    Providers spell the arguments as an object, and some models write a JSON
    string instead.  Both are accepted here; malformed arguments are kept
    under ``_raw`` so the tool can answer with a useful error instead of the
    request dying.
    """
    normalized = []
    for index, call in enumerate(calls or []):
        if not isinstance(call, dict):
            continue
        function = call.get("function")
        if not isinstance(function, dict):
            function = call
        raw_arguments = function.get(
            "arguments", function.get("args", {}))
        name = str(function.get("name") or "").strip()
        if isinstance(raw_arguments, str):
            try:
                parsed = json.loads(raw_arguments)
            except (json.JSONDecodeError, ValueError):
                parsed = None
            arguments = parsed if isinstance(parsed, dict) else {
                "_raw": raw_arguments,
            }
        elif isinstance(raw_arguments, dict):
            arguments = raw_arguments
        else:
            arguments = {}
        call_id = str(call.get("id") or function.get("id") or "").strip()
        if not call_id:
            call_id = f"call_{index + 1}"
        normalized_call = {
            "id": call_id,
            "name": name,
            "arguments": arguments,
        }
        # Some OpenAI-compatible providers attach required round-trip
        # metadata to a tool call.  Gemini 3, for example, puts a thought
        # signature in ``extra_content`` and rejects the next request when
        # the assistant call is replayed without it.
        extra_content = call.get("extra_content")
        if isinstance(extra_content, dict) and extra_content:
            normalized_call["extra_content"] = extra_content
        normalized.append(normalized_call)
    return normalized
