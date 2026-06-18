# -*- coding: utf-8 -*-
"""The Ollama model list and streaming chat format."""

import json
import urllib.error
import urllib.request

from webstudio.ai.providers.base import (
    _http_error_message, _request_headers, _timeout, normalize_tool_calls,
    provider_endpoint_url,
)
from webstudio.ai.providers.registry import provider_info
from webstudio.ai.transport import cancellable_urlopen


def list_ollama_models(cfg, info=None):
    """The model names Ollama reports from its manifest's model endpoint."""
    info = info or provider_info(cfg.get("provider"))
    url = provider_endpoint_url(cfg, info, "models")
    request = urllib.request.Request(url, headers=_request_headers(cfg))
    try:
        with urllib.request.urlopen(
                request, timeout=_timeout(cfg)) as response:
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

    entries = payload.get("models") if isinstance(payload, dict) else None
    models = []
    for entry in entries or []:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("model")
        else:
            name = entry
        if name and str(name) not in models:
            models.append(str(name))
    return models


def stream_ollama_chat(cfg, url, request, on_chunk=None, should_stop=None):
    """Read Ollama's newline-delimited chat stream into the common shape."""
    content = ""
    thinking = ""
    tool_calls = []
    done_reason = ""
    finished = False
    stopped = False
    try:
        with cancellable_urlopen(request, timeout=_timeout(cfg),
                                   should_stop=should_stop) as response:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                stream_error = str(data.get("error") or "").strip()
                if stream_error:
                    raise RuntimeError(
                        "The provider reported an error: "
                        + stream_error[:300])
                message = data.get("message")
                if not isinstance(message, dict):
                    message = {}
                piece = str(message.get("content") or "")
                if piece:
                    content += piece
                    if on_chunk is not None:
                        on_chunk(piece, content)
                thought = str(message.get("thinking") or "")
                if thought:
                    thinking += thought
                calls = message.get("tool_calls")
                if isinstance(calls, list) and calls:
                    tool_calls.extend(calls)
                if data.get("done"):
                    finished = True
                    done_reason = str(
                        data.get("done_reason") or "").strip().lower()
                    break
                if should_stop is not None and should_stop():
                    stopped = True
                    break
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"{_http_error_message(exc)} (from {url})") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(
            f"The provider timed out after {int(_timeout(cfg))} seconds. "
            "The model may still be loading; try again."
        ) from exc
    if not finished and not stopped:
        raise RuntimeError("The provider closed the stream before it finished.")
    return {
        "content": content,
        "thinking": thinking,
        "tool_calls": normalize_tool_calls(tool_calls),
        "done_reason": done_reason,
    }
