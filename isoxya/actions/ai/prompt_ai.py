# -*- coding: utf-8 -*-
"""The Prompt_AI action: its catalog entry and settings."""

from isoxya.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from isoxya.actions.constants import (
    ai_provider_labels, ai_provider_options,
)
from isoxya.actions.registry import action

from isoxya.actions.ai.params import ai_settings_params
SPEC = ActionSpec(
        "Prompt_AI", "AI",
        "Send a prompt to the selected AI provider and save the answer as "
        "text. Uses the provider and model from AI Settings unless this "
        "action overrides them, and can attach images or text files.",
        (
            Param("prompt", "Prompt", ParamType.MULTILINE,
                  placeholder="Summarise @page_text in three lines.",
                  help="Prompt text. Write @variable outside quotes to insert "
                       "its value; tokens inside single or double quotes are "
                       "left literal, as are tokens that do not name an "
                       "existing variable. The system prompt from AI Settings "
                       "is also applied.",
                  section="Prompt"),
            *ai_settings_params("Leave empty for no attachments."),
            save_to("Save answer into variable name", accepts=(str,),
                     default="ai_response", section="Output"),
        ),
        catalog_summary="Send a prompt to an AI provider and save the answer",
        notes="Writes to 'ai_response' by default. A provider or model set "
              "here overrides AI Settings; if neither the action nor AI "
              "Settings names a model, the action fails before sending. The "
              "prompt replaces @variable tokens outside quotes, and unknown "
              "tokens stay literal; image attachments go to vision models and "
              "text files are appended to the prompt. This makes a network "
              "request that may cost money or hit rate limits, and a retry "
              "sends the prompt again. Prompts and attachments leave the "
              "machine, so do not include secrets unless the provider is "
              "trusted.",
    )


from isoxya.actions.runtime.process import run_interruptibly
from isoxya.actions.runtime.values import resolve_val
from isoxya.variables import reference_parts, reference_span

def _quoted_span_end(text, start, quote):
    escaped = False
    for index in range(start + 1, len(text)):
        character = text[index]
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == quote:
            return index
    return -1


def _starts_quote(text, index):
    return not (index > 0
                and (text[index - 1].isalnum() or text[index - 1] == "_"))


def _expand_inline_vars(text, runtime_vars, parent_window=None):
    text = str(text)
    result = []
    index = 0
    while index < len(text):
        character = text[index]
        if character in ("'", '"') and _starts_quote(text, index):
            end = _quoted_span_end(text, index, character)
            if end >= 0:
                result.append(text[index:end + 1])
                index = end + 1
                continue
        if character == "@":
            end = reference_span(text, index)
            if end > index + 1:
                token = text[index:end]
                name = token.lstrip("@")
                parts = reference_parts(name)
                base = str(parts[0]) if parts else ""
                if name in runtime_vars:
                    value = runtime_vars[name]
                elif base in runtime_vars:
                    value = resolve_val(
                        token, runtime_vars, parent_window, strict=True)
                else:
                    result.append(token)
                    index = end
                    continue
                result.append("" if value is None else str(value))
                index = end
                continue
        result.append(character)
        index += 1
    return "".join(result)


def run(ctx):
    from isoxya.ai.client import run_prompt

    action = ctx.action
    config = dict(getattr(ctx.pw, "ai_config", None) or {})
    provider = str(action.get("provider") or "").strip()
    if provider:
        config["provider"] = provider
    model = str(action.get("model") or "").strip()
    if model:
        config["model"] = model

    raw_prompt = action.get("prompt", "")
    if isinstance(raw_prompt, str):
        prompt = _expand_inline_vars(raw_prompt, ctx.runtime_vars, ctx.pw)
    else:
        prompt = str(resolve_val(raw_prompt, ctx.runtime_vars, ctx.pw))

    attachments = []
    for name in (action.get("files") or []):
        attachments.append(
            resolve_val(str(name), ctx.runtime_vars, ctx.pw))

    destination = ctx.dest("save_to", "ai_response")
    answer = run_interruptibly(
        ctx.pw, run_prompt, config, prompt, attachments)
    if getattr(ctx.pw, "stop_requested", False):
        raise RuntimeError("Stopped by user.")
    ctx.runtime_vars[destination] = answer
    return destination



def on_create(action, parent_window=None):
    config = getattr(parent_window, "ai_config", None) or {}
    action["provider"] = str(config.get("provider") or "ollama")
    action["model"] = str(config.get("model") or "")
    action["save_to"] = "ai_response"
    action["files"] = []


ACTION = action(SPEC, run=run, on_create=on_create)
