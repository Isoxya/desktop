# -*- coding: utf-8 -*-
"""Human-readable descriptions of commands and their steps.

The palette and the agent tools both need to explain what a command takes;
the descriptions are built from the same definition the engine runs.
"""

from isoxya.command_engine.definitions import command_steps
from isoxya.command_engine.language import options_for


def step_help(step):
    """One command step as the agent and the palette describe it."""
    key = str(step.get("key") or "")
    data = {
        "key": key,
        "label": step.get("label") or key,
        "required": bool(step.get("required")),
        "source": step.get("source") or "",
        "allow_empty": bool(step.get("allow_empty")),
        "dynamic": bool(step.get("dynamic")),
        "at_least": int(step.get("at_least") or 0),
        "insert": step.get("insert") or "",
        "accepts": list(step.get("accepts") or ()),
        "subject_from": step.get("subject_from") or "",
        "exclude_from": step.get("exclude_from") or "",
        "allow_placement": bool(step.get("allow_placement")),
        "options_from": step.get("options_from") or "",
    }
    try:
        data["options"] = options_for(step, {})
    except Exception:
        data["options"] = []
    return data


def command_example(steps):
    """The shape of a command line, one placeholder per step."""
    example = []
    for step in steps:
        key = str(step.get("key") or "")
        if step.get("dynamic"):
            example.append("setting=value")
        elif step.get("insert"):
            example.append(f"{step.get('insert')}<{key}>")
        else:
            example.append(f"<{key}>")
    return example


def command_help(command):
    """Everything the agent needs to explain one command."""
    steps = command_steps(command)
    return {
        "id": command["id"],
        "name": command["name"],
        "syntax": command["syntax"],
        "summary": command["summary"],
        "steps": [step_help(step) for step in steps],
        "example_arguments": command_example(steps),
    }


def ordered_step_lines(command):
    """The command's arguments in palette order, as short numbered lines."""
    lines = []
    for index, step in enumerate(command_help(command)["steps"], 1):
        label = str(step.get("label") or step.get("key") or "argument")
        if step.get("dynamic"):
            suffix = "one or more key=value settings"
        elif step.get("required"):
            suffix = "required"
        else:
            suffix = "optional"
        lines.append(f"{index}. {label} ({suffix})")
    return lines
