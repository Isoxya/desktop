# -*- coding: utf-8 -*-
"""The commands that make, open, change and remove a project's subflows."""

COMMANDS = [
    {
        "id": "subflows/switch_to",
        "name": "Open a subflow",
        "syntax": "subflows\\switch_to\\<subflow>",
        "summary": (
            "Open one of this project's subflows in the editor so its "
            "actions and variables can be edited. Use switch_back to return "
            "to the project."),
        "params": {
            "kind": "subflow",
            "steps": [{
                "key": "subflow",
                "label": "Subflow",
                "required": True,
                "source": "subflow_ref",
            }],
        },
    },
    {
        "id": "subflows/switch_back",
        "name": "Return to project",
        "syntax": "subflows\\switch_back",
        "summary": "Leave the open subflow and return to the project.",
        "params": {"kind": "subflow", "steps": []},
    },
    {
        "id": "subflows/new",
        "name": "Make a subflow",
        "syntax": "subflows\\new\\<name>",
        "summary": (
            "Add an empty subflow to this project. Open it with switch_to to "
            "add its actions, then call it with a Call_Subflow action."),
        "params": {
            "kind": "subflow",
            "steps": [{
                "key": "name",
                "label": "Name of the new subflow",
                "required": True,
                "source": "value",
            }],
        },
    },
    {
        "id": "subflows/extract",
        "name": "Move actions into a subflow",
        "syntax": "subflows\\extract\\<name>\\<first id>[\\<last id>]",
        "summary": (
            "Move an action, or the actions from the first id to the last "
            "id in the same list, into a new subflow of this project and put "
            "a call to it in their place. What they read from before them is "
            "passed in and what they set that is used afterwards is handed "
            "back, so the workflow does the same as before."),
        "params": {
            "kind": "subflow",
            "steps": [
                {"key": "name", "label": "Name of the new subflow",
                 "required": True, "source": "value"},
                {"key": "first", "label": "First action id",
                 "required": True, "source": "action_ref"},
                {"key": "last", "label": "Last action id (optional)",
                 "required": False, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "subflows/rename",
        "name": "Rename a subflow",
        "syntax": "subflows\\rename\\<subflow>\\<new name>",
        "summary": (
            "Give one of this project's subflows another name. Every "
            "Call_Subflow action that names it is updated."),
        "params": {
            "kind": "subflow",
            "steps": [
                {"key": "subflow", "label": "Subflow", "required": True,
                 "source": "subflow_ref", "local_only": True},
                {"key": "name", "label": "New name", "required": True,
                 "source": "value"},
            ],
        },
    },
    {
        "id": "subflows/delete",
        "name": "Delete a subflow",
        "syntax": "subflows\\delete\\<subflow>",
        "summary": (
            "Remove one of this project's subflows. A subflow that an "
            "action still calls cannot be deleted."),
        "params": {
            "kind": "subflow",
            "steps": [{
                "key": "subflow", "label": "Subflow", "required": True,
                "source": "subflow_ref", "local_only": True,
            }],
        },
    },
]
