# -*- coding: utf-8 -*-
"""Measure a model's context and summarize a conversation that fills it.

The token count is deliberately an estimate.  Providers tokenize text
differently, but the same conservative estimate that keeps the request
limiter safe is close enough to draw the context ring and to decide which
recent messages must stay verbatim.
"""

import json

from isoxya.ai import rate_limit
from isoxya.ai.config import normalize_config
from isoxya.secrets import redact_text

# What OpenCode calls the "keep" budget: the newest conversation is kept
# exact, while everything before it is replaced by a summary.  A smaller
# context window gets a proportionally smaller keep budget.
DEFAULT_KEEP_TOKENS = 15000
UNKNOWN_KEEP_TOKENS = 4000
# Without published metadata, assume a small local model.  This keeps the
# request inside an 8k window (5k prompt + 2k summary + safety) instead of
# guessing a large window and failing with a request-too-large error.
UNKNOWN_SUMMARY_INPUT_TOKENS = 5000
SUMMARY_OUTPUT_TOKENS = 4096
MIN_SUMMARY_OUTPUT_TOKENS = 512
SUMMARY_SAFETY_TOKENS = 256
SUMMARY_HEADER = "## Conversation summary\n\n"
SUMMARY_TOOL_LIMIT = 6000
SUMMARY_ENTRY_LIMIT = 12000

SUMMARY_SYSTEM_PROMPT = """You compact a long assistant conversation so \
another assistant can take over without losing the thread. Write concise, \
structured Markdown with exactly these sections:

## Goal and constraints
The user's objective, limits, preferences, and any instruction that still \
applies.

## Plan and progress
The latest plan, completed steps, the step in progress, and anything blocked. \
The newest `update_plan` result is authoritative; do not replace it with an \
older plan.

## Next step
The next concrete action, including the action ID and setting to change.

## Decisions
Choices already made and the reason, especially rejected selectors or \
settings.

## Probed context
Exact selectors, selector strategies, URLs, page titles, element names, \
variable paths and types, action IDs, commands, and error messages that the \
next assistant must not rediscover.

## Work completed
Changes applied and the files, pages, or actions involved.

Keep the system prompt and its constraints intact in meaning. Include exact \
names, IDs, URLs, commands, variables, and errors when they matter. Do not \
invent anything. Do not call tools. Output only the summary."""


class CompactionCancelled(Exception):
    """The user left or replaced the conversation while it was summarized."""


class CompactionNotNeeded(Exception):
    """The conversation already fits in the recent-message budget."""


def selected_model_metadata(config=None):
    """The provider-published metadata for the selected model."""
    cfg = normalize_config(config)
    model = str(cfg.get("model") or "").strip()
    metadata = cfg.get("model_metadata")
    if not isinstance(metadata, dict) or not model:
        return {}
    item = metadata.get(model)
    return item if isinstance(item, dict) else {}


def context_window(config=None):
    """The selected model's context window, or 0 when it is not published."""
    item = selected_model_metadata(config)
    for key in ("context_window", "context_length"):
        try:
            value = int(item.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return 0


def chars_to_tokens(chars):
    """The token estimate for a change in text length (may be negative)."""
    return int(round(chars / rate_limit.CHARS_PER_TOKEN))


def usage_from_tokens(used, config=None):
    """The usage record for an already measured prompt size."""
    used = max(1, int(used))
    window = context_window(config)
    ratio = (used / window) if window else 0.0
    return {
        "used": used,
        "window": window,
        "fraction": min(1.0, ratio),
        "ratio": ratio,
        "known": window > 0,
    }


def context_usage(messages, tools=None, config=None):
    """Estimate how much of the selected model's context is already used."""
    return usage_from_tokens(
        rate_limit.request_tokens(messages, tools), config)


def message_tokens(value):
    """A conservative estimate for one saved chat entry or a list of them."""
    return rate_limit.estimate_tokens(value)


def keep_tokens_for(config=None):
    """How many recent tokens a compaction should keep verbatim."""
    window = context_window(config)
    if window <= 0:
        return UNKNOWN_KEEP_TOKENS
    return max(500, min(DEFAULT_KEEP_TOKENS, int(window * 0.30)))


def split_for_compaction(chat, keep_tokens=DEFAULT_KEEP_TOKENS):
    """Split a conversation into the older part and the recent exact part.

    The boundary is moved back to a user message so a turn's assistant reply
    and tool results are never separated from the message that asked for it.
    """
    entries = [entry for entry in (chat or []) if isinstance(entry, dict)]
    if not entries:
        return [], []
    try:
        budget = max(0, int(keep_tokens))
    except (TypeError, ValueError):
        budget = DEFAULT_KEEP_TOKENS

    start = len(entries)
    total = 0
    for index in range(len(entries) - 1, -1, -1):
        cost = message_tokens(entries[index])
        if total + cost > budget and start < len(entries):
            break
        total += cost
        start = index

    while start > 0:
        role = str(entries[start].get("role") or "").strip().lower()
        if role == "user":
            break
        start -= 1
    return entries[:start], entries[start:]


def _clip(text, limit):
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n… (truncated)"


def _arguments_text(entry):
    arguments = entry.get("arguments")
    if not isinstance(arguments, dict) or not arguments:
        return ""
    try:
        return json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(arguments)


def _entry_block(entry):
    """One readable block in the transcript sent to the summarizer."""
    role = str(entry.get("role") or "").strip().lower()
    content = redact_text(str(entry.get("content") or "")).strip()
    if role == "tool":
        name = str(entry.get("name") or "tool").strip() or "tool"
        status = str(entry.get("status") or "done").strip().lower()
        arguments = _clip(
            redact_text(_arguments_text(entry)), SUMMARY_ENTRY_LIMIT)
        lines = [f"### Tool: {name}", f"Status: {status}"]
        if arguments:
            lines.append(f"Arguments: {arguments}")
        if content:
            lines.extend(["Result:", _clip(content, SUMMARY_TOOL_LIMIT)])
        return "\n".join(lines)
    if role not in ("user", "assistant", "summary"):
        return ""
    if entry.get("compaction"):
        role = "summary"
    if not content:
        return ""
    label = {
        "user": "User",
        "assistant": "Assistant",
        "summary": "Conversation summary",
    }[role]
    return f"### {label}\n{_clip(content, SUMMARY_ENTRY_LIMIT)}"


def transcript_for_summary(chat, max_tokens):
    """A transcript that keeps the opening context and the newest tail.

    When the conversation is too large for one request, the middle is left
    out.  The opening messages carry the objective and constraints, while the
    newest messages carry the current state and next steps, so those are the
    parts a summary must never lose.
    """
    try:
        budget_chars = max(
            1000, int(max_tokens * rate_limit.CHARS_PER_TOKEN))
    except (TypeError, ValueError):
        budget_chars = int(
            UNKNOWN_SUMMARY_INPUT_TOKENS * rate_limit.CHARS_PER_TOKEN)

    entries = [item for item in (chat or []) if isinstance(item, dict)]
    blocks = []
    plan_index = None
    plan_block = ""
    for index, entry in enumerate(entries):
        block = _entry_block(entry)
        if not block:
            continue
        blocks.append((index, block))
        if (str(entry.get("role") or "").lower() == "tool"
                and str(entry.get("name") or "") == "update_plan"):
            plan_index = index
            plan_block = block
    if not blocks:
        return ""

    selected = {}
    used = 0
    opening_budget = max(500, int(budget_chars * 0.30))
    for index, block in blocks[:3]:
        needed = len(block) + (2 if selected else 0)
        if used + needed > opening_budget and selected:
            break
        if used + needed > budget_chars:
            break
        selected[index] = block
        used += needed

    # A long tool history can push the latest plan out of the newest tail.
    # Always carry it forward, clipped if necessary, before filling the tail.
    if plan_index is not None and plan_index not in selected:
        plan_budget = max(500, int(budget_chars * 0.25))
        chosen = (
            _clip(plan_block, plan_budget)
            if len(plan_block) > plan_budget else plan_block)
        needed = len(chosen) + (2 if selected else 0)
        if used + needed <= budget_chars:
            selected[plan_index] = chosen
            used += needed

    for index, block in reversed(blocks):
        if index in selected:
            continue
        needed = len(block) + (2 if selected else 0)
        if used + needed > budget_chars:
            if not selected:
                selected[index] = _clip(block, budget_chars)
            break
        selected[index] = block
        used += needed

    text = "\n\n".join(selected[index] for index in sorted(selected))
    if len(selected) < len(blocks):
        text = ("[Earlier messages were left out because the conversation "
                "was too long.]\n\n" + text)
    return text


def summary_request(config, chat):
    """Build the provider request that summarizes ``chat``."""
    cfg = normalize_config(config)
    window = context_window(cfg)
    metadata = selected_model_metadata(cfg)
    try:
        model_limit = int(metadata.get("max_output_tokens") or 0)
    except (TypeError, ValueError):
        model_limit = 0
    if window > 0:
        output_tokens = min(
            SUMMARY_OUTPUT_TOKENS,
            max(MIN_SUMMARY_OUTPUT_TOKENS, window // 4))
        if model_limit > 0:
            output_tokens = min(output_tokens, model_limit)
        input_tokens = window - output_tokens - SUMMARY_SAFETY_TOKENS
        if input_tokens < 512:
            raise RuntimeError(
                "The selected model's context window is too small to make "
                "a summary. Choose a model with a larger context window.")
    else:
        output_tokens = min(SUMMARY_OUTPUT_TOKENS, 2048)
        if model_limit > 0:
            output_tokens = min(output_tokens, model_limit)
        input_tokens = UNKNOWN_SUMMARY_INPUT_TOKENS

    transcript = transcript_for_summary(chat, input_tokens)
    if not transcript.strip():
        raise RuntimeError("There is no conversation to compact.")
    messages = [
        {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": "Conversation to summarize:\n\n" + transcript,
        },
    ]
    call_config = dict(cfg)
    call_config["num_predict"] = output_tokens
    call_config["temperature"] = 0.2
    call_config["top_p"] = 0.9
    return call_config, messages


def summarize_conversation(config, chat, should_stop=None,
                           keep_tokens=None):
    """Ask the selected model for a summary of the older conversation."""
    from isoxya.ai import client as ai_module

    if should_stop is not None and should_stop():
        raise CompactionCancelled()
    if keep_tokens is None:
        keep_tokens = keep_tokens_for(config)
    older, _recent = split_for_compaction(chat, keep_tokens)
    if not older:
        raise CompactionNotNeeded()
    call_config, messages = summary_request(config, older)
    limit = rate_limit.effective_tokens_per_minute(call_config)
    limiter = rate_limit.limiter_for(call_config) if limit else None
    if limiter is not None:
        cost = rate_limit.request_cost(call_config, messages, None)
        if not limiter.wait(cost, limit, should_stop):
            raise CompactionCancelled()

    result = ai_module.stream_chat(
        call_config,
        messages,
        tools=None,
        on_chunk=None,
        should_stop=should_stop,
    )
    if should_stop is not None and should_stop():
        raise CompactionCancelled()
    if limiter is not None:
        limiter.record(rate_limit.result_tokens(
            messages, None, result, call_config))

    summary = redact_text(str(result.get("content") or "")).strip()
    if not summary:
        raise RuntimeError(
            "The model did not return a summary. Try again or choose a "
            "different model.")
    return summary


def summary_message(summary, when="", message_id=""):
    """The visible assistant message that stands for the summarized part."""
    content = redact_text(str(summary or "")).strip()
    if not content.lower().startswith("#"):
        content = SUMMARY_HEADER + content
    message = {
        "role": "assistant",
        "content": content,
        "time": str(when or ""),
        "compaction": True,
    }
    if message_id:
        message["id"] = str(message_id)
    return message


def pinned_request_message(chat):
    """The first real user request, kept verbatim through compaction.

    Returns ``(message, source_entry)``.  A message already marked as pinned
    is reused so repeated compactions do not lose the original constraints.
    """
    entries = [entry for entry in (chat or []) if isinstance(entry, dict)]
    for entry in entries:
        if not entry.get("pinned_request"):
            continue
        content = str(entry.get("content") or "").strip()
        if content:
            return {
                "role": "user",
                "content": content,
                "pinned_request": True,
            }, entry
    for entry in entries:
        if entry.get("compaction"):
            continue
        if str(entry.get("role") or "").strip().lower() != "user":
            continue
        content = str(entry.get("content") or "").strip()
        if content:
            return {
                "role": "user",
                "content": content,
                "pinned_request": True,
            }, entry
    return None, None


def compacted_chat(summary, chat, keep_tokens=DEFAULT_KEEP_TOKENS,
                   when="", message_id=""):
    """Return the replacement chat: summary, pinned request, recent exact part."""
    _older, recent = split_for_compaction(chat, keep_tokens)
    pinned, pinned_source = pinned_request_message(chat)
    if pinned is not None:
        recent = [
            entry for entry in recent
            if not entry.get("pinned_request") and entry is not pinned_source
        ]
    replacement = [summary_message(summary, when, message_id)]
    if pinned is not None:
        replacement.append(pinned)
    replacement.extend(recent)
    return replacement, recent
