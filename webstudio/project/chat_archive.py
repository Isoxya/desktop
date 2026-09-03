# -*- coding: utf-8 -*-
"""The AI conversation stored beside ``project.json`` in a project archive.

The transcript can be large, so it lives in its own ``chat.json`` member
instead of making every project save rewrite it.  Older archives that still
keep the conversation in ``project.json`` are read normally and are moved to
the separate member when they are next saved or normalized.
"""

import hashlib
import json
import os
import shutil
import tempfile
import zipfile

from webstudio.utils.files import atomic_write_text

CHAT_MEMBER = "chat.json"


def _chat_bytes(chat):
    if not isinstance(chat, list):
        chat = []
    return json.dumps(chat, indent=4).encode("utf-8")


def write_chat_member(archive, chat):
    """Write the conversation to an open archive and return its digest."""
    data = _chat_bytes(chat)
    archive.writestr(
        CHAT_MEMBER, data,
        compress_type=zipfile.ZIP_DEFLATED)
    return hashlib.sha256(data).hexdigest()


def update_chat_member(archive, chat, known_digest=None):
    """Append the conversation only when it differs from the stored member.

    ``known_digest`` is the hash recorded in the previous manifest.  When it
    matches the new conversation the stored member cannot have changed, so the
    full transcript does not need to be read back out of the archive.  Returns
    ``(written, digest)``.
    """
    data = _chat_bytes(chat)
    digest = hashlib.sha256(data).hexdigest()
    if known_digest is not None and known_digest == digest:
        return False, digest
    existing = None
    if CHAT_MEMBER in archive.namelist():
        try:
            existing = archive.read(CHAT_MEMBER)
        except (KeyError, OSError, zipfile.BadZipFile):
            existing = None
    if existing == data:
        return False, digest
    archive.writestr(
        CHAT_MEMBER, data,
        compress_type=zipfile.ZIP_DEFLATED)
    return True, digest


def read_chat_member(archive, fallback=None):
    """Read the conversation member, or return ``fallback`` when absent."""
    if CHAT_MEMBER not in archive.namelist():
        return fallback
    try:
        data = json.loads(archive.read(CHAT_MEMBER).decode("utf-8"))
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return fallback
    return data if isinstance(data, list) else fallback


def read_project_chat(path):
    """Read only the AI conversation from an archive or legacy JSON file."""
    from webstudio.project.archive import PROJECT_MEMBER, is_archive

    try:
        if is_archive(path):
            with zipfile.ZipFile(path) as archive:
                chat = read_chat_member(archive)
                if chat is not None:
                    return chat
                data = json.loads(
                    archive.read(PROJECT_MEMBER).decode("utf-8"))
        else:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return []
    chat = data.get("chat", []) if isinstance(data, dict) else []
    return chat if isinstance(chat, list) else []


def project_has_chat(path):
    """Whether a project has a non-empty saved AI conversation."""
    from webstudio.project.archive import (
        MANIFEST_MEMBER, PROJECT_MEMBER, is_archive,
    )

    try:
        if is_archive(path):
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                if MANIFEST_MEMBER in names:
                    manifest = json.loads(
                        archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
                    if (isinstance(manifest, dict)
                            and manifest.get("has_chat") is True):
                        return True
                chat = read_chat_member(archive)
                if chat is not None:
                    return bool(chat)
                data = json.loads(
                    archive.read(PROJECT_MEMBER).decode("utf-8"))
        else:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return False
    chat = data.get("chat", []) if isinstance(data, dict) else []
    return isinstance(chat, list) and bool(chat)


def _copy_members(original, target, skip):
    """Copy members once, preserving their compression and metadata."""
    seen = set()
    for name in original.namelist():
        if name in seen:
            continue
        seen.add(name)
        if name in skip or name.endswith("/"):
            continue
        info = original.getinfo(name)
        copied = zipfile.ZipInfo(info.filename, info.date_time)
        copied.compress_type = info.compress_type
        copied.external_attr = info.external_attr
        copied.internal_attr = info.internal_attr
        copied.create_system = info.create_system
        with original.open(name) as source, target.open(
                copied, "w", force_zip64=info.file_size > 2**31 - 1) as sink:
            shutil.copyfileobj(source, sink)


def rewrite_project_chat(path, include_chat=True):
    """Normalize an archive's chat and optionally remove it.

    With ``include_chat`` true, a legacy ``chat`` key in ``project.json`` is
    moved into ``chat.json``.  With it false, the conversation is removed.
    Returns ``True`` when the file changed.
    """
    from webstudio.project.archive import (
        ARCHIVE_FORMAT, ARCHIVE_VERSION, MANIFEST_MEMBER, PROJECT_MEMBER,
        is_archive,
    )

    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path):
        return False
    if not is_archive(path):
        if include_chat:
            return False
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError, UnicodeDecodeError):
            return False
        if not isinstance(data, dict) or "chat" not in data:
            return False
        data.pop("chat", None)
        atomic_write_text(path, json.dumps(data, indent=4))
        return True

    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            data = json.loads(
                archive.read(PROJECT_MEMBER).decode("utf-8"))
            if not isinstance(data, dict):
                return False
            manifest = {}
            if MANIFEST_MEMBER in names:
                try:
                    manifest = json.loads(
                        archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
                except (ValueError, UnicodeDecodeError):
                    manifest = {}
            if not isinstance(manifest, dict):
                manifest = {}
            has_legacy = "chat" in data
            has_member = CHAT_MEMBER in names
            manifest_has = bool(manifest.get("has_chat"))
            chat = read_chat_member(archive)
            if chat is None:
                chat = data.get("chat", [])
            if not isinstance(chat, list):
                chat = []
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return False

    if include_chat:
        if not has_legacy:
            return False
        data.pop("chat", None)
        manifest["has_chat"] = bool(chat)
        write_chat = True
    else:
        if not has_member and not has_legacy and not manifest_has:
            return False
        data.pop("chat", None)
        manifest["has_chat"] = False
        write_chat = False

    manifest.setdefault("format", ARCHIVE_FORMAT)
    manifest.setdefault("version", ARCHIVE_VERSION)
    directory = os.path.dirname(path) or "."
    fd, temporary = tempfile.mkstemp(
        prefix=".webstudio-", suffix=".tmp", dir=directory)
    os.close(fd)
    try:
        with zipfile.ZipFile(path) as original, zipfile.ZipFile(
                temporary, "w", zipfile.ZIP_DEFLATED) as target:
            _copy_members(
                original, target,
                {PROJECT_MEMBER, CHAT_MEMBER, MANIFEST_MEMBER})
            target.writestr(
                PROJECT_MEMBER, json.dumps(data, indent=4).encode("utf-8"),
                compress_type=zipfile.ZIP_DEFLATED)
            if write_chat:
                write_chat_member(target, chat)
            target.writestr(
                MANIFEST_MEMBER,
                json.dumps(manifest, indent=2).encode("utf-8"),
                compress_type=zipfile.ZIP_DEFLATED)
        with open(temporary, "rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass
    return True


__all__ = [
    "CHAT_MEMBER", "project_has_chat", "read_project_chat",
    "rewrite_project_chat",
]
