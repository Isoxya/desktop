# -*- coding: utf-8 -*-
"""Reading, writing and unpacking ``.wsp`` profile archives."""

import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from urllib.parse import quote

from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, sanitize_profile_name, wsp_filename,
)
from webstudio.browser.profiles.paths import (
    CACHE_DIR_NAMES, LOCK_FILE_NAMES, _SYNC_LOCK, working_root, wsp_path,
)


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

def _should_skip_arcname(rel):
    """True for cache directories and lock files inside an archive path."""
    parts = [p for p in rel.split("/") if p]
    if not parts:
        return False
    dir_parts = parts if rel.endswith("/") else parts[:-1]
    for part in dir_parts:
        if part.lower() in CACHE_DIR_NAMES:
            return True
    return parts[-1].lower() in LOCK_FILE_NAMES

def _manifest_from_zip(zf):
    try:
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
        return man if isinstance(man, dict) else None
    except Exception:
        return None

def read_manifest(wsp):
    """Manifest dict of an archive, or None when it is missing/unreadable."""
    try:
        with zipfile.ZipFile(wsp) as zf:
            return _manifest_from_zip(zf)
    except Exception:
        return None

def _base_manifest(dest_wsp, token):
    """Manifest for a new snapshot, keeping provenance of the previous one."""
    prior = read_manifest(dest_wsp) if os.path.exists(dest_wsp) else None
    man = dict(prior) if isinstance(prior, dict) else {}
    man["format"] = "wsp"
    man["version"] = 1
    man["browser"] = token
    man.setdefault("created", int(time.time()))
    man["modified"] = int(time.time())
    return man

def _is_sqlite(path):
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False

def _zip_sqlite(zf, path, arcname):
    """Write a consistent copy of a live SQLite database into ``zf``.

    Copying the main file while the browser writes it can capture a torn
    database, especially when the committed pages are still in ``-wal``.
    SQLite's backup API reads a stable snapshot even while the database is
    open and writes it as one self-contained file.
    """
    fd, tmp = tempfile.mkstemp(prefix=".wsp-sqlite-", suffix=".db")
    os.close(fd)
    try:
        uri = "file:%s?mode=ro" % quote(path, safe="/:")
        source = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            target = sqlite3.connect(tmp)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
        zf.write(tmp, arcname)
        return True
    except (OSError, sqlite3.Error):
        return False
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

def _zip_tree(zf, src_dir, prefix):
    """Zip ``src_dir`` under ``prefix``; returns True when anything was added."""
    wrote = False
    for dirpath, dirnames, filenames in os.walk(src_dir):
        rel_dir = os.path.relpath(dirpath, src_dir)
        rel_dir = "" if rel_dir == os.curdir else rel_dir.replace(os.sep, "/")
        keep = []
        for entry in sorted(dirnames):
            rel = f"{rel_dir}/{entry}" if rel_dir else entry
            if not _should_skip_arcname(rel + "/"):
                keep.append(entry)
        dirnames[:] = keep
        backed_up = set()
        for fname in sorted(filenames):
            rel = f"{rel_dir}/{fname}" if rel_dir else fname
            if _should_skip_arcname(rel):
                continue
            full = os.path.join(dirpath, fname)
            if not os.path.isfile(full):
                continue
            # The backup of a SQLite database already contains the committed
            # WAL pages, so its sidecar files must not be added again.  A hot
            # rollback journal would otherwise undo those pages on unpack.
            sidecar = next(
                (suffix for suffix in ("-wal", "-shm", "-journal")
                 if fname.endswith(suffix)), None)
            if sidecar is not None:
                base = full[:-len(sidecar)]
                if base in backed_up:
                    continue
            if _is_sqlite(full):
                if _zip_sqlite(zf, full, prefix + rel):
                    backed_up.add(full)
                    wrote = True
                    continue
            try:
                zf.write(full, prefix + rel)
            except FileNotFoundError:
                continue  # vanished mid-walk; the next snapshot picks it up
            wrote = True
    return wrote

def zip_working_dir(src_dir, dest_wsp, token, attempts=3):
    """Atomically snapshot ``src_dir`` into the ``.wsp`` at ``dest_wsp``.

    A live browser may hold SQLite/WAL files open, so a failed attempt (a file
    changing size under the reader) is retried before giving up.
    """
    if not os.path.isdir(src_dir):
        raise ValueError(f"No profile directory at {src_dir}")
    manifest = _base_manifest(dest_wsp, token)
    directory = os.path.dirname(os.path.abspath(dest_wsp))
    os.makedirs(directory, exist_ok=True)
    last_exc = None
    for attempt in range(max(1, attempts)):
        tmp = None
        try:
            with _SYNC_LOCK:
                # A unique name in the destination directory so the replace
                # below is atomic and two writers never share a temporary.
                fd, tmp = tempfile.mkstemp(
                    prefix=".wsp-", suffix=".tmp", dir=directory)
                with os.fdopen(fd, "wb") as raw:
                    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as zf:
                        zf.writestr("manifest.json", json.dumps(manifest))
                        if not _zip_tree(zf, src_dir, "profile/"):
                            zf.writestr(zipfile.ZipInfo("profile/"), "")
                    raw.flush()
                    os.fsync(raw.fileno())
                os.replace(tmp, dest_wsp)
                tmp = None
                _fsync_dir(directory)
            return True
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            last_exc = exc
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            if attempt + 1 < attempts:
                time.sleep(0.35)
    raise last_exc if last_exc else OSError("could not write profile archive")

def extract_wsp(wsp, dest_root):
    """Unpack the ``profile/`` entries of ``wsp`` into ``dest_root``.

    ``dest_root`` must not exist or be empty; it is replaced only once the
    whole archive unpacked cleanly, so a failed import never leaves a
    half-written working copy behind.
    """
    parent = os.path.dirname(dest_root) or "."
    os.makedirs(parent, exist_ok=True)
    tmp_root = f"{dest_root}.extracting-{os.getpid()}"
    with _SYNC_LOCK:
        shutil.rmtree(tmp_root, ignore_errors=True)
        os.makedirs(tmp_root, exist_ok=True)
        try:
            with zipfile.ZipFile(wsp) as zf:
                man = _manifest_from_zip(zf)
                if man is not None and man.get("format") not in (None, "wsp"):
                    raise ValueError("Unrecognized profile archive format.")
                real_tmp = os.path.realpath(tmp_root)
                for info in zf.infolist():
                    arc = info.filename
                    if arc == "manifest.json" or not arc.startswith("profile/"):
                        continue
                    rel = arc[len("profile/"):]
                    if not rel or _should_skip_arcname(rel):
                        continue
                    target = os.path.realpath(os.path.join(tmp_root, rel))
                    if target != real_tmp and not target.startswith(real_tmp + os.sep):
                        raise ValueError(f"Unsafe path in profile archive: {arc}")
                    if info.is_dir() or arc.endswith("/"):
                        os.makedirs(target, exist_ok=True)
                        continue
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
            if os.path.isdir(dest_root):
                try:
                    os.rmdir(dest_root)  # succeeds only for empty directories
                except OSError:
                    raise RuntimeError(
                        f"Profile directory {dest_root} is not empty; "
                        "refusing to replace it.")
            os.replace(tmp_root, dest_root)
        except Exception:
            shutil.rmtree(tmp_root, ignore_errors=True)
            raise

def prepare_working_dir(name, token=BUILTIN_TOKEN):
    """Working directory of a profile: an existing copy wins, else unpack."""
    name = sanitize_profile_name(name)
    root = working_root(name, token)
    if os.path.isdir(root):
        try:
            if os.listdir(root):
                return root
        except OSError:
            pass
    archive = wsp_path(name, token)
    if os.path.exists(archive):
        try:
            extract_wsp(archive, root)
            return root
        except Exception as exc:
            print(f"Could not unpack profile {name!r}: {exc}")
    try:
        os.makedirs(root, exist_ok=True)
    except OSError as exc:
        print(f"Could not create profile directory {root}: {exc}")
    return root
