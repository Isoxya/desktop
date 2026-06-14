# -*- coding: utf-8 -*-
"""The RegEx action: search, extract, replace and split with a regex."""

import re

from webstudio.actions.registry import action
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)

REGEX_OPERATIONS = (
    "Match first",
    "Match all",
    "Extract group",
    "Extract all groups",
    "Replace",
    "Split",
    "Test",
    "Count",
    "Escape",
)

GROUP_OPERATIONS = ("Extract group", "Extract all groups")

SPEC = ActionSpec(
    "RegEx", "Variables & Data",
    "Search, extract, replace, split, test, or count with a Python regular "
    "expression. Each operation chooses the shape it saves: text, a list, a "
    "number, or true/false.",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=REGEX_OPERATIONS, default="Extract group",
              help="What to do with the pattern. Match first and Extract "
                   "group save text; Match all and Extract all groups save "
                   "a list; Split saves a list; Test saves true/false; "
                   "Count saves a number; Replace saves text; Escape turns "
                   "Input Text into a literal regex pattern."),
        Param("pattern", "Regular Expression Pattern", ParamType.TEXT,
              placeholder=r"Order #(\d+)",
              help="Python regular expression, for example Order #(\\d+) "
                   "to capture the digits. Use parentheses for capture "
                   "groups, and the whole setting may be an @variable "
                   "holding the pattern. Ignored by Escape."),
        Param("text", "Input Text", ParamType.TEXT,
              placeholder="The text to search, or @variable",
              help="Text to search, replace, split, or escape, or an "
                   "@variable that holds it. Numbers and other values are "
                   "converted to text before matching."),
        Param("group", "Capture Group Index", ParamType.INTEGER,
              required=False, default="0", placeholder="0",
              help="Zero-based capture group number to save: 0 is the whole "
                   "match, 1 is the first parenthesized group. If the "
                   "pattern has fewer groups than this number, the whole "
                   "match is saved instead. Used by the Extract operations.",
              visible_when=(("operation", GROUP_OPERATIONS),)),
        Param("replacement", "Replace With", ParamType.TEXT,
              required=False, default="",
              placeholder=r"\1",
              help="Replacement text for Replace. It may use backreferences "
                   "such as \\1, and an @variable is read before replacing.",
              visible_when=(("operation", ("Replace",)),)),
        Param("count", "Max Replacements or Splits", ParamType.INTEGER,
              required=False, default=0, placeholder="0",
              help="For Replace, the maximum number of replacements; 0 "
                   "replaces every match. For Split, the maximum number of "
                   "splits; 0 splits at every match.",
              visible_when=(("operation", ("Replace", "Split")),)),
        Param("ignore_case", "Ignore Case", ParamType.BOOLEAN,
              required=False, default=False, advanced=True,
              help="Match letters without regard to uppercase or lowercase."),
        Param("multiline", "Multiline (^ and $ per line)", ParamType.BOOLEAN,
              required=False, default=False, advanced=True,
              help="Let ^ and $ match at the start and end of every line."),
        Param("dotall", "Dot Matches Newline", ParamType.BOOLEAN,
              required=False, default=False, advanced=True,
              help="Let . match newline characters as well as other text."),
        Param("verbose", "Verbose Pattern", ParamType.BOOLEAN,
              required=False, default=False, advanced=True,
              help="Ignore whitespace and # comments in the pattern, so a "
                   "long expression can be written over several lines."),
        save_to("Save result into variable name", default="regex_result"),
    ),
    catalog_summary="Search, extract, replace, split, or count with RegEx",
    notes="The operation chooses the saved value: Match first, Extract "
          "group, Replace, and Escape save text; Match all, Extract all "
          "groups, and Split save a list; Test saves true/false; Count saves "
          "a number. When an Extract group number is larger than the "
          "pattern's group count, the whole match is saved instead. An "
          "invalid pattern fails the action. The flags apply to every "
          "operation except Escape.",
)


def _flags(action):
    flags = 0
    if action.get("ignore_case"):
        flags |= re.IGNORECASE
    if action.get("multiline"):
        flags |= re.MULTILINE
    if action.get("dotall"):
        flags |= re.DOTALL
    if action.get("verbose"):
        flags |= re.VERBOSE
    return flags


def _group_index(ctx):
    return ctx.to_int(ctx.res(ctx.action.get("group") or "0"))


def _first_group(match, index):
    if match and index <= len(match.groups()):
        return match.group(index) or ""
    return match.group(0) if match else ""


def _all_groups(matches, index):
    result = []
    for match in matches:
        if index <= len(match.groups()):
            result.append(match.group(index) or "")
        else:
            result.append(match.group(0))
    return result


def run(ctx):
    action = ctx.action
    operation = str(action.get("operation") or "Extract group")
    text = str(ctx.res(action.get("text", "")))
    pattern = str(ctx.res(action.get("pattern", "")))
    flags = _flags(action)
    if operation == "Escape":
        output = re.escape(text)
    elif operation not in REGEX_OPERATIONS:
        raise ValueError(f"Unknown RegEx operation '{operation}'.")
    elif operation == "Match first":
        match = re.search(pattern, text, flags)
        output = match.group(0) if match else ""
    elif operation == "Match all":
        output = [match.group(0)
                  for match in re.finditer(pattern, text, flags)]
    elif operation == "Extract group":
        match = re.search(pattern, text, flags)
        output = _first_group(match, _group_index(ctx))
    elif operation == "Extract all groups":
        matches = list(re.finditer(pattern, text, flags))
        output = _all_groups(matches, _group_index(ctx))
    elif operation == "Replace":
        count = ctx.to_int(ctx.res(action.get("count") or "0"))
        replacement = str(ctx.res(action.get("replacement", "")))
        output = re.sub(pattern, replacement, text, count=count, flags=flags)
    elif operation == "Split":
        count = ctx.to_int(ctx.res(action.get("count") or "0"))
        output = re.split(pattern, text, maxsplit=count, flags=flags)
    elif operation == "Test":
        output = re.search(pattern, text, flags) is not None
    else:  # Count
        output = len(re.findall(pattern, text, flags))

    destination = ctx.dest("save_to", "regex_result")
    ctx.runtime_vars[destination] = output
    ctx.notify()


ACTION = action(SPEC, run=run)
