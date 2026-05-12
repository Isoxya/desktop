# -*- coding: utf-8 -*-
"""The Gemini request and stream format."""

import json
import urllib.error
import urllib.parse
import urllib.request

from webstudio.ai.config import PROVIDER_GOOGLE
from webstudio.ai.transport import cancellable_urlopen
from webstudio.ai.providers.base import (
    _api_key, _base_url, _http_error_message, _iter_sse_json,
    _request_headers, _response_error, _timeout, build_options,
    normalize_tool_calls,
)


# Gemini 3.8 Flash and Gemini 4 use the discrete thinking levels.  Older
# models use a numeric budget, so sending this field to them would be wrong.
_GOOGLE_THINKING_LEVEL_MODELS = (
    "gemini-3.8-flash",
    "gemini-4-argon",
    "gemini-flash-latest",
)


def _google_thinking_config(config):
    """The ``thinkingConfig`` for models that accept a thinking level."""
    level = str(config.get("thinking_level") or "").strip().lower()
    if level not in ("low", "medium", "high"):
        return None
    model = str(config.get("model") or "").strip().removeprefix("models/")
    if not model.startswith(_GOOGLE_THINKING_LEVEL_MODELS):
        return None
    return {"thinkingLevel": level}


def _google_model_name(config):
    model = str(config.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")
    if model.startswith(("models/", "tunedModels/")):
        return model
    return f"models/{model}"

def _google_generation_config(config, include_format=True):
    """The Gemini ``generationConfig`` built from the stored settings."""
    options = build_options(config)
    generation = {}
    for source, target in (("temperature", "temperature"),
                           ("top_p", "topP"),
                           ("top_k", "topK"),
                           ("seed", "seed")):
        if source not in options:
            continue
        if source == "seed" and int(options[source]) < 0:
            continue
        generation[target] = options[source]
    try:
        max_tokens = int(options.get("num_predict") or 0)
    except (TypeError, ValueError):
        max_tokens = 0
    if max_tokens > 0:
        generation["maxOutputTokens"] = max_tokens
    if (include_format
            and str(config.get("format") or "").strip().lower() == "json"):
        generation["responseMimeType"] = "application/json"
    thinking = _google_thinking_config(config)
    if thinking:
        generation["thinkingConfig"] = thinking
    return generation

def _google_url(config, method, stream=False):
    base = _base_url(config).removesuffix("/models")
    url = f"{base}/{_google_model_name(config)}:{method}"
    if stream:
        url += "?alt=sse"
    return url

def _list_google_models(cfg):
    """Ask the Gemini API which models can answer generateContent."""
    base = _base_url(cfg).removesuffix("/models")
    models = []
    page_token = ""
    for _page in range(10):
        url = f"{base}/models"
        if page_token:
            url += "?" + urllib.parse.urlencode({"pageToken": page_token})
        request = urllib.request.Request(
            url, headers={"Accept": "application/json",
                          "x-goog-api-key": _api_key(cfg)})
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
        if not isinstance(payload, dict):
            raise RuntimeError(f"{url} returned an unexpected answer.")
        error = _response_error(payload)
        if error:
            raise RuntimeError("The provider reported an error: " + error)

        for entry in payload.get("models") or []:
            if not isinstance(entry, dict):
                continue
            methods = entry.get("supportedGenerationMethods")
            if (isinstance(methods, list) and methods
                    and "generateContent" not in methods):
                continue
            name = str(entry.get("name") or "").strip()
            if name.startswith("models/") and entry.get("baseModelId"):
                name = str(entry["baseModelId"]).strip()
            name = name.removeprefix("models/")
            if name and name not in models:
                models.append(name)

        page_token = str(payload.get("nextPageToken") or "").strip()
        if not page_token:
            break
    return models

def _google_prompt_parts(text, images):
    """The Gemini parts for one prompt and its attached images."""
    parts = []
    if text:
        parts.append({"text": text})
    for mime_type, data in images:
        parts.append({
            "inlineData": {
                "mimeType": mime_type,
                "data": data,
            },
        })
    if not parts:
        parts.append({"text": ""})
    return parts

def _google_block_reason(data):
    feedback = data.get("promptFeedback") if isinstance(data, dict) else None
    if isinstance(feedback, dict):
        return str(feedback.get("blockReason") or "").strip()
    return ""

def _google_first_candidate(data):
    candidates = data.get("candidates") if isinstance(data, dict) else None
    if not isinstance(candidates, list) or not candidates:
        return None
    candidate = candidates[0]
    return candidate if isinstance(candidate, dict) else {}

def _google_candidate_parts(candidate):
    content = candidate.get("content") if isinstance(candidate, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    return parts if isinstance(parts, list) else []

def _normalize_finish_reason(reason):
    text = str(reason or "").strip().lower()
    return "length" if text == "max_tokens" else text

def _google_response_text(data):
    block = _google_block_reason(data)
    if block:
        raise RuntimeError(f"Google blocked the prompt ({block}).")
    candidate = _google_first_candidate(data)
    if candidate is None:
        raise RuntimeError("Google returned no answer.")
    texts = []
    for part in _google_candidate_parts(candidate):
        if not isinstance(part, dict) or part.get("thought"):
            continue
        text = part.get("text")
        if isinstance(text, str) and text:
            texts.append(text)
    answer = "".join(texts)
    if answer.strip():
        return answer
    finish = str(candidate.get("finishReason") or "").strip()
    if finish:
        raise RuntimeError(f"Google returned no answer ({finish}).")
    raise RuntimeError("Google returned no answer.")

def _google_chunk(data):
    """The text, thinking, tool calls and finish reason of one stream chunk."""
    block = _google_block_reason(data)
    if block:
        raise RuntimeError(f"Google blocked the prompt ({block}).")
    candidate = _google_first_candidate(data)
    if candidate is None:
        return "", "", [], ""
    text_parts = []
    thinking_parts = []
    calls = []
    for part in _google_candidate_parts(candidate):
        if not isinstance(part, dict):
            continue
        function_call = part.get("functionCall")
        if isinstance(function_call, dict):
            function_call = dict(function_call)
            signature = part.get("thoughtSignature")
            if signature:
                function_call["thought_signature"] = str(signature)
            calls.append(function_call)
            continue
        text = part.get("text")
        if not isinstance(text, str) or not text:
            continue
        if part.get("thought"):
            thinking_parts.append(text)
        else:
            text_parts.append(text)
    return (
        "".join(text_parts),
        "".join(thinking_parts),
        calls,
        _normalize_finish_reason(candidate.get("finishReason")),
    )

_GOOGLE_SCHEMA_KEYS = {
    "type", "format", "description", "nullable", "enum", "items",
    "properties", "required", "anyOf", "minimum", "maximum", "minItems",
    "maxItems", "minLength", "maxLength", "pattern", "propertyOrdering",
}

def _google_schema(schema):
    """Keep the JSON Schema subset the Gemini function declarations accept."""
    if not isinstance(schema, dict):
        return schema
    clean = {}
    for key, value in schema.items():
        if key not in _GOOGLE_SCHEMA_KEYS:
            continue
        if key == "properties" and isinstance(value, dict):
            clean[key] = {
                str(name): _google_schema(child)
                for name, child in value.items()
            }
        elif key == "items":
            clean[key] = _google_schema(value)
        elif key == "anyOf" and isinstance(value, list):
            clean[key] = [_google_schema(child) for child in value]
        else:
            clean[key] = value
    if "properties" in clean and "type" not in clean:
        clean["type"] = "object"
    if clean.get("type") == "object" and "properties" not in clean:
        clean["properties"] = {}
    return clean

def _google_tools(tools):
    declarations = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function") if tool.get("type") == "function" else tool
        if not isinstance(function, dict):
            continue
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        declaration = {"name": name}
        description = str(function.get("description") or "").strip()
        if description:
            declaration["description"] = description
        parameters = function.get("parameters")
        if isinstance(parameters, dict) and parameters:
            declaration["parameters"] = _google_schema(parameters)
        declarations.append(declaration)
    if not declarations:
        return None
    return [{"functionDeclarations": declarations}]

def _google_append_content(contents, role, parts):
    if not parts:
        return
    if contents and contents[-1].get("role") == role:
        contents[-1]["parts"].extend(parts)
    else:
        contents.append({"role": role, "parts": parts})

def _google_contents(messages):
    """Turn the provider-neutral chat messages into Gemini contents."""
    contents = []
    system_parts = []
    # Gemini 3 requires every functionCall sent back in the history to carry
    # the thought signature that came with it.  Older saved conversations and
    # a provider that omits the signature would otherwise make every later
    # request fail with HTTP 400.  Remember which calls can be sent as real
    # function calls; the results of the others become plain text instead.
    signed_call_ids = set()
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "").strip().lower()
        content = message.get("content")
        content = "" if content is None else str(content)
        if role == "system":
            if content.strip():
                system_parts.append({"text": content})
            continue
        if role == "tool":
            name = str(message.get("tool_name") or message.get("name")
                       or "tool").strip() or "tool"
            call_id = str(message.get("id") or "").strip()
            if not call_id or call_id not in signed_call_ids:
                # The matching call was not sent, usually because its
                # thought signature is missing from an older conversation.
                # A functionResponse without its functionCall is rejected by
                # Gemini, so keep the result as readable text instead.
                result = content or "No result was returned."
                _google_append_content(contents, "user", [{
                    "text": f"Tool {name} returned: {result}",
                }])
                continue
            response = {"result": content or "No result was returned."}
            function_response = {
                "name": name,
                "response": response,
                "id": call_id,
            }
            _google_append_content(contents, "user", [{
                "functionResponse": function_response,
            }])
            continue
        if role not in ("user", "assistant", "model"):
            continue
        parts = []
        if content.strip():
            parts.append({"text": content})
        calls = message.get("tool_calls")
        if isinstance(calls, list):
            for call in calls:
                if not isinstance(call, dict):
                    continue
                function = call.get("function")
                if not isinstance(function, dict):
                    function = call
                name = str(function.get("name") or "").strip()
                arguments = function.get("arguments", {})
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except (json.JSONDecodeError, ValueError):
                        arguments = {}
                if not isinstance(arguments, dict):
                    arguments = {}
                if name:
                    call_id = str(call.get("id") or "").strip()
                    signature = str(
                        call.get("thought_signature")
                        or function.get("thought_signature") or "").strip()
                    if not signature:
                        # Never send an unsigned functionCall.  The tool
                        # result below is turned into text instead.
                        continue
                    function_call = {
                        "name": name,
                        "args": arguments,
                    }
                    if call_id:
                        function_call["id"] = call_id
                        signed_call_ids.add(call_id)
                    part = {
                        "functionCall": function_call,
                        "thoughtSignature": signature,
                    }
                    parts.append(part)
        _google_append_content(
            contents, "model" if role in ("assistant", "model") else "user",
            parts)
    return contents, system_parts

def _google_chat_request(cfg, messages, tools, stream):
    contents, system_parts = _google_contents(messages)
    if not contents:
        contents = [{"role": "user", "parts": [{"text": ""}]}]
    payload = {"contents": contents}
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    google_tools = _google_tools(tools)
    if google_tools:
        payload["tools"] = google_tools
    generation = _google_generation_config(cfg, include_format=False)
    if generation:
        payload["generationConfig"] = generation
    method = "streamGenerateContent" if stream else "generateContent"
    url = _google_url(cfg, method, stream=stream)
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=_request_headers(cfg, stream=stream),
        method="POST",
    )
    return cfg, url, request

def _stream_google_chat(cfg, url, request, on_chunk, should_stop):
    content = ""
    thinking = ""
    tool_calls = []
    done_reason = ""
    got_data = False
    stopped = False
    try:
        with cancellable_urlopen(request, timeout=_timeout(cfg),
                                   should_stop=should_stop) as response:
            for data in _iter_sse_json(response):
                got_data = True
                error = _response_error(data)
                if error:
                    raise RuntimeError(
                        "The provider reported an error: " + error[:300])
                piece, thought, calls, finish = _google_chunk(data)
                if piece:
                    content += piece
                    if on_chunk is not None:
                        on_chunk(piece, content)
                if thought:
                    thinking += thought
                if calls:
                    tool_calls.extend(calls)
                if finish:
                    # The finish event is the end of this model turn.  Some
                    # connections stay open afterwards, so waiting for EOF
                    # here makes the chat look like it is stuck forever.
                    done_reason = finish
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
    if not got_data and not stopped:
        raise RuntimeError("The provider returned no answer.")
    return {
        "content": content,
        "thinking": thinking,
        "tool_calls": normalize_tool_calls(tool_calls),
        "done_reason": done_reason,
    }
