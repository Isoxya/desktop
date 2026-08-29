# -*- coding: utf-8 -*-
"""Lazy file values and the blob sources that back them.

A :class:`FileValue` is a handle to immutable bytes, not the bytes themselves.
Opening a project creates handles from the archive's ``files/<sha256>`` index;
the archive member is read only when an action, preview, or save needs it.

The important rule is that a file value never carries a user-visible path.
Paths belong to the explicit disk boundary (``Load_from_Disk`` /
``Save_to_Disk``) and to migration-only sources.
"""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import zipfile
from dataclasses import dataclass, field, replace
from typing import BinaryIO, Protocol, runtime_checkable

FILE_DESCRIPTOR_KEY = "__webstudio_file__"
BLOB_MEMBER_ROOT = "files"
CHUNK_SIZE = 1024 * 1024


class BlobError(FileNotFoundError):
    """A blob could not be resolved."""


class BlobMissingError(BlobError):
    """No source can supply the requested blob."""


class BlobIntegrityError(OSError):
    """The bytes read do not match the blob's content hash."""


def _content_id(data):
    return hashlib.sha256(data).hexdigest()


def _is_hash_id(blob_id):
    text = str(blob_id or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def _file_size(path):
    return os.stat(path).st_size


@runtime_checkable
class BlobSource(Protocol):
    """The minimal interface a blob source must provide."""

    def open(self, blob_id: str) -> BinaryIO:
        """Open one blob for binary streaming."""

    def read(self, blob_id: str) -> bytes:
        """Read one blob into memory."""

    def exists(self, blob_id: str) -> bool:
        """Whether this source can supply the blob."""

    def is_loaded(self, blob_id: str) -> bool:
        """Whether the source already holds the bytes locally."""


class MemoryBlob:
    """Blob source for bytes created or edited during the current session."""

    def __init__(self, blobs=None):
        self._blobs = dict(blobs or {})

    def put(self, data):
        data = bytes(data)
        blob_id = _content_id(data)
        self._blobs[blob_id] = data
        return blob_id

    def open(self, blob_id):
        return io.BytesIO(self.read(blob_id))

    def read(self, blob_id):
        try:
            return self._blobs[blob_id]
        except KeyError as exc:
            raise BlobMissingError(blob_id) from exc

    def exists(self, blob_id):
        return blob_id in self._blobs

    def is_loaded(self, blob_id):
        return blob_id in self._blobs

    def __len__(self):
        return len(self._blobs)


class PathBlobSource:
    """Migration-only source that reads blobs from real filesystem paths.

    The mapping is intentionally private and short-lived.  New values created
    by the application use :class:`MemoryBlob`, :class:`BlobCache`, or an
    archive-backed source instead.
    """

    def __init__(self, paths=None):
        self._paths = dict(paths or {})

    def add(self, path, blob_id=None):
        path = os.path.abspath(os.path.expanduser(str(path)))
        if blob_id is None:
            digest = hashlib.sha256()
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
                    digest.update(chunk)
            blob_id = digest.hexdigest()
        self._paths[blob_id] = path
        return blob_id

    def open(self, blob_id):
        try:
            return open(self._paths[blob_id], "rb")
        except KeyError as exc:
            raise BlobMissingError(blob_id) from exc
        except OSError as exc:
            raise BlobMissingError(blob_id) from exc

    def read(self, blob_id):
        with self.open(blob_id) as handle:
            return handle.read()

    def exists(self, blob_id):
        path = self._paths.get(blob_id)
        return bool(path and os.path.isfile(path))

    def is_loaded(self, blob_id):
        return False


class BlobCache:
    """Flat ``blobs/<sha256>`` cache under an application or run directory."""

    def __init__(self, directory):
        self.directory = os.path.abspath(os.path.expanduser(str(directory)))

    def path_for(self, blob_id):
        return os.path.join(self.directory, str(blob_id))

    def put(self, data):
        data = bytes(data)
        blob_id = _content_id(data)
        os.makedirs(self.directory, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=".blob-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path_for(blob_id))
            temporary = None
        finally:
            if temporary is not None:
                try:
                    os.remove(temporary)
                except OSError:
                    pass
        return blob_id

    def put_path(self, path):
        """Copy a real file into the cache without loading it into memory."""
        digest = hashlib.sha256()
        os.makedirs(self.directory, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=".blob-", suffix=".tmp", dir=self.directory)
        try:
            with open(path, "rb") as source, os.fdopen(fd, "wb") as target:
                for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
                    digest.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            blob_id = digest.hexdigest()
            os.replace(temporary, self.path_for(blob_id))
            temporary = None
            return blob_id
        finally:
            if temporary is not None:
                try:
                    os.remove(temporary)
                except OSError:
                    pass

    def open(self, blob_id):
        try:
            return open(self.path_for(blob_id), "rb")
        except OSError as exc:
            raise BlobMissingError(blob_id) from exc

    def read(self, blob_id):
        with self.open(blob_id) as handle:
            return handle.read()

    def exists(self, blob_id):
        return os.path.isfile(self.path_for(blob_id))

    def is_loaded(self, blob_id):
        return self.exists(blob_id)


class RunBlobStore(BlobCache):
    """Flat run-scoped cache for downloads, screenshots, and journal recovery."""


class _ZipStream:
    """A stream that closes its archive when the caller closes the member."""

    def __init__(self, archive, member):
        self._archive = archive
        self._member = member

    def read(self, size=-1):
        return self._member.read(size)

    def readinto(self, buffer):
        return self._member.readinto(buffer)

    def seek(self, offset, whence=0):
        return self._member.seek(offset, whence)

    def tell(self):
        return self._member.tell()

    def close(self):
        try:
            self._member.close()
        finally:
            self._archive.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False


class ProjectBlobStore:
    """Read ``files/<sha256>`` members from a project archive on demand."""

    def __init__(self, path):
        self.path = os.path.abspath(os.path.expanduser(str(path)))

    @staticmethod
    def member_name(blob_id):
        return f"{BLOB_MEMBER_ROOT}/{blob_id}"

    def open(self, blob_id):
        try:
            archive = zipfile.ZipFile(self.path)
            member = archive.open(self.member_name(blob_id))
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise BlobMissingError(blob_id) from exc
        return _ZipStream(archive, member)

    def read(self, blob_id):
        with self.open(blob_id) as handle:
            return handle.read()

    def exists(self, blob_id):
        try:
            with zipfile.ZipFile(self.path) as archive:
                return self.member_name(blob_id) in archive.namelist()
        except (OSError, zipfile.BadZipFile):
            return False

    def is_loaded(self, blob_id):
        return False


class ArchiveMemberBlobSource:
    """Read arbitrary archive members through a blob-id mapping.

    This is used only while converting archives written before the flat
    ``files/<sha256>`` layout existed.
    """

    def __init__(self, path, members=None):
        self.path = os.path.abspath(os.path.expanduser(str(path)))
        self.members = dict(members or {})

    def add(self, blob_id, member):
        self.members[blob_id] = member
        return blob_id

    def open(self, blob_id):
        member = self.members.get(blob_id)
        if member is None:
            raise BlobMissingError(blob_id)
        try:
            archive = zipfile.ZipFile(self.path)
            handle = archive.open(member)
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise BlobMissingError(blob_id) from exc
        return _ZipStream(archive, handle)

    def read(self, blob_id):
        with self.open(blob_id) as handle:
            return handle.read()

    def exists(self, blob_id):
        member = self.members.get(blob_id)
        if member is None:
            return False
        try:
            with zipfile.ZipFile(self.path) as archive:
                return member in archive.namelist()
        except (OSError, zipfile.BadZipFile):
            return False

    def is_loaded(self, blob_id):
        return False


class BlobResolver:
    """Resolve a blob through sources in order: memory, cache, archive."""

    def __init__(self, *sources):
        self.sources = tuple(source for source in sources if source is not None)

    def open(self, blob_id):
        for source in self.sources:
            if source.exists(blob_id):
                return source.open(blob_id)
        raise BlobMissingError(blob_id)

    def read(self, blob_id):
        for source in self.sources:
            if source.exists(blob_id):
                return source.read(blob_id)
        raise BlobMissingError(blob_id)

    def exists(self, blob_id):
        return any(source.exists(blob_id) for source in self.sources)

    def is_loaded(self, blob_id):
        return any(source.is_loaded(blob_id) for source in self.sources)


@dataclass(frozen=True, slots=True)
class BlobRef:
    """An immutable content id plus the source that can supply its bytes."""

    blob_id: str
    source: BlobSource | None = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        if not str(self.blob_id or "").strip():
            raise ValueError("A blob reference needs a blob id.")

    def open(self):
        if self.source is None:
            raise BlobMissingError(self.blob_id)
        return self.source.open(self.blob_id)

    def read(self):
        if self.source is None:
            raise BlobMissingError(self.blob_id)
        data = self.source.read(self.blob_id)
        if _is_hash_id(self.blob_id):
            actual = _content_id(data)
            if actual != self.blob_id:
                raise BlobIntegrityError(
                    f"Blob {self.blob_id} is damaged or has changed.")
        return data

    @property
    def is_loaded(self):
        return bool(self.source is not None
                    and self.source.is_loaded(self.blob_id))

    def with_source(self, source):
        return replace(self, source=source)

    def __deepcopy__(self, memo):
        return self


@dataclass(frozen=True, slots=True)
class FileValue:
    """A lazy, immutable file handle stored as an ordinary variable value."""

    name: str
    blob: BlobRef
    size: int

    def __post_init__(self):
        name = str(self.name or "")
        size = int(self.size)
        if size < 0:
            raise ValueError("A file value cannot have a negative size.")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "size", size)

    @classmethod
    def from_bytes(cls, name, data, source=None):
        data = bytes(data)
        if source is None:
            source = MemoryBlob()
        if not hasattr(source, "put"):
            raise TypeError("A blob source used for new bytes must support put().")
        blob_id = source.put(data)
        return cls(str(name or "file"), BlobRef(blob_id, source), len(data))

    @classmethod
    def from_text(cls, name, text, encoding="utf-8"):
        return cls.from_bytes(name, str(text).encode(encoding))

    @classmethod
    def from_path(cls, name, path, source=None):
        """Create a migration-only value backed by a real file path."""
        path = os.path.abspath(os.path.expanduser(str(path)))
        if not os.path.isfile(path):
            raise BlobMissingError(path)
        source = source or PathBlobSource()
        if not hasattr(source, "add"):
            raise TypeError("A path-backed source must support add(path).")
        blob_id = source.add(path)
        return cls(str(name or os.path.basename(path)),
                   BlobRef(blob_id, source), _file_size(path))

    @property
    def blob_id(self):
        return self.blob.blob_id

    @property
    def is_loaded(self):
        return self.blob.is_loaded

    def open(self):
        return self.blob.open()

    def read_bytes(self):
        data = self.blob.read()
        if len(data) != self.size:
            raise BlobIntegrityError(
                f"File {self.name!r} has size {len(data)}, expected {self.size}.")
        return data

    def text(self, encoding="utf-8"):
        return self.read_bytes().decode(encoding)

    def replace(self, data, name=None):
        return FileValue.from_bytes(self.name if name is None else name, data)

    def with_source(self, source):
        return replace(self, blob=self.blob.with_source(source))

    def to_descriptor(self):
        return {
            FILE_DESCRIPTOR_KEY: {
                "name": self.name,
                "blob": self.blob_id,
                "size": self.size,
            }
        }

    @classmethod
    def from_descriptor(cls, descriptor, source=None):
        data = descriptor
        if isinstance(descriptor, dict) and FILE_DESCRIPTOR_KEY in descriptor:
            data = descriptor[FILE_DESCRIPTOR_KEY]
        if not isinstance(data, dict):
            raise ValueError("A file descriptor must be an object.")
        blob_id = str(data.get("blob") or "").strip()
        if not blob_id:
            raise ValueError("A file descriptor needs a blob id.")
        try:
            size = int(data.get("size"))
        except (TypeError, ValueError) as exc:
            raise ValueError("A file descriptor needs a size.") from exc
        return cls(str(data.get("name") or "file"), BlobRef(blob_id, source), size)

    def __deepcopy__(self, memo):
        return self


def app_blob_cache():
    """The evictable application cache used for files loaded from disk."""
    from webstudio.app.paths import app_cache_dir
    return BlobCache(os.path.join(app_cache_dir(), "blobs"))


def file_from_path(path, name=None, cache=None):
    """Copy one real file into the blob cache and return a FileValue."""
    path = os.path.abspath(os.path.expanduser(str(path)))
    cache = cache or app_blob_cache()
    blob_id = cache.put_path(path)
    return FileValue(name or os.path.basename(path), BlobRef(blob_id, cache),
                     _file_size(path))


def folder_from_path(path, cache=None):
    """Copy a real folder into a dictionary tree of FileValues."""
    path = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isdir(path):
        raise BlobMissingError(path)
    cache = cache or app_blob_cache()
    result = {}
    for root, directories, files in os.walk(path):
        directories.sort()
        for dirname in directories:
            full = os.path.join(root, dirname)
            relative = os.path.relpath(full, path).replace(os.sep, "/")
            parts = [part for part in relative.split("/") if part]
            node = result
            for part in parts:
                node = node.setdefault(part, {})
        for filename in sorted(files):
            full = os.path.join(root, filename)
            relative = os.path.relpath(full, path).replace(os.sep, "/")
            parts = [part for part in relative.split("/") if part]
            if not parts:
                continue
            value = file_from_path(full, parts[-1], cache)
            node = result
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
    return result


def is_file_descriptor(value):
    if not isinstance(value, dict) or FILE_DESCRIPTOR_KEY not in value:
        return False
    data = value[FILE_DESCRIPTOR_KEY]
    return (isinstance(data, dict)
            and isinstance(data.get("blob"), str)
            and "size" in data)


def encode_file_values(value):
    """Replace every :class:`FileValue` with its JSON descriptor.

    Containers that hold no file value are returned unchanged.  Serializing a
    large action tree or chat transcript therefore does not copy it just to
    discover that it contains no file handles.
    """
    if isinstance(value, FileValue):
        return value.to_descriptor()
    if isinstance(value, dict):
        encoded = None
        for key, item in value.items():
            replacement = encode_file_values(item)
            if replacement is not item:
                if encoded is None:
                    encoded = dict(value)
                encoded[key] = replacement
        return value if encoded is None else encoded
    if isinstance(value, list):
        encoded = None
        for index, item in enumerate(value):
            replacement = encode_file_values(item)
            if replacement is not item:
                if encoded is None:
                    encoded = list(value)
                encoded[index] = replacement
        return value if encoded is None else encoded
    return value


def decode_file_values(value, source=None):
    """Rebuild lazy :class:`FileValue` handles from JSON descriptors."""
    if is_file_descriptor(value):
        return FileValue.from_descriptor(value, source)
    if isinstance(value, dict):
        return {key: decode_file_values(item, source)
                for key, item in value.items()}
    if isinstance(value, list):
        return [decode_file_values(item, source) for item in value]
    return value


__all__ = [
    "BLOB_MEMBER_ROOT", "FILE_DESCRIPTOR_KEY", "ArchiveMemberBlobSource",
    "BlobCache", "BlobError", "BlobIntegrityError", "BlobMissingError",
    "BlobRef", "BlobResolver", "BlobSource", "FileValue", "MemoryBlob",
    "PathBlobSource", "ProjectBlobStore", "RunBlobStore", "app_blob_cache",
    "file_from_path", "folder_from_path", "decode_file_values",
    "encode_file_values", "is_file_descriptor",
]
