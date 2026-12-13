# -*- coding: utf-8 -*-
"""Provider identity and the complete AI settings shape.

Provider metadata is loaded from ``isoxya/ai/providers/manifests`` and the
user's ``$XDG_CONFIG_HOME/isoxya/ai_providers`` directory.  The constants
below name the protocols and the long-standing defaults; the actual provider
list and its ordering come from the JSON manifests.
"""

from isoxya.ai.providers.registry import (
    DEFAULT_PROVIDER_ID,
    PROVIDERS,
    provider_default_urls,
    provider_ids,
    provider_info,
    provider_label,
    provider_protocol,
)
from isoxya.ai.retry import (
    BASE_RETRY_DELAY,
    DEFAULT_RETRY_BACKOFF,
    MAX_AUTO_RETRIES,
    MAX_RETRY_ATTEMPTS,
    MAX_RETRY_DELAY,
)

__all__ = [
    "DEFAULT_AI_CONFIG",
    "PROVIDERS",
    "PROVIDER_GOOGLE",
    "PROVIDER_GROQ",
    "PROVIDER_OLLAMA",
    "normalize_config",
    "provider_ids",
    "tool_calls_require_signatures",
    "provider_info",
    "provider_label",
    "provider_protocol",
]

PROVIDER_OLLAMA = "ollama"

PROVIDER_GOOGLE = "google"

PROVIDER_GROQ = "groq"

OPTION_SPECS = {
    "temperature": float,
    "top_p": float,
    "top_k": int,
    "num_predict": int,
}

DEFAULT_AI_CONFIG = {
    "provider": DEFAULT_PROVIDER_ID,
    "url": PROVIDERS[DEFAULT_PROVIDER_ID]["default_url"],
    "api_key": "",
    "model": "",
    "available_models": [],
    "model_metadata": {},
    # The default system prompt for Prompt_AI and Extract_Fields_with_AI.
    # Build and Agent mode have their own editable prompts below.
    "system_prompt": "",
    "system_prompt_build": "",
    "system_prompt_agent": "",
    "temperature": 0.3,
    "top_p": 0.9,
    "top_k": 40,
    "num_predict": -1,
    "timeout": 900,
    # Model/tool rounds for the project agent.  0 means unlimited.
    "max_rounds": 100,
    # Hard ceilings for one run.  0 means no ceiling for that dimension.
    "max_run_tokens": 0,
    "max_run_seconds": 0,
    # Recovery thresholds.  These are read once into a RuntimePolicy.
    "repeat_failure_note_after": 2,
    "repeat_failure_stop_after": 3,
    "selector_probe_limit": 3,
    "pre_write_probe_limit": 5,
    "thought_nudge_steps": 10,
    "thought_required_before_write": True,
    "allow_unlimited_steps": False,
    "transient_execute_limit": 8,
    "transient_failure_limit": 2,
    "transient_repeat_limit": 3,
    # Action capability policy.  Dangerous capabilities stay off until the
    # user enables them; enabling one still asks for approval when it is used.
    "ai_allow_shell": False,
    "ai_allow_python": False,
    "ai_allow_api": False,
    "ai_allow_filesystem_write": False,
    "ai_allow_javascript": False,
    "ai_allow_credentials": False,
    "ai_allow_destructive": False,
    "ai_allow_recursive": False,
    "ai_action_allowlist": [],
    "ai_action_denylist": [],
    "ai_action_max_depth": 32,
    # Opt-in local trace persistence.
    "trace_persist": False,
    "trace_max_bytes": 5_000_000,
    "trace_retain_runs": 20,
    # Application logging policy.
    "log_level": "INFO",
    "log_max_bytes": 2_000_000,
    "log_retain_files": 5,
    # Seconds to wait before each new agent round.  Hosted free tiers often
    # reject several model requests in quick succession; this spaces them out
    # without slowing the first request or any tool execution.
    "round_delay": 0.0,
    # Providers cap the prompt plus answer tokens used per minute.  0 keeps
    # the app-side limiter off; set this below the provider's cap to make the
    # agent wait before a round that would cross it.
    "max_tokens_per_minute": 0,
    # Optional automatic retries for a model request that failed before it
    # answered.  These mirror the Retry section of every action.
    "retry_attempts": MAX_AUTO_RETRIES,
    "retry_delay": BASE_RETRY_DELAY,
    "retry_backoff": DEFAULT_RETRY_BACKOFF,
    "retry_max_delay": MAX_RETRY_DELAY,
    "retry_on": "",
    # Transient read-only tool retries reuse ``retry_attempts`` for a small
    # total budget, with their own short backoff.
    "tool_retry_delay": 0.5,
    "tool_retry_backoff": 2.0,
    "tool_retry_max_delay": 4.0,
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

MAX_FOLDER_FILES = 50

MAX_TEXT_CHARS = 200000

def normalize_config(config):
    """A complete config: every known key present, unknown ones kept.

    Anything missing falls back to the default.
    """
    merged = dict(DEFAULT_AI_CONFIG)
    if isinstance(config, dict):
        merged.update(config)
    try:
        rounds = int(merged.get("max_rounds", DEFAULT_AI_CONFIG["max_rounds"]))
    except (TypeError, ValueError):
        rounds = DEFAULT_AI_CONFIG["max_rounds"]
    if rounds < 0:
        raise ValueError("max_rounds cannot be negative.")
    merged["max_rounds"] = min(1000, rounds)
    for key, default, low, high in (
        ("max_run_tokens", 0, 0, 10_000_000),
        ("max_run_seconds", 0, 0, 86_400),
        ("repeat_failure_note_after", 2, 1, 10),
        ("repeat_failure_stop_after", 3, 2, 20),
        ("selector_probe_limit", 3, 1, 10),
        ("pre_write_probe_limit", 5, 1, 20),
        ("thought_nudge_steps", 10, 1, 10),
        ("transient_execute_limit", 8, 1, 50),
        ("transient_failure_limit", 2, 1, 10),
        ("transient_repeat_limit", 3, 2, 20),
        ("ai_action_max_depth", 32, 1, 128),
        ("trace_max_bytes", 5_000_000, 100_000, 50_000_000),
        ("trace_retain_runs", 20, 1, 500),
        ("log_max_bytes", 2_000_000, 100_000, 20_000_000),
        ("log_retain_files", 5, 1, 50),
    ):
        try:
            number = int(merged.get(key, default))
        except (TypeError, ValueError):
            number = default
        merged[key] = max(low, min(high, number))
    if (merged["repeat_failure_stop_after"]
            <= merged["repeat_failure_note_after"]):
        merged["repeat_failure_stop_after"] = min(
            20, merged["repeat_failure_note_after"] + 1)
    for key, default in (
        ("thought_required_before_write", True),
        ("allow_unlimited_steps", False),
        ("ai_allow_shell", False),
        ("ai_allow_python", False),
        ("ai_allow_api", False),
        ("ai_allow_filesystem_write", False),
        ("ai_allow_javascript", False),
        ("ai_allow_credentials", False),
        ("ai_allow_destructive", False),
        ("ai_allow_recursive", False),
        ("trace_persist", False),
    ):
        value = merged.get(key, default)
        if isinstance(value, bool):
            merged[key] = value
        else:
            merged[key] = str(value or "").strip().lower() in (
                "1", "true", "yes", "on", "enabled")
    for key in ("ai_action_allowlist", "ai_action_denylist"):
        value = merged.get(key, [])
        if isinstance(value, str):
            names = value.replace(",", " ").split()
        elif isinstance(value, (list, tuple, set, frozenset)):
            names = value
        else:
            names = ()
        merged[key] = [
            str(name).strip() for name in names if str(name).strip()
        ]
    level = str(merged.get("log_level") or "INFO").strip().upper()
    merged["log_level"] = (
        level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO")
    try:
        merged["round_delay"] = max(
            0.0, min(3600.0, float(
                merged.get("round_delay", DEFAULT_AI_CONFIG["round_delay"]))))
    except (TypeError, ValueError):
        merged["round_delay"] = DEFAULT_AI_CONFIG["round_delay"]
    try:
        merged["max_tokens_per_minute"] = max(
            0, min(10_000_000, int(merged.get(
                "max_tokens_per_minute",
                DEFAULT_AI_CONFIG["max_tokens_per_minute"]))))
    except (TypeError, ValueError):
        merged["max_tokens_per_minute"] = DEFAULT_AI_CONFIG[
            "max_tokens_per_minute"]
    try:
        merged["retry_attempts"] = max(0, min(
            MAX_RETRY_ATTEMPTS,
            int(merged.get("retry_attempts",
                           DEFAULT_AI_CONFIG["retry_attempts"]))))
    except (TypeError, ValueError):
        merged["retry_attempts"] = DEFAULT_AI_CONFIG["retry_attempts"]
    try:
        merged["retry_delay"] = max(0.0, min(
            3600.0,
            float(merged.get("retry_delay",
                             DEFAULT_AI_CONFIG["retry_delay"]))))
    except (TypeError, ValueError):
        merged["retry_delay"] = DEFAULT_AI_CONFIG["retry_delay"]
    try:
        backoff = float(merged.get("retry_backoff",
                                   DEFAULT_AI_CONFIG["retry_backoff"]))
        merged["retry_backoff"] = max(1.0, min(60.0, backoff))
    except (TypeError, ValueError):
        merged["retry_backoff"] = DEFAULT_AI_CONFIG["retry_backoff"]
    try:
        merged["retry_max_delay"] = max(0.0, min(
            3600.0,
            float(merged.get("retry_max_delay",
                             DEFAULT_AI_CONFIG["retry_max_delay"]))))
    except (TypeError, ValueError):
        merged["retry_max_delay"] = DEFAULT_AI_CONFIG["retry_max_delay"]
    merged["retry_on"] = str(merged.get("retry_on") or "").strip()
    for key, default, low, high in (
        ("tool_retry_delay", 0.5, 0.0, 60.0),
        ("tool_retry_backoff", 2.0, 1.0, 60.0),
        ("tool_retry_max_delay", 4.0, 0.0, 300.0),
    ):
        try:
            number = float(merged.get(key, default))
        except (TypeError, ValueError):
            number = default
        merged[key] = max(low, min(high, number))
    for key in ("system_prompt", "system_prompt_build", "system_prompt_agent"):
        merged[key] = str(merged.get(key) or "")
    provider = str(merged.get("provider") or DEFAULT_PROVIDER_ID)
    if provider not in PROVIDERS:
        provider = DEFAULT_PROVIDER_ID
    merged["provider"] = provider
    merged["api_key"] = str(merged.get("api_key") or "").strip()
    url = str(merged.get("url") or "").strip().rstrip("/")
    # Switching providers leaves the old provider's default URL behind.  It
    # is not a server the new provider can use, so fall back to the new one.
    other_defaults = provider_default_urls() - {
        str(PROVIDERS[provider].get("default_url") or "").rstrip("/")}
    if not url or url in other_defaults:
        url = PROVIDERS[provider]["default_url"]
    merged["url"] = url
    models = merged.get("available_models")
    merged["available_models"] = [str(m) for m in models] if isinstance(models, list) else []
    metadata = merged.get("model_metadata")
    clean_metadata = {}
    if isinstance(metadata, dict):
        for name, item in metadata.items():
            key = str(name or "").strip()
            if not key or not isinstance(item, dict):
                continue
            record = {}
            for field in ("context_window", "max_output_tokens",
                          "max_tokens_per_minute", "top_k"):
                try:
                    number = int(item.get(field) or 0)
                except (TypeError, ValueError):
                    number = 0
                if number > 0:
                    record[field] = number
            for field in ("temperature", "top_p"):
                try:
                    number = float(item.get(field))
                except (TypeError, ValueError):
                    continue
                if number >= 0:
                    record[field] = number
            for field in ("name", "description", "family", "parameter_size"):
                value = str(item.get(field) or "").strip()
                if value:
                    record[field] = value
            if isinstance(item.get("active"), bool):
                record["active"] = item["active"]
            clean_metadata[key] = record
    merged["model_metadata"] = clean_metadata
    return merged


def tool_calls_require_signatures(config):
    """Whether replayed tool calls need provider-native thought signatures.

    Gemini 3 and newer require the signature that arrives in a tool call's
    ``extra_content``.  Older saved chats do not contain one, so their tool
    results have to be replayed as text instead of as unsigned function calls.
    """
    cfg = normalize_config(config)
    if str(cfg.get("provider") or "") == PROVIDER_GOOGLE:
        return True
    model = str(cfg.get("model") or "").lower()
    if "gemini-3" in model or "gemini-4" in model:
        return True
    return "generativelanguage.googleapis.com" in str(
        cfg.get("url") or "").lower()
