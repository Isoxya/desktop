# -*- coding: utf-8 -*-
"""The AI conversation stored beside ``project.json`` in a project archive.

The transcript can be large, so it lives in its own ``chat.json`` member
instead of making every project save rewrite it.
"""

import hashlib
import json
import os
import shutil
import tempfile
import zipfile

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
    """Read only the AI conversation from a project archive."""
    from isoxya.projects.core.archive import is_archive

    if not is_archive(path):
        return []
    try:
        with zipfile.ZipFile(path) as archive:
            chat = read_chat_member(archive)
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return []
    return chat if isinstance(chat, list) else []


def project_has_chat(path):
    """Whether a project has a non-empty saved AI conversation."""
    from isoxya.projects.core.archive import MANIFEST_MEMBER, is_archive

    if not is_archive(path):
        return False
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if MANIFEST_MEMBER in names:
                manifest = json.loads(
                    archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
                if (isinstance(manifest, dict)
                        and manifest.get("has_chat") is True):
                    return True
            chat = read_chat_member(archive)
            return bool(chat)
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return False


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
    """Remove an archive's saved conversation when ``include_chat`` is false.

    With ``include_chat`` true a current project already has its conversation
    in ``chat.json``, so there is nothing to rewrite.
    Returns ``True`` when the file changed.
    """
    from isoxya.projects.core.archive import (
        ARCHIVE_FORMAT, ARCHIVE_VERSION, MANIFEST_MEMBER, PROJECT_MEMBER,
        is_archive,
    )

    if include_chat:
        return False
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path) or not is_archive(path):
        return False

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
            if CHAT_MEMBER not in names and not manifest.get("has_chat"):
                return False
    except (KeyError, OSError, ValueError, UnicodeDecodeError,
            zipfile.BadZipFile):
        return False

    data.pop("chat", None)
    manifest["has_chat"] = False
    manifest.pop("chat_sha256", None)
    manifest.setdefault("format", ARCHIVE_FORMAT)
    manifest.setdefault("version", ARCHIVE_VERSION)
    directory = os.path.dirname(path) or "."
    fd, temporary = tempfile.mkstemp(
        prefix=".isy-", suffix=".tmp", dir=directory)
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
