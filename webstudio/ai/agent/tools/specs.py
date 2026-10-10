# -*- coding: utf-8 -*-
"""The JSON tool definitions sent to the model."""

from webstudio.ai.agent.tools.common import (
    _AGENT_MODE_TOOL_NAMES,
)
from webstudio.ai.agent.tools.specs_browser import browser_tool_specs


_TOOL_SPEC_CACHE = {}


def tool_specs(mode="build"):
    """The tool definitions sent to the provider for the given AI mode.

    The definitions are static, so a long agent run reuses the same objects
    instead of rebuilding hundreds of dictionaries for every model call.
    Callers must treat the returned list as read-only.
    """
    key = "agent" if str(mode or "").strip().lower() == "agent" else "build"
    cached = _TOOL_SPEC_CACHE.get(key)
    if cached is not None:
        return cached
    specs = [
        {
            "type": "function",
            "function": {
                "name": "project_overview",
                "description": (
                    "Read the current project: metadata, project settings, "
                    "a compact action tree with IDs, and a compact variable "
                    "tree with paths and types. Start here to find IDs."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_execution_journal",
                "description": (
                    "Read the execution journal of the most recent finished "
                    "project run. It returns the run status, completed and "
                    "skipped action paths, the failed action, and the "
                    "error details, so you can diagnose what happened after "
                    "a run. The project cannot run while you are active; use "
                    "this after the user returns from a run. Start with the "
                    "failure field, then inspect the current project with "
                    "project_overview, get_action, and get_variable."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "offset": {
                            "type": "integer",
                            "description": (
                                "Optional zero-based entry offset for a long "
                                "journal. Defaults to 0."
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "description": (
                                "Maximum action entries to return. Defaults "
                                "to 100; at most 1000."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_action",
                "description": (
                    "Read one action's full settings, parent, and child IDs. "
                    "Use an action ID returned by project_overview."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": "The action ID.",
                        },
                    },
                    "required": ["id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_project",
                "description": (
                    "Search the current project by name or value. It matches "
                    "action IDs and types, action setting values, variable "
                    "paths and values, project settings, and subflow names, "
                    "descriptions, and inputs. Use it on a large project to "
                    "find the entry before calling get_action or "
                    "get_variable. Results are snippets; fetch the exact "
                    "entry with the matching read tool."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": (
                                "Case-insensitive text to find, for example "
                                "a URL, button label, variable name, or "
                                "action type."
                            ),
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["all", "action", "variable", "setting",
                                     "subflow"],
                            "description": (
                                "Optional entry type to search. Defaults to "
                                "all."
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "description": (
                                "Maximum matches to return. Defaults to 50; "
                                "at most 200."
                            ),
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_subflows",
                "description": (
                    "List the subflows of this project with their "
                    "description and documented inputs and outputs. Use "
                    "this to choose a subflow to call or edit."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_subflow_documentation",
                "description": (
                    "Read one subflow's description, documented inputs and "
                    "defaults, outputs, action count, and whether it can be "
                    "opened for editing. Use this before calling a subflow or "
                    "switching the editor to it."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": (
                                "The subflow id or name, for example Log in."
                            ),
                        },
                    },
                    "required": ["id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_subflow",
                "description": (
                    "Read one subflow project's variables and compact "
                    "action tree. Use an id or name returned by "
                    "project_overview. Subflow action ids are local to that "
                    "project file; its selected variables are the "
                    "Call_Subflow inputs."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": (
                                "The subflow id or name, for example "
                                "Log in."
                            ),
                        },
                    },
                    "required": ["id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_variable",
                "description": (
                    "Read one variable's type, value, and child paths. Use "
                    "the bracket path spelling returned by project_overview. "
                    "Dictionaries are the folder model and list their "
                    "entries (up to 100) with each entry's name, type, value, "
                    "and variable path; use folder[2026][file] to read a "
                    "nested file or dictionary. File values are returned as "
                    "name, size, and blob metadata, never as a filesystem "
                    "path or raw bytes."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": (
                                "The variable path, for example "
                                "user_profile.name or items[0]."
                            ),
                        },
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_project_file",
                "description": (
                    "Read a file value or list a dictionary that is held in "
                    "the project's variables. Pass a variable path from "
                    "project_overview or get_variable, such as 'notes_file' "
                    "or 'documents[2026]'. Dictionary results include entry "
                    "paths that can be passed back to this tool. Large files "
                    "and dictionaries are returned in part with truncated "
                    "set. Only project variables are allowed; raw filesystem "
                    "paths are refused."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": (
                                "The variable path for a file value or "
                                "dictionary, for example notes_file or "
                                "documents[2026][invoice]."
                            ),
                        },
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_action_catalog",
                "description": (
                    "List every action type, or read one action's parameter "
                    "schema generated from the action action_registry. The schema "
                    "separates required, defaulted, and optional settings "
                    "and includes types, help, accepted values, and an add "
                    "argument example. Call this before adding or editing an "
                    "action whose settings you do not know."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": (
                                "Optional action name, for example "
                                "Press_Element. Omit it for the full action_registry."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_command_help",
                "description": (
                    "List the project commands, or read one command's "
                    "ordered argument steps. For actions\\add and "
                    "actions\\edit, also pass action= to get that action's "
                    "exact required, defaulted, and optional settings "
                    "generated from the action action_registry. The result includes "
                    "an example_command and a run_command_call; copy one and "
                    "replace only the values. Call this before run_command "
                    "when you are unsure how to shape the command line."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": (
                                "Optional command ID, for example "
                                "actions\\add or settings\\set."
                            ),
                        },
                        "action": {
                            "type": "string",
                            "description": (
                                "Optional, for actions\\add or actions\\edit: "
                                "the action type name for add, or the action "
                                "ID for edit. Returns the action catalog's "
                                "exact required, defaulted, and optional "
                                "settings plus an example command line."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ask_user",
                "description": (
                    "Ask the user a focused question and wait for the answer. "
                    "Use this whenever you would otherwise guess or choose "
                    "a detail that the user did not specify and the project "
                    "data does not settle. Offer short choices when there "
                    "are clear options; the user can always type a different "
                    "answer. Do not use this to ask permission for a command; "
                    "run_command has its own approval."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": (
                                "The one question the user should answer. "
                                "Be specific about what is undecided."
                            ),
                        },
                        "choices": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Optional short answers to offer as buttons. "
                                "The user may type another answer instead. "
                                "Omit this for an open question."
                            ),
                        },
                    },
                    "required": ["question"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "thought",
                "description": (
                    "Record a short thought or plan for the user. It changes "
                    "nothing, asks nothing, and has no side effects. Use it "
                    "to show what you are about to do or what you noticed. "
                    "It is never a substitute for ask_user or for an "
                    "approval."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {
                            "type": "string",
                            "description": (
                                "The thought, at most 2000 characters. Keep "
                                "it short and useful."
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
                "name": "test_run",
                "description": (
                    "Test run one action, one block, or the whole open "
                    "document in the editor's visible run bar. Use it to "
                    "probe a selector, check a condition, or confirm that a "
                    "change works before telling the user it is done. Pass "
                    "an action id to run that action or block with its "
                    "children; leave the id out to run the entire open "
                    "project or subflow. A block that is an If or Try also "
                    "runs its Else/Catch/Finally siblings. The run is shown "
                    "to the user and needs approval the first time; it does "
                    "not edit the project. The result says whether it "
                    "succeeded, stopped, or which action failed and why. "
                    "Do not use it while the user is already running the "
                    "automation."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": (
                                "The action id to test, such as \"a3\". A "
                                "block id tests the block and everything "
                                "inside it. Omit it to test the whole open "
                                "document."
                            ),
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_command",
                "description": (
                    "Run one or more project commands in order. This is the "
                    "only way to change the project. Pass a commands array "
                    "of full command lines in exactly the same syntax as the "
                    "command palette, for example "
                    "'actions\\add\\Open_URL\\url=https://example.com'. Use "
                    "a backslash between parts; do not use the internal "
                    "actions/add spelling. For "
                    "actions\\add, the part after the command is the action "
                    "name by itself, not action=Open_URL. The batch is shown "
                    "for one approval and stops at the first command that "
                    "fails. Commands are applied one at a time and are not "
                    "rolled back: if command 3 fails, commands 1 and 2 "
                    "remain applied. Inspect the result instead of rerunning "
                    "the successful commands."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "commands": {
                            "type": "array",
                            "description": (
                                "The command lines to run in order. A later "
                                "command sees the changes made by earlier "
                                "commands. Earlier successes are not undone "
                                "when a later command fails."
                            ),
                            "items": {
                                "type": "string",
                                "description": (
                                    "One full command line, such as "
                                    "'actions\\add\\Open_URL\\"
                                    "url=https://example.com'."
                                ),
                            },
                        },
                    },
                    "required": ["commands"],
                },
            },
        },
    ]
    specs.extend(browser_tool_specs())
    if key == "agent":
        result = [
            spec for spec in specs
            if spec["function"]["name"] in _AGENT_MODE_TOOL_NAMES
        ]
    else:
        result = specs
    _TOOL_SPEC_CACHE[key] = result
    return result
