# -*- coding: utf-8 -*-
"""A recursive-descent parser for the small expression grammar."""

from webstudio.actions.runtime.expressions.errors import ExpressionSyntaxError
from webstudio.actions.runtime.expressions.lexer import tokenize
from webstudio.actions.runtime.expressions.nodes import (
    Binary, FunctionCall, Literal, Reference, Unary,
)

_COMPARISONS = {
    "==", "!=", ">", "<", ">=", "<=",
    "contains", "startswith", "endswith", "matches", "in",
}
_WORD_COMPARISONS = {
    "contains": "contains", "startswith": "startsWith",
    "endswith": "endsWith", "matches": "matches", "in": "in",
}
_RESERVED = {
    "true", "false", "null", "none", "and", "or", "not",
    *_COMPARISONS,
}


class Parser:
    def __init__(self, text):
        self.text = str(text or "")
        self.tokens = tokenize(self.text)
        self.index = 0

    def current(self):
        return self.tokens[self.index]

    def advance(self):
        token = self.current()
        if token.kind != "EOF":
            self.index += 1
        return token

    def at_op(self, *values):
        token = self.current()
        return token.kind == "OP" and token.value in values

    def at_name(self, *values):
        token = self.current()
        return (token.kind == "NAME"
                and str(token.value).lower() in values)

    def expect_op(self, value):
        token = self.current()
        if token.kind != "OP" or token.value != value:
            raise ExpressionSyntaxError(
                f"Expected {value!r}", token.position, self.text)
        return self.advance()

    def parse(self):
        expression = self.parse_or()
        token = self.current()
        if token.kind != "EOF":
            raise ExpressionSyntaxError(
                f"Unexpected {token.value!r}", token.position, self.text)
        return expression

    def parse_or(self):
        left = self.parse_and()
        while self.at_name("or") or self.at_op("||"):
            token = self.advance()
            right = self.parse_and()
            left = Binary("or", left, right, token.position)
        return left

    def parse_and(self):
        left = self.parse_not()
        while self.at_name("and") or self.at_op("&&"):
            token = self.advance()
            right = self.parse_not()
            left = Binary("and", left, right, token.position)
        return left

    def parse_not(self):
        if self.at_name("not") or self.at_op("!"):
            token = self.advance()
            return Unary("not", self.parse_not(), token.position)
        return self.parse_comparison()

    def parse_comparison(self):
        left = self.parse_additive()
        token = self.current()
        operator = None
        if token.kind == "OP" and token.value in _COMPARISONS:
            operator = token.value
        elif token.kind == "NAME":
            operator = _WORD_COMPARISONS.get(str(token.value).lower())
        if operator is None:
            return left
        self.advance()
        right = self.parse_additive()
        return Binary(operator, left, right, token.position)

    def parse_additive(self):
        left = self.parse_multiplicative()
        while self.at_op("+", "-"):
            token = self.advance()
            right = self.parse_multiplicative()
            left = Binary(token.value, left, right, token.position)
        return left

    def parse_multiplicative(self):
        left = self.parse_unary()
        while self.at_op("*", "/", "%"):
            token = self.advance()
            right = self.parse_unary()
            left = Binary(token.value, left, right, token.position)
        return left

    def parse_unary(self):
        if self.at_op("+", "-"):
            token = self.advance()
            return Unary(token.value, self.parse_unary(), token.position)
        return self.parse_primary()

    def parse_primary(self):
        token = self.current()
        if token.kind == "NUMBER":
            self.advance()
            return Literal(token.value, token.position)
        if token.kind == "STRING":
            self.advance()
            return Literal(token.value, token.position)
        if token.kind == "REFERENCE":
            self.advance()
            return Reference(token.value, token.position)
        if token.kind == "NAME":
            word = str(token.value)
            lowered = word.lower()
            if lowered in ("true", "false", "null", "none"):
                self.advance()
                value = {"true": True, "false": False,
                         "null": None, "none": None}[lowered]
                return Literal(value, token.position)
            if lowered in _RESERVED and not (
                    self.tokens[self.index + 1].kind == "OP"
                    and self.tokens[self.index + 1].value == "("):
                raise ExpressionSyntaxError(
                    f"Unexpected operator {word!r}", token.position, self.text)
            self.advance()
            if self.at_op("("):
                self.advance()
                arguments = []
                if not self.at_op(")"):
                    while True:
                        arguments.append(self.parse_or())
                        if not self.at_op(","):
                            break
                        self.advance()
                self.expect_op(")")
                return FunctionCall(word, tuple(arguments), token.position)
            # Bare words keep old conditions such as "@status == active".
            return Literal(word, token.position)
        if self.at_op("("):
            self.advance()
            expression = self.parse_or()
            self.expect_op(")")
            return expression
        if token.kind == "EOF":
            raise ExpressionSyntaxError(
                "The expression is incomplete", token.position, self.text)
        raise ExpressionSyntaxError(
            f"Unexpected {token.value!r}", token.position, self.text)


def parse_expression(text):
    """Parse expression text into an AST."""
    return Parser(text).parse()
