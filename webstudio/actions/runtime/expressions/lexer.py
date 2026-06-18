# -*- coding: utf-8 -*-
"""Turn expression text into tokens without using eval()."""

import ast
import re
from dataclasses import dataclass

from webstudio.actions.runtime.expressions.errors import ExpressionSyntaxError
from webstudio.variables.references import reference_span

_NUMBER_RE = re.compile(
    r"(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?")
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO_CHAR = ("==", "!=", ">=", "<=", "&&", "||")
_ONE_CHAR = "><+-*/%!(),"


@dataclass(frozen=True)
class Token:
    kind: str
    value: object
    position: int


def _string_token(text, start):
    quote = text[start]
    index = start + 1
    escaped = False
    while index < len(text):
        character = text[index]
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == quote:
            raw = text[start:index + 1]
            try:
                value = ast.literal_eval(raw)
            except (SyntaxError, ValueError, TypeError) as exc:
                raise ExpressionSyntaxError(
                    "Invalid string literal", start, text) from exc
            return Token("STRING", value, start), index + 1
        index += 1
    raise ExpressionSyntaxError("Unterminated string", start, text)


def tokenize(text):
    """Return the tokens of an expression, ending with an EOF token."""
    text = str(text or "")
    tokens = []
    index = 0
    while index < len(text):
        character = text[index]
        if character.isspace():
            index += 1
            continue

        if character == "@":
            end = reference_span(text, index)
            if end <= index + 1:
                raise ExpressionSyntaxError(
                    "A variable reference needs a name after @", index, text)
            tokens.append(Token("REFERENCE", text[index:end], index))
            index = end
            continue

        if character in ("'", '"'):
            token, index = _string_token(text, index)
            tokens.append(token)
            continue

        number = _NUMBER_RE.match(text, index)
        if number:
            raw = number.group(0)
            value = float(raw) if any(
                marker in raw for marker in (".", "e", "E")) else int(raw)
            tokens.append(Token("NUMBER", value, index))
            index = number.end()
            continue

        name = _NAME_RE.match(text, index)
        if name:
            tokens.append(Token("NAME", name.group(0), index))
            index = name.end()
            continue

        pair = text[index:index + 2]
        if pair in _TWO_CHAR:
            tokens.append(Token("OP", pair, index))
            index += 2
            continue

        if character in _ONE_CHAR:
            tokens.append(Token("OP", character, index))
            index += 1
            continue

        raise ExpressionSyntaxError(
            f"Unexpected character {character!r}", index, text)

    tokens.append(Token("EOF", None, len(text)))
    return tokens
