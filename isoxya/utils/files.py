# -*- coding: utf-8 -*-
"""Writing files so a crash can never leave a half-written document."""

import os
import shutil
import tempfile
import time

try:
    import fcntl
except ImportError:  # pragma: no cover - non-Linux fallback
    fcntl = None

# Linux copy-on-write clone ioctl.  Btrfs and XFS support it; other
# filesystems reject it and clone_file falls back to a normal copy.
FICLONE = 0x40049409


def clone_file(src, dest):
    """Copy ``src`` to ``dest``, sharing blocks when the filesystem can.

    On Btrfs this makes a copy of a multi-gigabyte project almost instant and
    does not duplicate its contents on disk.  Filesystems without reflink
    support simply get a normal byte copy.
    """
    try:
        if os.path.exists(dest) and os.path.samefile(src, dest):
            return dest
    except OSError:
        pass
    try:
        with open(src, "rb") as source, open(dest, "wb") as target:
            if fcntl is None:
                raise OSError("copy-on-write clones are unavailable")
            fcntl.ioctl(target.fileno(), FICLONE, source.fileno())
        try:
            shutil.copystat(src, dest)
        except OSError:
            pass
        return dest
    except OSError:
        try:
            os.unlink(dest)
        except OSError:
            pass
    shutil.copyfile(src, dest)
    try:
        shutil.copystat(src, dest)
    except OSError:
        pass
    return dest


def fsync_dir(directory):
    """Best-effort fsync of a directory so a rename survives a power loss."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_text(path, text, encoding="utf-8"):
    """Replace ``path`` with ``text`` without ever leaving a half-written file.

    The content is written to a temporary file in the same directory, flushed
    to disk, and then renamed over the destination.  A crash, a full disk or a
    serialization error can therefore never truncate the existing file.
    """
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)

    # Preserve the permissions of an existing file (mkstemp creates 0600).
    try:
        existing_mode = os.stat(path).st_mode & 0o777
    except OSError:
        existing_mode = None

    fd, tmp_path = tempfile.mkstemp(prefix=".isy-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path)
        tmp_path = None
        fsync_dir(directory)
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def atomic_copy_file(src, dest):
    """Copy ``src`` over ``dest`` atomically (used for project import/export)."""
    directory = os.path.dirname(os.path.abspath(dest))
    os.makedirs(directory, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(prefix=".isy-", suffix=".tmp", dir=directory)
    try:
        os.close(fd)
        clone_file(src, tmp_path)
        # The cloned file keeps the source mode, which may be read-only.  An
        # fsync only needs a readable descriptor, so never request write mode.
        # Windows rejects _commit on some read-only handles; durability is
        # best effort there, and a failed flush must not lose the copy.
        try:
            with open(tmp_path, "rb") as copied:
                os.fsync(copied.fileno())
        except OSError:
            pass
        os.replace(tmp_path, dest)
        tmp_path = None
        fsync_dir(directory)
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def timestamp_tag():
    """A compact timestamp for backup names."""
    return time.strftime("%Y%m%d-%H%M%S")


def unique_path(path):
    """A free path next to ``path``, keeping its extension."""
    if not os.path.exists(path):
        return path
    base, extension = os.path.splitext(path)
    counter = 1
    candidate = f"{base}-{counter}{extension}"
    while os.path.exists(candidate):
        counter += 1
        candidate = f"{base}-{counter}{extension}"
    return candidate
