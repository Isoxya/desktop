# -*- coding: utf-8 -*-
"""The zip-based project container and its flat file values.

A current ``.webstudio`` file is a zip archive with ``project.json`` at its
root.  Legacy project files are still plain JSON and are detected by their
first bytes, so old work keeps opening while every new save uses the archive.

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
import tempfile
import threading
import time
import warnings
import zipfile

from webstudio.project.chat_archive import (
    CHAT_MEMBER, read_chat_member, update_chat_member, write_chat_member,
)
from webstudio.utils.files import clone_file
from webstudio.variables.file_value import (
    BLOB_MEMBER_ROOT, ArchiveMemberBlobSource, BlobRef, FileValue, MemoryBlob,
    PathBlobSource, ProjectBlobStore, encode_file_values,
    is_file_descriptor,
)

ARCHIVE_FORMAT = "webstudio-project"
ARCHIVE_VERSION = 2
PROJECT_MEMBER = "project.json"
MANIFEST_MEMBER = "manifest.json"
ASSET_KEY = "__webstudio_asset__"
BACKUP_SUFFIX = ".bak"
FILE_MEMBER_ROOT = BLOB_MEMBER_ROOT


def is_archive(path):
    """Whether ``path`` starts with a zip local-file header."""
    try:
        with open(path, "rb") as handle:
            return handle.read(4) in (b"PK\x03\x04", b"PK\x05\x06")
    except OSError:
        return False


def _is_token(value):
    return (isinstance(value, dict)
            and isinstance(value.get(ASSET_KEY), str)
            and value.get("kind") in ("file", "folder"))


def _safe_relative(text):
    """A zip member name that cannot leave the archive root."""
    parts = []
    for part in str(text or "").replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError("Unsafe path in project archive.")
        parts.append(part)
    return "/".join(parts)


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


def _path_value(path, source, name=None):
    """Convert one real path to a FileValue or a dictionary of FileValues.

    This is used only when an old project still stores a filesystem path.  A
    path that does not exist is left as text; the new model never invents an
    empty file for a missing source.
    """
    expanded = os.path.abspath(os.path.expanduser(str(path or "")))
    if os.path.isfile(expanded):
        blob_id = "path:" + hashlib.sha256(
            expanded.encode("utf-8")).hexdigest()
        source.add(expanded, blob_id)
        return FileValue(
            name or os.path.basename(expanded),
            BlobRef(blob_id, source), os.path.getsize(expanded))
    if not os.path.isdir(expanded):
        return None

    result = {}
    for root, directories, files in os.walk(expanded):
        directories.sort()
        for dirname in directories:
            full = os.path.join(root, dirname)
            relative = os.path.relpath(full, expanded).replace(os.sep, "/")
            parts = [part for part in relative.split("/") if part]
            node = result
            for part in parts:
                node = node.setdefault(part, {})
        for filename in sorted(files):
            full = os.path.join(root, filename)
            relative = os.path.relpath(full, expanded).replace(os.sep, "/")
            parts = [part for part in relative.split("/") if part]
            if not parts:
                continue
            blob_id = "path:" + hashlib.sha256(
                full.encode("utf-8")).hexdigest()
            source.add(full, blob_id)
            value = FileValue(
                parts[-1], BlobRef(blob_id, source), os.path.getsize(full))
            node = result
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
    return result


def _legacy_token_value(token, sizes, names, source):
    """Turn an old ``__webstudio_asset__`` token into lazy file values."""
    relative = _safe_relative(token.get(ASSET_KEY))
    kind = token.get("kind")
    if kind == "file":
        if relative not in sizes:
            raise ValueError(
                f"The project archive is missing the file asset {relative!r}.")
        blob_id = "legacy:" + hashlib.sha256(
            relative.encode("utf-8")).hexdigest()
        source.add(blob_id, relative)
        return FileValue(
            os.path.basename(relative) or "file",
            BlobRef(blob_id, source),
            sizes[relative],
        )

    prefix = relative.rstrip("/") + "/"
    result = {}
    for member in names:
        if not member.startswith(prefix) or member.endswith("/"):
            continue
        tail = member[len(prefix):]
        if not tail or tail.endswith("/.keep"):
            continue
        parts = [part for part in tail.split("/") if part and part != ".keep"]
        if not parts:
            continue
        blob_id = "legacy:" + hashlib.sha256(
            member.encode("utf-8")).hexdigest()
        source.add(blob_id, member)
        value = FileValue(parts[-1], BlobRef(blob_id, source),
                          sizes.get(member, 0))
        node = result
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return result


def _looks_like_path(value):
    """Whether text is an explicit filesystem path, not an ordinary word.

    Old file pickers stored absolute paths.  A bare text value that happens to
    match a folder name must stay text; only explicit path spellings are
    migration candidates.
    """
    text = str(value or "").strip()
    if not text:
        return False
    expanded = os.path.expanduser(text)
    return (os.path.isabs(expanded) or text.startswith("~")
            or text.startswith("./") or text.startswith("../"))


def _prepare_file_values(value, existing_sizes, entries, sizes, path_source):
    """Normalise file values and collect any bytes a save needs to add.

    Unchanged archive members are reused without reading their bytes.  New or
    edited values, values copied from another project, and legacy path-backed
    values are read once and given a content-hash blob id.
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
        if _is_token(value):
            raise ValueError("An unresolved legacy asset token reached the save.")
        return {key: _prepare_file_values(
            item, existing_sizes, entries, sizes, path_source)
            for key, item in value.items()}

    if isinstance(value, list):
        return [_prepare_file_values(
            item, existing_sizes, entries, sizes, path_source)
            for item in value]

    if isinstance(value, str) and _looks_like_path(value):
        converted = _path_value(value, path_source)
        if converted is not None:
            return _prepare_file_values(
                converted, existing_sizes, entries, sizes, path_source)
    return value


def _prepare_project(data, existing_sizes):
    """Prepare variables and input defaults for the flat file archive."""
    path_source = PathBlobSource()
    entries = {}
    sizes = {}
    prepared = dict(data)
    prepared["variables"] = _prepare_file_values(
        data.get("variables") or {}, existing_sizes, entries, sizes,
        path_source)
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
            if type_name == "file" and isinstance(default, str) \
                    and default.strip():
                expanded = os.path.abspath(os.path.expanduser(default))
                if not os.path.isfile(expanded):
                    raise ValueError(
                        f"The project input '{item.get('name')}' refers to "
                        f"a missing file: {default}")
                default = _path_value(default, path_source)
            elif (type_name in ("folder", "dictionary")
                    and isinstance(default, str) and default.strip()):
                expanded = os.path.abspath(os.path.expanduser(default))
                if os.path.isdir(expanded):
                    # ``folder`` was normalised to ``dictionary`` before this
                    # point. A dictionary input never has a path string as its
                    # valid default, so this can only be the old folder form.
                    default = _path_value(default, path_source)
                elif type_name == "folder" or os.path.isabs(
                        os.path.expanduser(default)) or "/" in default \
                        or "\\" in default:
                    raise ValueError(
                        f"The project input '{item.get('name')}' refers to "
                        f"a missing folder: {default}")
            elif (type_name not in ("file", "folder", "dictionary")
                    and not isinstance(default, (FileValue, dict, list))):
                # An ordinary input default is data, even when the text
                # happens to spell an existing path.
                continue
            item["default"] = _prepare_file_values(
                default, existing_sizes, entries, sizes, path_source)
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
        prefix=".webstudio-", suffix=".tmp", dir=directory)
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
        prefix=".webstudio-", suffix=".tmp", dir=directory)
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


def write_archive(path, data):
    """Write project data using flat ``files/<sha256>`` members."""
    existing_sizes, existing_names, manifest = _cached_existing_members(path)
    has_legacy_assets = any(
        name.startswith("assets/") for name in existing_names)
    prepared, entries, files = _prepare_project(
        data, {} if has_legacy_assets else existing_sizes)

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
    if manifest is None or has_legacy_assets or bad_member:
        _write_file_archive(path, prepared, entries, files)
    else:
        _update_file_archive(
            path, prepared, entries, files, existing_names,
            existing_sizes=existing_sizes, existing_manifest=manifest)
    return path


def _decode_archive_values(value, source, legacy_source, sizes, names):
    if _is_token(value):
        return _legacy_token_value(value, sizes, names, legacy_source)
    if is_file_descriptor(value):
        return FileValue.from_descriptor(value, source)
    if isinstance(value, dict):
        return {key: _decode_archive_values(
            item, source, legacy_source, sizes, names)
            for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_archive_values(
            item, source, legacy_source, sizes, names) for item in value]
    return value


def read_project_json(path):
    """Read only ``project.json`` from an archive, without restoring assets."""
    try:
        with zipfile.ZipFile(path) as archive:
            data = json.loads(archive.read(PROJECT_MEMBER).decode("utf-8"))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"The project archive is damaged: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("The project archive does not contain an object.")
    return data


def read_archive(path):
    """Read a zip project and return ``(data, manifest)``.

    New archives decode ``__webstudio_file__`` descriptors into lazy
    :class:`FileValue` handles and never read the file members.  Archives from
    the old ``assets/`` layout are converted from their member names only.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = list(dict.fromkeys(archive.namelist()))
            sizes = {
                info.filename: info.file_size
                for info in archive.infolist()
            }
            manifest = {}
            if MANIFEST_MEMBER in names:
                manifest = json.loads(
                    archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
            if manifest.get("format") not in (None, ARCHIVE_FORMAT):
                raise ValueError("Not a WebStudio project archive.")
            if PROJECT_MEMBER not in names:
                raise ValueError("The project archive has no project.json.")
            data = json.loads(archive.read(PROJECT_MEMBER).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("The project archive does not contain an object.")
            data["chat"] = read_chat_member(archive, data.get("chat", []))
            source = ProjectBlobStore(path)
            legacy_source = ArchiveMemberBlobSource(path)
            data["variables"] = _decode_archive_values(
                data.get("variables") or {}, source, legacy_source, sizes, names)
            if "inputs" in data:
                data["inputs"] = _decode_archive_values(
                    data["inputs"], source, legacy_source, sizes, names)
            return data, manifest
    except zipfile.BadZipFile as exc:
        raise ValueError(f"The project archive is damaged: {exc}") from exc


def archive_members(path):
    """The member names in an existing archive, or an empty list."""
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return []


__all__ = [
    "ARCHIVE_FORMAT", "ARCHIVE_VERSION", "ASSET_KEY",
    "BACKUP_SUFFIX", "MANIFEST_MEMBER", "PROJECT_MEMBER",
    "archive_members", "is_archive",
    "read_archive", "read_project_json", "write_archive",
]
