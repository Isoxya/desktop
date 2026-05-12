# -*- coding: utf-8 -*-
"""The RegEx_Match_Extract action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "RegEx_Match_Extract", "Scripting & Automation",
        "Test string against regular expression pattern and extract matches",
        (
            Param("pattern", "Regular Expression Pattern", ParamType.TEXT),
            Param("text", "Input Text", ParamType.TEXT,
                  placeholder="The text to search, or @variable"),
            Param("group", "Capture Group Index", ParamType.INTEGER,
                  required=False, default="0",
                  help="0 is the whole match; 1 is the first group."),
            save_to("Save match into variable name", accepts=(str,),
                     default="regex_match"),
        ),
    )

import re

def run(ctx):
    action = ctx.action
    pattern = str(ctx.res(action.get("pattern", "")))
    text = str(ctx.res(action.get("text", "")))
    destination = ctx.dest("save_to", "regex_match")
    group_index = ctx.to_int(ctx.res(action.get("group") or "1"))
    match = re.search(pattern, text)
    if match and group_index <= len(match.groups()):
        output = match.group(group_index) or ""
    else:
        output = match.group(0) if match else ""
    ctx.runtime_vars[destination] = output
    ctx.notify()
    ctx.log(f"[VERBOSE] RegEx extracted -> @{destination} = {output!r}")

ACTION = action(SPEC, run=run)
