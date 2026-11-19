# -*- coding: utf-8 -*-
"""The project agent loop.

The loop is deliberately free of GTK and of the project model.  It receives
the provider conversation, the tool definitions, and two callbacks: one that
asks the model for the next message, and one that carries out a tool call.
That keeps the control flow testable while the chat panel owns the widgets,
the approvals, and the saved conversation.
"""
import itertools
import time

MAX_STEPS = 100
MAX_EMPTY_REPLIES = 2

FINAL_STEP_NOTE = (
    "You have reached the tool step limit. Summarize what you changed and "
    "what still needs attention. Do not call any more tools."
)

EMPTY_REPLY_NOTE = (
    "Your previous reply was empty. Do not stop silently. Continue the task "
    "now: call the next tool if you need one, or give the user a clear final "
    "answer."
)

EMPTY_REPLY_FALLBACK = (
    "The model returned an empty answer. This can happen when a local model "
    "is still loading, the conversation is too long for its context, or the "
    "provider dropped the reply. Try again, or start a new chat if it keeps "
    "happening."
)

EMPTY_REPLY_CONTEXT = (
    "The model ran out of context before it could answer. Start a new chat, "
    "or choose a model with a larger context window, then try again."
)


class AgentCancelled(Exception):
    """Raised when the user stops the agent while it is working."""


def _now():
    return time.strftime("%H:%M")


def _wait_before_round(seconds, cancel):
    """Sleep in short slices so Stop interrupts a rate-limit delay."""
    remaining = max(0.0, float(seconds))
    while remaining > 0:
        if cancel():
            return False
        slice_seconds = min(0.1, remaining)
        time.sleep(slice_seconds)
        remaining -= slice_seconds
    return not cancel()


def run_agent(provider_messages, tools, call_model, run_tool, on_chunk,
              should_stop=None, max_steps=MAX_STEPS, on_tool_calls=None,
              round_delay=0.0):
    """Run the model/tool loop until a final answer or the step limit.

    ``call_model(messages, tools, on_chunk, should_stop)`` returns a dict
    with ``content`` and ``tool_calls``.  ``run_tool(call)`` returns the text
    that goes back to the model, or a dict with a ``content`` key.  It may
    raise :class:`AgentCancelled` when the user stops the run.

    ``on_tool_calls(calls)`` is called once for every model reply that asks
    for tools, before the first tool runs.  The chat uses it to save the whole
    batch first, so an interruption in the middle of a batch can still be
    resumed.

    ``max_steps`` is the number of model/tool rounds.  ``0`` means unlimited;
    the run then ends only with a final answer or a cancellation.
    ``round_delay`` waits that many seconds before every round after the
    first, which spaces out model requests for providers with rate limits.
    """
    cancel = should_stop or (lambda: False)
    stream = on_chunk or (lambda _message, _text: None)
    try:
        steps = int(MAX_STEPS if max_steps is None else max_steps)
    except (TypeError, ValueError):
        steps = MAX_STEPS
    if steps < 0:
        steps = 0
    unlimited = steps == 0
    empty_replies = 0

    for step in (itertools.count() if unlimited else range(steps)):
        if cancel():
            return {"content": "", "cancelled": True}
        if step and round_delay:
            if not _wait_before_round(round_delay, cancel):
                return {"content": "", "cancelled": True}

        # One model reply is one assistant message.  It is only added to the
        # conversation by the UI when it has text; a reply that only asks for
        # tools leaves no empty assistant row behind.
        assistant_message = {
            "role": "assistant",
            "content": "",
            "time": _now(),
        }
        streamed = {"value": False}

        def on_delta(_piece, whole):
            streamed["value"] = True
            assistant_message["content"] = str(whole)
            stream(assistant_message, str(whole))

        final_step = (not unlimited) and step == steps - 1
        if final_step:
            # Every request carries the tools, but this last one is for an
            # answer in words.  Any call it still makes is ignored below.
            provider_messages.append({"role": "user", "content": FINAL_STEP_NOTE})

        try:
            result = call_model(
                provider_messages,
                tools,
                on_delta,
                cancel,
            )
        except AgentCancelled:
            return {"content": assistant_message["content"], "cancelled": True}
        if cancel():
            return {"content": assistant_message["content"], "cancelled": True}

        result = result if isinstance(result, dict) else {}
        content = str(result.get("content") or "")
        done_reason = str(result.get("done_reason") or "").strip().lower()
        if not content and streamed["value"]:
            # Keep what was already shown if a provider omits the final text.
            content = str(assistant_message.get("content") or "")
        assistant_message["content"] = content
        if content and not streamed["value"]:
            stream(assistant_message, content)

        if content.strip():
            provider_messages.append({"role": "assistant", "content": content})

        calls = result.get("tool_calls") or []
        if final_step:
            answer = content or (
                "I reached the tool step limit before I could finish."
            )
            if not content:
                assistant_message["content"] = answer
                stream(assistant_message, answer)
            return {"content": answer, "cancelled": False}
        if not calls:
            if content.strip():
                return {"content": content, "cancelled": False}
            # An empty reply is not a finished task.  Some local models do
            # this while loading or after a tool result, and treating it as
            # the final answer leaves the user with a silent, stopped run.
            if done_reason == "length":
                answer = EMPTY_REPLY_CONTEXT
            elif empty_replies < MAX_EMPTY_REPLIES:
                empty_replies += 1
                provider_messages.append({
                    "role": "user",
                    "content": EMPTY_REPLY_NOTE,
                })
                continue
            else:
                answer = EMPTY_REPLY_FALLBACK
            assistant_message["content"] = answer
            stream(assistant_message, answer)
            return {
                "content": answer,
                "cancelled": False,
                "empty": True,
            }
        empty_replies = 0

        if on_tool_calls is not None:
            try:
                on_tool_calls(calls)
            except Exception as exc:
                # Saving the calls is a recovery aid, not part of the task.
                # A chat that cannot draw a row must not stop the agent.
                print(f"Could not save the pending tool calls: {exc}")

        for call in calls:
            if cancel():
                return {
                    "content": assistant_message["content"],
                    "cancelled": True,
                }
            if not isinstance(call, dict):
                continue
            try:
                tool_result = run_tool(call)
            except AgentCancelled:
                return {
                    "content": assistant_message["content"],
                    "cancelled": True,
                }

            if isinstance(tool_result, dict):
                result_text = str(tool_result.get("content") or "")
            else:
                result_text = str(tool_result or "")
            if not result_text.strip():
                result_text = "No result was returned."

            name = str(call.get("name") or "").strip()
            arguments = call.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            call_id = str(call.get("id") or "").strip()
            tool_call = {
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": arguments,
                },
            }
            if call_id:
                tool_call["id"] = call_id
            extra_content = call.get("extra_content")
            if isinstance(extra_content, dict) and extra_content:
                tool_call["extra_content"] = extra_content
            provider_messages.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [tool_call],
            })
            tool_message = {
                "role": "tool",
                "tool_name": name,
                "content": result_text,
            }
            if call_id:
                tool_message["id"] = call_id
            provider_messages.append(tool_message)

    return {"content": "", "cancelled": False}
