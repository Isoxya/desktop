# -*- coding: utf-8 -*-
"""HTTP, SSE and request-shape helpers shared by every provider."""

import json
import os
import urllib.error

from webstudio.ai.config import (
    DEFAULT_AI_CONFIG, OPTION_SPECS, PROVIDER_GOOGLE,
)


def _base_url(config):
    return str(config.get("url") or "").strip().rstrip("/")

def _timeout(config):
    try:
        value = float(config.get("timeout", DEFAULT_AI_CONFIG["timeout"]))
    except (TypeError, ValueError):
        value = float(DEFAULT_AI_CONFIG["timeout"])
    return max(1.0, value)

def _api_key(config):
    """The key for a hosted provider, from the settings or the environment."""
    key = str(config.get("api_key") or "").strip()
    if not key:
        key = str(os.environ.get("GOOGLE_API_KEY")
                  or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "No Google API key is set. Add one in AI Settings.")
    return key

def _request_headers(config, stream=False):
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    if config.get("provider") == PROVIDER_GOOGLE:
        headers["x-goog-api-key"] = _api_key(config)
    return headers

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
    """The Ollama ``options`` object built from the stored settings."""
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

def _iter_sse_json(response):
    """Yield the JSON objects of a Server-Sent Events response."""
    data_lines = []
    for raw in response:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines = []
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
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            pass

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
        if isinstance(call.get("functionCall"), dict):
            function = call["functionCall"]
            raw_arguments = function.get("args", function.get("arguments", {}))
        else:
            function = call.get("function")
            if not isinstance(function, dict):
                function = call
            raw_arguments = function.get(
                "arguments", function.get("args", {}))
        name = str(function.get("name") or "").strip()
        thought_signature = str(
            call.get("thought_signature")
            or function.get("thought_signature") or "").strip()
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
        item = {
            "id": call_id,
            "name": name,
            "arguments": arguments,
        }
        if thought_signature:
            item["thought_signature"] = thought_signature
        normalized.append(item)
    return normalized
