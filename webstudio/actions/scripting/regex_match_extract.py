# -*- coding: utf-8 -*-
"""The RegEx_Match_Extract action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "RegEx_Match_Extract", "Variables & Data",
        "Search the input text with a Python regular expression and save the "
        "first match or a capture group as a string. Saves an empty string "
        "when there is no match; it does not return all matches or a list.",
        (
            Param("pattern", "Regular Expression Pattern", ParamType.TEXT,
                  placeholder=r"Order #(\d+)",
                  help="Python regular expression, for example Order #(\\d+) "
                       "to capture the digits. re.search finds the first "
                       "match only; use parentheses for capture groups, and "
                       "the whole setting may be an @variable holding the "
                       "pattern."),
            Param("text", "Input Text", ParamType.TEXT,
                  placeholder="The text to search, or @variable",
                  help="Text to search, or an @variable that holds it. "
                       "Numbers and other values are converted to text "
                       "before matching."),
            Param("group", "Capture Group Index", ParamType.INTEGER,
                  required=False, default="0", placeholder="0",
                  help="Zero-based capture group number to save: 0 is the "
                       "whole match, 1 is the first parenthesized group. If "
                       "the pattern has fewer groups than this number, the "
                       "whole match is saved instead. Empty falls back to 1 "
                       "at runtime."),
            save_to("Save match into variable name", accepts=(str,),
                     default="regex_match"),
        ),
        catalog_summary="Extract the first regex match or capture group",
        notes="Writes to 'regex_match' by default. Uses re.search, so only "
              "the first match is considered, and no flags such as "
              "case-insensitive matching are available. If the requested "
              "group number is larger than the pattern's group count, the "
              "whole match is saved instead. An invalid pattern fails the "
              "action. This action returns only one match; use Run_Python_Code "
              "with re.findall when every match is needed.",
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

ACTION = action(SPEC, run=run)
