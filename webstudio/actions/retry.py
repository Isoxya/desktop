# -*- coding: utf-8 -*-
"""Retry policy shared by every action.

Retries are opt-in.  An action may retry only when the policy allows it, the
error matches the code filter, and the action is idempotent or the user turned
on ``retry_unsafe``.  This module stays headless so the interpreter, editor and
command engine can all use it.
"""

from dataclasses import dataclass

from webstudio.actions.runtime.execution.errors import matches_error_filter
from webstudio.actions.spec import RETRY_KEYS

# Names that only read state or wait for it.  Repeating them cannot create a
# second order, delete a file twice, or send a second message.
_IDEMPOTENT_PREFIXES = (
    "Get_", "Wait_", "Wait_for_", "Assert_", "List_", "Read_",
    "Evaluate_", "Math_", "RegEx_", "Folder_Count", "Date_Time",
)
_IDEMPOTENT_NAMES = {
    "Wait", "Assert_Value", "Evaluate_Expression", "Math_Operation",
    "RegEx_Match_Extract", "Get_Page_Title", "Get_Current_URL",
    "Get_Folder_Item_by_Index", "Folder_Count",
}
_SAFE_HTTP_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class RetryPolicy:
    """How one action retries after a failure."""

    attempts: int = 0
    delay: float = 1.0
    backoff: float = 2.0
    max_delay: float = 30.0
    codes: tuple = ()
    unsafe: bool = False

    def delay_for(self, attempt):
        """Seconds to wait before the retry after ``attempt`` failed."""
        try:
            value = self.delay * (self.backoff ** max(0, attempt - 1))
        except (OverflowError, ValueError):
            value = self.max_delay
        return max(0.0, min(value, self.max_delay))

    def wants_error(self, error):
        if not self.codes:
            return bool(getattr(error, "retryable", False))
        return matches_error_filter(error, ", ".join(self.codes))


def _whole_number(value, default):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(0, number)


def _number(value, default):
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(0.0, number)


def retry_policy(action):
    """Read an action's retry settings, with safe defaults for old projects."""
    if not isinstance(action, dict):
        return RetryPolicy()
    raw_codes = str(action.get("retry_on", "") or "")
    codes = tuple(
        piece.strip() for piece in raw_codes.split(",") if piece.strip())
    backoff = _number(action.get("retry_backoff", 2.0), 2.0)
    if backoff < 1.0:
        backoff = 1.0
    return RetryPolicy(
        attempts=_whole_number(action.get("retry_attempts", 0), 0),
        delay=_number(action.get("retry_delay", 1.0), 1.0),
        backoff=backoff,
        max_delay=_number(action.get("retry_max_delay", 30.0), 30.0),
        codes=codes,
        unsafe=bool(action.get("retry_unsafe", False)),
    )


def is_idempotent(action, spec=None):
    """Whether repeating this action is safe without an explicit opt-in."""
    if spec is not None and getattr(spec, "idempotent", False):
        return True
    name = str((action or {}).get("name") or "")
    if name == "API_Call":
        method = str((action or {}).get("method", "GET")).upper()
        return method in _SAFE_HTTP_METHODS
    if name in _IDEMPOTENT_NAMES:
        return True
    return name.startswith(_IDEMPOTENT_PREFIXES)


def should_retry(policy, error, action, spec, attempt):
    """Whether the action should run again after ``attempt`` failed.

    ``attempt`` is 1 for the first run, so a policy with two extra attempts
    allows attempts 1, 2 and 3.
    """
    if policy.attempts <= 0 or attempt >= 1 + policy.attempts:
        return False
    if not policy.unsafe and not is_idempotent(action, spec):
        return False
    return policy.wants_error(error)


def validate_retry(action):
    """Problems with an action's retry settings, as readable sentences."""
    problems = []
    raw = (action or {}).get("retry_attempts", 0)
    if raw not in (None, ""):
        try:
            attempts = int(str(raw).strip())
        except (TypeError, ValueError):
            problems.append('"Retry Attempts" must be a whole number.')
        else:
            if attempts < 0:
                problems.append('"Retry Attempts" cannot be negative.')
            elif attempts > 100:
                problems.append('"Retry Attempts" must be 100 or less.')
    for key, label in (
            ("retry_delay", "Retry Delay"),
            ("retry_backoff", "Retry Backoff"),
            ("retry_max_delay", "Retry Max Delay")):
        value = (action or {}).get(key, "")
        if value in (None, ""):
            continue
        try:
            number = float(str(value).strip())
        except (TypeError, ValueError):
            problems.append(f'"{label}" must be a number.')
            continue
        if number < 0:
            problems.append(f'"{label}" cannot be negative.')
    return problems


def retry_keys_present(action):
    """Whether an action explicitly carries any retry setting."""
    return any(key in (action or {}) for key in RETRY_KEYS)


__all__ = [
    "RetryPolicy", "is_idempotent", "retry_policy", "retry_keys_present",
    "should_retry", "validate_retry",
]
