# -*- coding: utf-8 -*-
"""AI providers.

Ollama is the only provider supported for now.  Everything provider specific
-- the wire format, the model listing, the request options -- lives here, so
the action executor and the settings page talk to the same code and cannot
drift apart.
"""
import base64
import json
import os
import re
import urllib.error
import urllib.request

PROVIDER_OLLAMA = "ollama"

PROVIDERS = {
    PROVIDER_OLLAMA: {
        "label": "Ollama",
        "default_url": "http://localhost:11434",
    },
}

# The request options Ollama understands, and the type each one is sent as.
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
    "provider": PROVIDER_OLLAMA,
    "url": "http://localhost:11434",
    "model": "",
    "available_models": [],
    "system_prompt": "",
    "format": "",
    "keep_alive": "",
    "temperature": 0.7,
    "top_p": 0.9,
    "top_k": 40,
    "num_ctx": 4096,
    "num_predict": -1,
    "repeat_penalty": 1.1,
    "seed": 0,
    "timeout": 120,
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

# A folder can hold thousands of files and a single file can be enormous, so
# one attachment may never flood the model: only the first files of a folder
# are attached, and a text file is truncated.
MAX_FOLDER_FILES = 50
MAX_TEXT_CHARS = 200000


def provider_ids():
    """The known provider ids, in the order they should be offered."""
    return list(PROVIDERS.keys())


def provider_label(provider_id):
    info = PROVIDERS.get(provider_id)
    return info["label"] if info else str(provider_id)


def normalize_config(config):
    """A complete config: every known key present, unknown ones kept.

    Anything missing falls back to the default, so a settings file written by
    an older version still works.
    """
    merged = dict(DEFAULT_AI_CONFIG)
    if isinstance(config, dict):
        merged.update(config)
    provider = str(merged.get("provider") or PROVIDER_OLLAMA)
    if provider not in PROVIDERS:
        provider = PROVIDER_OLLAMA
    merged["provider"] = provider
    url = str(merged.get("url") or "").strip()
    if not url:
        url = PROVIDERS[provider]["default_url"]
    merged["url"] = url
    models = merged.get("available_models")
    merged["available_models"] = [str(m) for m in models] if isinstance(models, list) else []
    return merged


def _base_url(config):
    return str(config.get("url") or "").strip().rstrip("/")


def _timeout(config):
    try:
        value = float(config.get("timeout", 120))
    except (TypeError, ValueError):
        value = 120.0
    return max(1.0, value)


def build_options(config):
    """The Ollama ``options`` object built from the stored settings."""
    options = {}
    for key, kind in OPTION_SPECS.items():
        if key not in config:
            continue
        raw = config.get(key)
        if raw is None or raw == "":
            continue
        try:
            options[key] = kind(raw)
        except (TypeError, ValueError):
            continue
    return options


def list_models(config):
    """The models the provider offers, in the order it lists them."""
    cfg = normalize_config(config)
    provider = cfg["provider"]
    if provider != PROVIDER_OLLAMA:
        raise RuntimeError(
            f"Provider '{provider_label(provider)}' cannot list models."
        )

    url = f"{_base_url(cfg)}/api/tags"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=_timeout(cfg)) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} {exc.reason} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{url} did not return JSON: {body[:200]}") from exc

    entries = payload.get("models") if isinstance(payload, dict) else None
    models = []
    for entry in entries or []:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("model")
        else:
            name = entry
        if name and str(name) not in models:
            models.append(str(name))
    return models


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(MAX_TEXT_CHARS)
    except OSError:
        return ""


def _flatten(values):
    for value in values or []:
        if isinstance(value, (list, tuple)):
            yield from _flatten(value)
        else:
            yield value


def _folder_files(folder):
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    files = []
    for name in names[:MAX_FOLDER_FILES]:
        child = os.path.join(folder, name)
        if os.path.isfile(child):
            files.append(child)
    return files


def _add_attachment(path, images, sections):
    """Attach one file: an image goes to the model as an image, the rest as text."""
    ext = os.path.splitext(path.lower())[1]
    name = os.path.basename(path)
    if ext in IMAGE_EXTS:
        try:
            with open(path, "rb") as handle:
                images.append(base64.b64encode(handle.read()).decode("ascii"))
        except OSError:
            return
        return
    sections.append((name, _read_text(path)))


def prepare_attachments(values):
    """Split the attached values into images and readable text sections.

    Returns ``(images, sections)``: the images are base64 encoded payloads
    for a vision capable model, the sections are ``(name, text)`` pairs that
    are appended to the prompt.  A value that is not a path on disk is
    attached as literal text, so a variable holding a note works too.
    """
    images = []
    sections = []
    for value in _flatten(values):
        if value is None:
            continue
        text = str(value)
        if not text:
            continue
        if os.path.isdir(text):
            for child in _folder_files(text):
                _add_attachment(child, images, sections)
            continue
        if os.path.isfile(text):
            _add_attachment(text, images, sections)
            continue
        sections.append((os.path.basename(text) or "attachment", text))
    return images, sections


def _generate_request(config, prompt, attachments=None, system=None, stream=False):
    """The request that asks the provider for a completion.

    Returns ``(cfg, url, request)``: the normalized settings, where the
    request goes and the request itself.
    """
    cfg = normalize_config(config)
    provider = cfg["provider"]
    if provider != PROVIDER_OLLAMA:
        raise RuntimeError(
            f"Provider '{provider_label(provider)}' is not supported yet."
        )

    model = str(cfg.get("model") or "").strip()
    if not model:
        raise RuntimeError("No AI model is selected. Choose one in AI Settings.")

    images, sections = prepare_attachments(attachments or [])
    text = str(prompt or "")
    if sections:
        blocks = [text] if text else []
        for name, body in sections:
            blocks.append(f"--- Attached file: {name} ---\n{body}")
        text = "\n\n".join(blocks)

    payload = {
        "model": model,
        "prompt": text,
        "stream": bool(stream),
    }
    system_prompt = str(
        system if system is not None else cfg.get("system_prompt") or ""
    ).strip()
    if system_prompt:
        payload["system"] = system_prompt
    response_format = str(cfg.get("format") or "").strip()
    if response_format:
        payload["format"] = response_format
    keep_alive = str(cfg.get("keep_alive") or "").strip()
    if keep_alive:
        payload["keep_alive"] = keep_alive
    options = build_options(cfg)
    if options:
        payload["options"] = options
    if images:
        payload["images"] = images

    url = f"{_base_url(cfg)}/api/generate"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    return cfg, url, request


def run_prompt(config, prompt, attachments=None, system=None):
    """Send the prompt to the provider and return its answer as text.

    Raises ``RuntimeError`` with a readable message when the provider cannot
    be reached or answers with something unexpected.
    """
    cfg, url, request = _generate_request(config, prompt, attachments, system)
    try:
        with urllib.request.urlopen(request, timeout=_timeout(cfg)) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} {exc.reason} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc

    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{url} did not return JSON: {body[:200]}") from exc

    if not isinstance(data, dict):
        raise RuntimeError("The provider returned an unexpected answer.")
    if "response" in data:
        return str(data.get("response") or "")
    message = data.get("message")
    if isinstance(message, dict) and "content" in message:
        return str(message.get("content") or "")
    raise RuntimeError(f"The provider returned no answer: {body[:200]}")


def stream_prompt(config, prompt, attachments=None, system=None,
                  on_chunk=None, should_stop=None):
    """Ask the provider and hand the answer over while it is being written.

    The provider writes the answer in pieces; ``on_chunk`` is called with the
    piece that arrived and the whole answer so far, so the caller can show it
    as it comes.  ``should_stop`` is asked after every piece: when it says
    yes the request is dropped -- the provider sees the connection go away and
    stops working on the answer -- and what arrived so far is returned.

    Returns the answer as it stood when the request ended.
    """
    cfg, url, request = _generate_request(
        config, prompt, attachments, system, stream=True)
    text = ""
    try:
        with urllib.request.urlopen(request, timeout=_timeout(cfg)) as response:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                piece = str(data.get("response") or "")
                if piece:
                    text += piece
                    if on_chunk is not None:
                        on_chunk(piece, text)
                if data.get("done"):
                    break
                if should_stop is not None and should_stop():
                    # The request is dropped here: the provider sees the
                    # connection go away and stops working on the answer.
                    break
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} {exc.reason} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc
    return text


# --------------------------------------------------------------------------- #
# Structured extraction
# --------------------------------------------------------------------------- #
def parse_field_lines(text):
    """Parse the field list the user wrote.

    One field per line.  A line is either ``name`` or ``name: what to look
    for``; the name becomes the key of the answer and the description tells
    the model what to collect.  Blank lines and lines starting with ``#``
    are ignored, and a name that appears twice is only kept once.
    """
    fields = []
    seen = set()
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, hint = line.partition(":")
        name = name.strip()
        hint = hint.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        fields.append({"name": name, "hint": hint})
    return fields


def format_field_lines(fields):
    """The field list as the text the user writes it."""
    lines = []
    for field in fields or []:
        if isinstance(field, dict):
            name = str(field.get("name") or "").strip()
            hint = str(field.get("hint") or "").strip()
        else:
            name, hint = str(field or "").strip(), ""
        if not name:
            continue
        lines.append(f"{name}: {hint}" if hint else name)
    return "\n".join(lines)


def build_field_prompt(fields, content, instructions=""):
    """The prompt that asks a model for the given fields."""
    listing = format_field_lines(fields)
    parts = [
        "Extract the fields listed below from the content at the end of this message.",
        "",
        listing,
        "",
        "Rules:",
        "- Answer with a single JSON object and nothing else.",
        "- Use exactly the field names listed above as the keys.",
        "- Use null for a field that is not present in the content.",
        "- Keep the values as they appear in the content; do not invent anything.",
    ]
    if instructions:
        parts += ["", str(instructions).strip()]
    parts += ["", "--- Content ---", str(content or "")]
    return "\n".join(parts)


def parse_json_object(text):
    """Pull a JSON object out of a model answer.

    Models like to wrap the answer in a code fence or to add a sentence
    before the object, so the answer is cleaned up before it is parsed.
    Returns ``None`` when the answer holds no object at all.
    """
    raw = str(text or "").strip()
    if not raw:
        return None

    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_+-]*\s*", "", raw)
        raw = re.sub(r"\s*```\s*$", "", raw).strip()

    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        return parsed

    # The object may be preceded by a sentence or followed by a remark, so
    # every balanced {...} block is tried.
    start = raw.find("{")
    while start != -1:
        block = _balanced_object(raw, start)
        if block:
            try:
                parsed = json.loads(block)
            except (json.JSONDecodeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                return parsed
        start = raw.find("{", start + 1)
    return None


def _balanced_object(text, start):
    """The ``{...}`` block that starts at ``start``, or an empty string."""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
            if depth < 0:
                return ""
    return ""


# --------------------------------------------------------------------------- #
# Chat
# --------------------------------------------------------------------------- #
def build_chat_prompt(messages, context=""):
    """Turn a conversation into the single prompt the provider takes.

    The provider answers one completion at a time, so the conversation is
    written out as a transcript and the model continues it.
    """
    parts = []
    lead = str(context or "").strip()
    if lead:
        parts.append(lead)
        parts.append("")
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = "Assistant" if str(message.get("role")) == "assistant" else "User"
        content = str(message.get("content") or "").strip()
        if not content:
            continue
        parts.append(f"{role}: {content}")
    parts.append("Assistant:")
    return "\n\n".join(parts)


def build_page_context(title="", url="", text="", limit=60000):
    """The block that tells the model which page is on screen."""
    lines = ["The browser is on the page below."]
    if url:
        lines.append(f"Address: {url}")
    if title:
        lines.append(f"Title: {title}")
    body = str(text or "").strip()
    if body:
        if len(body) > limit:
            body = body[:limit]
        lines.append("")
        lines.append("The visible text of the page:")
        lines.append("")
        lines.append(body)
    return "\n".join(lines)


def extract_fields(config, fields, content="", attachments=None, instructions="",
                    on_answer=None):
    """Ask the model for the given fields and return them as a dictionary.

    Every requested field is present in the result; the ones the model did
    not find are ``None``.  ``on_answer`` is called with the raw answer, so
    the caller can put it in the log.
    """
    cfg = normalize_config(config)
    wanted = [field for field in (fields or [])
              if str((field or {}).get("name") or "").strip()]
    if not wanted:
        raise RuntimeError("No fields were given to extract.")

    prompt = build_field_prompt(wanted, content, instructions)
    # The answer has to be JSON, whatever the global format says.
    cfg["format"] = "json"
    answer = run_prompt(cfg, prompt, attachments)
    if on_answer is not None:
        try:
            on_answer(answer)
        except Exception:
            pass

    parsed = parse_json_object(answer)
    if parsed is None:
        raise RuntimeError(
            "The model did not answer with a JSON object. "
            f"The answer was: {str(answer)[:200]}")

    result = {}
    for field in wanted:
        name = str(field.get("name") or "").strip()
        result[name] = parsed.get(name)
    # Anything else the model returned is kept as well; it may be useful.
    for key, value in parsed.items():
        result.setdefault(key, value)
    return result
