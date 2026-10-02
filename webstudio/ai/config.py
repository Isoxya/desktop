# -*- coding: utf-8 -*-
"""Provider identity and the complete AI settings shape.

Provider metadata is loaded from ``webstudio/ai/providers/manifests`` and the
user's ``$XDG_CONFIG_HOME/webstudio/ai_providers`` directory.  The constants
below name the protocols and the long-standing defaults; the actual provider
list and its ordering come from the JSON manifests.
"""

from webstudio.ai.providers.registry import (
    DEFAULT_PROVIDER_ID,
    PROVIDERS,
    provider_default_urls,
    provider_ids,
    provider_info,
    provider_label,
    provider_protocol,
)
from webstudio.ai.retry import (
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
    "temperature": 0.7,
    "top_p": 0.9,
    "top_k": 40,
    "num_predict": -1,
    "timeout": 900,
    # Model/tool rounds for the project agent.  0 means unlimited.
    "max_rounds": 100,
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
        merged["max_rounds"] = max(
            0, int(merged.get("max_rounds", DEFAULT_AI_CONFIG["max_rounds"])))
    except (TypeError, ValueError):
        merged["max_rounds"] = DEFAULT_AI_CONFIG["max_rounds"]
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
