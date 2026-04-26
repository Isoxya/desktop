# -*- coding: utf-8 -*-
"""Persistent browser profiles stored as ``.wsp`` profile archives.

Every profile the application can run on — the built-in (WebKit) browser as
well as imported copies of external browser profiles — lives as a single zip
archive in the profile library::

    ~/.config/webstudio/profile_library/<profile_name>.<browser>.wsp

``<browser>`` is ``webstudio`` for the built-in browser and the lower-case
browser name for external ones, so a built-in profile named ``selleraccount``
is stored as ``selleraccount.webstudio.wsp``.

Each archive is unpacked into a working copy on disk::

    ~/.config/webstudio/browser_profiles/<name>/               built-in
    ~/.config/webstudio/browser_profiles/_browser_copies/<browser>/<name>/
                                                              external copies

Automations run on the working copy only.  The browser's own profile
directories are read once when a profile is imported and are never written to
or deleted: deleting a profile in the manager removes the imported ``.wsp``
(and its working copy) and leaves the original browser profile intact and
ready to be imported again.

After every automation run — and when the window closes — the working copy is
zipped back over the ``.wsp`` so a mutated profile always replaces its
original archive.  External profiles are adopted into the library on first
use: launching a browser with a profile name that has no archive yet imports
the browser's own directory into a ``.wsp`` copy and runs from then on.

A profile archive contains::

    manifest.json        {"format": "wsp", "browser": <token>, ...}
    profile/...          the working copy's contents
"""
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from urllib.parse import quote

DEFAULT_PROFILE = "Default"

# Token of the built-in (WebKit) browser in profile file names.
BUILTIN_TOKEN = "webstudio"

# Browser tokens that may appear in a ``name.<browser>.wsp`` file name.
KNOWN_TOKENS = {
    "webstudio", "chrome", "google-chrome", "chromium", "chromium-browser",
    "firefox", "firefox-esr", "edge", "microsoft-edge", "brave", "vivaldi",
    "opera",
}

# Test suites replace DATA_ROOT; the library then lives next to it.  Tests may
# also set this directly.  Production keeps archives in the WebStudio config
# directory.
LIBRARY_ROOT = None

DATA_ROOT = os.path.expanduser("~/.config/webstudio/browser_profiles")
CACHE_ROOT = os.path.expanduser("~/.cache/webstudio/browser_profiles")

# Subdirectory of DATA_ROOT holding extracted external-profile working copies.
COPIES_DIRNAME = "_browser_copies"

# Directory and file names that are pure caches or locks: they are skipped
# when zipping and unpacking so archives stay small and start cleanly.
CACHE_DIR_NAMES = {
    "cache", "caches", "cache2", "code cache", "code_cache", "gpucache",
    "shadercache", "grshadercache", "dawncache", "startupcache", "crashpad",
    "thumbnails", "cachestorage",
}
LOCK_FILE_NAMES = {
    "lock", "parent.lock", ".parentlock", "lockfile", "singletonlock",
    "singletonsocket", "singletoncookie",
}

_SESSIONS = {}
_LOCK = threading.Lock()          # guards _SESSIONS
_DIRTY = set()                    # (name, token) pairs with unsaved mutations
_DIRTY_LOCK = threading.Lock()    # guards _DIRTY
_SYNC_LOCK = threading.Lock()     # serializes zip/unpack/delete file work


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


def sanitize_profile_name(name):
    """Reduce ``name`` to a single, filesystem-safe path component."""
    name = str(name or "").strip()
    for sep in (os.sep, "/", "\\", "\0"):
        name = name.replace(sep, " ")
    name = name.strip(" .")
    if not name:
        return DEFAULT_PROFILE
    return name[:80]


# --------------------------------------------------------------------------- #
# File names and browser tokens
# --------------------------------------------------------------------------- #
def browser_token(browser_name, browser_type=None):
    """Archive token of a browser, e.g. ``Chrome`` -> ``chrome``."""
    try:
        from webstudio.browser.builtin import BROWSER_NAME, BROWSER_TYPE
    except Exception:
        BROWSER_NAME, BROWSER_TYPE = "Builtin", "builtin"
    if browser_type == BROWSER_TYPE or browser_name in (BROWSER_NAME, "Built-in Browser"):
        return BUILTIN_TOKEN
    token = str(browser_name or "").strip().lower().replace(" ", "-")
    return token or "unknown"


def token_to_label(token):
    """Human-readable browser label of an archive token."""
    labels = {
        "webstudio": "Built-in Browser", "chrome": "Chrome",
        "google-chrome": "Chrome", "chromium": "Chromium",
        "chromium-browser": "Chromium-browser", "firefox": "Firefox",
        "firefox-esr": "Firefox ESR", "edge": "Microsoft Edge",
        "microsoft-edge": "Microsoft Edge", "brave": "Brave",
        "vivaldi": "Vivaldi", "opera": "Opera",
    }
    if not token:
        return "Browser"
    return labels.get(token, token.capitalize())


def parse_wsp_filename(filename):
    """``(profile_name, browser_token)`` of a ``name.browser.wsp`` file.

    Returns ``(name, None)`` when the file name carries no known browser
    token; the caller may then consult the archive's manifest.  The profile
    name may itself contain dots.
    """
    base = os.path.basename(str(filename or ""))
    if not base.lower().endswith(".wsp"):
        return None, None
    stem = base[:-4]
    if not stem:
        return None, None
    name, dot, token = stem.rpartition(".")
    token = token.lower()
    if dot and name and token in KNOWN_TOKENS:
        return name, token
    return stem, None


def wsp_filename(name, token=BUILTIN_TOKEN):
    """Canonical archive file name of a profile."""
    return "%s.%s.wsp" % (sanitize_profile_name(name), token)


# --------------------------------------------------------------------------- #
# Library and working-copy locations
# --------------------------------------------------------------------------- #
def library_root():
    """Directory holding the ``.wsp`` archives (created on demand)."""
    root = LIBRARY_ROOT or os.path.join(
        os.path.dirname(os.path.abspath(DATA_ROOT)), "profile_library")
    try:
        os.makedirs(root, exist_ok=True)
    except OSError as exc:
        print(f"Could not create the profile library at {root}: {exc}")
    return root


def profile_dirs(name):
    """``(data_dir, cache_dir)`` of a built-in profile without creating them."""
    name = sanitize_profile_name(name)
    return os.path.join(DATA_ROOT, name), os.path.join(CACHE_ROOT, name)


def working_root(name, token=BUILTIN_TOKEN):
    """Working copy directory a profile's archive is unpacked into."""
    name = sanitize_profile_name(name)
    if token and token != BUILTIN_TOKEN:
        base = os.path.join(DATA_ROOT, COPIES_DIRNAME, token)
        try:
            os.makedirs(base, exist_ok=True)
        except OSError as exc:
            print(f"Could not create the profile copy directory {base}: {exc}")
        return os.path.join(base, name)
    return os.path.join(DATA_ROOT, name)


def wsp_path(name, token=BUILTIN_TOKEN):
    """Full path of a profile's archive inside the library."""
    return os.path.join(library_root(), wsp_filename(name, token))


def has_wsp(name, token=BUILTIN_TOKEN):
    """True when an archive for ``name`` exists in the library."""
    return os.path.isfile(wsp_path(name, token))


# --------------------------------------------------------------------------- #
# Zipping / unpacking
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# The library: listing and adopting working directories
# --------------------------------------------------------------------------- #
def _library_filenames():
    try:
        return sorted(os.listdir(library_root()))
    except OSError:
        return []


def list_library_profiles(token=None, adopt=True):
    """Archive records of the library, newest listing sorted by browser/name.

    ``token`` filters to one browser; ``adopt`` snapshots working directories
    that predate the library so they show up as profiles too.
    """
    if adopt:
        adopt_working_dirs()
    out = []
    for fn in _library_filenames():
        if not fn.lower().endswith(".wsp"):
            continue
        name, tok = parse_wsp_filename(fn)
        if not name:
            continue
        path = os.path.join(library_root(), fn)
        if tok is None:
            # Renamed file without a known token: ask the manifest.
            man = read_manifest(path) or {}
            tok = man.get("browser")
            if tok not in KNOWN_TOKENS:
                continue
        if token is not None and tok != token:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        out.append({
            "name": name, "token": tok, "path": path,
            "size": st.st_size, "mtime": st.st_mtime,
        })
    out.sort(key=lambda r: (token_to_label(r["token"]).lower(), r["name"].lower()))
    return out


def _library_names(token=None):
    """Names already present in the library, optionally for one browser.

    Adoption is about built-in working directories, so it must not let an
    imported profile from another browser with the same name hide one of
    them.  ``token`` narrows the answer to the browser that matters.
    """
    names = set()
    for fn in _library_filenames():
        if not fn.lower().endswith(".wsp"):
            continue
        name, tok = parse_wsp_filename(fn)
        if not name:
            continue
        if token is not None and tok is None:
            # A renamed archive without a known token; its manifest is the
            # only place that still says which browser it belongs to.
            man = read_manifest(os.path.join(library_root(), fn)) or {}
            tok = man.get("browser")
        if token is not None and tok != token:
            continue
        names.add(name)
    return names


def adopt_working_dirs():
    """Snapshot profile directories that have no archive yet.

    Directories created before the profile library existed become library
    profiles so the selector can show them.  ``Default`` is adopted even when
    empty because it is the application's built-in profile; other empty
    directories are skipped as leftovers.
    """
    known = _library_names(BUILTIN_TOKEN)
    try:
        entries = sorted(os.listdir(DATA_ROOT))
    except OSError:
        return
    for entry in entries:
        if entry in known or entry == COPIES_DIRNAME:
            continue
        path = os.path.join(DATA_ROOT, entry)
        if not os.path.isdir(path):
            continue
        try:
            if not os.listdir(path) and entry != DEFAULT_PROFILE:
                continue
        except OSError:
            continue
        try:
            zip_working_dir(path, wsp_path(entry, BUILTIN_TOKEN), BUILTIN_TOKEN)
        except Exception as exc:
            print(f"Could not adopt profile {entry!r} into the library: {exc}")


# --------------------------------------------------------------------------- #
# Library operations
# --------------------------------------------------------------------------- #
def create_profile(name, token=BUILTIN_TOKEN):
    """Create an empty profile directory plus its archive; returns the name."""
    name = sanitize_profile_name(name)
    if token == BUILTIN_TOKEN:
        ensure_profile(name)
    root = working_root(name, token)
    try:
        os.makedirs(root, exist_ok=True)
    except OSError as exc:
        print(f"Could not create profile directory {root}: {exc}")
    archive = wsp_path(name, token)
    if not os.path.exists(archive):
        try:
            # An empty snapshot keeps the new profile visible in the selector
            # until the first real snapshot replaces it.
            zip_working_dir(root, archive, token)
        except Exception as exc:
            print(f"Could not store the new profile archive: {exc}")
    return name


def import_from_file(src_path):
    """Add a ``.wsp`` file to the library; returns its record.

    The archive is validated first and deduplicated by name, so importing a
    file never overwrites an existing profile.
    """
    src_path = os.path.abspath(str(src_path or ""))
    if not os.path.isfile(src_path):
        raise ValueError("File not found.")
    if not zipfile.is_zipfile(src_path):
        raise ValueError("Not a WebStudio profile file (.wsp).")
    with zipfile.ZipFile(src_path) as zf:
        man = _manifest_from_zip(zf)
        if man is not None and man.get("format") not in (None, "wsp"):
            raise ValueError("Not a WebStudio profile file (bad manifest).")
        if not any(n == "manifest.json" or n.startswith("profile/")
                   for n in zf.namelist()):
            raise ValueError(
                "Not a WebStudio profile file: it contains no profile data.")
    name, token = parse_wsp_filename(src_path)
    if token is None:
        token = (man or {}).get("browser")
        if token not in KNOWN_TOKENS:
            raise ValueError(
                "Unrecognized profile file. Name it '<profile>.<browser>.wsp' "
                "(e.g. 'selleraccount.webstudio.wsp').")
    name = sanitize_profile_name(name or DEFAULT_PROFILE)
    base, n = name, 2
    while os.path.exists(wsp_path(name, token)):
        name = f"{base} ({n})"
        n += 1
    dest = wsp_path(name, token)
    tmp = f"{dest}.tmp-import-{os.getpid()}"
    shutil.copy2(src_path, tmp)
    os.replace(tmp, dest)
    return {"name": name, "token": token, "path": dest}


def export_to_file(name, token, dest_path):
    """Copy a profile's current archive to ``dest_path``.

    The working copy is snapshotted first, so the exported file reflects any
    mutations an automation made.
    """
    name = sanitize_profile_name(name)
    src = wsp_path(name, token)
    if not os.path.exists(src) and not os.path.isdir(working_root(name, token)):
        raise ValueError(f"Profile '{name}' does not exist.")
    # Snapshot first: the exported file must reflect the current state.
    _sync_one(name, token)
    if not os.path.exists(src):
        raise ValueError(f"Profile '{name}' has no saved copy to export.")
    dest_path = str(dest_path or "")
    if not dest_path.lower().endswith(".wsp"):
        dest_path += ".wsp"
    dest_parent = os.path.dirname(os.path.abspath(dest_path))
    if not os.path.isdir(dest_parent):
        raise ValueError(f"The folder {dest_parent} does not exist.")
    tmp = f"{dest_path}.tmp-export-{os.getpid()}"
    shutil.copy2(src, tmp)
    os.replace(tmp, dest_path)
    return dest_path


def duplicate_profile(token, name, new_name):
    """Copy a profile under ``new_name``; returns the name actually used."""
    name = sanitize_profile_name(name)
    if not new_name or sanitize_profile_name(new_name) != new_name:
        raise ValueError("Enter a valid name for the copy (it must not be "
                         "empty or contain path separators).")
    src = wsp_path(name, token)
    if not os.path.exists(src) and not os.path.isdir(working_root(name, token)):
        raise ValueError(f"Profile '{name}' does not exist.")
    # Snapshot first: the copy must reflect the current (possibly mutated) state.
    _sync_one(name, token)
    if not os.path.exists(src):
        raise ValueError(f"Profile '{name}' has no saved copy to duplicate.")
    base, n = new_name, 2
    while (os.path.exists(wsp_path(new_name, token))
           or os.path.isdir(working_root(new_name, token))):
        new_name = f"{base} ({n})"
        n += 1
    dest = wsp_path(new_name, token)
    tmp = f"{dest}.tmp-copy-{os.getpid()}"
    shutil.copy2(src, tmp)
    os.replace(tmp, dest)
    return new_name


def rename_profile(token, old_name, new_name):
    """Rename a profile's archive and working copy; returns the new name."""
    # A name is only safe when sanitizing it changes nothing; anything else
    # (an empty entry, separators, "..") would silently rename another profile.
    if not old_name or sanitize_profile_name(old_name) != old_name:
        raise ValueError(f"Profile '{old_name}' does not exist.")
    if not new_name or sanitize_profile_name(new_name) != new_name:
        raise ValueError("Enter a valid profile name (it must not be empty "
                         "or contain path separators).")
    new_name = sanitize_profile_name(new_name)
    if new_name == old_name:
        return new_name
    old_wsp = wsp_path(old_name, token)
    new_wsp = wsp_path(new_name, token)
    old_root = working_root(old_name, token)
    new_root = working_root(new_name, token)
    if not os.path.exists(old_wsp) and not os.path.isdir(old_root):
        raise ValueError(f"Profile '{old_name}' does not exist.")
    if os.path.exists(new_wsp) or os.path.isdir(new_root):
        raise ValueError(f"A profile named '{new_name}' already exists.")
    with _SYNC_LOCK:
        if os.path.isdir(old_root):
            os.makedirs(os.path.dirname(new_root), exist_ok=True)
            os.rename(old_root, new_root)
        if os.path.exists(old_wsp):
            os.replace(old_wsp, new_wsp)
    forget_profile(old_name, token)
    # Make sure the renamed state is snapshotted under its new name too.
    mark_dirty(new_name, token)
    return new_name


def delete_profile(token, name):
    """Delete a profile's archive and working copy.

    Only the imported copies are removed; a browser's own profile directory
    that this profile was imported from stays intact and can be imported
    again at any time.
    """
    name = sanitize_profile_name(name)
    archive = wsp_path(name, token)
    root = working_root(name, token)
    if not os.path.exists(archive) and not os.path.isdir(root):
        raise ValueError(f"Profile '{name}' does not exist.")
    with _SYNC_LOCK:
        if os.path.exists(archive):
            os.unlink(archive)
        if os.path.isdir(root):
            shutil.rmtree(root, ignore_errors=True)
    forget_profile(name, token)
    return True


def import_from_browser_source(browser_name, browser_type, app_id,
                               source_name=None, source_dir=None):
    """Zip a browser's own profile directory into the library as a ``.wsp``.

    Chrome/Chromium profiles are stored together with the user-data-dir's
    ``Local State`` (which holds the cookie encryption keys) under their
    original sub-directory name, so the copy can be launched standalone.
    """
    family = _browser_family(browser_name)
    if family is None:
        raise ValueError(f"Profiles of {browser_name} cannot be imported.")
    if source_dir is None:
        source_name = source_name or DEFAULT_PROFILE
        source_dir = discover_profile_dir(
            browser_name, browser_type, app_id, source_name)
    if not source_dir or not os.path.isdir(source_dir):
        raise ValueError(
            f"Profile '{source_name or source_dir}' was not found on this system.")
    source_dir = os.path.abspath(source_dir)
    source_name = source_name or os.path.basename(source_dir)
    token = browser_token(browser_name, browser_type)
    name = sanitize_profile_name(source_name)
    base, n = name, 2
    while os.path.exists(wsp_path(name, token)):
        name = f"{base} ({n})"
        n += 1
    dest = wsp_path(name, token)
    manifest = {
        "format": "wsp", "version": 1, "browser": token,
        "created": int(time.time()), "imported_from": source_dir,
    }
    if family == "chrome":
        manifest["profile_directory"] = os.path.basename(source_dir)
    directory = os.path.dirname(os.path.abspath(dest))
    os.makedirs(directory, exist_ok=True)
    tmp = None
    try:
        with _SYNC_LOCK:
            fd, tmp = tempfile.mkstemp(
                prefix=".wsp-import-", suffix=".tmp", dir=directory)
            with os.fdopen(fd, "wb") as raw:
                with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("manifest.json", json.dumps(manifest))
                    if family == "chrome":
                        local_state = os.path.join(
                            os.path.dirname(source_dir), "Local State")
                        if os.path.isfile(local_state):
                            zf.write(local_state, "profile/Local State")
                        _zip_tree(
                            zf, source_dir,
                            f"profile/{os.path.basename(source_dir)}/")
                    else:
                        _zip_tree(zf, source_dir, "profile/")
                raw.flush()
                os.fsync(raw.fileno())
            os.replace(tmp, dest)
            tmp = None
            _fsync_dir(directory)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return {"name": name, "token": token, "path": dest}


# --------------------------------------------------------------------------- #
# Discovering installed browsers and their own profile directories
# --------------------------------------------------------------------------- #
def _browser_family(browser_name):
    """``chrome``/``firefox`` for supported browsers, else None."""
    name = str(browser_name or "")
    if name in ("Chrome", "Chromium"):
        return "chrome"
    if name.startswith("Firefox"):
        return "firefox"
    return None


def selectable_browsers():
    """Every browser a project can choose, with the built-in one first."""
    from webstudio.browser.builtin import (
        BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE,
    )
    browsers = [{
        "label": BROWSER_LABEL,
        "name": BROWSER_NAME,
        "type": BROWSER_TYPE,
        "app_id": "",
        "exec": "",
    }]
    browsers.extend(installed_browsers())
    return browsers


def installed_browsers():
    """External browsers found on the system (system and flatpak installs)."""
    import subprocess
    browsers = []
    seen_keys = set()

    def add_browser(label, name, b_type, app_id, executable):
        key = (name, b_type, app_id)
        if key not in seen_keys:
            seen_keys.add(key)
            browsers.append({
                "label": label,
                "name": name,
                "type": b_type,
                "app_id": app_id,
                "exec": executable
            })

    in_flatpak = os.path.exists("/.flatpak-info")

    def run_cmd(cmd):
        try:
            full_cmd = f"flatpak-spawn --host {cmd}" if in_flatpak else cmd
            res = subprocess.run(full_cmd, shell=True, capture_output=True, text=True, timeout=3)
            if res.returncode == 0:
                return res.stdout.strip()
        except Exception:
            pass
        return ""

    flatpak_apps = [
        ("org.mozilla.firefox", "Firefox", "Firefox (Flatpak)"),
        ("com.google.Chrome", "Chrome", "Chrome (Flatpak)"),
        ("org.chromium.Chromium", "Chromium", "Chromium (Flatpak)")
    ]

    for app_id, name, label in flatpak_apps:
        out = run_cmd(f"flatpak info {app_id}")
        if out or os.path.exists(f"/var/lib/flatpak/app/{app_id}") or os.path.exists(os.path.expanduser(f"~/.local/share/flatpak/app/{app_id}")):
            add_browser(label, name, "flatpak", app_id, "flatpak")

    if not in_flatpak:
        system_binaries = [
            ("firefox", "Firefox", "Firefox"),
            ("firefox-esr", "Firefox", "Firefox ESR"),
            ("google-chrome", "Chrome", "Chrome"),
            ("chrome", "Chrome", "Chrome"),
            ("chromium", "Chromium", "Chromium"),
            ("chromium-browser", "Chromium", "Chromium-browser")
        ]

        for bin_name, name, label in system_binaries:
            path_out = run_cmd(f"command -v {bin_name}")
            if path_out:
                add_browser(label, name, "system", "", path_out.splitlines()[0])

    return browsers


def _host_dir_entries(path):
    """Directory listing that also works from inside a flatpak sandbox."""
    import subprocess
    if os.path.isdir(path):
        try:
            return sorted(os.listdir(path))
        except OSError:
            pass
    if os.path.exists("/.flatpak-info"):
        try:
            cmd = f'flatpak-spawn --host sh -c "ls -1 \\"{path}\\" 2>/dev/null"'
            res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=3)
            if res.returncode == 0 and res.stdout:
                return sorted(line.strip() for line in res.stdout.splitlines() if line.strip())
        except Exception:
            pass
    return []


def _candidate_home_dirs():
    user_name = os.environ.get("USER") or os.environ.get("LOGNAME") or "user"
    homes = {os.path.expanduser("~"), f"/home/{user_name}",
             f"/var/home/{user_name}", f"/run/host/home/{user_name}"}
    if "HOME" in os.environ:
        homes.add(os.environ["HOME"])
    return homes


def _profile_base_dirs(browser_name, browser_type, app_id):
    """Base directories that may hold a browser's profile directories."""
    family = _browser_family(browser_name)
    bases = []
    for h_dir in _candidate_home_dirs():
        if browser_type == "flatpak":
            base_app_dir = os.path.join(h_dir, f".var/app/{app_id}")
            if family == "chrome":
                sub = "config/google-chrome" if browser_name == "Chrome" else "config/chromium"
                bases.append(os.path.join(base_app_dir, sub))
            else:
                bases.append(os.path.join(base_app_dir, ".mozilla/firefox"))
        else:
            if family == "chrome":
                sub = "google-chrome" if browser_name == "Chrome" else "chromium"
                bases.append(os.path.join(h_dir, f".config/{sub}"))
            else:
                bases.append(os.path.join(h_dir, ".mozilla/firefox"))
    return bases


def discover_browser_profiles(browser_name, browser_type, app_id):
    """A browser's own existing profiles as ``[{"name", "path"}, ...]``.

    This is the source for "Import from Browser": only directories the
    browser itself owns, read-only, existing ones only.
    """
    family = _browser_family(browser_name)
    if family is None:
        return []
    out = []
    seen = set()

    def add(name, path):
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, "path": path})

    for base in _profile_base_dirs(browser_name, browser_type, app_id):
        if family == "chrome":
            for entry in _host_dir_entries(base):
                if entry == "Default" or entry.startswith("Profile "):
                    path = os.path.join(base, entry)
                    if os.path.isdir(path):
                        add(entry, path)
            continue
        # Firefox: profiles.ini is authoritative, directory entries fill in.
        ini_path = os.path.join(base, "profiles.ini")
        if os.path.isfile(ini_path):
            try:
                with open(ini_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if not line.startswith("Path="):
                            continue
                        p_name = line.strip().split("=", 1)[1]
                        label = os.path.basename(p_name)
                        path = os.path.join(base, p_name)
                        if not os.path.isdir(path):
                            path = os.path.join(base, label)
                        if label and os.path.isdir(path):
                            add(label, path)
            except Exception:
                pass
        for entry in _host_dir_entries(base):
            if entry == "pending-messager-ping":
                continue
            if "default" in entry.lower() or "." in entry:
                path = os.path.join(base, entry)
                if os.path.isdir(path):
                    add(entry, path)
    return out


def discover_profile_dir(browser_name, browser_type, app_id, profile_name):
    """Path of a browser's own profile directory, or None."""
    for rec in discover_browser_profiles(browser_name, browser_type, app_id):
        if rec["name"] == profile_name:
            return rec["path"]
    return None


# --------------------------------------------------------------------------- #
# Working copies
# --------------------------------------------------------------------------- #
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


def chrome_profile_directory(root, manifest=None):
    """Name of the Chrome profile sub-directory inside a user-data-dir copy."""
    if manifest:
        pdir = manifest.get("profile_directory")
        if pdir:
            return pdir
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        entries = []
    dirs = [e for e in entries
            if not e.startswith(".") and os.path.isdir(os.path.join(root, e))]
    for entry in dirs:
        if os.path.isfile(os.path.join(root, entry, "Preferences")):
            return entry
    if "Default" in dirs:
        return "Default"
    if dirs:
        return dirs[0]
    return "Default"


def prepare_external_profile(browser_name, browser_type, app_id, profile_name):
    """Resolve an external profile to a managed working copy.

    Returns None for unsupported browsers or when the profile cannot be
    found; otherwise a dict with ``root`` (the directory to launch against),
    ``profile_directory`` (Chrome only) and ``legacy`` (True when the
    browser's own directory had to be used because importing it failed).
    """
    family = _browser_family(browser_name)
    if family is None:
        return None
    name = sanitize_profile_name(profile_name or DEFAULT_PROFILE)
    token = browser_token(browser_name, browser_type)
    archive = wsp_path(name, token)
    root = working_root(name, token)
    if os.path.exists(archive):
        prepare_working_dir(name, token)
        mark_dirty(name, token)
        man = read_manifest(archive) or {}
        pdir = None
        if family == "chrome":
            pdir = man.get("profile_directory") or chrome_profile_directory(root, None)
        return {"root": root, "profile_directory": pdir, "legacy": False}
    # The profile is not in the library yet: it is imported from the
    # browser's own directory once, and the copy is used from then on.
    source = discover_profile_dir(browser_name, browser_type, app_id, name)
    if source and os.path.isdir(source):
        try:
            import_from_browser_source(browser_name, browser_type, app_id, name, source)
            prepare_working_dir(name, token)
            mark_dirty(name, token)
            man = read_manifest(archive) or {}
            pdir = None
            if family == "chrome":
                pdir = man.get("profile_directory") or os.path.basename(source)
            return {"root": root, "profile_directory": pdir, "legacy": False}
        except Exception as exc:
            print(f"Could not import browser profile {name!r}; "
                  f"using its original directory: {exc}")
            if family == "chrome":
                return {"root": os.path.dirname(source),
                        "profile_directory": os.path.basename(source),
                        "legacy": True}
            return {"root": source, "profile_directory": None, "legacy": True}
    return None


# --------------------------------------------------------------------------- #
# Snapshots: writing mutations back over the archives
# --------------------------------------------------------------------------- #
def mark_dirty(name, token=BUILTIN_TOKEN):
    """Remember that a profile's working copy may hold unsaved mutations."""
    with _DIRTY_LOCK:
        _DIRTY.add((sanitize_profile_name(name), token))


def forget_profile(name, token=BUILTIN_TOKEN):
    """Drop the cached session and dirty state of a renamed/deleted profile."""
    name = sanitize_profile_name(name)
    root = working_root(name, token)
    with _LOCK:
        for key in [k for k in _SESSIONS if k[0] == name and k[1] == root]:
            _SESSIONS.pop(key, None)
    with _DIRTY_LOCK:
        for key in [k for k in _DIRTY if k[0] == name and k[1] == token]:
            _DIRTY.discard(key)


def _sync_one(name, token):
    """Snapshot one working copy over its archive; True when up to date."""
    root = working_root(name, token)
    archive = wsp_path(name, token)
    try:
        if not os.path.isdir(root):
            return True  # no working copy; the archive stays as it is
        if not os.listdir(root):
            if not os.path.exists(archive):
                # Nothing on disk and nothing archived: an empty snapshot is
                # the profile's state, so write it once.
                zip_working_dir(root, archive, token)
            # An empty working copy never replaces an existing archive (that
            # would throw away the profile), but it stops being dirty.
            return True
        zip_working_dir(root, archive, token)
        return True
    except Exception as exc:
        print(f"Could not write profile '{name}' back to its archive: {exc}")
        return False


def sync_dirty_profiles(include_builtin_sessions=False):
    """Write every mutated profile back over its ``.wsp`` archive.

    Called after each automation run and when the window closes; with
    ``include_builtin_sessions`` every built-in profile that was opened is
    snapshotted too, so manual browsing mutations are kept as well.
    """
    with _DIRTY_LOCK:
        pending = set(_DIRTY)
    if include_builtin_sessions:
        with _LOCK:
            for name, _data_dir in _SESSIONS:
                pending.add((name, BUILTIN_TOKEN))
    for name, token in sorted(pending):
        if _sync_one(name, token):
            with _DIRTY_LOCK:
                _DIRTY.discard((name, token))


# --------------------------------------------------------------------------- #
# Built-in profile sessions (persistent cookies and site data)
# --------------------------------------------------------------------------- #
def ensure_profile(name):
    """Create the built-in profile's directories if needed; returns paths."""
    data_dir, cache_dir = profile_dirs(name)
    for path in (data_dir, cache_dir):
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            print(f"Could not create browser profile directory {path}: {exc}")
    return data_dir, cache_dir


def list_profiles():
    """Built-in working directories; ``Default`` is always present and first."""
    names = [DEFAULT_PROFILE]
    try:
        entries = sorted(os.listdir(DATA_ROOT))
    except OSError:
        entries = []
    for entry in entries:
        if entry in names or entry == COPIES_DIRNAME:
            continue
        try:
            if os.path.isdir(os.path.join(DATA_ROOT, entry)):
                names.append(entry)
        except OSError:
            continue
    return names


def network_session(name):
    """The process-wide ``WebKit.NetworkSession`` of a built-in profile.

    The session carries the profile's data and cache directories, and its
    cookie manager persists into the working copy, so cookies and site
    storage survive restarts.  Call on the GTK main thread.
    """
    from gi.repository import WebKit

    name = sanitize_profile_name(name)
    # Unpack the archive on first use; browsing marks the profile dirty so
    # mutations are written back after runs and on close.
    data_dir = prepare_working_dir(name, BUILTIN_TOKEN)
    _data_dir, cache_dir = profile_dirs(name)
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except OSError as exc:
        print(f"Could not create browser profile cache directory {cache_dir}: {exc}")
    mark_dirty(name, BUILTIN_TOKEN)
    key = (name, data_dir)
    with _LOCK:
        session = _SESSIONS.get(key)
        if session is not None:
            return session
        session = WebKit.NetworkSession.new(data_dir, cache_dir)
        try:
            session.get_cookie_manager().set_persistent_storage(
                os.path.join(data_dir, "cookies.sqlite"),
                WebKit.CookiePersistentStorage.SQLITE,
            )
        except Exception as exc:
            print(f"Could not enable cookie persistence for profile {name!r}: {exc}")
        _SESSIONS[key] = session
        return session
