# -*- coding: utf-8 -*-
"""The JSON tool definitions sent to the model.

Build mode exposes nine tools and agent mode five.  Reads are typed tools;
every write or execution goes through ``run_command``.
"""

from isoxya.ai.agent.tools.common import _AGENT_MODE_TOOL_NAMES
from isoxya.ai.agent.tools.specs_browser import browser_tool_specs


_TOOL_SPEC_CACHE = {}


def _read_specs():
    return [
        {
            "type": "function",
            "function": {
                "name": "project",
                "description": (
                    "Read the current project. op=overview returns metadata, "
                    "settings, the compact action tree with IDs, variable "
                    "paths and types, and subflows. op=search finds saved "
                    "project entries (actions, variables, settings, and "
                    "subflows) by name or value. It does not search the "
                    "action library; use help query=<word> to find an action "
                    "type. Start here to find IDs; use inspect to read one."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["overview", "search"],
                            "description": "Defaults to overview.",
                        },
                        "query": {
                            "type": "string",
                            "description": "Text to find for op=search.",
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["all", "action", "variable", "setting",
                                     "subflow"],
                            "description": "Optional search kind.",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Maximum matches. Defaults to 50.",
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inspect",
                "description": (
                    "Read one project entry. kind=action needs an action id; "
                    "kind=variable or kind=file needs a variable path; "
                    "kind=subflow lists subflows, or reads one with id/name "
                    "(op=documentation by default, op=tree for its actions). "
                    "Use project overview first to find exact IDs and paths."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": {
                            "type": "string",
                            "enum": ["action", "variable", "file", "subflow"],
                        },
                        "id": {
                            "type": "string",
                            "description": "Action or subflow id.",
                        },
                        "path": {
                            "type": "string",
                            "description": "Variable path for variable or file.",
                        },
                        "name": {
                            "type": "string",
                            "description": "Optional subflow name.",
                        },
                        "op": {
                            "type": "string",
                            "enum": ["list", "tree", "documentation"],
                            "description": "Optional subflow detail.",
                        },
                    },
                    "required": ["kind"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "help",
                "description": (
                    "The command and action reference. With no id, query, or "
                    "group it lists the agent commands. With query= or "
                    "group= it lists matching action names with their group "
                    "and a one-line summary. With id it returns syntax, "
                    "ordered steps, the settings that matter, and one "
                    "ready-to-run line. For actions\\add, actions\\edit, and "
                    "actions\\execute also pass action= to get that action's "
                    "settings. Put a command id in id and an action name in "
                    "action; an action name in id is explained, not run. "
                    "Advanced settings such as retries are omitted to keep "
                    "the result small. Do not guess a command or action name; "
                    "help is cheap."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": (
                                "Command id, for example actions\\add, "
                                "actions\\execute, run\\action, or "
                                "settings\\set. This is a command, not an "
                                "action name."
                            ),
                        },
                        "query": {
                            "type": "string",
                            "description": (
                                "Words to find in action names, groups, and "
                                "summaries. Returns a compact action list; "
                                "use action= afterward for exact settings."
                            ),
                        },
                        "group": {
                            "type": "string",
                            "description": (
                                "Action group filter, for example Browser, "
                                "AI, or Variables. Returns the actions in "
                                "that group."
                            ),
                        },
                        "action": {
                            "type": "string",
                            "description": (
                                "Action name for actions\\add or "
                                "actions\\execute, or action id for "
                                "actions\\edit. Pass it with id. Use query= "
                                "first when the action name is unknown."
                            ),
                        },
                        "advanced": {
                            "type": "boolean",
                            "description": (
                                "Include advanced action settings such as "
                                "retries. Defaults to false."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_log",
                "description": (
                    "Read the execution journal of the most recent finished "
                    "run: status, completed and skipped action paths, the "
                    "failed action, and the error. Start with the failure "
                    "field, then inspect the action or variable it names."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "offset": {
                            "type": "integer",
                            "description": "Zero-based entry offset.",
                        },
                        "limit": {
                            "type": "integer",
                            "description": (
                                "Maximum action entries. Defaults to 100; "
                                "at most 1000."
                            ),
                        },
                    },
                },
            },
        },
    ]


def _control_specs():
    return [
        {
            "type": "function",
            "function": {
                "name": "thought",
                "description": (
                    "Record a short, user-visible thought. Use it before each "
                    "state-changing run_command, before every browser_read "
                    "element probe, and after any failed or surprising "
                    "result: state what you learned, what you will do next, "
                    "and why. Before a probe, name the element, the "
                    "candidate selector or visible text, and the expected "
                    "match; a generic 'inspect the page' is not enough. A "
                    "state-changing command without a thought gets a "
                    "reminder; the command still runs."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {
                            "type": "string",
                            "description": (
                                "The thought, at most 2000 characters."
                            ),
                        },
                    },
                    "required": ["text"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ask_user",
                "description": (
                    "Ask the user a focused question and wait for the answer. "
                    "Use it instead of guessing a detail the project and page "
                    "do not settle. Do not use it to ask permission for a "
                    "command; run_command has its own approval."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": "One short question; no options.",
                        },
                        "choices": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional short answers.",
                        },
                    },
                    "required": ["question"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "update_plan",
                "description": (
                    "Record or update the build plan. Pass one flat JSON "
                    "object with goal at the top level; do not send a JSON "
                    "string and do not wrap the fields under a plan key. "
                    "Shape: {\"goal\": \"...\", \"steps\": [{\"text\": "
                    "\"...\", \"status\": \"in_progress\"}], \"next_step\": "
                    "\"...\", \"decisions\": [\"...\"], \"context\": "
                    "[\"...\"]}. Keep the goal, steps, next step, decisions, "
                    "and probed selectors or URLs here so the work survives "
                    "a long conversation or compaction. It changes nothing "
                    "in the project."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "goal": {
                            "type": "string",
                            "description": (
                                "Required. The user's goal, at the top "
                                "level of the arguments object."
                            ),
                        },
                        "steps": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "text": {"type": "string"},
                                    "status": {
                                        "type": "string",
                                        "enum": [
                                            "pending", "in_progress",
                                            "done", "blocked",
                                        ],
                                    },
                                },
                                "required": ["text", "status"],
                            },
                        },
                        "next_step": {"type": "string"},
                        "decisions": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "context": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["goal"],
                },
            },
        },
    ]


def _do_spec():
    return {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": (
                "Run one or more project commands in order. This is the only "
                "tool that changes or executes state. Use full command-palette "
                "lines with one backslash between parts. Writes: "
                "actions\\add|edit|delete|pop|parent|unparent|move_*, "
                "variables\\*, settings\\*, and edit\\*. Executes: "
                "actions\\execute (build one transient action and run it), "
                "run\\action\\<id> (run a saved action or block), "
                "run\\document, and run\\stop. A batch may contain writes and "
                "one terminal run request; a run request must be last. If a "
                "command fails, earlier writes stay applied. Inspect the "
                "result instead of rerunning successful commands. An action "
                "name alone (for example Open_URL) is not a command; put it "
                "after actions\\execute or actions\\add."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "commands": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Full command lines in order, for example "
                            "'actions\\add\\Press_Element\\by=css\\"
                            "selector=#submit'."
                        ),
                    },
                },
                "required": ["commands"],
            },
        },
    }


def tool_specs(mode="build"):
    """The tool definitions sent to the provider for the given AI mode."""
    key = "agent" if str(mode or "").strip().lower() == "agent" else "build"
    cached = _TOOL_SPEC_CACHE.get(key)
    if cached is not None:
        return cached
    specs = [
        *_control_specs(),
        *_read_specs(),
        _do_spec(),
        *browser_tool_specs(),
    ]
    if key == "agent":
        result = [
            spec for spec in specs
            if spec["function"]["name"] in _AGENT_MODE_TOOL_NAMES
        ]
    else:
        result = specs
    _TOOL_SPEC_CACHE[key] = result
    return result
