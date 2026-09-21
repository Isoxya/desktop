# -*- coding: utf-8 -*-
"""The Anthropic-compatible model list and streaming Messages format.

Anthropic and services that implement its Messages API use a different wire
shape from OpenAI: the system prompt is a top-level field, tool calls are
content blocks, and tool results are a user message.  The provider manifest
supplies the base URL and endpoint paths; this module only translates the
provider-neutral conversation to that shape.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from webstudio.ai.providers.base import (
    _http_error_message, _iter_sse_json, _request_headers, _response_error,
    _timeout, build_options, normalize_tool_calls, provider_endpoint_url,
)
from webstudio.ai.transport import cancellable_urlopen

DEFAULT_MAX_TOKENS = 4096


def _anthropic_text(content):
    """The text of a message content field, with list content accepted."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return "" if content is None else str(content)


def _anthropic_arguments(arguments):
    """Tool arguments as the object Anthropic's ``input`` field expects."""
    if isinstance(arguments, dict):
        return arguments
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
        except (json.JSONDecodeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _anthropic_content_blocks(text, images):
    """The content blocks for a user prompt and its attached images."""
    blocks = []
    if text:
        blocks.append({"type": "text", "text": text})
    for mime_type, data in images:
        blocks.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": mime_type,
                "data": data,
            },
        })
    if not blocks:
        blocks.append({"type": "text", "text": ""})
    return blocks


def _append_message(messages, role, blocks):
    """Append blocks, combining consecutive messages with the same role."""
    if not blocks:
        return
    if messages and messages[-1].get("role") == role:
        messages[-1]["content"].extend(blocks)
    else:
        messages.append({"role": role, "content": blocks})


def _anthropic_messages(messages):
    """Translate the provider-neutral conversation to Anthropic messages.

    Returns ``(system_text, messages)``.  The system prompt is separate in
    this wire format, and tool results replace the provider-neutral ``tool``
    role with a user message containing ``tool_result`` blocks.
    """
    system_parts = []
    clean = []
    tool_call_ids = set()
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "user").strip().lower()
        content = message.get("content")
        text = _anthropic_text(content)
        if role == "system":
            if text.strip():
                system_parts.append(text)
            continue
        if role == "tool":
            call_id = str(
                message.get("tool_call_id") or message.get("id") or "").strip()
            result = text or "No result was returned."
            if call_id and call_id in tool_call_ids:
                tool_call_ids.discard(call_id)
                blocks = [{
                    "type": "tool_result",
                    "tool_use_id": call_id,
                    "content": result,
                }]
            else:
                name = str(message.get("tool_name") or message.get("name")
                           or "tool").strip() or "tool"
                blocks = [{
                    "type": "text",
                    "text": f"Tool {name} returned: {result}",
                }]
            _append_message(clean, "user", blocks)
            continue
        if role not in ("user", "assistant"):
            continue

        blocks = []
        if text.strip():
            blocks.append({"type": "text", "text": text})
        if role == "assistant":
            calls = message.get("tool_calls")
            if isinstance(calls, list):
                for index, call in enumerate(calls):
                    if not isinstance(call, dict):
                        continue
                    function = call.get("function")
                    if not isinstance(function, dict):
                        function = call
                    name = str(function.get("name") or "").strip()
                    if not name:
                        continue
                    call_id = str(
                        call.get("id") or function.get("id")
                        or f"toolu_{index + 1}").strip()
                    blocks.append({
                        "type": "tool_use",
                        "id": call_id,
                        "name": name,
                        "input": _anthropic_arguments(
                            function.get("arguments")),
                    })
                    tool_call_ids.add(call_id)
        _append_message(clean, role, blocks)
    return "\n\n".join(system_parts), clean


def _anthropic_tools(tools):
    """Translate OpenAI-style function specs to Anthropic tool definitions."""
    declarations = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        function = (tool.get("function")
                    if tool.get("type") == "function" else tool)
        if not isinstance(function, dict):
            continue
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        declaration = {"name": name}
        description = str(function.get("description") or "").strip()
        if description:
            declaration["description"] = description
        schema = function.get("parameters")
        if not isinstance(schema, dict) or not schema:
            schema = {"type": "object", "properties": {}}
        declaration["input_schema"] = schema
        declarations.append(declaration)
    return declarations


def _anthropic_options(cfg, info):
    """Map the shared request options to Anthropic's field names."""
    options = build_options(cfg)
    mapped = {}
    for key in ("temperature", "top_p", "top_k"):
        if key in options:
            mapped[key] = options[key]
    try:
        max_tokens = int(options.get("num_predict") or 0)
    except (TypeError, ValueError):
        max_tokens = 0
    if max_tokens <= 0:
        try:
            max_tokens = int(info.get("default_max_tokens") or 0)
        except (TypeError, ValueError):
            max_tokens = 0
    mapped["max_tokens"] = max_tokens if max_tokens > 0 else DEFAULT_MAX_TOKENS
    return mapped


def _anthropic_payload(cfg, info, messages, tools, stream):
    model = str(cfg.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")
    system, converted = _anthropic_messages(messages)
    if not converted:
        converted = [{
            "role": "user",
            "content": [{"type": "text", "text": ""}],
        }]
    payload = {
        "model": model,
        "messages": converted,
        "stream": bool(stream),
    }
    payload.update(_anthropic_options(cfg, info))
    if system:
        payload["system"] = system
    declarations = _anthropic_tools(tools)
    if declarations:
        payload["tools"] = declarations
    return payload


def _anthropic_request(cfg, info, payload, stream, endpoint):
    url = provider_endpoint_url(cfg, info, endpoint,
                                model=str(cfg.get("model") or ""))
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=_request_headers(cfg, stream=stream),
        method="POST",
    )
    return cfg, url, request


def anthropic_chat_request(cfg, info, messages, tools=None, stream=False):
    """The request for an Anthropic-compatible chat message."""
    payload = _anthropic_payload(cfg, info, messages, tools, stream)
    return _anthropic_request(cfg, info, payload, stream, "chat")


def anthropic_generate_request(cfg, info, text, images, system_prompt,
                               stream=False):
    """The request for a single prompt, using the Messages endpoint."""
    model = str(cfg.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": _anthropic_content_blocks(text, images),
        }],
        "stream": bool(stream),
    }
    payload.update(_anthropic_options(cfg, info))
    system = str(system_prompt or "").strip()
    if system:
        payload["system"] = system
    return _anthropic_request(cfg, info, payload, stream, "generate")


def _anthropic_int(value):
    if value is None or value == "":
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _anthropic_model_entry(entry):
    """Normalize one Anthropic model object, keeping published limits."""
    if isinstance(entry, dict):
        name = entry.get("id") or entry.get("name") or entry.get("model")
    else:
        name = entry
    name = str(name or "").strip()
    if not name:
        return {}
    item = {"id": name}
    if isinstance(entry, dict):
        display = str(
            entry.get("display_name")
            or (entry.get("name") if entry.get("id") else "")
            or "").strip()
        if display and display != name:
            item["name"] = display
        description = str(entry.get("description") or "").strip()
        if description:
            item["description"] = description
        for sources, target in (
                (("context_window", "context_length", "max_input_tokens"),
                 "context_window"),
                (("max_output_tokens", "max_completion_tokens",
                  "max_tokens"), "max_output_tokens"),
                (("max_tokens_per_minute", "tokens_per_minute", "tpm"),
                 "max_tokens_per_minute")):
            for source in sources:
                value = _anthropic_int(entry.get(source))
                if value:
                    item[target] = value
                    break
        active = entry.get("active")
        if isinstance(active, bool):
            item["active"] = active
    return item


def _anthropic_models_payload(cfg, info):
    """Read the model list, following Anthropic's cursor pagination."""
    base_url = provider_endpoint_url(cfg, info, "models")
    models = []
    seen = set()
    after = ""
    for _page in range(20):
        url = base_url
        if after:
            separator = "&" if "?" in url else "?"
            url += separator + urllib.parse.urlencode({"after": after})
        request = urllib.request.Request(
            url, headers=_request_headers(cfg))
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
            raise RuntimeError(
                f"{url} did not return JSON: {body[:200]}") from exc
        error = _response_error(payload)
        if error:
            raise RuntimeError("The provider reported an error: " + error)
        entries = payload
        if isinstance(payload, dict):
            entries = payload.get("data")
            if not isinstance(entries, list):
                entries = payload.get("models")
        if not isinstance(entries, list):
            break
        for entry in entries:
            item = _anthropic_model_entry(entry)
            name = str(item.get("id") or "")
            if not name or name in seen:
                continue
            seen.add(name)
            models.append(item)
        if not isinstance(payload, dict) or not payload.get("has_more"):
            break
        after = str(payload.get("last_id") or "").strip()
        if not after:
            break
    return models


def list_anthropic_models(cfg, info):
    """The model names an Anthropic-compatible provider reports."""
    return [item["id"] for item in _anthropic_models_payload(cfg, info)]


def list_anthropic_model_catalog(cfg, info):
    """The model names plus the limits the provider exposes."""
    return _anthropic_models_payload(cfg, info)


def anthropic_model_details(cfg, info, model):
    """Ask for one model's metadata, when the endpoint supports it."""
    model = str(model or "").strip()
    if not model:
        return {}
    spec = info.get("model") if isinstance(info.get("model"), dict) else {}
    if spec.get("path"):
        url = provider_endpoint_url(cfg, info, "model", model=model)
    else:
        base = provider_endpoint_url(cfg, info, "models").rstrip("/")
        url = f"{base}/{urllib.parse.quote(model, safe='/')}"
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
    error = _response_error(payload)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        payload = payload["data"]
    return _anthropic_model_entry(payload)


def anthropic_response_text(data):
    """The text of a non-streamed Anthropic message."""
    error = _response_error(data)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    content = data.get("content") if isinstance(data, dict) else None
    if isinstance(content, str) and content.strip():
        return content
    texts = []
    for block in content or []:
        if not isinstance(block, dict):
            continue
        if str(block.get("type") or "") == "thinking":
            continue
        text = block.get("text")
        if isinstance(text, str):
            texts.append(text)
    answer = "".join(texts)
    if answer.strip():
        return answer
    stop_reason = ""
    if isinstance(data, dict):
        stop_reason = str(data.get("stop_reason") or "").strip()
    if stop_reason:
        raise RuntimeError(f"The provider returned no answer ({stop_reason}).")
    raise RuntimeError("The provider returned no answer.")


def _anthropic_usage(usage, metadata):
    if not isinstance(metadata, dict):
        return
    for source, target in (("input_tokens", "prompt_tokens"),
                           ("output_tokens", "completion_tokens")):
        value = metadata.get(source)
        if value is None:
            continue
        try:
            usage[target] = int(value)
        except (TypeError, ValueError):
            continue


def _normalize_stop_reason(reason):
    text = str(reason or "").strip().lower()
    return "length" if text == "max_tokens" else text


def _stream_tool_calls(accumulator):
    calls = []
    for index in sorted(accumulator):
        item = accumulator[index]
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        parts = "".join(item.get("parts") or [])
        if parts:
            arguments = parts
        elif item.get("initial"):
            arguments = json.dumps(
                item["initial"], ensure_ascii=False, separators=(",", ":"))
        else:
            arguments = "{}"
        calls.append({
            "id": item.get("id") or f"toolu_{index + 1}",
            "function": {"name": name, "arguments": arguments},
        })
    return normalize_tool_calls(calls)


def stream_anthropic_chat(cfg, url, request, on_chunk=None, should_stop=None):
    """Read an Anthropic-compatible SSE stream into the common chat shape."""
    content = ""
    thinking = ""
    tool_blocks = {}
    done_reason = ""
    finished = False
    stopped = False
    usage = {}
    try:
        with cancellable_urlopen(request, timeout=_timeout(cfg),
                                  should_stop=should_stop) as response:
            for data in _iter_sse_json(response):
                if not isinstance(data, dict):
                    continue
                event_type = str(data.get("type") or "").strip()
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                if event_type == "error":
                    error = _response_error(data) or "unknown error"
                    raise RuntimeError(
                        "The provider reported an error: " + error[:300])
                if event_type == "message_start":
                    message = data.get("message")
                    if isinstance(message, dict):
                        _anthropic_usage(usage, message.get("usage"))
                    continue
                if event_type == "content_block_start":
                    try:
                        index = int(data.get("index") or 0)
                    except (TypeError, ValueError):
                        index = 0
                    block = data.get("content_block")
                    block = block if isinstance(block, dict) else {}
                    kind = str(block.get("type") or "").strip()
                    if kind == "tool_use":
                        tool_blocks[index] = {
                            "id": str(block.get("id") or "").strip(),
                            "name": str(block.get("name") or "").strip(),
                            "parts": [],
                            "initial": block.get("input")
                            if isinstance(block.get("input"), dict) else {},
                        }
                    elif kind == "text":
                        piece = str(block.get("text") or "")
                        if piece:
                            content += piece
                            if on_chunk is not None:
                                on_chunk(piece, content)
                    elif kind == "thinking":
                        thought = str(block.get("thinking") or "")
                        if thought:
                            thinking += thought
                    continue
                if event_type == "content_block_delta":
                    try:
                        index = int(data.get("index") or 0)
                    except (TypeError, ValueError):
                        index = 0
                    delta = data.get("delta")
                    delta = delta if isinstance(delta, dict) else {}
                    kind = str(delta.get("type") or "").strip()
                    if kind == "text_delta":
                        piece = str(delta.get("text") or "")
                        if piece:
                            content += piece
                            if on_chunk is not None:
                                on_chunk(piece, content)
                    elif kind == "thinking_delta":
                        thinking += str(delta.get("thinking") or "")
                    elif kind == "input_json_delta":
                        item = tool_blocks.setdefault(
                            index, {"id": "", "name": "", "parts": [],
                                    "initial": {}})
                        item.setdefault("parts", []).append(
                            str(delta.get("partial_json") or ""))
                    continue
                if event_type == "message_delta":
                    delta = data.get("delta")
                    delta = delta if isinstance(delta, dict) else {}
                    reason = str(delta.get("stop_reason") or "").strip()
                    if reason:
                        done_reason = _normalize_stop_reason(reason)
                    _anthropic_usage(usage, data.get("usage"))
                    continue
                if event_type == "message_stop":
                    finished = True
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
    if usage:
        usage["total_tokens"] = (
            usage.get("prompt_tokens", 0)
            + usage.get("completion_tokens", 0))
    return {
        "content": content,
        "thinking": thinking,
        "tool_calls": _stream_tool_calls(tool_blocks),
        "done_reason": done_reason,
        "usage": usage,
    }
