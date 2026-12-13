# -*- coding: utf-8 -*-
"""The public AI client: model lists, prompts, chat and extraction."""

import json
import urllib.error
import urllib.request

from isoxya.ai.attachments import prepare_attachments
from isoxya.ai.config import (
    normalize_config, provider_info, provider_label, provider_protocol,
)
from isoxya.ai.prompts import build_field_prompt, parse_json_object
from isoxya.ai.providers.anthropic import (
    anthropic_chat_request, anthropic_generate_request,
    anthropic_model_details, anthropic_response_text,
    list_anthropic_model_catalog, stream_anthropic_chat,
)
from isoxya.ai.providers.base import (
    _http_error_message, _response_error, _timeout,
)
from isoxya.ai.providers.openai import (
    list_openai_model_catalog, openai_chat_request,
    openai_generate_request, openai_model_details, openai_response_text,
    stream_openai_chat,
)


def _protocol(cfg):
    return provider_protocol(cfg.get("provider"))


def list_model_catalog(config):
    """The provider's models plus the limits it publishes for each."""
    cfg = normalize_config(config)
    protocol = _protocol(cfg)
    if protocol == "openai":
        return list_openai_model_catalog(cfg, provider_info(cfg["provider"]))
    if protocol == "anthropic":
        return list_anthropic_model_catalog(
            cfg, provider_info(cfg["provider"]))
    raise RuntimeError(
        f"Provider '{provider_label(cfg['provider'])}' cannot list models."
    )


def describe_model(config, model=None):
    """The limits for one model, when the provider can describe it.

    Providers that already include the limits in the list return the same
    shape here.  An empty dict means the provider has nothing to add.
    """
    cfg = normalize_config(config)
    selected = str(model or cfg.get("model") or "").strip()
    if not selected:
        return {}
    protocol = _protocol(cfg)
    if protocol == "openai":
        return openai_model_details(
            cfg, provider_info(cfg["provider"]), selected)
    if protocol == "anthropic":
        return anthropic_model_details(
            cfg, provider_info(cfg["provider"]), selected)
    return {}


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

    if protocol == "openai":
        return openai_generate_request(
            cfg, provider_info(provider), text, images, system_prompt,
            stream=stream)

    if protocol == "anthropic":
        return anthropic_generate_request(
            cfg, provider_info(provider), text, images, system_prompt,
            stream=stream)

    raise RuntimeError(
        f"Provider '{provider_label(provider)}' is not supported yet."
    )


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

    if protocol == "openai":
        return openai_chat_request(
            cfg, provider_info(provider), messages, tools=tools, stream=stream)
    if protocol == "anthropic":
        return anthropic_chat_request(
            cfg, provider_info(provider), messages, tools=tools,
            stream=stream)
    raise RuntimeError(
        f"Provider '{provider_label(provider)}' is not supported yet."
    )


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
    if protocol == "openai":
        return openai_response_text(data)
    if protocol == "anthropic":
        return anthropic_response_text(data)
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
    if protocol == "openai":
        return stream_openai_chat(cfg, url, request, on_chunk, should_stop)
    if protocol == "anthropic":
        return stream_anthropic_chat(
            cfg, url, request, on_chunk, should_stop)
    raise RuntimeError(
        f"Provider '{provider_label(cfg['provider'])}' is not supported yet."
    )


def build_agent_messages(chat, system_prompt="",
                         unsigned_tool_results_as_text=False):
    """Turn the project conversation into the provider's chat messages.

    Assistant commentary stays an assistant message.  Every tool result is
    paired with the tool call that produced it, which is the provider-neutral
    shape a follow-up request needs.  When a provider requires thought
    signatures, a saved call from before they were preserved cannot be
    replayed; its result becomes a user message instead of an invalid
    unsigned function call.
    """
    messages = []
    prompt = str(system_prompt or "").strip()
    if prompt:
        messages.append({"role": "system", "content": prompt})

    entries = [entry for entry in (chat or []) if isinstance(entry, dict)]
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        role = str(entry.get("role") or "").strip().lower()
        content = str(entry.get("content") or "")
        if entry.get("compaction") and content.strip():
            # A compacted conversation keeps the summary visible, but the
            # model should read it as context supplied by the user rather
            # than as something it said before.
            messages.append({"role": "user", "content": content})
            continue
        if role == "tool":
            status = str(entry.get("status") or "done").strip().lower()
            if status in ("pending", "awaiting_approval", "awaiting_answer",
                          "running"):
                # The call has not produced a result yet.  It is saved so an
                # interrupted run can finish it; it is not a result to send.
                continue
            batch = str(entry.get("batch") or "").strip()
            group = [entry]
            if batch:
                while index < len(entries):
                    candidate = entries[index]
                    if str(candidate.get("role") or "").strip().lower() \
                            != "tool":
                        break
                    candidate_status = str(
                        candidate.get("status") or "done").strip().lower()
                    if candidate_status in (
                            "pending", "awaiting_approval", "awaiting_answer",
                            "running"):
                        break
                    if str(candidate.get("batch") or "").strip() != batch:
                        break
                    group.append(candidate)
                    index += 1

            calls = []
            results = []
            for item in group:
                name = str(item.get("name") or "tool").strip() or "tool"
                arguments = item.get("arguments")
                if not isinstance(arguments, dict):
                    arguments = {}
                item_content = str(item.get("content") or "")
                extra_content = item.get("extra_content")
                if (unsigned_tool_results_as_text
                        and not (isinstance(extra_content, dict)
                                 and extra_content)):
                    results.append({
                        "role": "user",
                        "content": (
                            f"Result from the earlier {name} tool call:\n"
                            f"{item_content or 'No result was returned.'}"),
                    })
                    continue
                call_id = str(item.get("id") or "").strip()
                tool_call = {
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": arguments,
                    },
                }
                if call_id:
                    tool_call["id"] = call_id
                if isinstance(extra_content, dict) and extra_content:
                    tool_call["extra_content"] = extra_content
                calls.append(tool_call)
                tool_message = {
                    "role": "tool",
                    "tool_name": name,
                    "content": item_content or "No result was returned.",
                }
                if call_id:
                    tool_message["id"] = call_id
                results.append(tool_message)
            if calls:
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": calls,
                })
            messages.extend(results)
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
