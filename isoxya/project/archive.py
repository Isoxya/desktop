# -*- coding: utf-8 -*-
"""The zip-based project container and its flat file values.

A ``.isy`` file is a zip archive with ``project.json`` at its root.
All schema and archive versions start at 1.  Archives renamed from WebStudio
may still carry the legacy ``webstudio-project`` format name; the contents
use the same layout and are accepted when opened.

Files are ordinary immutable :class:`FileValue` variables.  Their bytes live
in flat ``files/<sha256>`` members and ``project.json`` stores a compact
descriptor.  Opening a project decodes descriptors only; a blob is read when
an action, preview, or save needs its bytes.

Saving an unchanged project only appends a fresh ``project.json``,
``manifest.json`` and, when needed, ``chat.json`` to a copy-on-write clone
of the archive.  Existing file members are reused without being read or
recompressed.
"""

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import warnings
import zipfile

from isoxya.project.chat_archive import (
    CHAT_MEMBER, read_chat_member, update_chat_member, write_chat_member,
)
from isoxya.utils.files import clone_file
from isoxya.variables.file_value import (
    BLOB_MEMBER_ROOT, BlobRef, FileValue, MemoryBlob, ProjectBlobStore,
    decode_file_values, encode_file_values,
)

ARCHIVE_FORMAT = "isoxya-project"
LEGACY_ARCHIVE_FORMAT = "webstudio-project"
ARCHIVE_VERSION = 1
SUPPORTED_ARCHIVE_FORMATS = (ARCHIVE_FORMAT, LEGACY_ARCHIVE_FORMAT)
PROJECT_MEMBER = "project.json"
MANIFEST_MEMBER = "manifest.json"
BACKUP_SUFFIX = ".bak"
FILE_MEMBER_ROOT = BLOB_MEMBER_ROOT


def is_archive(path):
    """Whether ``path`` starts with a zip local-file header."""
    try:
        with open(path, "rb") as handle:
            return handle.read(4) in (b"PK\x03\x04", b"PK\x05\x06")
    except OSError:
        return False


def _link_backup(path):
    """Keep the previous file as ``.bak`` without copying its contents."""
    if not os.path.exists(path):
        return
    backup = path + BACKUP_SUFFIX
    temporary = backup + ".tmp"
    try:
        try:
            os.remove(temporary)
        except OSError:
            pass
        try:
            os.link(path, temporary)
        except OSError:
            clone_file(path, temporary)
        os.replace(temporary, backup)
    except OSError:
        # A backup is a convenience; never fail a save because it could not
        # be made (for example on a read-only directory or a full disk).  The
        # previous backup is kept if the new one cannot be completed.
        try:
            os.remove(temporary)
        except OSError:
            pass


def _zip_snapshot(path):
    """Manifest and member metadata for an existing archive, if it has one."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if PROJECT_MEMBER not in names:
                return None
            infos = archive.infolist()
            manifest = {}
            try:
                manifest = json.loads(
                    archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
            except (KeyError, ValueError, UnicodeDecodeError):
                manifest = {}
            if not isinstance(manifest, dict):
                manifest = {}
            return manifest, infos, names
    except (OSError, zipfile.BadZipFile, ValueError):
        return None


def _existing_members(path):
    """Map member names to their last size in an existing archive."""
    snapshot = _zip_snapshot(path)
    if snapshot is None:
        return {}, [], None
    manifest, infos, names = snapshot
    sizes = {}
    for info in infos:
        sizes[info.filename] = info.file_size
    return sizes, list(dict.fromkeys(names)), manifest


# Reading a zip central directory is cheap for a small project and noticeable
# for a project with thousands of file members.  Saves are frequent, so keep
# the last index for a path until the file changes on disk.  The stat
# signature also catches an external writer or a replaced archive.
_ARCHIVE_INDEX_CACHE = {}
_ARCHIVE_INDEX_LOCK = threading.Lock()
_ARCHIVE_INDEX_LIMIT = 32


def _stat_signature(path):
    stat = os.stat(path)
    return (stat.st_mtime_ns, stat.st_size, getattr(stat, "st_ino", 0))


def _remember_archive_index(path, sizes, names, manifest):
    """Store the member index for the archive we just wrote."""
    key = os.path.abspath(path)
    try:
        signature = _stat_signature(key)
    except OSError:
        with _ARCHIVE_INDEX_LOCK:
            _ARCHIVE_INDEX_CACHE.pop(key, None)
        return
    with _ARCHIVE_INDEX_LOCK:
        _ARCHIVE_INDEX_CACHE[key] = (
            signature, dict(sizes), list(names), manifest)
        while len(_ARCHIVE_INDEX_CACHE) > _ARCHIVE_INDEX_LIMIT:
            _ARCHIVE_INDEX_CACHE.pop(next(iter(_ARCHIVE_INDEX_CACHE)))


def _cached_existing_members(path):
    """Like :func:`_existing_members`, reusing an unchanged archive index."""
    key = os.path.abspath(path)
    try:
        signature = _stat_signature(key)
    except OSError:
        return {}, [], None
    with _ARCHIVE_INDEX_LOCK:
        cached = _ARCHIVE_INDEX_CACHE.get(key)
    if cached is not None and cached[0] == signature:
        return dict(cached[1]), list(cached[2]), cached[3]
    sizes, names, manifest = _existing_members(key)
    if names or manifest is not None:
        _remember_archive_index(key, sizes, names, manifest)
    return sizes, names, manifest


def _prepare_file_values(value, existing_sizes, entries, sizes):
    """Normalise file values and collect any bytes a save needs to add.

    Unchanged archive members are reused without reading their bytes.  New or
    edited values and values copied from another project are read once and
    given a content-hash blob id.
    """
    if isinstance(value, FileValue):
        blob_id = value.blob_id
        if (len(blob_id) == 64
                and existing_sizes.get(f"{FILE_MEMBER_ROOT}/{blob_id}")
                == value.size):
            sizes[blob_id] = value.size
            return value
        data = value.read_bytes()
        content_id = hashlib.sha256(data).hexdigest()
        entries[content_id] = data
        sizes[content_id] = len(data)
        if blob_id == content_id:
            return value
        return FileValue(value.name, BlobRef(content_id, MemoryBlob(
            {content_id: data})), len(data))

    if isinstance(value, dict):
        return {key: _prepare_file_values(
            item, existing_sizes, entries, sizes)
            for key, item in value.items()}

    if isinstance(value, list):
        return [_prepare_file_values(
            item, existing_sizes, entries, sizes)
            for item in value]

    return value


def _prepare_project(data, existing_sizes):
    """Prepare variables and input defaults for the flat file archive."""
    entries = {}
    sizes = {}
    prepared = dict(data)
    raw_variables = data.get("variables")
    if raw_variables is None:
        raw_variables = {}
    prepared["variables"] = _prepare_file_values(
        raw_variables, existing_sizes, entries, sizes)
    raw_inputs = data.get("inputs")
    inputs = (
        [dict(item) if isinstance(item, dict) else item
         for item in raw_inputs]
        if isinstance(raw_inputs, list) else raw_inputs
    )
    if isinstance(inputs, list):
        for item in inputs:
            if not isinstance(item, dict) or "default" not in item:
                continue
            type_name = str(item.get("type") or "").strip().lower()
            default = item["default"]
            if type_name in ("file", "folder", "dictionary"):
                if isinstance(default, str) and default.strip():
                    raise ValueError(
                        f"The project input '{item.get('name')}' has a path "
                        "default; choose a file or folder value instead.")
                item["default"] = _prepare_file_values(
                    default, existing_sizes, entries, sizes)
        prepared["inputs"] = inputs
    elif inputs is not None:
        prepared["inputs"] = inputs
    files = [
        {"blob": blob_id, "size": sizes[blob_id]}
        for blob_id in sorted(sizes)
    ]
    return prepared, entries, files


def _file_manifest(data, files, extra=None):
    manifest = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "schema_version": data.get("schema_version"),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "files": list(files or []),
    }
    if extra:
        manifest.update(extra)
    return manifest


def _write_file_archive(path, data, entries, files, backup=True,
                        manifest_extra=None):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".isy-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
                data = dict(data)
                chat = data.pop("chat", [])
                archive.writestr(
                    PROJECT_MEMBER,
                    json.dumps(data, indent=4).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                chat_digest = write_chat_member(archive, chat)
                manifest = _file_manifest(data, files, manifest_extra)
                manifest["has_chat"] = bool(chat)
                manifest["chat_sha256"] = chat_digest
                archive.writestr(
                    MANIFEST_MEMBER,
                    json.dumps(manifest, indent=2).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                for blob_id in sorted(entries):
                    archive.writestr(
                        f"{FILE_MEMBER_ROOT}/{blob_id}", entries[blob_id],
                        compress_type=zipfile.ZIP_STORED)
            handle.flush()
            os.fsync(handle.fileno())
        if backup:
            _link_backup(path)
        os.replace(temporary, path)
        temporary = None
        names = [PROJECT_MEMBER, CHAT_MEMBER, MANIFEST_MEMBER]
        names += [
            f"{FILE_MEMBER_ROOT}/{blob_id}" for blob_id in sorted(entries)]
        sizes = {
            f"{FILE_MEMBER_ROOT}/{item['blob']}": item["size"]
            for item in files
        }
        _remember_archive_index(path, sizes, names, manifest)
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass


def _update_file_archive(path, data, entries, files, existing_names,
                         existing_sizes=None, existing_manifest=None,
                         backup=True, manifest_extra=None):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".isy-", suffix=".tmp", dir=directory)
    os.close(fd)
    existing_name_set = set(existing_names)
    written_files = []
    try:
        clone_file(path, temporary)
        with zipfile.ZipFile(temporary, "a", zipfile.ZIP_DEFLATED) as archive:
            data = dict(data)
            chat = data.pop("chat", [])
            for blob_id in sorted(entries):
                member = f"{FILE_MEMBER_ROOT}/{blob_id}"
                if member in existing_name_set:
                    continue
                archive.writestr(
                    member, entries[blob_id], compress_type=zipfile.ZIP_STORED)
                written_files.append(member)
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore", message="Duplicate name", category=UserWarning)
                archive.writestr(
                    PROJECT_MEMBER,
                    json.dumps(data, indent=4).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                known_chat_digest = (
                    existing_manifest.get("chat_sha256")
                    if (isinstance(existing_manifest, dict)
                        and CHAT_MEMBER in existing_name_set) else None)
                chat_written, chat_digest = update_chat_member(
                    archive, chat, known_chat_digest)
                manifest = _file_manifest(data, files, manifest_extra)
                manifest["has_chat"] = bool(chat)
                manifest["chat_sha256"] = chat_digest
                archive.writestr(
                    MANIFEST_MEMBER,
                    json.dumps(manifest, indent=2).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
        with open(temporary, "rb+") as handle:
            os.fsync(handle.fileno())
        if backup:
            _link_backup(path)
        os.replace(temporary, path)
        temporary = None
        names = list(existing_names)
        names.extend(written_files)
        if chat_written and CHAT_MEMBER not in existing_name_set:
            names.append(CHAT_MEMBER)
        for member in (PROJECT_MEMBER, MANIFEST_MEMBER):
            if member not in existing_name_set:
                names.append(member)
        sizes = dict(existing_sizes or {})
        sizes.update({
            f"{FILE_MEMBER_ROOT}/{item['blob']}": item["size"]
            for item in files
        })
        _remember_archive_index(path, sizes, names, manifest)
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass


# Saving appends fresh copies of project.json, manifest.json and chat.json and
# leaves the old ones in the file, which keeps a save cheap for a project with
# large file members.  The old copies are dead weight, so once they outweigh a
# few megabytes and a quarter of the file the archive is rewritten once.
COMPACT_MIN_BYTES = 4 * 1024 * 1024
COMPACT_RATIO = 0.25


def _dead_bytes(path, existing_sizes):
    """How much of the archive is shadowed copies of its members."""
    try:
        total = os.path.getsize(path)
    except OSError:
        return 0, 0
    live = sum(existing_sizes.values())
    return max(0, total - live), total


def needs_compaction(path, existing_sizes):
    dead, total = _dead_bytes(path, existing_sizes)
    return dead > max(COMPACT_MIN_BYTES, total * COMPACT_RATIO)


def _copy_member(source, info, target):
    """Copy one stored member between archives without holding it in memory."""
    member = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    member.compress_type = info.compress_type
    with source.open(info) as reader:
        with target.open(
                member, "w", force_zip64=info.file_size > (1 << 30)) as writer:
            shutil.copyfileobj(reader, writer, 1024 * 1024)


def _compact_file_archive(path, data, entries, files, existing_sizes,
                          manifest_extra=None):
    """Rewrite the archive with one copy of every member.

    Every live file member is copied as it is, so a value that only an undo
    step still refers to stays readable.  Only the shadowed copies of the
    three metadata members are dropped.
    """
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, temporary = tempfile.mkstemp(
        prefix=".isy-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as target:
                data = dict(data)
                chat = data.pop("chat", [])
                target.writestr(
                    PROJECT_MEMBER,
                    json.dumps(data, indent=4).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                chat_digest = write_chat_member(target, chat)
                manifest = _file_manifest(data, files, manifest_extra)
                manifest["has_chat"] = bool(chat)
                manifest["chat_sha256"] = chat_digest
                target.writestr(
                    MANIFEST_MEMBER,
                    json.dumps(manifest, indent=2).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                written = set()
                with zipfile.ZipFile(path) as source:
                    live = {}
                    for info in source.infolist():
                        if info.filename.startswith(FILE_MEMBER_ROOT + "/"):
                            live[info.filename] = info
                    for name in sorted(live):
                        _copy_member(source, live[name], target)
                        written.add(name)
                for blob_id in sorted(entries):
                    member = f"{FILE_MEMBER_ROOT}/{blob_id}"
                    if member not in written:
                        target.writestr(
                            member, entries[blob_id],
                            compress_type=zipfile.ZIP_STORED)
                        written.add(member)
            handle.flush()
            os.fsync(handle.fileno())
        _link_backup(path)
        os.replace(temporary, path)
        temporary = None
        names = [PROJECT_MEMBER, CHAT_MEMBER, MANIFEST_MEMBER]
        names += sorted(written)
        sizes = {name: size for name, size in existing_sizes.items()
                 if name in written}
        sizes.update({
            f"{FILE_MEMBER_ROOT}/{item['blob']}": item["size"]
            for item in files
        })
        _remember_archive_index(path, sizes, names, manifest)
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass


def write_archive(path, data):
    """Write project data using flat ``files/<sha256>`` members."""
    existing_sizes, existing_names, manifest = _cached_existing_members(path)
    # The transcript can be megabytes and holds no file values, so it is kept
    # out of the passes that walk the project for them.
    chat = data.get("chat") if isinstance(data, dict) else None
    if chat is not None:
        data = {key: value for key, value in data.items() if key != "chat"}
    prepared, entries, files = _prepare_project(data, existing_sizes)

    # A member with the same content id but a different size means the archive
    # is damaged.  Rebuild it by reading every current value.
    bad_member = any(
        existing_sizes.get(f"{FILE_MEMBER_ROOT}/{item['blob']}") not in
        (None, item["size"])
        for item in files
    )
    if bad_member:
        prepared, entries, files = _prepare_project(data, {})

    prepared = encode_file_values(prepared)
    if chat is not None:
        prepared["chat"] = chat
    if manifest is None or bad_member:
        _write_file_archive(path, prepared, entries, files)
    elif needs_compaction(path, existing_sizes):
        _compact_file_archive(
            path, prepared, entries, files, existing_sizes)
    else:
        _update_file_archive(
            path, prepared, entries, files, existing_names,
            existing_sizes=existing_sizes, existing_manifest=manifest)
    return path


def read_project_json(path):
    """Read ``project.json`` after checking the archive manifest."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if MANIFEST_MEMBER not in names:
                raise ValueError("The project archive has no manifest.json.")
            manifest = json.loads(
                archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
            if not isinstance(manifest, dict):
                raise ValueError("The project archive manifest is not an object.")
            if manifest.get("format") not in SUPPORTED_ARCHIVE_FORMATS:
                raise ValueError("Not a Isoxya project archive.")
            if manifest.get("version") != ARCHIVE_VERSION:
                raise ValueError(
                    f"This project uses archive version "
                    f"{manifest.get('version')!r}, but this app only supports "
                    f"archive version {ARCHIVE_VERSION}.")
            data = json.loads(archive.read(PROJECT_MEMBER).decode("utf-8"))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"The project archive is damaged: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("The project archive does not contain an object.")
    return data


def read_archive(path):
    """Read a zip project and return ``(data, manifest)``.

    File descriptors become lazy :class:`FileValue` handles; opening a project
    never reads the file members themselves.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = list(dict.fromkeys(archive.namelist()))
            if MANIFEST_MEMBER not in names:
                raise ValueError("The project archive has no manifest.json.")
            manifest = json.loads(
                archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
            if not isinstance(manifest, dict):
                raise ValueError("The project archive manifest is not an object.")
            if manifest.get("format") not in SUPPORTED_ARCHIVE_FORMATS:
                raise ValueError("Not a Isoxya project archive.")
            if manifest.get("version") != ARCHIVE_VERSION:
                raise ValueError(
                    f"This project uses archive version "
                    f"{manifest.get('version')!r}, but this app only supports "
                    f"archive version {ARCHIVE_VERSION}.")
            if PROJECT_MEMBER not in names:
                raise ValueError("The project archive has no project.json.")
            data = json.loads(archive.read(PROJECT_MEMBER).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("The project archive does not contain an object.")
            data["chat"] = read_chat_member(archive, data.get("chat", []))
            source = ProjectBlobStore(path)
            raw_variables = data.get("variables")
            if raw_variables is None:
                raw_variables = {}
            data["variables"] = decode_file_values(raw_variables, source)
            if "inputs" in data:
                data["inputs"] = decode_file_values(data["inputs"], source)
            return data, manifest
    except zipfile.BadZipFile as exc:
        raise ValueError(f"The project archive is damaged: {exc}") from exc


__all__ = [
    "ARCHIVE_FORMAT", "ARCHIVE_VERSION", "LEGACY_ARCHIVE_FORMAT",
    "SUPPORTED_ARCHIVE_FORMATS",
    "BACKUP_SUFFIX", "MANIFEST_MEMBER", "PROJECT_MEMBER",
    "is_archive", "read_archive", "read_project_json", "write_archive",
]
