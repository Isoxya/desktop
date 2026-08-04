# -*- coding: utf-8 -*-
"""The commands that move the editor between a project and its subflows."""

COMMANDS = [
    {
        "id": "subflows/switch_to",
        "name": "Open a subflow",
        "syntax": "subflows\\switch_to\\<subflow>",
        "summary": (
            "Open an unprotected library subflow in the editor so its actions "
            "and variables can be edited. Use switch_back to return to the "
            "project you came from."),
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
        "summary": (
            "Leave the open subflow and return to the project it was opened "
            "from."),
        "params": {"kind": "subflow", "steps": []},
    },
]
