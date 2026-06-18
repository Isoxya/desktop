# -*- coding: utf-8 -*-
"""Field lists and JSON extraction for the structured-extraction action."""

import json
import re


def parse_field_lines(text):
    """Parse the field list the user wrote.

    One field per line.  A line is either ``name`` or ``name: what to look
    for``; the name becomes the key of the answer and the description tells
    the model what to collect.  Blank lines and lines starting with ``#``
    are ignored, and a name that appears twice is only kept once.
    """
    fields = []
    seen = set()
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, hint = line.partition(":")
        name = name.strip()
        hint = hint.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        fields.append({"name": name, "hint": hint})
    return fields

def format_field_lines(fields):
    """The field list as the text the user writes it."""
    lines = []
    for field in fields or []:
        if isinstance(field, dict):
            name = str(field.get("name") or "").strip()
            hint = str(field.get("hint") or "").strip()
        else:
            name, hint = str(field or "").strip(), ""
        if not name:
            continue
        lines.append(f"{name}: {hint}" if hint else name)
    return "\n".join(lines)

def build_field_prompt(fields, content, instructions=""):
    """The prompt that asks a model for the given fields."""
    listing = format_field_lines(fields)
    parts = [
        "Extract the fields listed below from the content at the end of this message.",
        "",
        listing,
        "",
        "Rules:",
        "- Answer with a single JSON object and nothing else.",
        "- Use exactly the field names listed above as the keys.",
        "- Use null for a field that is not present in the content.",
        "- Keep the values as they appear in the content; do not invent anything.",
    ]
    if instructions:
        parts += ["", str(instructions).strip()]
    parts += ["", "--- Content ---", str(content or "")]
    return "\n".join(parts)

def parse_json_object(text):
    """Pull a JSON object out of a model answer.

    Models like to wrap the answer in a code fence or to add a sentence
    before the object, so the answer is cleaned up before it is parsed.
    Returns ``None`` when the answer holds no object at all.
    """
    raw = str(text or "").strip()
    if not raw:
        return None

    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_+-]*\s*", "", raw)
        raw = re.sub(r"\s*```\s*$", "", raw).strip()

    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        return parsed

    # The object may be preceded by a sentence or followed by a remark, so
    # every balanced {...} block is tried.
    start = raw.find("{")
    while start != -1:
        block = _balanced_object(raw, start)
        if block:
            try:
                parsed = json.loads(block)
            except (json.JSONDecodeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                return parsed
        start = raw.find("{", start + 1)
    return None

def _balanced_object(text, start):
    """The ``{...}`` block that starts at ``start``, or an empty string."""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
            if depth < 0:
                return ""
    return ""
