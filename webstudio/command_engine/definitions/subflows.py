# -*- coding: utf-8 -*-
"""The ``subflows`` commands of the palette."""

COMMANDS = [
    {
        "id": "subflows/add",
        "name": "Add a subflow project",
        "syntax": "subflows\\add\\name=<name>",
        "summary": "Create an empty project file in the subflow library.",
        "params": {
            "kind": "subflow_create",
            "check": "subflow.add",
            "steps": [
                {
                    "key": "name",
                    "label": "Subflow name",
                    "required": True,
                    "source": "name",
                },
            ],
        },
    },
    {
        "id": "subflows/rename",
        "name": "Rename a subflow",
        "syntax": "subflows\\rename\\<id or name>\\name=<new name>",
        "summary": "Rename a subflow project file in the library.",
        "params": {
            "kind": "subflow_ref",
            "check": "subflow.rename",
            "steps": [
                {
                    "key": "subflow",
                    "label": "Subflow id or name",
                    "required": True,
                    "source": "subflow_ref",
                },
                {
                    "key": "name",
                    "label": "New name",
                    "required": True,
                    "insert": "name=",
                },
            ],
        },
    },
    {
        "id": "subflows/delete",
        "name": "Delete a subflow",
        "syntax": "subflows\\delete\\<id or name>",
        "summary": "Remove a project file from the subflow library.",
        "params": {
            "kind": "subflow_ref",
            "check": "subflow.delete",
            "steps": [
                {
                    "key": "subflow",
                    "label": "Subflow id or name",
                    "required": True,
                    "source": "subflow_ref",
                },
            ],
        },
    },
    {
        "id": "subflows/extract",
        "name": "Extract an action into a subflow",
        "syntax": "subflows\\extract\\<action id>\\name=<name>\\save_to=<variable>",
        "summary": "Move an action into a new subflow project and call it in its place.",
        "params": {
            "kind": "action_ref",
            "check": "subflow.extract",
            "steps": [
                {
                    "key": "action",
                    "label": "Action id",
                    "required": True,
                    "source": "action_ref",
                },
                {
                    "key": "name",
                    "label": "New subflow name",
                    "insert": "name=",
                },
                {
                    "key": "save_to",
                    "label": "Store the returned dictionary in",
                    "insert": "save_to=",
                },
            ],
        },
    },
    {
        "id": "subflows/import",
        "name": "Import a subflow",
        "syntax": "subflows\\import\\path=<file>",
        "summary": "Add any .webstudio project file to the subflow library.",
        "params": {
            "kind": "subflow_import",
            "check": "subflow.import",
            "steps": [
                {
                    "key": "path",
                    "label": "Project file",
                    "required": True,
                    "insert": "path=",
                },
            ],
        },
    },
    {
        "id": "subflows/export",
        "name": "Export a subflow",
        "syntax": "subflows\\export\\<id or name>\\path=<file>",
        "summary": "Copy a subflow project file out of the library.",
        "params": {
            "kind": "subflow_ref",
            "check": "subflow.export",
            "steps": [
                {
                    "key": "subflow",
                    "label": "Subflow id or name",
                    "required": True,
                    "source": "subflow_ref",
                },
                {
                    "key": "path",
                    "label": "Destination file",
                    "required": True,
                    "insert": "path=",
                },
            ],
        },
    },
]
