# -*- coding: utf-8 -*-
"""The public AI client: model lists, prompts, chat and extraction."""

import json
import urllib.error
import urllib.request

from webstudio.ai.attachments import prepare_attachments
from webstudio.ai.config import (
    DEFAULT_AI_CONFIG, normalize_config, provider_info, provider_label,
    provider_protocol,
)
from webstudio.ai.prompts import build_field_prompt, parse_json_object
from webstudio.ai.providers.base import (
    _http_error_message, _request_headers, _response_error, _timeout,
    build_options, provider_endpoint_url,
)
from webstudio.ai.providers.google import (
    _google_chat_request, _google_generation_config, _google_prompt_parts,
    _google_response_text, _google_url, _list_google_models,
    _stream_google_chat,
)
from webstudio.ai.providers.ollama import (
    list_ollama_models, stream_ollama_chat,
)
from webstudio.ai.providers.openai import (
    list_openai_models, openai_chat_request, openai_generate_request,
    openai_response_text, stream_openai_chat,
)


def _protocol(cfg):
    return provider_protocol(cfg.get("provider"))


def list_models(config):
    """The models the provider offers, in the order it lists them."""
    cfg = normalize_config(config)
    protocol = _protocol(cfg)
    if protocol == "google":
        return _list_google_models(cfg)
    if protocol == "openai":
        return list_openai_models(cfg, provider_info(cfg["provider"]))
    if protocol == "ollama":
        return list_ollama_models(cfg)
    raise RuntimeError(
        f"Provider '{provider_label(cfg['provider'])}' cannot list models."
    )


def _generate_request(config, prompt, attachments=None, system=None, stream=False):
    """The request that asks the provider for a completion.

    Returns ``(cfg, url, request)``: the normalized settings, where the
    request goes and the request itself.
    """
    cfg = normalize_config(config)
    provider = cfg["provider"]
    protocol = _protocol(cfg)
    model = str(cfg.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")

    images, sections = prepare_attachments(attachments or [])
    text = str(prompt or "")
    if sections:
        blocks = [text] if text else []
        for name, body in sections:
            blocks.append(f"--- Attached file: {name} ---\n{body}")
        text = "\n\n".join(blocks)
    system_prompt = str(
        system if system is not None else cfg.get("system_prompt") or ""
    ).strip()

    if protocol == "google":
        payload = {
            "contents": [{
                "role": "user",
                "parts": _google_prompt_parts(text, images),
            }],
        }
        if system_prompt:
            payload["systemInstruction"] = {
                "parts": [{"text": system_prompt}],
            }
        generation = _google_generation_config(cfg)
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

    if protocol == "openai":
        return openai_generate_request(
            cfg, provider_info(provider), text, images, system_prompt,
            stream=stream)

    if protocol != "ollama":
        raise RuntimeError(
            f"Provider '{provider_label(provider)}' is not supported yet."
        )

    payload = {
        "model": model,
        "prompt": text,
        "stream": bool(stream),
    }
    if system_prompt:
        payload["system"] = system_prompt
    response_format = str(cfg.get("format") or "").strip()
    if response_format:
        payload["format"] = response_format
    keep_alive = str(cfg.get("keep_alive") or "").strip()
    if keep_alive:
        payload["keep_alive"] = keep_alive
    options = build_options(cfg)
    if options:
        payload["options"] = options
    if images:
        payload["images"] = [data for _mime_type, data in images]

    url = provider_endpoint_url(cfg, provider_info(provider), "generate")
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=_request_headers(cfg),
        method="POST",
    )
    return cfg, url, request

def _chat_request(config, messages, tools=None, stream=False):
    """The request that asks the provider for the next chat message.

    Unlike the single-prompt API, this keeps the roles of the conversation
    and can carry tool definitions.  The global format setting is never sent
    here: agents need native tool calls, not a JSON answer.
    """
    cfg = normalize_config(config)
    provider = cfg["provider"]
    protocol = _protocol(cfg)

    model = str(cfg.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")

    if protocol == "google":
        return _google_chat_request(cfg, messages, tools, stream)
    if protocol == "openai":
        return openai_chat_request(
            cfg, provider_info(provider), messages, tools=tools, stream=stream)
    if protocol != "ollama":
        raise RuntimeError(
            f"Provider '{provider_label(provider)}' is not supported yet."
        )

    payload = {
        "model": model,
        "messages": list(messages or []),
        "stream": bool(stream),
    }
    if tools:
        payload["tools"] = list(tools)

    keep_alive = str(cfg.get("keep_alive") or "").strip()
    if keep_alive:
        payload["keep_alive"] = keep_alive
    options = build_options(cfg)
    if tools:
        # The system prompt and the tool definitions already take several
        # thousand tokens.  A tiny context leaves no room for a tool result,
        # and the model then answers with an empty reply.
        try:
            context = int(options.get("num_ctx") or 0)
        except (TypeError, ValueError):
            context = 0
        minimum = int(DEFAULT_AI_CONFIG["num_ctx"])
        if context < minimum:
            options["num_ctx"] = minimum
    if options:
        payload["options"] = options

    url = provider_endpoint_url(cfg, provider_info(provider), "chat")
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=_request_headers(cfg),
        method="POST",
    )
    return cfg, url, request


def run_prompt(config, prompt, attachments=None, system=None):
    """Send the prompt to the provider and return its answer as text.

    Raises ``RuntimeError`` with a readable message when the provider cannot
    be reached or answers with something unexpected.
    """
    cfg, url, request = _generate_request(config, prompt, attachments, system)
    try:
        with urllib.request.urlopen(request, timeout=_timeout(cfg)) as response:
            body = response.read().decode("utf-8", "replace")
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

    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{url} did not return JSON: {body[:200]}") from exc

    if not isinstance(data, dict):
        raise RuntimeError("The provider returned an unexpected answer.")
    stream_error = _response_error(data)
    if stream_error:
        raise RuntimeError(
            "The provider reported an error: " + stream_error[:300])
    protocol = _protocol(cfg)
    if protocol == "google":
        return _google_response_text(data)
    if protocol == "openai":
        return openai_response_text(data)
    if "response" in data:
        return str(data.get("response") or "")
    message = data.get("message")
    if isinstance(message, dict) and "content" in message:
        return str(message.get("content") or "")
    raise RuntimeError(f"The provider returned no answer: {body[:200]}")

def stream_chat(config, messages, tools=None, on_chunk=None, should_stop=None):
    """Ask the provider for the next chat message and stream its text.

    Tool calls are collected from every streamed chunk and returned together
    with the text.  ``on_chunk`` receives ``(piece, whole)`` as the answer is
    written.  ``should_stop`` is checked after each chunk.
    """
    cfg, url, request = _chat_request(
        config, messages, tools=tools, stream=True)
    protocol = _protocol(cfg)
    if protocol == "google":
        return _stream_google_chat(cfg, url, request, on_chunk, should_stop)
    if protocol == "openai":
        return stream_openai_chat(cfg, url, request, on_chunk, should_stop)
    return stream_ollama_chat(cfg, url, request, on_chunk, should_stop)


def build_agent_messages(chat, system_prompt=""):
    """Turn the project conversation into the provider's chat messages.

    Assistant commentary stays an assistant message.  Every tool result is
    paired with the tool call that produced it, which is the provider-neutral
    shape a follow-up request needs.
    """
    messages = []
    prompt = str(system_prompt or "").strip()
    if prompt:
        messages.append({"role": "system", "content": prompt})

    for entry in chat or []:
        if not isinstance(entry, dict):
            continue
        role = str(entry.get("role") or "").strip().lower()
        content = str(entry.get("content") or "")
        if role == "tool":
            status = str(entry.get("status") or "done").strip().lower()
            if status in ("pending", "awaiting_approval", "awaiting_answer",
                          "running"):
                # The call has not produced a result yet.  It is saved so an
                # interrupted run can finish it; it is not a result to send.
                continue
            name = str(entry.get("name") or "tool").strip() or "tool"
            arguments = entry.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            call_id = str(entry.get("id") or "").strip()
            tool_call = {
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": arguments,
                },
            }
            if call_id:
                tool_call["id"] = call_id
            signature = str(entry.get("thought_signature") or "").strip()
            if signature:
                tool_call["thought_signature"] = signature
            messages.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [tool_call],
            })
            tool_message = {
                "role": "tool",
                "tool_name": name,
                "content": content or "No result was returned.",
            }
            if call_id:
                tool_message["id"] = call_id
            messages.append(tool_message)
        elif role in ("user", "assistant"):
            if role == "assistant" and (entry.get("incomplete")
                                        or entry.get("interrupted")):
                # A reply that was still being written when the app stopped
                # must not look like a finished answer to the model.
                continue
            if content.strip():
                messages.append({"role": role, "content": content})
    return messages

def extract_fields(config, fields, content="", attachments=None, instructions="",
                    on_answer=None):
    """Ask the model for the given fields and return them as a dictionary.

    Every requested field is present in the result; the ones the model did
    not find are ``None``.  ``on_answer`` is called with the raw answer, so
    the caller can put it in the log.
    """
    cfg = normalize_config(config)
    wanted = [field for field in (fields or [])
              if str((field or {}).get("name") or "").strip()]
    if not wanted:
        raise RuntimeError("No fields were given to extract.")

    prompt = build_field_prompt(wanted, content, instructions)
    # The answer has to be JSON, whatever the global format says.
    cfg["format"] = "json"
    answer = run_prompt(cfg, prompt, attachments)
    if on_answer is not None:
        try:
            on_answer(answer)
        except Exception:
            pass

    parsed = parse_json_object(answer)
    if parsed is None:
        raise RuntimeError(
            "The model did not answer with a JSON object. "
            f"The answer was: {str(answer)[:200]}")

    result = {}
    for field in wanted:
        name = str(field.get("name") or "").strip()
        result[name] = parsed.get(name)
    # Anything else the model returned is kept as well; it may be useful.
    for key, value in parsed.items():
        result.setdefault(key, value)
    return result
