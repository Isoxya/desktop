# -*- coding: utf-8 -*-
"""Provider definitions loaded from ``provider.json`` manifests.

A provider is data, not a Python subclass: its id, label, protocol, default
URL, authentication and endpoint paths live in a JSON file.  The protocol
modules only know how to speak the OpenAI-compatible wire format or the
Anthropic-compatible wire format, so adding another hosted service is
usually a manifest plus no code.

Built-in manifests live in ``webstudio/ai/providers/manifests``.  Users can
add their own manifests by placing ``*.json`` files in
``$XDG_CONFIG_HOME/webstudio/ai_providers`` (or by importing them from AI
Settings).  Importing this module loads only the trusted built-ins; the
desktop app and the CLI call :func:`reload_providers` during startup.  A broken
user manifest is reported and skipped instead of making the whole application
unusable.
"""

import json
import re
from pathlib import Path

from webstudio.app.paths import app_config_dir

SUPPORTED_PROTOCOLS = {"anthropic", "openai"}

_REQUIRED_KEYS = ("id", "label", "protocol", "default_url")
_PROVIDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_AUTH_TYPES = {"bearer", "header", "none"}
_ENDPOINTS = ("models", "model", "details", "chat", "generate")


def _builtin_manifest_paths():
    root = Path(__file__).with_name("manifests")
    return sorted(root.glob("*/provider.json"))


def user_provider_dir():
    """The directory where users keep their own provider JSON files."""
    return Path(app_config_dir()) / "ai_providers"


def ensure_user_provider_dir():
    """Create and return the user provider directory."""
    folder = user_provider_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _user_manifest_paths():
    folder = user_provider_dir()
    if not folder.is_dir():
        return []
    found = set(folder.glob("*.json"))
    found.update(folder.glob("*/provider.json"))
    return sorted(found)


def _manifest_error(path, message):
    return RuntimeError(f"Provider manifest {path}: {message}")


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

    if not _PROVIDER_ID_RE.fullmatch(data["id"]):
        raise _manifest_error(
            path,
            "the 'id' may only contain letters, digits, dots, dashes and "
            "underscores, and must start with a letter or digit.")
    data["default_url"] = data["default_url"].rstrip("/")
    if not data["default_url"].startswith(("http://", "https://")):
        raise _manifest_error(
            path, "the 'default_url' must be an http:// or https:// URL.")
    if data["protocol"] not in SUPPORTED_PROTOCOLS:
        raise _manifest_error(
            path,
            f"unsupported protocol '{data['protocol']}'. Supported protocols "
            f"are {', '.join(sorted(SUPPORTED_PROTOCOLS))}.")

    try:
        data["order"] = int(data.get("order", 1000))
    except (TypeError, ValueError):
        data["order"] = 1000
    data["api_key"] = bool(data.get("api_key", False))
    env = data.get("api_key_env") or []
    if isinstance(env, str):
        env = [env]
    data["api_key_env"] = [str(name).strip() for name in env if str(name).strip()]

    auth = data.get("auth")
    if auth is None:
        auth = {"type": "none"}
    if not isinstance(auth, dict):
        raise _manifest_error(path, "the 'auth' field must be an object.")
    kind = str(auth.get("type") or "none").strip().lower()
    if kind not in _AUTH_TYPES:
        raise _manifest_error(
            path,
            f"unsupported auth type '{kind}'. Use none, bearer or header.")
    auth["type"] = kind
    if kind == "header":
        auth["name"] = str(auth.get("name") or "Authorization").strip()
    data["auth"] = auth

    headers = data.get("headers") or {}
    if not isinstance(headers, dict):
        raise _manifest_error(path, "the 'headers' field must be an object.")
    data["headers"] = {
        str(name).strip(): str(value)
        for name, value in headers.items()
        if str(name).strip() and value is not None
    }

    for endpoint in _ENDPOINTS:
        spec = data.get(endpoint) or {}
        if not isinstance(spec, dict):
            raise _manifest_error(
                path, f"the '{endpoint}' field must be an object.")
        data[endpoint] = spec
    data.setdefault("options", {})
    if not isinstance(data["options"], dict):
        raise _manifest_error(path, "the 'options' field must be an object.")

    try:
        data["default_max_tokens"] = max(
            0, int(data.get("default_max_tokens", 0) or 0))
    except (TypeError, ValueError):
        data["default_max_tokens"] = 0
    data["_manifest"] = str(path)
    return data


def _ordered(providers):
    return dict(sorted(
        providers.items(),
        key=lambda item: (item[1].get("order", 1000), item[0]),
    ))


def load_providers(extra_paths=()):
    """Load the built-in manifests plus ``extra_paths``.

    Returns ``(providers, errors)``.  Built-in manifests are trusted and raise
    when broken.  Extra manifests are user data: a bad file is recorded in
    ``errors`` and skipped.
    """
    builtin_paths = _builtin_manifest_paths()
    if not builtin_paths:
        raise RuntimeError(
            "No AI provider manifests were found. Expected "
            "webstudio/ai/providers/manifests/*/provider.json.")

    providers = {}
    for path in builtin_paths:
        info = _load_manifest(path)
        provider_id = info["id"]
        if provider_id in providers:
            raise RuntimeError(
                f"Duplicate AI provider id '{provider_id}' in {path}.")
        providers[provider_id] = info

    errors = []
    for path in extra_paths:
        try:
            info = _load_manifest(Path(path))
        except RuntimeError as exc:
            errors.append(str(exc))
            continue
        provider_id = info["id"]
        if provider_id in providers:
            errors.append(
                f"Provider manifest {path}: duplicate provider id "
                f"'{provider_id}'.")
            continue
        providers[provider_id] = info
    return _ordered(providers), errors


PROVIDERS = {}
PROVIDER_ERRORS = []


def _load_builtin_providers():
    """Start with the trusted manifests, without reading user files.

    The application calls :func:`reload_providers` during startup.  Keeping
    the import itself deterministic means command-line tools, tests and the
    action schema see the same built-in provider list regardless of what is
    in the user's config directory.
    """
    providers, errors = load_providers()
    PROVIDERS.clear()
    PROVIDERS.update(providers)
    PROVIDER_ERRORS[:] = errors
    return PROVIDERS


_load_builtin_providers()

# A fresh install starts with the local provider.  Keep this explicit so a
# future built-in manifest or a user manifest cannot silently change the
# default just by sorting earlier.
DEFAULT_PROVIDER_ID = "ollama"
if DEFAULT_PROVIDER_ID not in PROVIDERS:
    DEFAULT_PROVIDER_ID = next(iter(PROVIDERS))


def reload_providers():
    """Re-read the user directory and update the shared provider mapping.

    The mapping is updated in place because other modules import the same
    dict object at import time.
    """
    providers, errors = load_providers(_user_manifest_paths())
    PROVIDERS.clear()
    PROVIDERS.update(providers)
    PROVIDER_ERRORS[:] = errors
    return PROVIDERS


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


def provider_errors():
    """User manifest errors found during the last reload."""
    return list(PROVIDER_ERRORS)


def provider_default_urls():
    return {
        str(info.get("default_url") or "").rstrip("/")
        for info in PROVIDERS.values()
        if info.get("default_url")
    }


def install_provider_manifest(source, directory=None):
    """Validate a JSON file and copy it into the user provider directory.

    Passing ``directory`` copies there instead and does not reload the live
    registry; that form exists for tests and other callers that manage their
    own provider set.
    """
    source = Path(source).expanduser()
    info = _load_manifest(source)
    provider_id = info["id"]

    for path in _builtin_manifest_paths():
        try:
            builtin_id = str(json.loads(
                path.read_text(encoding="utf-8")).get("id") or "")
        except (OSError, json.JSONDecodeError):
            continue
        if builtin_id == provider_id:
            raise RuntimeError(
                f"'{provider_id}' is a built-in provider id and cannot be "
                "replaced by a user manifest.")

    folder = (Path(directory).expanduser() if directory is not None
              else ensure_user_provider_dir())
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{provider_id}.json"
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read {source}: {exc}") from exc
    data.pop("_manifest", None)
    target.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    if directory is None:
        reload_providers()
    return dict(info, _manifest=str(target))
