# -*- coding: utf-8 -*-
"""Typed errors for the expression language."""


class ExpressionError(ValueError):
    """A problem with an expression, optionally tied to one character."""

    def __init__(self, message, position=None, text=None):
        self.message = str(message)
        self.position = position
        self.text = text
        super().__init__(self._format())

    def _format(self):
        if self.position is None:
            return self.message
        where = f" at character {self.position + 1}"
        if not self.text:
            return self.message + where
        start = max(0, self.position - 24)
        end = min(len(self.text), self.position + 25)
        snippet = self.text[start:end].replace("\n", " ")
        caret = " " * (self.position - start) + "^"
        return f"{self.message}{where}\n  {snippet}\n  {caret}"


class ExpressionSyntaxError(ExpressionError):
    """The text does not follow the expression grammar."""


class ExpressionEvaluationError(ExpressionError):
    """The expression parsed, but could not be evaluated."""
