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

from isoxya.ai.agent.cancel import AgentCancelled
from isoxya.ai.agent.self_nudges import (
    NudgeInjector, provider_tool_call as _provider_tool_call,
    provider_tool_message as _provider_tool_message,
    repeated_read_help_call as _repeated_read_help_call,
    selector_help_call as _selector_help_call,
)
from isoxya.ai.errors import coerce_tool_result
from isoxya.ai.events import safe_add
from isoxya.ai.harness import (
    REPEATED_FAILURE_NOTE, REPEATED_FAILURE_STOP, REPEATED_READ_NOTE,
    REPEATED_READ_STOP, THOUGHT_REQUIRED_NOTE,
    PreWriteProbeGuard, RepeatedSuccessHint, RepeatFailureGuard,
    SelectorProbeGuard, ThoughtNudgeGuard, ThoughtRequirementGuard,
    capture_guard_state, classify_tool_result, merge_notes,
    restore_guard_state, selector_probe_signature, tool_result_text,
    tool_retry_allowed,
)
from isoxya.ai.runtime.guards import GuardState
from isoxya.ai.runtime.reads import RepeatedReadResultGuard
from isoxya.ai.runtime.transient import (
    TRANSIENT_EXECUTE_NOTE, TRANSIENT_EXECUTE_STOP, TransientExecuteGuard,
)
from isoxya.ai.runtime.config import (
    RunContext, normalize_policy, validate_rounds,
)
from isoxya.app.logging import LOG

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


def _record(trace, kind, **data):
    """Send one event to a trace object or callback, never break the run."""
    if trace is None:
        return None
    failure = safe_add(trace, kind, **data)
    if failure is None:
        return None
    LOG.warning("Could not record the %s trace event: %s", kind, failure)
    if kind != "diagnostic":
        safe_add(
            trace, "diagnostic", message="The trace sink failed.",
            failed_kind=str(kind), error=str(failure))
    return failure


def _usage_tokens(usage):
    """The total tokens in a provider usage record, or zero."""
    if not isinstance(usage, dict):
        return 0
    total = usage.get("total_tokens")
    if total is None:
        total = usage.get("totalTokenCount")
    if total is not None:
        try:
            return max(0, int(total))
        except (TypeError, ValueError):
            return 0
    prompt = usage.get("prompt_tokens")
    if prompt is None:
        prompt = usage.get("promptTokenCount")
    completion = usage.get("completion_tokens")
    if completion is None:
        completion = usage.get("candidatesTokenCount")
    try:
        return max(0, int(prompt or 0)) + max(0, int(completion or 0))
    except (TypeError, ValueError):
        return 0


def _usage_record(usage):
    """A redaction-safe usage record for the trace."""
    if not isinstance(usage, dict):
        return None
    total = _usage_tokens(usage)
    prompt = usage.get("prompt_tokens")
    if prompt is None:
        prompt = usage.get("promptTokenCount")
    completion = usage.get("completion_tokens")
    if completion is None:
        completion = usage.get("candidatesTokenCount")
    try:
        prompt = max(0, int(prompt or 0))
    except (TypeError, ValueError):
        prompt = 0
    try:
        completion = max(0, int(completion or 0))
    except (TypeError, ValueError):
        completion = 0
    return {"input": prompt, "output": completion, "total": total}


def run_agent(provider_messages, tools, call_model, run_tool, on_chunk,
              should_stop=None, max_steps=None, on_tool_calls=None,
              round_delay=0.0, trace=None, policy=None, run_context=None,
              guard_state=None, on_guard_state=None):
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
    the run then ends only with a final answer or a cancellation.  When it is
    omitted, the policy's round budget is used.  Negative values are rejected.
    ``round_delay`` waits that many seconds before every round after the
    first, which spaces out model requests for providers with rate limits.
    ``trace`` is an optional :class:`HarnessTrace`, :class:`EventSink` or
    callback that receives structured request, response, tool, and end
    events.  ``policy`` is a :class:`RuntimePolicy` or a settings mapping;
    ``run_context`` supplies stable run identity for the trace header.
    ``guard_state`` restores the repeat, selector, pre-write and thought
    counters after a resume.  ``on_guard_state`` receives a copy whenever a
    guard changes so the caller can store a guard checkpoint.
    """
    cancel = should_stop or (lambda: False)
    stream = on_chunk or (lambda _message, _text: None)
    policy = normalize_policy(policy)
    steps = (policy.budget.max_rounds if max_steps is None
             else validate_rounds(max_steps))
    unlimited = steps == 0
    empty_replies = 0
    run_tokens = 0

    def finish(reason, content="", **extra):
        """Record one run boundary with the tokens used so far."""
        extra.setdefault("guard_state", publish_guard_state().to_dict())
        _record(
            trace, "run_end", reason=reason, content=content,
            used=run_tokens, **extra)

    failure_limits = policy.guards
    failures = RepeatFailureGuard(
        note_after=failure_limits.repeat_failure_note_after,
        stop_after=failure_limits.repeat_failure_stop_after)
    selectors = SelectorProbeGuard(failure_limits.selector_probe_limit)
    thoughts = ThoughtNudgeGuard(failure_limits.thought_nudge_steps)
    no_progress = RepeatedSuccessHint()
    repeated_reads = RepeatedReadResultGuard()
    thought_required = ThoughtRequirementGuard(
        write_tools=(None if failure_limits.thought_required_before_write
                     else frozenset()))
    transient = TransientExecuteGuard(
        limit=failure_limits.transient_execute_limit,
        failure_limit=failure_limits.transient_failure_limit,
        repeat_limit=failure_limits.transient_repeat_limit)
    tool_names = {str(((spec or {}).get("function") or {}).get("name") or "")
                  for spec in (tools or []) if isinstance(spec, dict)}
    build_mode = "run_command" in tool_names and "update_plan" in tool_names
    prewrite = PreWriteProbeGuard(
        enabled=build_mode, limit=failure_limits.pre_write_probe_limit)
    state = GuardState.from_dict(guard_state)
    restore_guard_state(
        state, failures=failures, selectors=selectors, prewrite=prewrite,
        thoughts=thoughts, thought_required=thought_required, transient=transient)
    if not build_mode:
        prewrite.active = False
        prewrite.enabled = False
        state.prewrite_active = False

    def publish_guard_state():
        """Snapshot guards and tell the caller how to checkpoint them."""
        nonlocal state
        state = capture_guard_state(
            failures=failures, selectors=selectors, prewrite=prewrite,
            thoughts=thoughts, thought_required=thought_required,
            transient=transient, state=state)
        snapshot = state.copy()
        if on_guard_state is not None:
            try:
                on_guard_state(snapshot)
            except Exception as exc:
                LOG.warning("Could not save the guard state: %s", exc)
        return snapshot

    def done(payload):
        """Attach the final guard state to a run result."""
        payload = payload if isinstance(payload, dict) else {
            "content": str(payload or ""),
        }
        payload.setdefault("guard_state", publish_guard_state())
        return payload

    nudges = NudgeInjector(
        provider_messages=provider_messages, trace=trace, run_tool=run_tool,
        record=_record, finish=finish, done=done, tool_names=tool_names,
        thoughts=thoughts, thought_required=thought_required,
        publish_guard_state=publish_guard_state,
        planned=lambda: prewrite.planned,
    )

    if run_context is None:
        run_context = RunContext.create(
            getattr(trace, "run_id", None),
            mode="",
            messages=provider_messages,
            tools=tools,
            budget=policy.budget,
        )
    _record(
        trace, "run_start",
        run_id=run_context.run_id,
        mode=run_context.mode,
        provider=run_context.provider,
        model=run_context.model,
        config_hash=run_context.config_hash,
        prompt_hash=run_context.prompt_hash,
        tool_schema_hash=run_context.tool_schema_hash,
        started_at=run_context.started_at,
        max_steps=steps,
        unlimited=unlimited,
        policy=policy.as_dict(),
    )

    # After the user answers a question, give the model one full round to
    # respond to that answer before any guard note appears again.
    quiet_round = False
    for step in (itertools.count() if unlimited else range(steps)):
        suppress_nudges = quiet_round
        quiet_round = False
        if cancel():
            finish(reason="cancelled", content="")
            return done({"content": "", "cancelled": True})
        if step and round_delay:
            if not _wait_before_round(round_delay, cancel):
                finish(reason="cancelled", content="")
                return done({"content": "", "cancelled": True})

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
            provider_messages.append({
                "role": "user",
                "content": FINAL_STEP_NOTE,
            })
        request_tools = [] if final_step else tools
        _record(
            trace, "model_request", step=step, final_step=final_step,
            messages=provider_messages, tools=request_tools)

        try:
            result = call_model(
                provider_messages,
                request_tools,
                on_delta,
                cancel,
            )
        except AgentCancelled:
            finish(
                reason="cancelled",
                content=assistant_message["content"])
            return done({
                "content": assistant_message["content"],
                "cancelled": True,
            })
        except Exception as exc:
            finish(
                reason="error",
                content=assistant_message["content"], error=str(exc))
            raise
        if cancel():
            finish(
                reason="cancelled",
                content=assistant_message["content"])
            return done({
                "content": assistant_message["content"],
                "cancelled": True,
            })

        result = result if isinstance(result, dict) else {}
        usage = result.get("usage")
        usage = usage if isinstance(usage, dict) else None
        usage_tokens = _usage_tokens(usage)
        run_tokens += usage_tokens
        content = str(result.get("content") or "")
        done_reason = str(result.get("done_reason") or "").strip().lower()
        if not content and streamed["value"]:
            # Keep what was already shown if a provider omits the final text.
            content = str(assistant_message.get("content") or "")
        assistant_message["content"] = content
        if content and not streamed["value"]:
            stream(assistant_message, content)

        calls = result.get("tool_calls") or []
        if not isinstance(calls, list):
            calls = []
        _record(
            trace, "model_response", step=step, content=content,
            done_reason=done_reason, tool_calls=calls,
            usage=_usage_record(usage), used=usage_tokens)

        if content.strip():
            provider_messages.append({"role": "assistant", "content": content})

        if final_step:
            answer = content or (
                "I reached the tool step limit before I could finish."
            )
            if not content:
                assistant_message["content"] = answer
                stream(assistant_message, answer)
            finish(reason="step_limit", content=answer)
            return done({"content": answer, "cancelled": False})
        if not calls:
            if content.strip():
                finish(reason="answer", content=content)
                return done({"content": content, "cancelled": False})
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
            finish(reason="empty", content=answer)
            return done({
                "content": answer,
                "cancelled": False,
                "empty": True,
            })
        empty_replies = 0

        pending_calls, start_note = prewrite.filter_calls(calls)
        if start_note:
            _record(
                trace, "guard", guard="prewrite", effect="nudge",
                notice=start_note)
        pending_calls, thought_note = thought_required.filter_calls(
            pending_calls)
        if thought_note:
            _record(
                trace, "guard", guard="thought", effect="nudge",
                reason=thought_note)
            start_note = merge_notes(start_note, thought_note)
        pending_calls, transient_note = transient.filter_calls(pending_calls)
        if transient_note:
            _record(
                trace, "guard", guard="transient", effect="nudge",
                reason=transient_note)
            start_note = merge_notes(start_note, transient_note)
        publish_guard_state()
        if not pending_calls:
            provider_messages.append({
                "role": "user",
                "content": start_note or (
                    "The tool call payload was not a JSON object. Call the "
                    "tool again with an arguments object."),
            })
            continue

        if on_tool_calls is not None:
            try:
                on_tool_calls(pending_calls)
            except Exception as exc:
                # Saving the calls is a recovery aid, not part of the task.
                # A chat that cannot draw a row must not stop the agent.
                LOG.warning("Could not save the pending tool calls: %s", exc)
                _record(
                    trace, "diagnostic",
                    message="The pending tool calls could not be saved.",
                    error=str(exc))

        # Keep all calls from one model reply in one assistant message.  The
        # provider then sees the same grouping the model produced instead of
        # several synthetic single-call turns.
        provider_messages.append({
            "role": "assistant",
            "content": "",
            "tool_calls": [
                _provider_tool_call(call) for call in pending_calls
            ],
        })

        batch_thought_failed = False
        asked_user = False
        self_nudges = []
        if start_note:
            self_nudges.extend(
                part.strip() for part in str(start_note).split("\n\n")
                if part.strip())
        read_ask = None
        for call in pending_calls:
            if cancel():
                finish(
                    reason="cancelled",
                    content=assistant_message["content"])
                return done({
                    "content": assistant_message["content"],
                    "cancelled": True,
                })
            name = str(call.get("name") or "").strip()
            if name == "ask_user":
                asked_user = True
            if (batch_thought_failed
                    and name in thought_required.write_tools):
                _record(
                    trace, "guard", step=step, guard="thought",
                    effect="nudge", call=call,
                    reason="A failed thought does not satisfy the gate.")
                self_nudges.append(THOUGHT_REQUIRED_NOTE)
            _record(trace, "tool_call", step=step, call=call)
            had_thought = thought_required.thought_since_write
            attempts = 0
            while True:
                attempts += 1
                try:
                    tool_result = coerce_tool_result(run_tool(call))
                except AgentCancelled:
                    finish(
                        reason="cancelled",
                        content=assistant_message["content"])
                    return done({
                        "content": assistant_message["content"],
                        "cancelled": True,
                    })
                except Exception as exc:
                    finish(
                        reason="error",
                        content=assistant_message["content"], error=str(exc))
                    raise
                if (attempts >= policy.retry.tool_attempts
                        or not tool_retry_allowed(call, tool_result)):
                    break
                delay = policy.retry.delay_for(attempts)
                _record(
                    trace, "retry", step=step, call=call, attempt=attempts,
                    delay=delay, reason=tool_result.code.value,
                    retryable=True, side_effect=False)
                if not _wait_before_round(delay, cancel):
                    finish(
                        reason="cancelled",
                        content=assistant_message["content"])
                    return done({
                        "content": assistant_message["content"],
                        "cancelled": True,
                    })

            thought_required.observe(call, tool_result)
            if name == "thought":
                if thought_required.thought_since_write:
                    batch_thought_failed = False
                elif not had_thought:
                    batch_thought_failed = True
            result_text = tool_result_text(tool_result)
            if not result_text.strip():
                result_text = "No result was returned."

            no_progress_note = no_progress.observe(call, tool_result)
            if no_progress_note:
                _record(
                    trace, "guard", step=step, guard="no_progress",
                    effect="nudge", call=call,
                    notice=no_progress_note)
                self_nudges.append(no_progress_note)

            read_action = repeated_reads.observe(call, tool_result)
            if read_action == "note":
                _record(
                    trace, "guard", step=step, guard="no_progress_result",
                    effect="nudge", call=call, notice=REPEATED_READ_NOTE)
                self_nudges.append(REPEATED_READ_NOTE)
            elif read_action == "ask":
                _record(
                    trace, "guard", step=step, guard="no_progress_result",
                    effect="ask_user", call=call,
                    notice=REPEATED_READ_STOP)
                read_ask = {"tool": name, "result": result_text}

            transient_action = transient.observe(call, tool_result)
            probe_signature = selector_probe_signature(call)
            selector_help = None
            guard_action = None
            if transient_action == "stop":
                guard_action = "transient_stop"
            elif transient_action == "note":
                guard_action = "transient_note"
            elif probe_signature is None:
                guard_action = failures.observe(call, tool_result)
            else:
                selector_help = selectors.observe(call, tool_result)
            if guard_action == "note":
                _record(
                    trace, "guard", step=step, guard="repeat",
                    effect="nudge", call=call,
                    notice=REPEATED_FAILURE_NOTE)
                self_nudges.append(REPEATED_FAILURE_NOTE)
            elif guard_action == "transient_note":
                _record(
                    trace, "guard", step=step, guard="transient",
                    effect="nudge", call=call,
                    notice=TRANSIENT_EXECUTE_NOTE)
                self_nudges.append(TRANSIENT_EXECUTE_NOTE)
            elif guard_action in ("stop", "transient_stop"):
                transient_stop = guard_action == "transient_stop"
                _record(
                    trace, "guard", step=step,
                    guard=("transient" if transient_stop else "repeat"),
                    effect="stop", call=call,
                    reason=(TRANSIENT_EXECUTE_STOP if transient_stop
                            else REPEATED_FAILURE_STOP))
            if selector_help is not None and len(pending_calls) > 1:
                _record(
                    trace, "guard", step=step, guard="selector",
                    effect="ask_user", call=call,
                    notice=selector_help.get("question"))
                self_nudges.append(
                    "I have tried the same selector three times and it keeps "
                    "failing. I should stop probing it and ask the user for "
                    "help. " + str(selector_help.get("question") or ""))
                selectors.reset()
            thought_note = thoughts.observe(call)
            if thought_note:
                _record(
                    trace, "guard", step=step, guard="thought_nudge",
                    effect="nudge", call=call, notice=thought_note)
            if thought_note and guard_action != "stop":
                self_nudges.append(thought_note)
            prewrite_note = prewrite.observe(call, tool_result)
            if prewrite_note:
                _record(
                    trace, "guard", step=step, guard="prewrite",
                    effect="nudge", call=call, notice=prewrite_note)
            if prewrite_note and guard_action != "stop":
                self_nudges.append(prewrite_note)
            publish_guard_state()

            _record(
                trace, "tool_result", step=step, call=call,
                category=classify_tool_result(tool_result),
                code=tool_result.code.value,
                retryable=tool_result.retryable,
                attempts=attempts,
                hint=tool_result.hint,
                content=result_text)
            provider_messages.append(_provider_tool_message(call, result_text))

            if guard_action in ("stop", "transient_stop"):
                transient_stop = guard_action == "transient_stop"
                content = (TRANSIENT_EXECUTE_STOP if transient_stop
                           else REPEATED_FAILURE_STOP)
                finish(reason=("stalled_execution" if transient_stop
                               else "repeated_failure"), content=content)
                return done({"content": content, "cancelled": False,
                             "repeated_failure": not transient_stop,
                             "stalled_execution": transient_stop})

            if selector_help is not None and len(pending_calls) == 1:
                ask_call = _selector_help_call(step, selector_help)
                cancelled = nudges.ask(
                    ask_call, step, assistant_message)
                if cancelled is not None:
                    return cancelled
                selectors.reset()
                # The ask already gives the user a concrete question; do not
                # stack earlier advisory thoughts on top of it, and let the
                # model answer the next round in its own voice.
                self_nudges = []
                read_ask = None
                quiet_round = True
                publish_guard_state()
                break

        if asked_user:
            quiet_round = True
        if asked_user or suppress_nudges:
            # The user just answered a question.  Let the model respond to
            # that answer in its own voice instead of stacking a synthetic
            # recovery thought on top of the reply.
            self_nudges = []
            read_ask = None
        if read_ask is None:
            cancelled = nudges.inject(
                self_nudges, step, assistant_message)
            if cancelled is not None:
                return cancelled
        else:
            if "ask_user" not in tool_names:
                finish(reason="stalled_reading", content=REPEATED_READ_STOP)
                return done({
                    "content": REPEATED_READ_STOP,
                    "cancelled": False,
                    "stalled_reading": True,
                })
            ask_call = _repeated_read_help_call(step, read_ask)
            cancelled = nudges.ask(
                ask_call, step, assistant_message)
            if cancelled is not None:
                return cancelled
            repeated_reads.reset()
            quiet_round = True
            publish_guard_state()

    finish(reason="step_limit", content="")
    return done({"content": "", "cancelled": False})
