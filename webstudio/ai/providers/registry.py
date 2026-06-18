# -*- coding: utf-8 -*-
"""Provider definitions loaded from ``provider.json`` manifests.

A provider is data, not a Python subclass: its id, label, protocol, default
URL, authentication and endpoint paths live in a JSON file.  The protocol
modules only know how to speak Ollama, Gemini or the OpenAI-compatible wire
format, so adding another hosted service is usually a manifest plus no code.
"""

import json
from pathlib import Path

SUPPORTED_PROTOCOLS = {"google", "ollama", "openai"}

_REQUIRED_KEYS = ("id", "label", "protocol", "default_url")


def _manifest_paths():
    root = Path(__file__).with_name("manifests")
    return sorted(root.glob("*/provider.json"))


def _load_manifest(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read provider manifest {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Provider manifest {path} must contain an object.")

    for key in _REQUIRED_KEYS:
        value = str(data.get(key) or "").strip()
        if not value:
            raise RuntimeError(
                f"Provider manifest {path} is missing the '{key}' field.")
        data[key] = value

    data["default_url"] = data["default_url"].rstrip("/")
    if data["protocol"] not in SUPPORTED_PROTOCOLS:
        raise RuntimeError(
            f"Provider manifest {path} uses unsupported protocol "
            f"'{data['protocol']}'.")

    try:
        data["order"] = int(data.get("order", 1000))
    except (TypeError, ValueError):
        data["order"] = 1000
    data["api_key"] = bool(data.get("api_key", False))
    env = data.get("api_key_env") or []
    if isinstance(env, str):
        env = [env]
    data["api_key_env"] = [str(name).strip() for name in env if str(name).strip()]
    data.setdefault("auth", {"type": "none"})
    data.setdefault("models", {})
    data.setdefault("chat", {})
    data.setdefault("generate", {})
    data.setdefault("options", {})
    data["_manifest"] = str(path)
    return data


def _load_providers():
    paths = _manifest_paths()
    if not paths:
        raise RuntimeError(
            "No AI provider manifests were found. Expected "
            "webstudio/ai/providers/manifests/*/provider.json.")
    providers = {}
    for path in paths:
        info = _load_manifest(path)
        provider_id = info["id"]
        if provider_id in providers:
            raise RuntimeError(
                f"Duplicate AI provider id '{provider_id}' in {path}.")
        providers[provider_id] = info
    return dict(sorted(
        providers.items(),
        key=lambda item: (item[1].get("order", 1000), item[0]),
    ))


PROVIDERS = _load_providers()

DEFAULT_PROVIDER_ID = next(iter(PROVIDERS))


def provider_ids():
    """The known provider ids, in manifest order."""
    return list(PROVIDERS.keys())


def provider_info(provider_id):
    """The manifest for one provider, or an empty dict when unknown."""
    info = PROVIDERS.get(str(provider_id or ""))
    return info if isinstance(info, dict) else {}


def provider_label(provider_id):
    info = provider_info(provider_id)
    return str(info.get("label") or provider_id)


def provider_protocol(provider_id):
    return str(provider_info(provider_id).get("protocol") or "")


def provider_env_keys(provider_id):
    return list(provider_info(provider_id).get("api_key_env") or [])


def provider_requires_api_key(provider_id):
    return bool(provider_info(provider_id).get("api_key"))


def provider_default_urls():
    return {
        str(info.get("default_url") or "").rstrip("/")
        for info in PROVIDERS.values()
        if info.get("default_url")
    }
