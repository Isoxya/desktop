# -*- coding: utf-8 -*-
"""Keep model requests below a provider's tokens-per-minute cap.

Providers count both the prompt and the generated answer.  The exact
tokenizer belongs to the provider, so this module deliberately overestimates:
a few extra seconds of waiting is much better than a 429 in the middle of an
agent run.  The sliding window is global per provider/model, because the cap
belongs to the account, not to one chat.
"""

import json
import re
import threading
import time
from math import ceil

WINDOW_SECONDS = 60.0
DEFAULT_COMPLETION_RESERVE = 1024
# Code and long tool results tokenize worse than prose.  Three characters per
# token is a deliberately conservative estimate for the common case.
CHARS_PER_TOKEN = 3.0
SLEEP_SLICE = 0.2
MIN_REQUEST_SAFETY = 64
MAX_REQUEST_SAFETY = 512

_LIMITERS = {}
_LEARNED_LIMITS = {}
_LEARNED_MAX_TOKENS = {}
_LIMITERS_LOCK = threading.Lock()

_TOO_LARGE_RE = re.compile(r"(?:request|payload)\s+too\s+large", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\blimit\s*[:=]?\s*([\d,]+)", re.IGNORECASE)
_REQUESTED_RE = re.compile(r"\brequested\s*[:=]?\s*([\d,]+)", re.IGNORECASE)


def _limit_key(config=None):
    data = config if isinstance(config, dict) else {}
    return (
        str(data.get("provider") or ""),
        str(data.get("model") or ""),
        str(data.get("url") or ""),
    )


def _configured_limit(config=None):
    data = config if isinstance(config, dict) else {}
    try:
        value = int(float(data.get("max_tokens_per_minute") or 0))
    except (TypeError, ValueError):
        return 0
    return max(0, value)


def max_tokens_per_minute(config=None):
    """The configured cap, or 0 when the limiter is disabled."""
    return _configured_limit(config)


def learned_tokens_per_minute(config=None):
    """A cap discovered from a provider's request-too-large error."""
    with _LIMITERS_LOCK:
        return int(_LEARNED_LIMITS.get(_limit_key(config)) or 0)


def learned_max_tokens(config=None):
    """An answer limit that was known to fit the provider's request cap."""
    with _LIMITERS_LOCK:
        return int(_LEARNED_MAX_TOKENS.get(_limit_key(config)) or 0)


def effective_tokens_per_minute(config=None):
    """The user's cap, falling back to one learned from the provider."""
    configured = _configured_limit(config)
    return configured if configured > 0 else learned_tokens_per_minute(config)


def remember_request_fit(config, limit, max_tokens):
    """Remember a request size the provider has told us about."""
    try:
        limit = int(limit)
        max_tokens = int(max_tokens)
    except (TypeError, ValueError):
        return
    if limit <= 0:
        return
    with _LIMITERS_LOCK:
        key = _limit_key(config)
        _LEARNED_LIMITS[key] = limit
        if max_tokens > 0:
            _LEARNED_MAX_TOKENS[key] = max_tokens


def _completion_reserve(config=None):
    data = config if isinstance(config, dict) else {}
    try:
        value = int(data.get("num_predict") or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_COMPLETION_RESERVE


def estimate_tokens(value):
    """A conservative token estimate for text or structured data."""
    if not value:
        return 0
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    return max(1, ceil(len(value) / CHARS_PER_TOKEN))


def request_tokens(messages, tools=None):
    """Estimate the prompt size of one model request."""
    if not messages and not tools:
        return 1
    payload = json.dumps(
        [messages or [], tools or []], ensure_ascii=False, default=str)
    return max(1, ceil(len(payload) / CHARS_PER_TOKEN))


def request_cost(config, messages, tools=None):
    """Prompt tokens plus a reserve for the answer."""
    return request_tokens(messages, tools) + _completion_reserve(config)


def _request_safety(limit):
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        return MIN_REQUEST_SAFETY
    return max(MIN_REQUEST_SAFETY, min(MAX_REQUEST_SAFETY, limit // 50))


def fit_completion_to_budget(config, messages, tools, limit):
    """The largest answer limit that should fit in one request.

    ``None`` means there is no known budget or the prompt already uses it
    all.  The estimate deliberately keeps a small safety margin below the
    provider's published number.
    """
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        return None
    if limit <= 0:
        return None
    prompt = request_tokens(messages, tools)
    available = limit - prompt - _request_safety(limit)
    if available <= 0:
        return None
    try:
        current = int((config or {}).get("num_predict") or 0)
    except (TypeError, ValueError):
        current = 0
    if current > 0:
        return current if current <= available else available
    return available


def _integer_match(pattern, text):
    match = pattern.search(text)
    if not match:
        return None
    try:
        return int(match.group(1).replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_request_too_large(error):
    """Read the provider's per-request token limit from a 413 message.

    Groq reports this as ``Request too large ... on tokens per minute (TPM):
    Limit 8000, Requested 12000``.  Other OpenAI-compatible providers use
    similar wording.  Returns ``None`` for unrelated 413 errors.
    """
    text = str(error or "")
    if not text:
        return None
    lowered = text.lower()
    if "413" not in lowered and not _TOO_LARGE_RE.search(text):
        return None
    limit = _integer_match(_LIMIT_RE, text)
    if not limit:
        return None
    requested = _integer_match(_REQUESTED_RE, text) or 0
    return {
        "limit": max(0, limit),
        "requested": max(0, requested),
        "message": text,
    }


def fit_after_request_too_large(config, error):
    """Shrink the answer limit enough for a rejected request to fit.

    The provider already told us the exact prompt-plus-answer size it saw,
    so this is more accurate than a local token estimate.  Returns
    ``(limit, max_tokens)`` or ``None`` when no useful reduction is possible.
    """
    parsed = parse_request_too_large(error)
    if not parsed:
        return None
    limit = parsed["limit"]
    requested = parsed["requested"]
    try:
        sent_max = int((config or {}).get("num_predict") or 0)
    except (TypeError, ValueError):
        sent_max = 0
    sent_max = max(0, sent_max)
    prompt = max(0, requested - sent_max) if requested > 0 else 0
    available = limit - prompt - _request_safety(limit)
    if available <= 0:
        return None
    if sent_max > 0 and available >= sent_max:
        return None
    return limit, max(1, available)



def result_tokens(messages, tools, result, config=None):
    """The tokens a finished request used, preferring provider usage."""
    prompt = request_tokens(messages, tools)
    result = result if isinstance(result, dict) else {}
    usage = result.get("usage")
    if isinstance(usage, dict):
        total = usage.get("total_tokens") or usage.get("totalTokenCount")
        if total:
            try:
                return max(prompt, int(total))
            except (TypeError, ValueError):
                pass
        prompt_used = (usage.get("prompt_tokens")
                       or usage.get("promptTokenCount"))
        completion_used = (usage.get("completion_tokens")
                           or usage.get("candidatesTokenCount"))
        if prompt_used is not None or completion_used is not None:
            try:
                return max(prompt, int(prompt_used or 0)
                           + int(completion_used or 0))
            except (TypeError, ValueError):
                pass
    output = estimate_tokens(result.get("content") or "")
    output += estimate_tokens(result.get("tool_calls") or [])
    if output <= 0:
        output = 1
    return prompt + output


class TokenRateLimiter:
    """A sliding 60-second window of token usage."""

    def __init__(self, window=WINDOW_SECONDS, clock=time.monotonic):
        self.window = float(window)
        self._clock = clock
        self._events = []
        self._lock = threading.Lock()

    def _prune(self, now):
        cutoff = now - self.window
        self._events = [
            (stamp, count) for stamp, count in self._events
            if stamp > cutoff and count > 0
        ]

    def used(self):
        """Tokens recorded inside the current window."""
        with self._lock:
            self._prune(self._clock())
            return sum(count for _stamp, count in self._events)

    def record(self, tokens):
        try:
            tokens = int(tokens)
        except (TypeError, ValueError):
            return
        if tokens <= 0:
            return
        with self._lock:
            now = self._clock()
            self._prune(now)
            self._events.append((now, tokens))

    def wait_time(self, tokens, limit):
        """Seconds to wait before ``tokens`` more fit under ``limit``."""
        try:
            tokens = max(0, int(tokens))
            limit = max(0, int(limit))
        except (TypeError, ValueError):
            return 0.0
        if limit <= 0 or tokens <= 0:
            return 0.0
        with self._lock:
            now = self._clock()
            self._prune(now)
            used = sum(count for _stamp, count in self._events)
            if used + tokens <= limit:
                return 0.0
            needed = used + tokens - limit
            freed = 0
            wait = 0.0
            for stamp, count in self._events:
                freed += count
                wait = max(0.0, stamp + self.window - now)
                if freed >= needed:
                    break
            return wait

    def wait(self, tokens, limit, should_stop=None, sleep=None):
        """Sleep until the request fits; return False when stopped."""
        sleep = sleep or time.sleep
        while True:
            if should_stop is not None and should_stop():
                return False
            delay = self.wait_time(tokens, limit)
            if delay <= 0:
                return True
            sleep(min(delay, SLEEP_SLICE))

    def clear(self):
        with self._lock:
            self._events = []


def limiter_for(config=None):
    """The shared limiter for one provider, model and endpoint."""
    key = _limit_key(config)
    with _LIMITERS_LOCK:
        limiter = _LIMITERS.get(key)
        if limiter is None:
            limiter = TokenRateLimiter()
            _LIMITERS[key] = limiter
        return limiter


def reset_limiters():
    """Forget every shared window and learned limit (used by tests)."""
    with _LIMITERS_LOCK:
        _LIMITERS.clear()
        _LEARNED_LIMITS.clear()
        _LEARNED_MAX_TOKENS.clear()
