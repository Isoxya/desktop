# -*- coding: utf-8 -*-
"""The profile library: list, create, import, export and delete."""

import os
import shutil
import zipfile

from webstudio.browser.profiles.archive import (
    _manifest_from_zip, read_manifest, zip_working_dir,
)
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, DEFAULT_PROFILE, INCOGNITO_PROFILE, KNOWN_TOKENS,
    incognito_scope, is_incognito, parse_wsp_filename,
    sanitize_profile_name, token_to_label,
)
from webstudio.browser.profiles.paths import (
    COPIES_DIRNAME, _SYNC_LOCK, library_root, profile_dirs, wsp_path,
    working_root,
)
from webstudio.browser.profiles import paths
from webstudio.browser.profiles.sync import (
    _sync_one, ensure_profile, forget_profile, mark_dirty,
)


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

def incognito_record():
    """Selector record of the permanent, never-saved temporary profile."""
    return {
        "name": INCOGNITO_PROFILE,
        "token": BUILTIN_TOKEN,
        "path": "",
        "size": 0,
        "mtime": 0,
        "ephemeral": True,
    }

def _profile_choice_order(record):
    """Incognito first, then Default, then imported profiles alphabetically."""
    name = record.get("name") or ""
    if is_incognito(name):
        return (0, "")
    if name == DEFAULT_PROFILE:
        return (1, "")
    return (2, name.casefold())

def list_profile_choices(token=None, adopt=True):
    """Profiles a project may select, including the temporary profile.

    ``list_library_profiles`` deliberately stays a record of real archives.
    This user-facing view adds Incognito and hides any real archive that used
    its reserved name before the temporary profile existed.
    """
    try:
        records = [record
                   for record in list_library_profiles(token, adopt=adopt)
                   if not is_incognito(record["name"])]
    except Exception as exc:
        # A broken library must not make the permanent temporary profile
        # disappear from every selector.
        print(f"Could not list browser profiles: {exc}")
        records = []
    if token is None or token == BUILTIN_TOKEN:
        records.append(incognito_record())
    records.sort(key=_profile_choice_order)
    return records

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
        entries = sorted(os.listdir(paths.DATA_ROOT))
    except OSError:
        return
    for entry in entries:
        if entry in known or entry == COPIES_DIRNAME or is_incognito(entry):
            continue
        path = os.path.join(paths.DATA_ROOT, entry)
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

def create_profile(name, token=BUILTIN_TOKEN):
    """Create an empty profile directory plus its archive; returns the name."""
    name = sanitize_profile_name(name)
    if is_incognito(name):
        raise ValueError(
            "The Incognito profile is built in and cannot be created or "
            "replaced.")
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
    if is_incognito(name):
        raise ValueError(
            "The Incognito profile is reserved for the built-in temporary "
            "profile and cannot be imported.")
    base, n = name, 2
    while os.path.exists(wsp_path(name, token)):
        name = f"{base} ({n})"
        n += 1
    dest = wsp_path(name, token)
    tmp = f"{dest}.tmp-import-{os.getpid()}"
    shutil.copy2(src_path, tmp)
    os.replace(tmp, dest)
    return {"name": name, "token": token, "path": dest}

def import_from_bundle(src_path):
    """Import a profile from a ``.webstudio`` exchange bundle."""
    from webstudio.project.bundle import import_profile_bundle
    return import_profile_bundle(src_path)

def export_to_file(name, token, dest_path):
    """Copy a profile's current archive to ``dest_path``.

    The working copy is snapshotted first, so the exported file reflects any
    mutations an automation made.
    """
    name = sanitize_profile_name(name)
    if is_incognito(name):
        raise ValueError(
            "The Incognito profile is temporary and cannot be exported.")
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

def export_to_bundle(name, token, dest_path):
    """Write a profile to a ``.webstudio`` exchange bundle."""
    if is_incognito(name):
        raise ValueError(
            "The Incognito profile is temporary and cannot be exported.")
    from webstudio.project.bundle import export_profile_bundle
    return export_profile_bundle(name, token, dest_path)

def duplicate_profile(token, name, new_name):
    """Copy a profile under ``new_name``; returns the name actually used."""
    name = sanitize_profile_name(name)
    if is_incognito(name):
        raise ValueError(
            "The Incognito profile is temporary and cannot be duplicated.")
    if not new_name or sanitize_profile_name(new_name) != new_name:
        raise ValueError("Enter a valid name for the copy (it must not be "
                         "empty or contain path separators).")
    if is_incognito(new_name):
        raise ValueError(
            "The name 'Incognito' is reserved for the built-in temporary "
            "profile.")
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
    if is_incognito(old_name):
        raise ValueError(
            "The Incognito profile is permanent and cannot be renamed.")
    if not new_name or sanitize_profile_name(new_name) != new_name:
        raise ValueError("Enter a valid profile name (it must not be empty "
                         "or contain path separators).")
    new_name = sanitize_profile_name(new_name)
    if is_incognito(new_name):
        raise ValueError(
            "The name 'Incognito' is reserved for the built-in temporary "
            "profile.")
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
    if is_incognito(name):
        raise ValueError(
            "The Incognito profile is permanent and cannot be deleted.")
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

def clear_profile_data(name, token=BUILTIN_TOKEN):
    """Remove a built-in profile's cookies and site data, keeping its identity.

    The working copy, its cache and the archived snapshot all have to go: if
    only the working copy were removed, ``prepare_working_dir`` would restore
    the old cookies from the archive on the next launch.  The profile is
    recreated empty so it remains selectable in the library.  Incognito has
    no archive, so clearing it starts a fresh temporary session instead.
    """
    if token != BUILTIN_TOKEN:
        raise ValueError("Only built-in browser profiles can be cleared.")
    name = sanitize_profile_name(name)
    if is_incognito(name):
        from webstudio.browser.profiles.incognito import reset_incognito
        reset_incognito(incognito_scope(name))
        return True
    archive = wsp_path(name, token)
    root = working_root(name, token)
    _data_dir, cache_dir = profile_dirs(name)
    if not os.path.exists(archive) and not os.path.isdir(root):
        raise ValueError(f"Profile '{name}' does not exist.")

    # Drop the cached NetworkSession before touching its files.  The caller is
    # responsible for closing any WebViews that still use it.
    forget_profile(name, token)
    with _SYNC_LOCK:
        for path in (root, cache_dir):
            if os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.exists(path):
                os.unlink(path)
        if os.path.exists(archive):
            os.unlink(archive)
        ensure_profile(name)
    # zip_working_dir takes _SYNC_LOCK itself; keep it outside the block.
    # An empty archive keeps the profile in the manager and prevents the next
    # session from unpacking the deleted one again.
    zip_working_dir(root, archive, token)
    return True
