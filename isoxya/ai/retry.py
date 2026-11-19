# -*- coding: utf-8 -*-
"""Retry policy for model requests that fail before they can answer.

The settings mirror the optional Retry section every action has: a number of
extra attempts, a first delay, a backoff multiplier, a maximum delay and an
optional error filter.  Keeping the policy headless lets the settings page and
the worker share exactly the same interpretation of the stored values.
"""

from dataclasses import dataclass
import fnmatch

MAX_AUTO_RETRIES = 3
BASE_RETRY_DELAY = 1.5
DEFAULT_RETRY_BACKOFF = 2.0
MAX_RETRY_DELAY = 8.0
MAX_RETRY_ATTEMPTS = 100

_RETRYABLE_TOKENS = (
    "timed out", "timeout", "connection", "could not reach",
    "temporarily unavailable", "http 5", "remote end closed", "429",
    "rate limit", "too many requests", "overloaded", "service unavailable",
    "bad gateway", "gateway timeout",
)


@dataclass(frozen=True)
class RetryConfig:
    """How model requests retry after a failure."""

    attempts: int = MAX_AUTO_RETRIES
    delay: float = BASE_RETRY_DELAY
    backoff: float = DEFAULT_RETRY_BACKOFF
    max_delay: float = MAX_RETRY_DELAY
    codes: tuple = ()

    def delay_for(self, attempt):
        """Seconds to wait before retry number ``attempt`` (1-based)."""
        try:
            value = self.delay * (
                self.backoff ** max(0, int(attempt) - 1))
        except (OverflowError, TypeError, ValueError):
            value = self.max_delay
        return max(0.0, min(value, self.max_delay))


def _whole_number(value, default):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(0, min(MAX_RETRY_ATTEMPTS, number))


def _number(value, default):
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(0.0, number)


def retry_config(config=None):
    """Read retry settings from an AI config with safe defaults."""
    data = config if isinstance(config, dict) else {}
    backoff = _number(
        data.get("retry_backoff", DEFAULT_RETRY_BACKOFF),
        DEFAULT_RETRY_BACKOFF)
    if backoff < 1.0:
        backoff = 1.0
    raw_codes = str(data.get("retry_on", "") or "")
    codes = tuple(
        piece.strip() for piece in raw_codes.split(",") if piece.strip())
    return RetryConfig(
        attempts=_whole_number(
            data.get("retry_attempts", MAX_AUTO_RETRIES),
            MAX_AUTO_RETRIES),
        delay=_number(data.get("retry_delay", BASE_RETRY_DELAY),
                      BASE_RETRY_DELAY),
        backoff=backoff,
        max_delay=_number(data.get("retry_max_delay", MAX_RETRY_DELAY),
                          MAX_RETRY_DELAY),
        codes=codes,
    )


def _matches_patterns(text, patterns):
    for pattern in patterns or ():
        pattern = str(pattern or "").strip().lower()
        if not pattern:
            continue
        if pattern in text:
            return True
        if fnmatch.fnmatch(text, pattern):
            return True
        if fnmatch.fnmatch(text, f"*{pattern}*"):
            return True
    return False


def retryable_error(error, patterns=()):
    """Whether an error is transient enough to retry.

    Authentication, a missing model, or a malformed request will not fix
    itself, so those stay stopped until the user presses Retry.  A custom
    ``Retry On`` filter is authoritative: when it is set, only errors
    matching one of its comma-separated patterns are retried.
    """
    text = str(error or "").lower()
    if patterns:
        return _matches_patterns(text, patterns)
    return any(token in text for token in _RETRYABLE_TOKENS)


def should_retry(error, retries, config=None):
    """Whether another automatic attempt is allowed after ``retries``."""
    policy = retry_config(config)
    if not retryable_error(error, policy.codes):
        return False
    try:
        retries = max(0, int(retries))
    except (TypeError, ValueError):
        retries = 0
    return retries < policy.attempts


def retry_delay(attempt, config=None):
    """Seconds to wait before retry number ``attempt`` (1-based)."""
    return retry_config(config).delay_for(attempt)


