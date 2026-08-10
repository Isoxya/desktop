# -*- coding: utf-8 -*-
"""The run's virtual filesystem and the two explicit disk bridges.

Workflow file actions never receive a real disk path.  They read and write
``vfs:///`` paths that live in a scratch directory owned by the current run.
Only :func:`save_to_disk` and :func:`load_from_disk` cross the boundary, and
both interpret user paths as rooted at the home directory.

The scratch directory is an implementation detail: actions, variables and
error messages speak in virtual paths.  It is removed when the next run starts
(or after it becomes stale, if the app was killed).
"""

import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import tempfile
import threading
import time

from webstudio.app.paths import app_runtime_dir

VFS_PREFIX = "vfs:///"
VFS_ROOT = os.path.join(app_runtime_dir(), "run_tmp")
_STALE_AFTER = 24 * 60 * 60
_UNSAFE_RUN_ID = re.compile(r"[^A-Za-z0-9_-]+")
_DELETED = object()

_VFS_BY_RUN = {}
_VFS_LOCK = threading.RLock()


# --------------------------------------------------------------------------- #
# Virtual paths
# --------------------------------------------------------------------------- #
def is_virtual(value):
    """Whether a value names a path inside the run's virtual filesystem."""
    return (isinstance(value, str)
            and (value.startswith("vfs://") or value.startswith("vfs:/")))


def virtual_path(value):
    """Normalise a path to ``vfs:///...``.

    A plain path is treated as virtual too.  That is the important safety
    rule: an action destination can never accidentally become a real path.
    """
    text = str(value or "").strip().replace("\\", "/")
    if text.startswith("vfs://"):
        text = text[len("vfs://"):]
    elif text.startswith("vfs:/"):
        text = text[len("vfs:/"):]
    if text.startswith("~/"):
        text = text[2:]
    parts = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError("A virtual path cannot leave the run folder.")
        parts.append(part)
    return VFS_PREFIX + "/".join(parts)


def virtual_parts(value):
    """The path components below the virtual root."""
    normal = virtual_path(value)
    return [part for part in normal[len(VFS_PREFIX):].split("/") if part]


def virtual_join(base, *names):
    """Join names onto a virtual path, normalising the result."""
    parts = virtual_parts(base)
    for name in names:
        parts.extend(virtual_parts(name))
    return VFS_PREFIX + "/".join(parts)


def virtual_basename(value):
    parts = virtual_parts(value)
    return parts[-1] if parts else ""


def virtual_dirname(value):
    parts = virtual_parts(value)
    return VFS_PREFIX + "/".join(parts[:-1])


def virtual_extension(value):
    return posixpath.splitext(virtual_basename(value))[1]


def virtual_stem(value):
    return posixpath.splitext(virtual_basename(value))[0]


# --------------------------------------------------------------------------- #
# Real-disk paths, rooted at the home directory
# --------------------------------------------------------------------------- #
def home_path(value):
    """Resolve a user-supplied path below the home directory.

    ``/`` means the home directory itself, ``/Documents`` means
    ``~/Documents``, and an absolute path that is already inside the home
    directory is accepted as written.  Anything that would escape the home
    directory is rejected.
    """
    home = os.path.realpath(os.path.expanduser("~"))
    raw = str(value or "").strip()
    if not raw or raw == "/":
        return home
    expanded = os.path.expanduser(raw)
    if os.path.isabs(expanded):
        candidate = os.path.realpath(expanded)
        if candidate != home and not candidate.startswith(home + os.sep):
            candidate = os.path.realpath(
                os.path.join(home, expanded.lstrip(os.sep)))
    else:
        candidate = os.path.realpath(os.path.join(home, expanded))
    if candidate != home and not candidate.startswith(home + os.sep):
        raise ValueError(
            f"'{value}' is outside the home directory.")
    return candidate


def display_home_path(path):
    """Show a real path the way the bridge dialog understands it."""
    home = os.path.realpath(os.path.expanduser("~"))
    absolute = os.path.realpath(path)
    if absolute == home:
        return "/"
    if absolute.startswith(home + os.sep):
        return "/" + os.path.relpath(absolute, home).replace(os.sep, "/")
    return absolute


# --------------------------------------------------------------------------- #
# The filesystem
# --------------------------------------------------------------------------- #
def _safe_run_id(value):
    safe = _UNSAFE_RUN_ID.sub("_", str(value or "default"))[:120]
    return safe if safe not in ("", ".", "..") else "default"


class VirtualFileSystem:
    """One run's scratch tree, addressed through virtual paths."""

    def __init__(self, run_id):
        safe = _safe_run_id(run_id)
        self.run_id = safe
        self.root = os.path.join(VFS_ROOT, safe)
        os.makedirs(self.root, exist_ok=True)
        self._materialized = []

    # -- path mapping ------------------------------------------------------ #
    def begin_legacy_action(self):
        """Forget materialisations from a previous legacy action."""
        self._materialized = []

    def _register_materialized(self, value, virtual):
        for known, path in self._materialized:
            if known is value and path == virtual:
                return
        self._materialized.append((value, virtual))

    def _read_materialized(self, value):
        """Read a file value from the run copy a legacy action changed."""
        from webstudio.variables import FileValue
        entries = [(known, path) for known, path in self._materialized
                   if known is value]
        if not entries:
            return value
        found = False
        for _known, virtual in entries:
            local = self._local_text(virtual)
            if not os.path.isfile(local):
                continue
            found = True
            try:
                with open(local, "rb") as handle:
                    data = handle.read()
                original = value.read_bytes()
            except (OSError, ValueError):
                original = None
            if data != original:
                return FileValue.from_bytes(value.name, data)
        if not found:
            return _DELETED
        return value

    def _add_new_files(self, folder, virtual):
        """Add files a legacy action created inside a materialised folder."""
        from webstudio.variables import FileValue
        root = self._local_text(virtual)
        if not os.path.isdir(root):
            return
        for current, _directories, files in os.walk(root):
            relative = os.path.relpath(current, root).replace(os.sep, "/")
            parts = [part for part in relative.split("/") if part]
            node = folder
            for part in parts:
                child = node.get(part)
                if child is None:
                    child = {}
                    node[part] = child
                if not isinstance(child, dict):
                    node = None
                    break
                node = child
            if node is None:
                continue
            for name in sorted(files):
                if name in node:
                    continue
                path = os.path.join(current, name)
                try:
                    with open(path, "rb") as handle:
                        data = handle.read()
                except OSError:
                    continue
                node[name] = FileValue.from_bytes(name, data)

    def _sync_value(self, value):
        from webstudio.variables import FileValue
        if isinstance(value, FileValue):
            return self._read_materialized(value)
        if isinstance(value, dict):
            for key, item in list(value.items()):
                updated = self._sync_value(item)
                if updated is _DELETED:
                    del value[key]
                elif updated is not item:
                    value[key] = updated
            for known, virtual in self._materialized:
                if known is value:
                    self._add_new_files(value, virtual)
            return value
        if isinstance(value, list):
            for index in range(len(value) - 1, -1, -1):
                item = value[index]
                updated = self._sync_value(item)
                if updated is _DELETED:
                    del value[index]
                elif updated is not item:
                    value[index] = updated
            return value
        return value

    def sync_legacy(self, runtime_vars):
        """Write run-copy changes back to the migrated variable values."""
        for key, value in list(runtime_vars.items()):
            updated = self._sync_value(value)
            if updated is _DELETED:
                del runtime_vars[key]
            elif updated is not value:
                runtime_vars[key] = updated

    # -- path mapping ------------------------------------------------------ #
    def _tree_descriptor(self, value):
        """A stable descriptor for materialising a migrated value tree."""
        from webstudio.variables import FileValue
        if isinstance(value, FileValue):
            return {"file": value.name, "blob": value.blob_id,
                    "size": value.size}
        if isinstance(value, dict):
            return {str(key): self._tree_descriptor(item)
                    for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
        if isinstance(value, (list, tuple)):
            return [self._tree_descriptor(item) for item in value]
        return value

    def _materialize(self, value):
        """Give a migrated file or dictionary a private run path.

        Legacy actions predate file values.  The compatibility shim writes
        them into the run scratch tree under a content-stable name so those
        actions can keep using their path-based implementation without
        exposing the path to variables or the UI.
        """
        from webstudio.variables import FileValue
        if isinstance(value, FileValue):
            virtual = virtual_join(
                "__values__", value.blob_id or "file", value.name)
            path = self._local_text(virtual)
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as handle:
                    with value.open() as source:
                        shutil.copyfileobj(source, handle)
            self._register_materialized(value, virtual)
            return virtual
        if isinstance(value, dict):
            digest = hashlib.sha256(json.dumps(
                self._tree_descriptor(value), sort_keys=True,
                default=str).encode("utf-8")).hexdigest()
            virtual = virtual_join("__values__", digest)
            self._register_materialized(value, virtual)
            self._materialize_dict(value, virtual)
            return virtual
        return value

    def _materialize_dict(self, value, virtual):
        from webstudio.variables import FileValue
        root = self._local_text(virtual)
        os.makedirs(root, exist_ok=True)
        for key, item in value.items():
            safe = str(key).replace("/", "_").replace("\\", "_")
            if not safe or safe in (".", ".."):
                continue
            child = virtual_join(virtual, safe)
            if isinstance(item, dict):
                self._register_materialized(item, child)
                self._materialize_dict(item, child)
                continue
            if isinstance(item, (list, tuple)):
                data = json.dumps(item, ensure_ascii=False,
                                  default=str).encode("utf-8")
                name = child + ("" if os.path.splitext(child)[1] else ".json")
            elif isinstance(item, FileValue):
                source = self._local_text(self._materialize(item))
                target = self._local_text(child)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(source, target)
                self._register_materialized(item, child)
                continue
            else:
                data = (str(item) if isinstance(item, str)
                        else json.dumps(item, ensure_ascii=False,
                                        default=str)).encode("utf-8")
                suffix = ".txt" if isinstance(item, str) else ".json"
                name = child + ("" if os.path.splitext(child)[1] else suffix)
            os.makedirs(os.path.dirname(self._local_text(name)), exist_ok=True)
            with open(self._local_text(name), "wb") as handle:
                handle.write(data)

    def _local_text(self, value):
        parts = virtual_parts(value)
        path = os.path.join(self.root, *parts) if parts else self.root
        root = os.path.abspath(self.root)
        absolute = os.path.abspath(path)
        if absolute != root and not absolute.startswith(root + os.sep):
            raise ValueError("A virtual path cannot leave the run folder.")
        return absolute

    def local(self, value):
        """The sandbox path behind a virtual path."""
        value = self._materialize(value)
        parts = virtual_parts(value)
        path = os.path.join(self.root, *parts) if parts else self.root
        # Defence in depth: a normalised virtual path cannot escape.
        root = os.path.abspath(self.root)
        absolute = os.path.abspath(path)
        if absolute != root and not absolute.startswith(root + os.sep):
            raise ValueError("A virtual path cannot leave the run folder.")
        return absolute

    def source(self, value):
        """The real path to read from a virtual or read-only real value."""
        value = self._materialize(value)
        if is_virtual(value):
            return self.local(value)
        return os.path.abspath(os.path.expanduser(str(value or "")))

    def virtualize(self, value):
        return virtual_path(value)

    def runtime_path(self, value, copy=False):
        """A writable run path, copying a real asset on first access.

        Virtual paths pass through.  A real absolute path is mapped to a
        stable run location; when ``copy`` is true its content is copied
        there before the caller modifies it.  A real project asset therefore
        stays read-only while append/delete/rename operate on a run copy.
        """
        value = self._materialize(value)
        if is_virtual(value):
            return virtual_path(value)
        text = str(value or "").strip()
        expanded = os.path.expanduser(text)
        if not os.path.isabs(expanded):
            return virtual_path(text)
        real = os.path.abspath(expanded)
        if not os.path.exists(real):
            return virtual_path(text)
        digest = hashlib.sha256(real.encode("utf-8")).hexdigest()[:16]
        destination = virtual_join(
            "__imports__", digest,
            os.path.basename(real.rstrip(os.sep)) or "asset")
        if copy and not self.exists(destination):
            target = self.local(destination)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.isdir(real):
                shutil.copytree(real, target)
            else:
                shutil.copy2(real, target)
        return destination

    def runtime_read_path(self, value):
        """A read source, preferring a run copy of a modified real asset."""
        value = self._materialize(value)
        if is_virtual(value):
            return virtual_path(value)
        text = str(value or "").strip()
        expanded = os.path.expanduser(text)
        if os.path.isabs(expanded) and os.path.exists(expanded):
            candidate = self.runtime_path(value)
            if self.exists(candidate):
                return candidate
            return text
        return self.source_or_virtual(value)

    def source_or_virtual(self, value):
        """A read source: a real project asset or a run path.

        A plain name that does not exist on disk is treated as a run path,
        so ``List_Folder`` understands ``reports`` inside the sandbox.
        """
        value = self._materialize(value)
        if is_virtual(value):
            return virtual_path(value)
        text = str(value or "")
        expanded = os.path.expanduser(text)
        if os.path.isabs(expanded) and os.path.exists(expanded):
            return text
        return virtual_path(text)

    # -- information ------------------------------------------------------- #
    def exists(self, value):
        return os.path.exists(self.source(value))

    def isfile(self, value):
        return os.path.isfile(self.source(value))

    def isdir(self, value):
        return os.path.isdir(self.source(value))

    def listdir(self, value):
        path = self.source(value)
        names = os.listdir(path)
        base = self.virtualize(value)
        return [virtual_join(base, name) for name in names]

    def info(self, value):
        path = self.source(value)
        try:
            result = os.stat(path)
        except OSError:
            return {
                "path": self.virtualize(value) if is_virtual(value) else path,
                "exists": False,
            }
        return {
            "path": self.virtualize(value) if is_virtual(value) else path,
            "exists": True,
            "name": os.path.basename(path.rstrip(os.sep)),
            "is_file": stat.S_ISREG(result.st_mode),
            "is_folder": stat.S_ISDIR(result.st_mode),
            "size": int(result.st_size),
            "modified": time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(result.st_mtime)),
        }

    # -- reading and writing ---------------------------------------------- #
    def read_bytes(self, value):
        with open(self.source(value), "rb") as handle:
            return handle.read()

    def read_text(self, value, encoding="utf-8"):
        with open(self.source(value), "r", encoding=encoding) as handle:
            return handle.read()

    def write_text(self, value, text, encoding="utf-8"):
        path = self.local(value)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_bytes(path, str(text).encode(encoding))
        return self.virtualize(value)

    def write_bytes(self, value, data):
        path = self.local(value)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_bytes(path, bytes(data))
        return self.virtualize(value)

    def append_text(self, value, text, encoding="utf-8"):
        path = self.local(value)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        existing = b""
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                existing = handle.read()
        atomic_write_bytes(path, existing + str(text).encode(encoding))
        return self.virtualize(value)

    def mkdir(self, value):
        path = self.local(value)
        os.makedirs(path, exist_ok=True)
        return self.virtualize(value)

    def copy(self, source, destination):
        source_path = self.source(source)
        destination_path = self.local(destination)
        if os.path.isdir(destination_path):
            destination_path = os.path.join(
                destination_path, os.path.basename(source_path.rstrip(os.sep)))
        os.makedirs(os.path.dirname(destination_path), exist_ok=True)
        if os.path.isdir(source_path):
            shutil.copytree(source_path, destination_path)
        else:
            shutil.copy2(source_path, destination_path)
        return self.virtualize(destination)

    def move(self, source, destination):
        if not is_virtual(source):
            raise PermissionError(
                "Runtime file actions cannot move or edit files outside the run.")
        source_path = self.local(source)
        destination_path = self.local(destination)
        os.makedirs(os.path.dirname(destination_path), exist_ok=True)
        shutil.move(source_path, destination_path)
        return self.virtualize(destination)

    def delete(self, value, recursive=False):
        if not is_virtual(value):
            raise PermissionError(
                "Runtime file actions cannot delete files outside the run.")
        path = self.local(value)
        if os.path.isdir(path):
            if not recursive:
                raise IsADirectoryError(
                    f"'{value}' is a folder. Enable recursive delete first.")
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
        else:
            raise FileNotFoundError(f"'{value}' does not exist.")
        return self.virtualize(value)

    def entries(self, folder, pattern="", recursive=False,
                include_folders=False):
        """Paths below a folder, in natural name order.

        A real folder is a read-only project asset, so its children stay real
        paths.  A virtual folder returns virtual paths.
        """
        from webstudio.utils.text import natural_sort_key
        folder = self._materialize(folder)
        virtual = is_virtual(folder)
        base = virtual_path(folder) if virtual else os.path.abspath(
            os.path.expanduser(str(folder or "")))
        root = self.source(folder)
        if not os.path.isdir(root):
            raise NotADirectoryError(f"'{folder}' is not a folder.")
        found = []
        if recursive:
            for current, dirs, files in os.walk(root):
                dirs.sort(key=natural_sort_key)
                files.sort(key=natural_sort_key)
                relative = os.path.relpath(current, root)
                if include_folders and relative != ".":
                    parts = relative.split(os.sep)
                    found.append(
                        virtual_join(base, *parts) if virtual
                        else os.path.join(base, *parts))
                for name in files:
                    if relative == ".":
                        candidate = (
                            virtual_join(base, name) if virtual
                            else os.path.join(base, name))
                    else:
                        parts = relative.split(os.sep) + [name]
                        candidate = (
                            virtual_join(base, *parts) if virtual
                            else os.path.join(base, *parts))
                    found.append(candidate)
        else:
            for name in os.listdir(root):
                if not include_folders and os.path.isdir(
                        os.path.join(root, name)):
                    continue
                found.append(
                    virtual_join(base, name) if virtual
                    else os.path.join(base, name))
        if pattern:
            import fnmatch
            found = [
                item for item in found
                if fnmatch.fnmatch(os.path.basename(item), str(pattern))]
        found.sort(key=lambda item: natural_sort_key(os.path.basename(item)))
        return found

    # -- the two disk bridges --------------------------------------------- #
    def import_from_disk(self, source):
        """Copy a real file/folder into the run and return its virtual path."""
        real = os.path.abspath(os.path.expanduser(str(source or "")))
        if not (os.path.isfile(real) or os.path.isdir(real)):
            raise FileNotFoundError(f"'{source}' does not exist.")
        name = os.path.basename(real.rstrip(os.sep)) or "imported"
        destination = _unique_virtual(self, virtual_join("imports", name))
        target = self.local(destination)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(real):
            shutil.copytree(real, target)
        else:
            shutil.copy2(real, target)
        return destination

    def export_to_disk(self, source, destination, on_exists="Error"):
        """Copy a run file/folder out to the user's home tree.

        Existing files are never edited or overwritten.  ``on_exists`` is one
        of ``Error``, ``Rename`` or ``Skip``.
        """
        source_path = self.source(source)
        if not (os.path.isfile(source_path) or os.path.isdir(source_path)):
            raise FileNotFoundError(f"'{source}' does not exist.")
        target = home_path(destination)
        if os.path.isdir(target):
            target = os.path.join(
                target, os.path.basename(source_path.rstrip(os.sep)))

        if os.path.exists(target):
            choice = str(on_exists or "Error").strip().lower()
            if choice == "skip":
                return target
            if choice == "rename":
                target = _unique_real(target)
            else:
                raise FileExistsError(
                    f"'{display_home_path(target)}' already exists. "
                    "Save_to_Disk never overwrites or edits a disk file.")

        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(source_path):
            temporary = tempfile.mkdtemp(
                prefix=".webstudio-export-", dir=os.path.dirname(target))
            try:
                shutil.copytree(
                    source_path, temporary, dirs_exist_ok=True)
                os.replace(temporary, target)
                temporary = None
            finally:
                if temporary is not None:
                    shutil.rmtree(temporary, ignore_errors=True)
        else:
            atomic_copy(source_path, target)
        return target


def _unique_virtual(vfs, candidate):
    if not vfs.exists(candidate):
        return candidate
    stem, extension = os.path.splitext(candidate)
    index = 2
    while True:
        proposal = f"{stem} ({index}){extension}"
        if not vfs.exists(proposal):
            return proposal
        index += 1


def _unique_real(path):
    stem, extension = os.path.splitext(path)
    index = 2
    while True:
        proposal = f"{stem} ({index}){extension}"
        if not os.path.exists(proposal):
            return proposal
        index += 1


def atomic_write_bytes(path, data, encoding=None):
    """Write bytes so a crash cannot leave a half-written run file."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".webstudio-vfs-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def atomic_copy(source, destination):
    """Create ``destination`` atomically from ``source``."""
    directory = os.path.dirname(os.path.abspath(destination))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".webstudio-vfs-", suffix=".tmp", dir=directory)
    os.close(fd)
    try:
        shutil.copy2(source, temporary)
        with open(temporary, "rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


# --------------------------------------------------------------------------- #
# One filesystem per run
# --------------------------------------------------------------------------- #
def for_run(run_id):
    """The virtual filesystem for a run, created on first use."""
    key = str(run_id or "default")
    with _VFS_LOCK:
        vfs = _VFS_BY_RUN.get(key)
        if vfs is None:
            cleanup_stale()
            vfs = VirtualFileSystem(key)
            _VFS_BY_RUN[key] = vfs
        return vfs


def cleanup_run(run_id):
    """Remove one run's scratch tree, if it is no longer active."""
    key = str(run_id or "default")
    with _VFS_LOCK:
        vfs = _VFS_BY_RUN.pop(key, None)
        if vfs is None:
            root = os.path.join(VFS_ROOT, _safe_run_id(key))
        else:
            root = vfs.root
    shutil.rmtree(root, ignore_errors=True)


def cleanup_stale(now=None):
    """Remove scratch trees left by earlier runs or a crash."""
    if not os.path.isdir(VFS_ROOT):
        return
    cutoff = (time.time() if now is None else now) - _STALE_AFTER
    with _VFS_LOCK:
        active = {vfs.root for vfs in _VFS_BY_RUN.values()}
        try:
            names = os.listdir(VFS_ROOT)
        except OSError:
            return
        for name in names:
            path = os.path.join(VFS_ROOT, name)
            if path in active:
                continue
            try:
                if os.path.getmtime(path) < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                continue


__all__ = [
    "VFS_PREFIX", "VFS_ROOT", "VirtualFileSystem", "is_virtual",
    "virtual_path", "virtual_parts", "virtual_join", "virtual_basename",
    "virtual_dirname", "virtual_extension", "virtual_stem", "home_path",
    "display_home_path", "for_run", "cleanup_run", "cleanup_stale",
]
