# -*- coding: utf-8 -*-
"""The OpenAI-compatible model list and streaming chat format.

Groq and many other hosted services use this wire format.  The provider's
manifest supplies the base URL and endpoint paths; this module only knows the
request and response shapes.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from webstudio.ai.providers.base import (
    _http_error_message, _request_headers, _response_error, _timeout,
    build_options, normalize_tool_calls, provider_endpoint_url,
)
from webstudio.ai.transport import cancellable_urlopen


def _openai_content(text, images):
    """A plain string, or OpenAI's multimodal content list."""
    if not images:
        return text
    content = []
    if text:
        content.append({"type": "text", "text": text})
    for mime_type, data in images:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime_type};base64,{data}"},
        })
    if not content:
        content.append({"type": "text", "text": ""})
    return content


def _openai_arguments(arguments):
    """OpenAI requires tool arguments to be a JSON *string*."""
    if isinstance(arguments, str):
        return arguments
    if arguments is None:
        return "{}"
    return json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))


def _openai_messages(messages, system_role="system"):
    """Translate the provider-neutral conversation to OpenAI's wire shape.

    Internally tool arguments are dictionaries and tool results carry an
    ``id``.  OpenAI-compatible services require ``function.arguments`` to be a
    JSON string and require ``tool_call_id`` on the result message.  A few
    compatible services call the system role ``developer`` instead; their
    manifests set ``system_role``.
    """
    clean = []
    system_role = str(system_role or "system").strip() or "system"
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "user").strip().lower()
        if role == "system":
            role = system_role
        item = {"role": role}
        if "content" in message:
            item["content"] = message.get("content")
        if role == "tool":
            call_id = message.get("tool_call_id") or message.get("id")
            if call_id:
                item["tool_call_id"] = str(call_id)
            if item.get("content") is None:
                item["content"] = ""
            clean.append(item)
            continue

        calls = message.get("tool_calls")
        if role == "assistant" and isinstance(calls, list) and calls:
            converted = []
            for call in calls:
                if not isinstance(call, dict):
                    continue
                function = call.get("function")
                if not isinstance(function, dict):
                    function = call
                name = str(function.get("name") or "").strip()
                if not name:
                    continue
                call_id = str(
                    call.get("id") or function.get("id") or "").strip()
                converted_call = {
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": _openai_arguments(
                            function.get("arguments")),
                    },
                }
                if call_id:
                    converted_call["id"] = call_id
                # Provider-specific tool-call metadata must survive the
                # round trip.  Gemini 3 puts its required thought signature
                # here, and drops the request without it.
                extra_content = call.get("extra_content")
                if isinstance(extra_content, dict) and extra_content:
                    converted_call["extra_content"] = extra_content
                converted.append(converted_call)
            if converted:
                item["tool_calls"] = converted
        clean.append(item)
    return clean


def _openai_options(cfg):
    """Map the shared request options onto OpenAI-compatible field names."""
    options = build_options(cfg)
    mapped = {}
    for source, target in (("temperature", "temperature"),
                           ("top_p", "top_p"),
                           ("num_predict", "max_tokens")):
        if source not in options:
            continue
        value = options[source]
        if source == "num_predict" and int(value) <= 0:
            continue
        mapped[target] = value
    return mapped


def openai_chat_request(cfg, info, messages, tools=None, stream=False,
                        json_mode=False, endpoint="chat"):
    """The request for an OpenAI-compatible chat completion."""
    model = str(cfg.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")

    payload = {
        "model": model,
        "messages": _openai_messages(
            messages, info.get("system_role") or "system"),
        "stream": bool(stream),
    }
    if tools:
        payload["tools"] = list(tools)
        payload["tool_choice"] = "auto"
    payload.update(_openai_options(cfg))
    if json_mode and str(cfg.get("format") or "").strip().lower() == "json":
        payload["response_format"] = {"type": "json_object"}

    url = provider_endpoint_url(cfg, info, endpoint, model=model)
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=_request_headers(cfg, stream=stream),
        method="POST",
    )
    return cfg, url, request


def openai_generate_request(cfg, info, text, images, system_prompt,
                            stream=False):
    """The request for a single prompt, using the chat completion endpoint."""
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({
        "role": "user",
        "content": _openai_content(text, images),
    })
    return openai_chat_request(
        cfg, info, messages, tools=None, stream=stream, json_mode=True,
        endpoint="generate")


def _openai_int(value):
    if value is None or value == "":
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _openai_context_window(entry):
    """A context limit, including Ollama's ``arch.context_length`` keys."""
    for source in ("context_window", "context_length", "max_context_length",
                   "max_input_tokens", "context"):
        value = _openai_int(entry.get(source))
        if value:
            return value
    lengths = []
    for key, value in entry.items():
        if not str(key or "").lower().endswith(".context_length"):
            continue
        number = _openai_int(value)
        if number:
            lengths.append(number)
    return max(lengths) if lengths else None


def _openai_model_entry(entry):
    """Normalize one model object, keeping the limits the provider sent."""
    if isinstance(entry, dict):
        name = entry.get("id") or entry.get("name") or entry.get("model")
    else:
        name = entry
    name = str(name or "").strip()
    if not name:
        return {}
    item = {"id": name}
    if isinstance(entry, dict):
        for source in ("name", "owned_by", "description", "family",
                       "parameter_size"):
            value = str(entry.get(source) or "").strip()
            if value:
                item[source] = value
        context = _openai_context_window(entry)
        if context:
            item["context_window"] = context
        for sources, target in (
                (("max_completion_tokens", "max_output_length",
                  "max_output_tokens", "max_tokens"), "max_output_tokens"),
                (("max_tokens_per_minute", "tokens_per_minute", "tpm",
                  "rate_limit_tokens_per_minute"), "max_tokens_per_minute")):
            for source in sources:
                value = _openai_int(entry.get(source))
                if value:
                    item[target] = value
                    break
        active = entry.get("active")
        if isinstance(active, bool):
            item["active"] = active
    return item


def _openai_model_catalog_from_payload(payload):
    if not isinstance(payload, dict):
        return []
    entries = payload.get("data")
    if not isinstance(entries, list):
        entries = payload.get("models")
    models = []
    seen = set()
    for entry in entries or []:
        item = _openai_model_entry(entry)
        name = str(item.get("id") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        models.append(item)
    return models


def _openai_models_from_payload(payload):
    return [item["id"] for item in _openai_model_catalog_from_payload(payload)]


def _openai_models_payload(cfg, info):
    url = provider_endpoint_url(cfg, info, "models")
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
        raise RuntimeError(f"{url} did not return JSON: {body[:200]}") from exc
    error = _response_error(payload)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    return payload


def list_openai_models(cfg, info):
    """The model names an OpenAI-compatible provider reports."""
    return _openai_models_from_payload(_openai_models_payload(cfg, info))


def list_openai_model_catalog(cfg, info):
    """The model names plus the limits the provider exposes."""
    return _openai_model_catalog_from_payload(
        _openai_models_payload(cfg, info))


def _openai_details_entry(payload, model, spec):
    """Flatten a provider's native metadata object into the shared shape."""
    entry = dict(payload)
    flatten = spec.get("flatten")
    if isinstance(flatten, str):
        flatten = [flatten]
    for key in flatten or []:
        nested = payload.get(key)
        if not isinstance(nested, dict):
            continue
        for name, value in nested.items():
            entry.setdefault(name, value)
    entry.setdefault("id", model)
    return _openai_model_entry(entry)


def _openai_native_details(cfg, info, model, spec):
    url = provider_endpoint_url(cfg, info, "details", model=model)
    method = str(spec.get("method") or "GET").strip().upper() or "GET"
    data = None
    if method == "POST":
        field = str(spec.get("model_field") or "model").strip() or "model"
        data = json.dumps({field: model}).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers=_request_headers(cfg), method=method)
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
    if not isinstance(payload, dict):
        return {}
    error = _response_error(payload)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    return _openai_details_entry(payload, model, spec)


def openai_model_details(cfg, info, model):
    """Ask for one model's metadata, when the endpoint supports it."""
    model = str(model or "").strip()
    if not model:
        return {}
    details = info.get("details")
    if isinstance(details, dict) and details.get("path"):
        return _openai_native_details(cfg, info, model, details)
    spec = info.get("model") if isinstance(info.get("model"), dict) else {}
    if spec.get("path"):
        url = provider_endpoint_url(cfg, info, "model", model=model)
    else:
        base = provider_endpoint_url(cfg, info, "models").rstrip("/")
        quoted = urllib.parse.quote(model, safe="/")
        url = f"{base}/{quoted}"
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
        raise RuntimeError(f"{url} did not return JSON: {body[:200]}") from exc
    error = _response_error(payload)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        payload = payload["data"]
    return _openai_model_entry(payload)


def _openai_message_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return "" if content is None else str(content)


def openai_response_text(data):
    """The text of a non-streamed chat completion."""
    error = _response_error(data)
    if error:
        raise RuntimeError("The provider reported an error: " + error)
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("The provider returned no answer.")
    choice = choices[0] if isinstance(choices[0], dict) else {}
    message = choice.get("message")
    if not isinstance(message, dict):
        message = {}
    answer = _openai_message_text(message.get("content"))
    if answer.strip():
        return answer
    finish = str(choice.get("finish_reason") or "").strip()
    if finish:
        raise RuntimeError(f"The provider returned no answer ({finish}).")
    raise RuntimeError("The provider returned no answer.")


def _iter_openai_events(response):
    """Yield parsed SSE data objects, with ``None`` for the ``[DONE]`` marker."""
    data_lines = []
    for raw in response:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines = []
                if payload.strip() == "[DONE]":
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
            # Some OpenAI-compatible servers omit SSE framing and send one
            # JSON object per line.
            data_lines.append(line)
    if data_lines:
        payload = "\n".join(data_lines)
        if payload.strip() == "[DONE]":
            yield None
            return
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            pass


def _openai_token_usage(data):
    """Map an OpenAI-compatible usage object onto the shared keys."""
    if not isinstance(data, dict):
        return {}
    usage = {}
    for source, target in (
            ("prompt_tokens", "prompt_tokens"),
            ("completion_tokens", "completion_tokens"),
            ("total_tokens", "total_tokens")):
        value = data.get(source)
        if value is None:
            continue
        try:
            usage[target] = int(value)
        except (TypeError, ValueError):
            continue
    return usage


def _merge_extra_content(target, source):
    """Merge streamed tool-call metadata without dropping sibling keys."""
    for key, value in source.items():
        current = target.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            _merge_extra_content(current, value)
        else:
            target[key] = value


def _merge_tool_call(accumulator, call):
    if not isinstance(call, dict):
        return
    try:
        index = int(call.get("index", len(accumulator)))
    except (TypeError, ValueError):
        index = len(accumulator)
    item = accumulator.setdefault(
        index, {"id": "", "name": "", "arguments": ""})
    call_id = str(call.get("id") or "").strip()
    if call_id:
        item["id"] = call_id
    function = call.get("function")
    if not isinstance(function, dict):
        function = {}
    name = str(function.get("name") or "").strip()
    if name:
        item["name"] = name
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        item["arguments"] += arguments
    elif isinstance(arguments, dict):
        item["arguments"] = json.dumps(arguments)
    extra_content = call.get("extra_content")
    if isinstance(extra_content, dict) and extra_content:
        current = item.get("extra_content")
        if not isinstance(current, dict):
            current = {}
            item["extra_content"] = current
        _merge_extra_content(current, extra_content)


def _normalized_tool_calls(accumulator):
    calls = []
    for index in sorted(accumulator):
        item = accumulator[index]
        if not item.get("name"):
            continue
        call = {
            "id": item.get("id") or f"call_{index + 1}",
            "function": {
                "name": item["name"],
                "arguments": item.get("arguments") or "{}",
            },
        }
        extra_content = item.get("extra_content")
        if isinstance(extra_content, dict) and extra_content:
            call["extra_content"] = extra_content
        calls.append(call)
    return normalize_tool_calls(calls)


def stream_openai_chat(cfg, url, request, on_chunk=None, should_stop=None):
    """Read an OpenAI-compatible SSE stream into the common chat shape."""
    content = ""
    thinking = ""
    tool_calls = {}
    done_reason = ""
    finished = False
    stopped = False
    usage = {}
    try:
        with cancellable_urlopen(request, timeout=_timeout(cfg),
                                   should_stop=should_stop) as response:
            for data in _iter_openai_events(response):
                if data is None:
                    finished = True
                    break
                if not isinstance(data, dict):
                    continue
                stream_error = _response_error(data)
                if stream_error:
                    raise RuntimeError(
                        "The provider reported an error: "
                        + stream_error[:300])
                metadata = data.get("usage")
                if isinstance(metadata, dict):
                    usage = _openai_token_usage(metadata)
                choices = data.get("choices")
                if not isinstance(choices, list) or not choices:
                    continue
                choice = choices[0] if isinstance(choices[0], dict) else {}
                delta = choice.get("delta")
                if not isinstance(delta, dict):
                    delta = {}

                piece = _openai_message_text(delta.get("content"))
                if piece:
                    content += piece
                    if on_chunk is not None:
                        on_chunk(piece, content)
                thought = delta.get("reasoning_content") or delta.get("reasoning")
                if thought:
                    thinking += str(thought)
                calls = delta.get("tool_calls")
                if isinstance(calls, list):
                    for call in calls:
                        _merge_tool_call(tool_calls, call)

                finish = str(choice.get("finish_reason") or "").strip().lower()
                if finish:
                    done_reason = finish
                    finished = True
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
        "tool_calls": _normalized_tool_calls(tool_calls),
        "done_reason": done_reason,
        "usage": usage,
    }
