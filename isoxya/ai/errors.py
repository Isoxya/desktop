# -*- coding: utf-8 -*-
"""Typed tool outcomes shared by the agent loop, tools and tests.

Tools have historically returned either a plain string or a small dict with
``ok`` and ``content``.  ``ToolResult`` is the typed shape control flow should
use.  ``coerce_tool_result`` is the temporary boundary adapter for the tools
that still return a legacy dict or string; it is not a data-compatibility
promise for saved files.

The adapter is also the only place where legacy free text is mapped to an
error code.  Nothing in the loop should branch on error wording.
"""

from dataclasses import dataclass, field
from enum import Enum


class ToolErrorCode(str, Enum):
    """Why a tool call succeeded or failed."""

    OK = "ok"
    WRONG_TOOL = "wrong_tool"
    INVALID_ARGUMENTS = "invalid_arguments"
    INVALID_PARAMETER = "invalid_parameter"
    STALE_STATE = "stale_state"
    MISSING_STATE = "missing_state"
    VALIDATION = "validation"
    NOT_FOUND = "not_found"
    DENIED = "denied"
    CANCELLED = "cancelled"
    RATE_LIMITED = "rate_limited"
    TRANSIENT = "transient"
    INTERNAL = "internal"


# The old trace taxonomy remains readable, but it is now derived from the
# typed code instead of being the source of truth.
CATEGORY_BY_CODE = {
    ToolErrorCode.OK: "ok",
    ToolErrorCode.WRONG_TOOL: "wrong_action_or_tool",
    ToolErrorCode.INVALID_ARGUMENTS: "invalid_call",
    ToolErrorCode.INVALID_PARAMETER: "invalid_parameter",
    ToolErrorCode.STALE_STATE: "stale_project_state",
    ToolErrorCode.MISSING_STATE: "hallucinated_state",
    ToolErrorCode.VALIDATION: "validation_recovery",
    ToolErrorCode.NOT_FOUND: "tool_error",
    ToolErrorCode.DENIED: "denied",
    ToolErrorCode.CANCELLED: "cancelled",
    ToolErrorCode.RATE_LIMITED: "tool_error",
    ToolErrorCode.TRANSIENT: "tool_error",
    ToolErrorCode.INTERNAL: "tool_error",
}

_RESULT_FIELDS = (
    "ok", "content", "code", "retryable", "hint", "details", "redacted",
)


@dataclass(frozen=True)
class ToolResult:
    """One typed tool outcome.

    ``hint`` is a single concrete next call, never a wall of prose.  Extra
    keys from a legacy dict are kept in ``details`` so existing callers that
    read fields such as ``await_run`` during the migration still work.
    """

    ok: bool
    content: str
    code: ToolErrorCode = ToolErrorCode.OK
    retryable: bool = False
    hint: str = ""
    details: dict = field(default_factory=dict)
    redacted: bool = False

    @classmethod
    def success(cls, content="", **details):
        return cls(ok=True, content=str(content or ""), details=dict(details))

    @classmethod
    def failure(cls, content, code=ToolErrorCode.INTERNAL,
                retryable=False, hint="", **details):
        return cls(
            ok=False, content=str(content or ""), code=code,
            retryable=bool(retryable), hint=str(hint or ""),
            details=dict(details),
        )

    def field(self, key, default=None):
        """Read a typed field or a legacy extra key."""
        if key not in _RESULT_FIELDS:
            return self.details.get(key, default)
        value = getattr(self, key)
        if key == "code":
            return value.value
        return default if value is None else value

    def get(self, key, default=None):
        return self.field(key, default)

    def __getitem__(self, key):
        if key not in _RESULT_FIELDS and key not in self.details:
            raise KeyError(key)
        return self.field(key)

    def __contains__(self, key):
        return key in _RESULT_FIELDS or key in self.details

    def keys(self):
        return tuple(_RESULT_FIELDS) + tuple(self.details)

    def items(self):
        return tuple((key, self.field(key)) for key in self.keys())

    def as_dict(self):
        """The legacy dict shape for existing callers and serializers."""
        data = {
            "ok": self.ok,
            "content": self.content,
            "code": self.code.value,
            "retryable": self.retryable,
            "hint": self.hint,
            "redacted": self.redacted,
        }
        data.update(self.details)
        return data


def tool_error_code(value, default=ToolErrorCode.INTERNAL):
    """Coerce a code-like value to :class:`ToolErrorCode`."""
    if isinstance(value, ToolErrorCode):
        return value
    if value is None:
        return default
    try:
        return ToolErrorCode(str(value).strip().lower())
    except ValueError:
        return default


def infer_error_code(text, default=ToolErrorCode.INTERNAL):
    """Map a legacy failure message to a typed code.

    This is an adapter, not control flow.  Unknown failures stay
    ``INTERNAL`` so nothing is silently reported as success.
    """
    lowered = str(text or "").strip().lower()
    if not lowered:
        return default
    if "denied" in lowered or "user aborted" in lowered:
        return ToolErrorCode.DENIED
    if "cancelled" in lowered or "canceled" in lowered:
        return ToolErrorCode.CANCELLED
    if "rate limit" in lowered or "too many requests" in lowered:
        return ToolErrorCode.RATE_LIMITED
    if ("timed out" in lowered or "timeout" in lowered
            or "temporarily unavailable" in lowered
            or "connection" in lowered):
        return ToolErrorCode.TRANSIENT
    if ("there is no tool called" in lowered
            or "not a command the agent may run" in lowered
            or "there is no action called" in lowered
            or "there is no action with the id" in lowered):
        return ToolErrorCode.WRONG_TOOL
    if ("incomplete or cannot be used" in lowered
            or "command could not be prepared" in lowered
            or "could not be prepared" in lowered
            or "must be" in lowered
            or "is required" in lowered
            or "needs a" in lowered
            or "must contain" in lowered
            or "invalid" in lowered):
        return ToolErrorCode.INVALID_ARGUMENTS
    if "not found" in lowered or "no match" in lowered:
        return ToolErrorCode.NOT_FOUND
    if "stale" in lowered:
        return ToolErrorCode.STALE_STATE
    return default


def coerce_tool_result(result):
    """Return a :class:`ToolResult` for a typed, dict or string result."""
    if isinstance(result, ToolResult):
        return result
    if result is None:
        return ToolResult.success("")
    if isinstance(result, str):
        return ToolResult.success(result)
    if isinstance(result, dict):
        ok = result.get("ok")
        ok = True if ok is None else bool(ok)
        content = str(result.get("content") or "")
        raw_code = result.get("code")
        if raw_code is not None:
            code = tool_error_code(raw_code)
        elif ok:
            code = ToolErrorCode.OK
        else:
            code = infer_error_code(content)
        details = {
            key: value for key, value in result.items()
            if key not in _RESULT_FIELDS
        }
        return ToolResult(
            ok=ok,
            content=content,
            code=code,
            retryable=bool(result.get("retryable")),
            hint=str(result.get("hint") or ""),
            details=details,
            redacted=bool(result.get("redacted")),
        )
    return ToolResult.success(str(result))


def result_category(result):
    """The historical trace category for a result."""
    return CATEGORY_BY_CODE.get(coerce_tool_result(result).code, "tool_error")
