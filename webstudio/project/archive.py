# -*- coding: utf-8 -*-
"""The zip-based project container and its file/folder assets.

A current ``.webstudio`` file is a zip archive with ``project.json`` at its
root.  Legacy project files are still plain JSON and are detected by their
first bytes, so old work keeps opening while every new save uses the archive.

File and folder variables are stored as string paths.  Choosing one copies it
into the project's private asset cache at once; when the project is written,
that copy is stored in ``assets/`` and replaced by a small token.  Loading
extracts the assets again and puts a working path back into the variable.  That
keeps a project portable without changing how variables are edited or used by
actions.

Saving an unchanged project only appends a fresh ``project.json``,
``manifest.json`` and, when needed, ``chat.json`` to a copy-on-write clone
of the archive.  The large asset members are never read or recompressed.
"""

import copy
import hashlib
import json
import os
import shutil
import tempfile
import time
import warnings
import zipfile

from webstudio.app.paths import app_cache_dir
from webstudio.project.chat_archive import read_chat_member, update_chat_member, write_chat_member
from webstudio.utils.files import clone_file

ARCHIVE_FORMAT = "webstudio-project"
ARCHIVE_VERSION = 1
PROJECT_MEMBER = "project.json"
MANIFEST_MEMBER = "manifest.json"
ASSET_KEY = "__webstudio_asset__"
ASSET_ROOT = os.path.join(app_cache_dir(), "project_assets")
INPUT_ASSET_TYPES = ("file", "folder")
BACKUP_SUFFIX = ".bak"


def is_archive(path):
    """Whether ``path`` starts with a zip local-file header."""
    try:
        with open(path, "rb") as handle:
            return handle.read(4) in (b"PK\x03\x04", b"PK\x05\x06")
    except OSError:
        return False


def asset_root(project_path):
    """The directory where one project's archived assets are unpacked."""
    absolute = os.path.abspath(os.path.expanduser(str(project_path or "")))
    digest = hashlib.sha256(absolute.encode("utf-8")).hexdigest()[:20]
    return os.path.join(ASSET_ROOT, digest)


def _token(relative, kind):
    return {ASSET_KEY: relative, "kind": kind}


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


def _asset_files(path):
    """``(relative, full_path)`` for a file, or every file under a folder."""
    path = os.path.abspath(os.path.expanduser(str(path)))
    if os.path.isfile(path):
        yield "", path
        return
    if not os.path.isdir(path):
        return
    for root, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(root, name)
            relative = os.path.relpath(full, path).replace(os.sep, "/")
            yield relative, full


def _stat_entry(source, member, owned):
    """Metadata for an asset member without reading its contents."""
    try:
        info = os.stat(source)
    except OSError:
        return None
    return {
        "member": _safe_relative(member),
        "source": source,
        "size": info.st_size,
        "mtime_ns": info.st_mtime_ns,
        "owned": owned,
    }


def _plan_assets(variables, project_path, inputs=None):
    """Map existing paths to archive tokens and describe their zip members.

    ``entries`` holds one record per file to write.  ``folders`` records the
    exact member set expected for each folder so a stale file left in an old
    archive is detected and removed by a full rebuild.
    """
    result = copy.deepcopy(variables)
    prepared_inputs = _input_defaults(inputs)
    entries = []
    folders = {}
    seen = {}
    root = os.path.abspath(asset_root(project_path))
    home = os.path.abspath(os.path.expanduser("~"))

    def relative_for(expanded):
        if expanded == root:
            return None
        prefix = root + os.sep
        if expanded.startswith(prefix):
            relative = os.path.relpath(expanded, root).replace(os.sep, "/")
            return _safe_relative(relative), True
        digest = hashlib.sha256(expanded.encode("utf-8")).hexdigest()[:16]
        base = os.path.basename(expanded.rstrip(os.sep)) or "asset"
        return _safe_relative(f"assets/{digest}/{base}"), False

    def register(expanded):
        if expanded in seen:
            return copy.deepcopy(seen[expanded])
        planned = relative_for(expanded)
        if planned is None:
            return None
        relative, owned = planned
        kind = "folder" if os.path.isdir(expanded) else "file"
        if kind == "file":
            entry = _stat_entry(expanded, relative, owned)
            if entry is None:
                return None
            entries.append(entry)
        else:
            expected = set()
            found_file = False
            for suffix, full in _asset_files(expanded):
                member = relative if not suffix else relative + "/" + suffix
                entry = _stat_entry(full, member, owned)
                if entry is None:
                    continue
                entries.append(entry)
                expected.add(entry["member"])
                found_file = True
            if not found_file:
                member = relative + "/.keep"
                entries.append({
                    "member": member,
                    "source": None,
                    "size": 0,
                    "mtime_ns": 0,
                    "owned": owned,
                })
                expected.add(member)
            folders[relative] = expected
        token = _token(relative, kind)
        seen[expanded] = token
        return copy.deepcopy(token)

    def visit(node):
        if isinstance(node, dict):
            if _is_token(node):
                return node
            return {key: visit(value) for key, value in node.items()}
        if isinstance(node, list):
            return [visit(value) for value in node]
        if not isinstance(node, str):
            return node
        text = node.strip()
        if not text:
            return node
        expanded = os.path.abspath(os.path.expanduser(text))
        if not (os.path.isfile(expanded) or os.path.isdir(expanded)):
            return node
        # Never vacuum a whole filesystem or a parent of the home directory
        # into a project because a text variable happened to hold "/", "~",
        # or "/home".
        if (expanded == os.path.abspath(os.sep) or expanded == home
                or home.startswith(expanded + os.sep)):
            return node
        token = register(expanded)
        return node if token is None else token

    result = visit(result)
    prepared_inputs = visit(prepared_inputs)
    return result, prepared_inputs, entries, folders


def collect_assets(variables, project_path):
    """Return ``(variables, members)`` with existing paths replaced by tokens.

    Only strings that name an existing file or folder are treated as assets.
    Text that merely looks like a path stays text, so ordinary values are not
    copied by mistake.  The returned members carry bytes and are intended for
    callers that really need them; ``write_archive`` streams files instead.
    """
    prepared, _defaults, entries, _folders = _plan_assets(
        variables, project_path)
    members = []
    for entry in entries:
        source = entry["source"]
        if source is None:
            members.append((entry["member"], b""))
            continue
        try:
            with open(source, "rb") as handle:
                members.append((entry["member"], handle.read()))
        except OSError:
            # A file may disappear while a folder is being archived.  The
            # rest of the project is still worth saving.
            continue
    return prepared, members


def _input_defaults(inputs):
    """File and folder defaults keyed by their position in the input list."""
    defaults = {}
    if not isinstance(inputs, list):
        return defaults
    for index, item in enumerate(inputs):
        if (isinstance(item, dict)
                and item.get("type") in INPUT_ASSET_TYPES
                and isinstance(item.get("default"), (str, dict))):
            defaults[str(index)] = item["default"]
    return defaults


def _apply_input_defaults(inputs, defaults):
    """Put restored asset paths back into file and folder input defaults."""
    if not isinstance(inputs, list):
        return
    for index, item in enumerate(inputs):
        if (isinstance(item, dict)
                and item.get("type") in INPUT_ASSET_TYPES
                and str(index) in defaults):
            item["default"] = defaults[str(index)]


def restore_assets(data, project_path, archive, manifest=None):
    """Put working paths back into variables and unpack their contents."""
    root = asset_root(project_path)
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)
    names = list(dict.fromkeys(archive.namelist()))
    timestamps = {}
    if isinstance(manifest, dict):
        for item in manifest.get("assets") or []:
            if not isinstance(item, dict) or not isinstance(item.get("member"), str):
                continue
            stamp = item.get("mtime_ns")
            if isinstance(stamp, int) and not isinstance(stamp, bool) and stamp > 0:
                timestamps[item["member"]] = stamp

    def extract_member(relative, destination):
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        with archive.open(relative) as source, open(destination, "wb") as target:
            shutil.copyfileobj(source, target)
        stamp = timestamps.get(relative)
        if stamp is not None:
            try:
                os.utime(destination, ns=(stamp, stamp))
            except OSError:
                pass

    def visit(node):
        if _is_token(node):
            relative = _safe_relative(node[ASSET_KEY])
            destination = os.path.join(root, *relative.split("/"))
            if node["kind"] == "folder":
                os.makedirs(destination, exist_ok=True)
                prefix = relative + "/"
                for name in names:
                    if not name.startswith(prefix) or name.endswith("/"):
                        continue
                    tail = _safe_relative(name[len(prefix):])
                    if tail == ".keep":
                        continue
                    extract_member(name, os.path.join(destination, *tail.split("/")))
            else:
                if relative in names:
                    extract_member(relative, destination)
            return destination
        if isinstance(node, dict):
            return {key: visit(value) for key, value in node.items()}
        if isinstance(node, list):
            return [visit(value) for value in node]
        return node
    restored = visit(data)
    if not any(name.startswith("assets/") for name in names):
        shutil.rmtree(root, ignore_errors=True)
    return restored


def _asset_index(entries):
    """A stable description of every asset member, used to detect changes."""
    indexed = {}
    for entry in entries:
        indexed[entry["member"]] = {
            "member": entry["member"],
            "size": entry["size"],
            "mtime_ns": entry["mtime_ns"],
            "owned": bool(entry["owned"]),
        }
    return [indexed[name] for name in sorted(indexed)]


def _index_matches(indexed, entries):
    """Compare an old asset index without rebuilding or hashing assets.

    Extraction restores each file's archived timestamp, so the ordinary case
    sees identical metadata after a load.  A changed timestamp means the user
    edited an extracted asset and the archive must be rebuilt.
    """
    if not isinstance(indexed, list):
        return False
    old_by_name = {}
    for item in indexed:
        if not isinstance(item, dict) or not isinstance(item.get("member"), str):
            return False
        old_by_name[item["member"]] = item
    current = {
        entry["member"]: entry
        for entry in entries
    }
    if old_by_name.keys() != current.keys():
        return False
    for name, entry in current.items():
        old = old_by_name[name]
        if old.get("size") != entry["size"]:
            return False
        if old.get("mtime_ns") != entry["mtime_ns"]:
            return False
    return True


def _manifest(data, entries, extra=None):
    manifest = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "schema_version": data.get("schema_version"),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "assets": _asset_index(entries),
    }
    if extra:
        manifest.update(extra)
    return manifest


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


def _write_archive(path, data, entries, backup=True, manifest_extra=None):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".webstudio-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
                manifest = _manifest(data, entries, manifest_extra)
                chat = data.pop("chat", [])
                manifest["has_chat"] = bool(chat)
                archive.writestr(
                    MANIFEST_MEMBER,
                    json.dumps(manifest, indent=2).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr(
                    PROJECT_MEMBER,
                    json.dumps(data, indent=4).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                write_chat_member(archive, chat)
                for entry in entries:
                    name = _safe_relative(entry["member"])
                    source = entry["source"]
                    if source is None:
                        archive.writestr(
                            name, b"", compress_type=zipfile.ZIP_STORED)
                    else:
                        archive.write(
                            source, name, compress_type=zipfile.ZIP_STORED)
            handle.flush()
            os.fsync(handle.fileno())
        if backup:
            _link_backup(path)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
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


def _archive_matches(manifest, infos, names, entries, folders):
    """Whether an existing archive already holds exactly these assets."""
    by_name = {}
    for info in infos:
        by_name[info.filename] = info
    for entry in entries:
        info = by_name.get(entry["member"])
        if info is None or info.file_size != entry["size"]:
            return False
    expected_assets = {entry["member"] for entry in entries}
    actual_assets = {
        name for name in names
        if name.startswith("assets/") and not name.endswith("/")
    }
    if actual_assets != expected_assets:
        return False
    for relative, expected in folders.items():
        prefix = relative + "/"
        actual = {
            name for name in names
            if name.startswith(prefix) and not name.endswith("/")
        }
        if actual != expected:
            return False
    indexed = manifest.get("assets")
    if isinstance(indexed, list):
        return _index_matches(indexed, entries)
    # Archives written before the index existed have matching sizes and
    # member sets; the first incremental save adds the index.
    return True


def _update_archive(path, data, entries, backup=True, manifest_extra=None):
    """Append a changed project/manifest to a copy-on-write clone."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, temporary = tempfile.mkstemp(
        prefix=".webstudio-", suffix=".tmp", dir=directory)
    os.close(fd)
    try:
        clone_file(path, temporary)
        with zipfile.ZipFile(temporary, "a", zipfile.ZIP_DEFLATED) as archive:
            manifest = _manifest(data, entries, manifest_extra)
            chat = data.pop("chat", [])
            manifest["has_chat"] = bool(chat)
            # Replacing a member means writing a second entry with the same
            # name.  Readers use the last one; the warning is expected.
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore", message="Duplicate name", category=UserWarning)
                archive.writestr(
                    PROJECT_MEMBER,
                    json.dumps(data, indent=4).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
                update_chat_member(archive, chat)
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
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass


def write_archive(path, data):
    """Write project data as a zip project, collecting file/folder assets."""
    prepared = copy.deepcopy(data)
    variables, defaults, entries, folders = _plan_assets(
        prepared.get("variables") or {}, path, prepared.get("inputs"))
    prepared["variables"] = variables
    _apply_input_defaults(prepared.get("inputs"), defaults)
    snapshot = _zip_snapshot(path)
    if snapshot is not None:
        manifest, infos, names = snapshot
        if _archive_matches(manifest, infos, names, entries, folders):
            _update_archive(path, prepared, entries)
            return path
    _write_archive(path, prepared, entries)
    return path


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
    """Read a zip project and return ``(data, manifest)``."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = list(dict.fromkeys(archive.namelist()))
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
            payload = {
                "variables": data.get("variables") or {},
                "inputs": _input_defaults(data.get("inputs")),
            }
            restored = restore_assets(payload, path, archive, manifest)
            data["variables"] = restored["variables"]
            _apply_input_defaults(data.get("inputs"), restored["inputs"])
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
    "ARCHIVE_FORMAT", "ARCHIVE_VERSION", "ASSET_KEY", "ASSET_ROOT",
    "BACKUP_SUFFIX", "INPUT_ASSET_TYPES", "MANIFEST_MEMBER", "PROJECT_MEMBER",
    "archive_members", "asset_root", "collect_assets", "is_archive",
    "read_archive", "read_project_json", "restore_assets", "write_archive",
]
