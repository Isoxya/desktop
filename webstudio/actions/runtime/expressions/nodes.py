# -*- coding: utf-8 -*-
"""The small AST the expression parser produces."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Literal:
    value: object
    position: int = 0


@dataclass(frozen=True)
class Reference:
    text: str
    position: int = 0


@dataclass(frozen=True)
class Unary:
    operator: str
    operand: object
    position: int = 0


@dataclass(frozen=True)
class Binary:
    operator: str
    left: object
    right: object
    position: int = 0


@dataclass(frozen=True)
class FunctionCall:
    name: str
    arguments: tuple
    position: int = 0
