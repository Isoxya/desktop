# -*- coding: utf-8 -*-
"""A small, persistent plan for the build agent.

The plan is a tool result, not hidden UI state.  That keeps it visible to the
model and lets conversation compaction summarise the latest progress instead
of guessing it from a long tool history.
"""

import json

from isoxya.ai.agent.tools.common import ToolError

GOAL_LIMIT = 1000
STEP_LIMIT = 300
STEP_COUNT = 30
NEXT_STEP_LIMIT = 600
DECISION_LIMIT = 500
DECISION_COUNT = 20
CONTEXT_LIMIT = 800
CONTEXT_COUNT = 40
VALID_STATES = ("pending", "in_progress", "done", "blocked")

PLAN_SHAPE = (
    '{"goal": "...", "steps": [{"text": "...", "status": "in_progress"}], '
    '"next_step": "...", "decisions": ["..."], "context": ["..."]}'
)


def _shape_hint():
    return (
        "update_plan takes one flat object with goal at the top level: "
        + PLAN_SHAPE
        + '. Do not send a JSON string and do not wrap the fields under a '
        '"plan" key.')


def _plan_arguments(arguments):
    """Accept the documented flat shape, plus a forgiving nested plan object."""
    arguments = arguments if isinstance(arguments, dict) else {}
    if "plan" not in arguments or str(arguments.get("goal") or "").strip():
        return arguments
    nested = arguments.get("plan")
    if isinstance(nested, str):
        try:
            nested = json.loads(nested)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ToolError(
                'The "plan" value was a string, not a JSON object. '
                + _shape_hint()) from exc
    if not isinstance(nested, dict):
        raise ToolError(
            'The "plan" value must be an object. ' + _shape_hint())
    return nested


def _text(value, label, limit, required=False):
    text = str(value or "").strip()
    if required and not text:
        raise ToolError(f"{label} is required.")
    if len(text) > limit:
        raise ToolError(
            f"{label} is longer than {limit} characters. Keep it short.")
    return text


def _strings(value, label, limit, count):
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ToolError(f"{label} must be an array of strings.")
    if len(value) > count:
        raise ToolError(f"{label} can hold at most {count} entries.")
    result = []
    for index, item in enumerate(value):
        if isinstance(item, (dict, list)):
            raise ToolError(f"{label}[{index}] must be a single string.")
        text = _text(item, f"{label}[{index}]", limit)
        if text:
            result.append(text)
    return result


def _steps(value):
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ToolError("steps must be an array.")
    if len(value) > STEP_COUNT:
        raise ToolError(f"steps can hold at most {STEP_COUNT} entries.")
    result = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            text = _text(item, f"steps[{index}]", STEP_LIMIT, required=True)
            state = "pending"
        elif isinstance(item, dict):
            text = _text(
                item.get("text") or item.get("step"),
                f"steps[{index}].text", STEP_LIMIT, required=True)
            state = str(
                item.get("status") or "pending").strip().lower()
            state = state.replace(" ", "_")
            if state not in VALID_STATES:
                raise ToolError(
                    f"steps[{index}].status must be one of: "
                    + ", ".join(VALID_STATES))
        else:
            raise ToolError(
                f"steps[{index}] must be a string or an object with text "
                "and status.")
        result.append({"text": text, "status": state})
    return result


def _prepare_update_plan(arguments):
    arguments = _plan_arguments(arguments)
    if not str(arguments.get("goal") or "").strip():
        raise ToolError("goal is required. " + _shape_hint())
    goal = _text(arguments.get("goal"), "goal", GOAL_LIMIT, required=True)
    plan = {
        "goal": goal,
        "steps": _steps(arguments.get("steps")),
        "next_step": _text(
            arguments.get("next_step"), "next_step", NEXT_STEP_LIMIT),
        "decisions": _strings(
            arguments.get("decisions"), "decisions", DECISION_LIMIT,
            DECISION_COUNT),
        "context": _strings(
            arguments.get("context"), "context", CONTEXT_LIMIT,
            CONTEXT_COUNT),
    }
    return {
        "tool": "update_plan",
        "kind": "plan",
        "summary": "Update build plan",
        "arguments": plan,
    }


def _plan_text(plan):
    """A compact human and model readable copy of the plan."""
    plan = plan if isinstance(plan, dict) else {}
    lines = [f"Goal: {plan.get('goal') or ''}"]
    steps = plan.get("steps") or []
    if steps:
        lines.append("Steps:")
        markers = {
            "done": "[x]",
            "in_progress": "[>]",
            "blocked": "[!]",
            "pending": "[ ]",
        }
        for step in steps:
            lines.append(
                f"- {markers.get(step.get('status'), '[ ]')} "
                f"{step.get('text')}")
    next_step = str(plan.get("next_step") or "").strip()
    if next_step:
        lines.append(f"Next step: {next_step}")
    decisions = plan.get("decisions") or []
    if decisions:
        lines.append("Decisions:")
        lines.extend(f"- {item}" for item in decisions)
    context = plan.get("context") or []
    if context:
        lines.append("Probed context:")
        lines.extend(f"- {item}" for item in context)
    return "\n".join(lines)


def _execute_update_plan(prepared):
    plan = prepared.get("arguments")
    if not isinstance(plan, dict):
        return {"ok": False, "content": "The plan was not prepared correctly."}
    return {
        "ok": True,
        "content": _plan_text(plan),
        "plan": plan,
    }
