# -*- coding: utf-8 -*-
"""Provider identity and the complete AI settings shape.

Provider metadata is loaded from ``webstudio/ai/providers/manifests``.  The
constants below name the protocols and the long-standing defaults; the actual
provider list and its ordering come from the JSON manifests.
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

__all__ = [
    "DEFAULT_AI_CONFIG",
    "PROVIDERS",
    "PROVIDER_GOOGLE",
    "PROVIDER_GROQ",
    "PROVIDER_OLLAMA",
    "normalize_config",
    "provider_ids",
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
    "num_ctx": int,
    "num_predict": int,
    "repeat_penalty": float,
    "seed": int,
}

DEFAULT_AI_CONFIG = {
    "provider": DEFAULT_PROVIDER_ID,
    "url": PROVIDERS[DEFAULT_PROVIDER_ID]["default_url"],
    "api_key": "",
    "model": "",
    "available_models": [],
    "system_prompt": "",
    "keep_alive": "",
    "temperature": 0.7,
    "top_p": 0.9,
    "top_k": 40,
    "num_ctx": 8192,
    "num_predict": -1,
    "repeat_penalty": 1.1,
    "seed": 0,
    "timeout": 900,
    # Gemini 3.8 Flash defaults to medium thinking, which is accurate but
    # noticeably slower.  Low is the fastest level the model supports and is
    # a better default for interactive automation.
    "thinking_level": "low",
    # Model/tool rounds for the project agent.  0 means unlimited.
    "max_rounds": 100,
    # Seconds to wait before each new agent round.  Hosted free tiers often
    # reject several model requests in quick succession; this spaces them out
    # without slowing the first request or any tool execution.
    "round_delay": 0.0,
}

_OLD_DEFAULT_NUM_CTX = 4096

_OLD_DEFAULT_TIMEOUT = 120

# Older releases used the stable ``v1`` root.  Some newer Gemini models accept
# that URL but never send a response, while the same model answers (or reports
# a real error such as quota exhaustion) on ``v1beta``.  The default moved to
# ``v1beta``; migrate the old saved default as well so an existing install does
# not keep a request open until the long read timeout expires.
_GOOGLE_V1_ROOT = "https://generativelanguage.googleapis.com/v1"
_GOOGLE_V1BETA_ROOT = "https://generativelanguage.googleapis.com/v1beta"

THINKING_LEVELS = ("auto", "low", "medium", "high")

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
        if int(merged.get("num_ctx") or 0) == _OLD_DEFAULT_NUM_CTX:
            merged["num_ctx"] = DEFAULT_AI_CONFIG["num_ctx"]
    except (TypeError, ValueError):
        pass
    try:
        if float(merged.get("timeout") or 0) == _OLD_DEFAULT_TIMEOUT:
            merged["timeout"] = DEFAULT_AI_CONFIG["timeout"]
    except (TypeError, ValueError):
        pass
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
    thinking = str(
        merged.get("thinking_level") or DEFAULT_AI_CONFIG["thinking_level"]
    ).strip().lower()
    if thinking not in THINKING_LEVELS:
        thinking = DEFAULT_AI_CONFIG["thinking_level"]
    merged["thinking_level"] = thinking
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
    if provider == PROVIDER_GOOGLE and (
            url == _GOOGLE_V1_ROOT
            or url.startswith(_GOOGLE_V1_ROOT + "/")):
        url = _GOOGLE_V1BETA_ROOT + url[len(_GOOGLE_V1_ROOT):]
    merged["url"] = url
    models = merged.get("available_models")
    merged["available_models"] = [str(m) for m in models] if isinstance(models, list) else []
    return merged
