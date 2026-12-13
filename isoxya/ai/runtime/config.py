# -*- coding: utf-8 -*-
"""Typed runtime policy for the agent loop.

The values come from the normalised AI settings dict.  A policy object is
built once at a run boundary so the loop never re-reads raw settings and so
invalid limits are rejected before a run starts.
"""

from dataclasses import dataclass, field, replace
import time

from isoxya.ai.runtime.hashing import stable_hash


DEFAULT_MAX_ROUNDS = 100
DEFAULT_RESERVE_OUTPUT_TOKENS = 1024


@dataclass(frozen=True)
class Budget:
    """Hard limits for one run."""

    context_tokens: int = 0
    reserve_output_tokens: int = DEFAULT_RESERVE_OUTPUT_TOKENS
    max_run_tokens: int = 0
    max_run_seconds: int = 0
    max_rounds: int = DEFAULT_MAX_ROUNDS


@dataclass(frozen=True)
class GuardPolicy:
    """Recovery thresholds the loop is allowed to use."""

    repeat_failure_note_after: int = 2
    repeat_failure_stop_after: int = 3
    selector_probe_limit: int = 3
    pre_write_probe_limit: int = 5
    thought_nudge_steps: int = 10
    thought_required_before_write: bool = True
    allow_unlimited_steps: bool = False
    transient_execute_limit: int = 8
    transient_failure_limit: int = 2
    transient_repeat_limit: int = 3


MAX_TOOL_RETRIES = 3


@dataclass(frozen=True)
class RetryPolicy:
    """Retry limits for transient read-only tool failures.

    Model transport retries keep their own settings; this policy only governs
    a tool call that returned ``retryable=True`` and cannot have a side effect.
    """

    tool_attempts: int = 2
    tool_delay: float = 0.5
    tool_backoff: float = 2.0
    tool_max_delay: float = 4.0

    def delay_for(self, attempt):
        """Seconds to wait before retry ``attempt`` (1-based)."""
        try:
            value = self.tool_delay * (
                self.tool_backoff ** max(0, int(attempt) - 1))
        except (OverflowError, TypeError, ValueError):
            value = self.tool_max_delay
        return max(0.0, min(value, self.tool_max_delay))


@dataclass(frozen=True)
class RuntimePolicy:
    """Everything the loop needs to enforce a run's limits."""

    budget: Budget = field(default_factory=Budget)
    guards: GuardPolicy = field(default_factory=GuardPolicy)
    retry: RetryPolicy = field(default_factory=RetryPolicy)

    def with_rounds(self, rounds):
        return replace(self, budget=replace(
            self.budget, max_rounds=validate_rounds(rounds)))

    def as_dict(self):
        return {
            "max_rounds": self.budget.max_rounds,
            "max_run_tokens": self.budget.max_run_tokens,
            "max_run_seconds": self.budget.max_run_seconds,
            "repeat_failure_note_after":
                self.guards.repeat_failure_note_after,
            "repeat_failure_stop_after":
                self.guards.repeat_failure_stop_after,
            "selector_probe_limit": self.guards.selector_probe_limit,
            "pre_write_probe_limit": self.guards.pre_write_probe_limit,
            "thought_nudge_steps": self.guards.thought_nudge_steps,
            "thought_required_before_write":
                self.guards.thought_required_before_write,
            "allow_unlimited_steps": self.guards.allow_unlimited_steps,
            "transient_execute_limit":
                self.guards.transient_execute_limit,
            "transient_failure_limit":
                self.guards.transient_failure_limit,
            "transient_repeat_limit": self.guards.transient_repeat_limit,
            "tool_retry_attempts": self.retry.tool_attempts,
            "tool_retry_delay": self.retry.tool_delay,
            "tool_retry_backoff": self.retry.tool_backoff,
            "tool_retry_max_delay": self.retry.tool_max_delay,
        }


@dataclass
class RunContext:
    """Stable identity for one run, suitable for a trace header."""

    run_id: str
    mode: str
    provider: str
    model: str
    config_hash: str
    prompt_hash: str
    tool_schema_hash: str
    started_at: float
    budget: Budget

    @classmethod
    def create(cls, run_id, config=None, mode="", messages=None, tools=None,
               budget=None):
        config = config if isinstance(config, dict) else {}
        safe_config = {
            key: value for key, value in config.items()
            if str(key).lower() != "api_key"
        }
        system_prompt = ""
        for message in messages or []:
            if isinstance(message, dict) and message.get("role") == "system":
                system_prompt = str(message.get("content") or "")
                break
        return cls(
            run_id=str(run_id or ""),
            mode=str(mode or ""),
            provider=str(config.get("provider") or ""),
            model=str(config.get("model") or ""),
            config_hash=stable_hash(safe_config),
            prompt_hash=stable_hash(system_prompt),
            tool_schema_hash=stable_hash(tools or []),
            started_at=time.time(),
            budget=budget or Budget(),
        )


def _number(value, default):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _fraction(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _truth(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in (
        "1", "true", "yes", "on", "enabled")


def _bounded(name, value, low, high):
    if value < low or value > high:
        raise ValueError(f"{name} must be between {low} and {high}.")
    return value


def validate_rounds(value):
    """Validate a model/tool round count.

    Negative values are rejected.  Zero means unlimited, which the caller
    must explicitly allow through :class:`GuardPolicy`.
    """
    rounds = _number(value, DEFAULT_MAX_ROUNDS)
    if rounds < 0:
        raise ValueError("max_rounds cannot be negative.")
    if rounds > 1000:
        return 1000
    return rounds


def validate_policy(policy):
    """Return a checked :class:`RuntimePolicy` or raise ``ValueError``."""
    if not isinstance(policy, RuntimePolicy):
        raise TypeError("policy must be a RuntimePolicy.")
    budget = policy.budget
    guards = policy.guards
    validate_rounds(budget.max_rounds)
    _bounded("reserve_output_tokens", budget.reserve_output_tokens, 0, 1_000_000)
    _bounded("max_run_tokens", budget.max_run_tokens, 0, 10_000_000)
    _bounded("max_run_seconds", budget.max_run_seconds, 0, 86_400)
    _bounded("repeat_failure_note_after",
             guards.repeat_failure_note_after, 1, 10)
    _bounded("repeat_failure_stop_after",
             guards.repeat_failure_stop_after, 2, 20)
    if guards.repeat_failure_stop_after <= guards.repeat_failure_note_after:
        raise ValueError(
            "repeat_failure_stop_after must be greater than "
            "repeat_failure_note_after.")
    _bounded("selector_probe_limit", guards.selector_probe_limit, 1, 10)
    _bounded("pre_write_probe_limit", guards.pre_write_probe_limit, 1, 20)
    _bounded("thought_nudge_steps", guards.thought_nudge_steps, 1, 10)
    _bounded("transient_execute_limit",
             guards.transient_execute_limit, 1, 50)
    _bounded("transient_failure_limit",
             guards.transient_failure_limit, 1, 10)
    _bounded("transient_repeat_limit",
             guards.transient_repeat_limit, 2, 20)
    retry = policy.retry
    _bounded("tool_retry_attempts", retry.tool_attempts, 1,
             MAX_TOOL_RETRIES + 1)
    _bounded("tool_retry_delay", retry.tool_delay, 0.0, 60.0)
    _bounded("tool_retry_backoff", retry.tool_backoff, 1.0, 60.0)
    _bounded("tool_retry_max_delay", retry.tool_max_delay, 0.0, 300.0)
    if budget.max_rounds == 0 and not guards.allow_unlimited_steps:
        raise ValueError(
            "max_rounds=0 requires allow_unlimited_steps=True.")
    if budget.max_rounds == 0 and not (
            budget.max_run_tokens or budget.max_run_seconds):
        raise ValueError(
            "An unlimited run requires a token or time ceiling.")
    return policy


def policy_from_config(config):
    """Build and validate a policy from the normalised AI settings."""
    config = config if isinstance(config, dict) else {}
    metadata = config.get("model_metadata")
    model = str(config.get("model") or "")
    model_info = (
        metadata.get(model) if isinstance(metadata, dict) else None)
    model_info = model_info if isinstance(model_info, dict) else {}
    context_tokens = _number(model_info.get("context_window"), 0)
    reserve = _number(config.get("num_predict"), 0)
    budget = Budget(
        context_tokens=max(0, context_tokens),
        reserve_output_tokens=(
            reserve if reserve > 0 else DEFAULT_RESERVE_OUTPUT_TOKENS),
        max_run_tokens=max(0, _number(
            config.get("max_run_tokens"), 0)),
        max_run_seconds=max(0, _number(
            config.get("max_run_seconds"), 0)),
        max_rounds=validate_rounds(
            config.get("max_rounds", DEFAULT_MAX_ROUNDS)),
    )
    guards = GuardPolicy(
        repeat_failure_note_after=_number(
            config.get("repeat_failure_note_after"), 2),
        repeat_failure_stop_after=_number(
            config.get("repeat_failure_stop_after"), 3),
        selector_probe_limit=_number(
            config.get("selector_probe_limit"), 3),
        pre_write_probe_limit=_number(
            config.get("pre_write_probe_limit"), 5),
        thought_nudge_steps=_number(
            config.get("thought_nudge_steps"), 10),
        thought_required_before_write=_truth(
            config.get("thought_required_before_write", True)),
        allow_unlimited_steps=_truth(
            config.get("allow_unlimited_steps", False)),
        transient_execute_limit=_number(
            config.get("transient_execute_limit"), 8),
        transient_failure_limit=_number(
            config.get("transient_failure_limit"), 2),
        transient_repeat_limit=_number(
            config.get("transient_repeat_limit"), 3),
    )
    retry_attempts = _number(config.get("retry_attempts"), 3)
    retry = RetryPolicy(
        tool_attempts=max(
            1, min(MAX_TOOL_RETRIES + 1, retry_attempts)),
        tool_delay=max(
            0.0, min(4.0, _fraction(
                config.get("tool_retry_delay"), 0.5))),
        tool_backoff=max(
            1.0, min(60.0, _fraction(
                config.get("tool_retry_backoff"), 2.0))),
        tool_max_delay=max(
            0.0, min(30.0, _fraction(
                config.get("tool_retry_max_delay"), 4.0))),
    )
    return validate_policy(
        RuntimePolicy(budget=budget, guards=guards, retry=retry))


def normalize_policy(policy=None, config=None):
    """Accept a policy, a config dict, or ``None`` and return a policy."""
    if policy is None and config is not None:
        return policy_from_config(config)
    if policy is None:
        return validate_policy(RuntimePolicy())
    if isinstance(policy, RuntimePolicy):
        return validate_policy(policy)
    if isinstance(policy, dict):
        return policy_from_config(policy)
    raise TypeError("policy must be a RuntimePolicy, dict or None.")
