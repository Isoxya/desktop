# -*- coding: utf-8 -*-
"""Running an action that an extension provides."""

from isoxya.projects.core.subflows import input_rows


def _text(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def make_run(record):
    """The function that runs one extension action for the interpreter.

    The action's settings are the subflow's inputs, so running it is calling
    the subflow with them; what it returns goes into ``save_to``.
    """
    rows = input_rows(record)

    def run(ctx):
        from isoxya.actions.subflows.call import run_subflow_record

        arguments = {}
        for row in rows:
            value = ctx.action.get(row["name"])
            if value is None:
                continue
            text = _text(value)
            # An empty number or switch keeps the subflow's own default.
            if text == "" and row["type"] != "text":
                continue
            arguments[row["name"]] = text
        return run_subflow_record(ctx, record, arguments)

    return run
