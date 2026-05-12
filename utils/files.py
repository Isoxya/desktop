# -*- coding: utf-8 -*-
"""Writing files so a crash can never leave a half-written document."""

import os
import shutil
import tempfile

def _fsync_dir(directory):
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

    fd, tmp_path = tempfile.mkstemp(prefix=".webstudio-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path)
        tmp_path = None
        _fsync_dir(directory)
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

    fd, tmp_path = tempfile.mkstemp(prefix=".webstudio-", suffix=".tmp", dir=directory)
    try:
        with open(src, "rb") as fin, os.fdopen(fd, "wb") as fout:
            shutil.copyfileobj(fin, fout)
            fout.flush()
            os.fsync(fout.fileno())
        try:
            shutil.copystat(src, tmp_path)
        except OSError:
            pass
        os.replace(tmp_path, dest)
        tmp_path = None
        _fsync_dir(directory)
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
