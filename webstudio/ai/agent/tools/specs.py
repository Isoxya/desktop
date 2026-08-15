# -*- coding: utf-8 -*-
"""The JSON tool definitions sent to the model."""

from webstudio.ai.agent.tools.common import (
    _AGENT_MODE_TOOL_NAMES, _BROWSER_ACTIONS, _BROWSER_TOOL_NAMES,
    _THOUGHT_LIMIT,
)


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
                "name": "list_subflows",
                "description": (
                    "List every installed library subflow with its "
                    "description, protection state, and documented inputs. "
                    "Use this to choose a subflow to call or edit."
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
                "name": "browser_tabs",
                "description": (
                    "List the open tabs in the built-in browser: each tab's "
                    "id, index, title, URL, profile, and whether it is "
                    "selected, plus the tab id you are anchored to. The "
                    "selected tab is the only tab the browser tools read or "
                    "act on. Call this before switching or closing a tab."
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
                "name": "browser_dom",
                "description": (
                    "Read the accessibility-flavoured DOM of the visible "
                    "browser tab. Without a selector it returns a compact "
                    "tree with tag, role, accessible name, a unique CSS "
                    "selector, visibility and state. With a selector it "
                    "returns match_count, visible_count and up to ten "
                    "matches with visibility, so it doubles as a selector "
                    "tester. A browser_action selector must match exactly one "
                    "element. A very large tree or match list is returned in "
                    "part, with truncated and returned counts set; use a "
                    "more specific selector or fewer nodes for the rest."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "selector": {
                            "type": "string",
                            "description": (
                                "Optional CSS or XPath selector to inspect. "
                                "Omit it to read the page tree."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": ["css", "xpath"],
                            "description": (
                                "How to read selector. Defaults to css."
                            ),
                        },
                        "max_nodes": {
                            "type": "integer",
                            "description": (
                                "Maximum nodes in the tree. Defaults to 250; "
                                "at most 800."
                            ),
                        },
                        "max_depth": {
                            "type": "integer",
                            "description": (
                                "Maximum tree depth. Defaults to 10; at most "
                                "30."
                            ),
                        },
                        "visible_only": {
                            "type": "boolean",
                            "description": (
                                "When true, hidden elements are omitted from "
                                "the tree. Defaults to false, which marks "
                                "them instead."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_visible",
                "description": (
                    "Read the visible text of the page in the visible browser "
                    "tab. Use this to understand the page without a "
                    "screenshot."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "description": (
                                "Maximum characters to return. Defaults to "
                                "10000."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_url",
                "description": (
                    "Read the URL, title, loading state and ready state of "
                    "the visible browser tab."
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
                "name": "browser_action",
                "description": (
                    "Act on the page in the visible browser tab. Every call "
                    "is shown for approval unless the user already chose "
                    "Always allow. click, type and select need a selector "
                    "that matches exactly one visible element; use "
                    "browser_dom to test it first. open_url navigates the "
                    "visible tab."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["click", "type", "select",
                                     "press_key", "scroll", "open_url"],
                            "description": "The action to perform.",
                        },
                        "selector": {
                            "type": "string",
                            "description": (
                                "CSS or XPath selector for click, type, "
                                "select; optional for press_key and scroll."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": ["css", "xpath"],
                            "description": "Defaults to css.",
                        },
                        "text": {
                            "type": "string",
                            "description": (
                                "Text to insert for op=type."
                            ),
                        },
                        "value": {
                            "type": "string",
                            "description": (
                                "Option value or visible label for "
                                "op=select."
                            ),
                        },
                        "key": {
                            "type": "string",
                            "description": (
                                "Key name for op=press_key, for example "
                                "Enter, Tab, Escape, ArrowDown, or a single "
                                "character."
                            ),
                        },
                        "amount": {
                            "type": "integer",
                            "description": (
                                "Pixels to scroll for op=scroll. Positive is "
                                "down. Defaults to 600."
                            ),
                        },
                        "clear": {
                            "type": "boolean",
                            "description": (
                                "For op=type: clear the field first. Defaults "
                                "to false."
                            ),
                        },
                        "url": {
                            "type": "string",
                            "description": (
                                "The http or https URL for op=open_url."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_tab_action",
                "description": (
                    "Manage the built-in browser's tabs. switch selects an "
                    "open tab by id and needs no approval; open creates a "
                    "tab in the visible tab's profile, selects it, and needs "
                    "no approval; close closes only the visible tab and "
                    "needs approval. The AI always works on the tab that is "
                    "selected in the browser."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["switch", "open", "close"],
                            "description": "The tab operation.",
                        },
                        "tab": {
                            "type": "string",
                            "description": (
                                "Tab id from browser_tabs, for op=switch."
                            ),
                        },
                        "url": {
                            "type": "string",
                            "description": (
                                "Optional http or https URL for op=open."
                            ),
                        },
                    },
                    "required": ["op"],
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
    if key == "agent":
        result = [
            spec for spec in specs
            if spec["function"]["name"] in _AGENT_MODE_TOOL_NAMES
        ]
    else:
        result = specs
    _TOOL_SPEC_CACHE[key] = result
    return result
