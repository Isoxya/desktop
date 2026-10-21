# -*- coding: utf-8 -*-
"""Back up and delete every directory WebStudio owns.

Resetting the application is a two-step operation: the durable data is first
written to a single archive in the user's Downloads folder, and only then are
the application directories removed.  If the backup cannot be written nothing
is deleted, so a reset is always recoverable.

This module is headless.  The GTK layer only supplies the confirmation and the
final message; resolving Downloads, building the archive, deleting the files
and clearing the keyring all live here so they can be tested without a display.
"""

import os
import shutil
import time
import zipfile
from dataclasses import dataclass, field
from typing import List, Tuple

from webstudio.app import paths

BACKUP_PREFIX = "webstudio-backup-"
BACKUP_EXTENSION = ".zip"

# The settings file also carries navigation history.  A settings-only reset
# keeps that history because it is not a preference and its projects still
# exist on disk.
PRESERVED_APP_SETTINGS = ("recent_projects",)

# Only these durable directories are copied into the backup.  Cache and
# runtime data are rebuilt on demand, so backing them up would only make the
# archive larger without preserving anything the user cannot recreate.
DURABLE_LABELS = ("config", "data", "state")


@dataclass
class ResetResult:
    """What a reset changed, for the caller's confirmation message."""

    backup: str = ""
    removed: List[str] = field(default_factory=list)
    errors: List[Tuple[str, str]] = field(default_factory=list)
    secrets_cleared: bool = False


def _absolute(path):
    return os.path.abspath(os.path.expanduser(str(path or "")))


def _timestamp():
    return time.strftime("%Y%m%d-%H%M%S")


def _unique_path(path):
    if not os.path.exists(path):
        return path
    base, extension = os.path.splitext(path)
    counter = 1
    candidate = f"{base}-{counter}{extension}"
    while os.path.exists(candidate):
        counter += 1
        candidate = f"{base}-{counter}{extension}"
    return candidate


def _expand_user_dir(value, environ):
    """Expand ``$HOME`` inside an XDG user-dirs value."""
    home = str(environ.get("HOME") or os.path.expanduser("~"))
    return str(value or "").replace("${HOME}", home).replace("$HOME", home)


def downloads_dir(environ=None):
    """The user's Downloads folder.

    ``XDG_DOWNLOAD_DIR`` and the user-dirs file are consulted first, then the
    conventional ``~/Downloads``.  ``WEBSTUDIO_DOWNLOADS_DIR`` exists so tests
    and launchers can point the backup somewhere else.
    """
    environ = os.environ if environ is None else environ
    override = str(environ.get("WEBSTUDIO_DOWNLOADS_DIR") or "").strip()
    if override:
        return _absolute(_expand_user_dir(override, environ))

    configured = str(environ.get("XDG_DOWNLOAD_DIR") or "").strip()
    if configured:
        return _absolute(_expand_user_dir(configured, environ))

    config_home = str(environ.get("XDG_CONFIG_HOME") or "").strip()
    if not config_home or not os.path.isabs(config_home):
        config_home = os.path.join(
            str(environ.get("HOME") or os.path.expanduser("~")), ".config")
    user_dirs = os.path.join(config_home, "user-dirs.dirs")
    try:
        with open(user_dirs, "r", encoding="utf-8") as handle:
            for line in handle:
                key, separator, raw = line.partition("=")
                if not separator or key.strip() != "XDG_DOWNLOAD_DIR":
                    continue
                value = raw.strip().strip('"')
                if value:
                    return _absolute(_expand_user_dir(value, environ))
    except OSError:
        pass

    home = str(environ.get("HOME") or os.path.expanduser("~"))
    return _absolute(os.path.join(home, "Downloads"))


def app_directories():
    """``(label, path)`` for every directory this application owns.

    Runtime falls back to the cache directory on systems without an XDG
    runtime dir, so duplicate paths are folded together before anything is
    backed up or deleted.
    """
    candidates = (
        ("config", paths.app_config_dir()),
        ("data", paths.app_data_dir()),
        ("state", paths.app_state_dir()),
        ("cache", paths.app_cache_dir()),
        ("runtime", paths.app_runtime_dir()),
    )
    result = []
    seen = set()
    for label, directory in candidates:
        absolute = _absolute(directory)
        if absolute in seen:
            continue
        seen.add(absolute)
        result.append((label, absolute))
    return result


def durable_directories():
    """The app directories worth keeping in a backup."""
    return [(label, path) for label, path in app_directories()
            if label in DURABLE_LABELS]


def _is_app_directory(path):
    """Refuse to delete anything that is not one of our own roots."""
    absolute = _absolute(path)
    return (os.path.basename(absolute) == paths.APP_DIRNAME
            and absolute != os.path.dirname(absolute))


def _add_directory(bundle, label, source):
    """Add every regular file below ``source`` under ``label/`` in the zip."""
    for root, directories, files in os.walk(source, followlinks=False):
        # Never follow a symlink out of the app directory.
        directories[:] = [
            name for name in directories
            if not os.path.islink(os.path.join(root, name))]
        for name in files:
            path = os.path.join(root, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            relative = os.path.relpath(path, source)
            bundle.write(path, os.path.join(label, relative))


def backup_app_data(destination_dir=None, directories=None):
    """Write one archive of the durable app data into ``destination_dir``.

    Returns the archive path, or an empty string when there was nothing to
    back up.  An OSError means the backup could not be written; callers must
    treat that as "do not delete anything".
    """
    destination_dir = _absolute(
        destination_dir if destination_dir is not None else downloads_dir())
    sources = list(directories if directories is not None
                   else durable_directories())
    existing = [
        (label, _absolute(path)) for label, path in sources
        if os.path.isdir(_absolute(path))
    ]
    if not existing:
        return ""

    try:
        os.makedirs(destination_dir, exist_ok=True)
    except OSError as exc:
        raise OSError(
            f"The Downloads folder could not be created: {exc}") from exc

    archive = _unique_path(os.path.join(
        destination_dir,
        f"{BACKUP_PREFIX}{_timestamp()}{BACKUP_EXTENSION}"))
    partial = archive + ".part"
    try:
        with zipfile.ZipFile(
                partial, "w", zipfile.ZIP_DEFLATED,
                allowZip64=True) as bundle:
            for label, source in existing:
                _add_directory(bundle, label, source)
        os.replace(partial, archive)
        # The archive can contain API keys and other application settings.
        try:
            os.chmod(archive, 0o600)
        except OSError as exc:
            print(f"Could not restrict the backup permissions: {exc}")
    except BaseException:
        try:
            os.remove(partial)
        except OSError:
            pass
        raise
    return archive


def delete_app_data(directories=None):
    """Remove the app's directories.  Returns ``(removed, errors)``."""
    removed = []
    errors = []
    sources = list(directories if directories is not None
                   else app_directories())
    for _label, directory in sources:
        path = _absolute(directory)
        if not os.path.lexists(path):
            continue
        if not _is_app_directory(path):
            errors.append((
                path,
                "Refused to delete a path that is not a WebStudio directory.",
            ))
            continue
        try:
            if os.path.islink(path) or not os.path.isdir(path):
                os.remove(path)
            else:
                shutil.rmtree(path)
            removed.append(path)
        except OSError as exc:
            errors.append((path, str(exc)))
    return removed, errors


def clear_app_secrets():
    """Remove every secret WebStudio stored in the keyring.

    The environment backend is read-only and owns nothing, so it reports
    ``False`` instead of pretending it deleted anything.
    """
    try:
        from webstudio.secrets import get_secret_store
        from webstudio.secrets.redaction import clear_known_secrets
    except Exception as exc:
        print(f"Could not load the secret store while resetting: {exc}")
        return False
    cleared = False
    try:
        store = get_secret_store()
        clear_all = getattr(store, "clear_all", None)
        if callable(clear_all):
            cleared = bool(clear_all())
    except Exception as exc:
        print(f"Could not clear saved secrets: {exc}")
    finally:
        clear_known_secrets()
    return cleared


def reset_app_settings():
    """Restore application settings without touching user data.

    Only the preference sections are removed.  Projects (and the subflows
    they contain), browser profiles, recent-project history and user provider
    manifests stay exactly where they are.  Returns ``True`` when the
    settings file was written.
    """
    from webstudio.settings.storage import read_app_settings, write_app_settings

    data = read_app_settings()
    kept = {
        key: data[key]
        for key in PRESERVED_APP_SETTINGS
        if key in data
    }
    return write_app_settings(kept)


def reset_app_data(destination_dir=None, directories=None, secrets=True):
    """Back up the durable app data, then delete all app directories.

    The backup is written before the first deletion, so an unwritable
    Downloads folder aborts the reset instead of losing the user's data.
    """
    backup = backup_app_data(destination_dir, directories)
    removed, errors = delete_app_data(directories)
    secrets_cleared = clear_app_secrets() if secrets else False
    return ResetResult(
        backup=backup,
        removed=removed,
        errors=errors,
        secrets_cleared=secrets_cleared,
    )


__all__ = [
    "BACKUP_EXTENSION", "BACKUP_PREFIX", "PRESERVED_APP_SETTINGS",
    "ResetResult", "app_directories", "backup_app_data", "clear_app_secrets",
    "delete_app_data", "downloads_dir", "durable_directories",
    "reset_app_data", "reset_app_settings",
]
