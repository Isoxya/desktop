# -*- coding: utf-8 -*-
"""Portable exports: projects and browser profiles."""

import io
import json
import os
import shutil
import tempfile
import warnings
import zipfile

from isoxya.projects.core.archive import (
    ARCHIVE_FORMAT, ARCHIVE_VERSION, MANIFEST_MEMBER, PROJECT_MEMBER,
    is_archive, read_project_json,
)
from isoxya.projects.core.chat_archive import (
    CHAT_MEMBER, read_project_chat,
)
from isoxya.utils.files import clone_file

BUNDLE_PROFILE = "profile/"
BUNDLE_VERSION = 1


def _read_json_manifest(archive):
    try:
        return json.loads(
            archive.read(MANIFEST_MEMBER).decode("utf-8") or "{}")
    except (KeyError, ValueError):
        return {}


def _json_bytes(value):
    return json.dumps(value, indent=4).encode("utf-8")


def _profile_archive(name, token):
    """A temporary ``.wsp`` path for one profile, or ``None``."""
    from isoxya.browser import profiles
    from isoxya.browser.profiles.names import wsp_filename

    handle, placeholder = tempfile.mkstemp(prefix=".wsp-bundle-")
    os.close(handle)
    path = os.path.join(os.path.dirname(placeholder),
                        wsp_filename(name, token))
    try:
        os.remove(placeholder)
    except OSError:
        pass
    try:
        profiles.export_to_file(name, token, path)
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        raise
    return path


def _copy_project_members(original, target, skip_members=()):
    """Stream a project's own members into a new bundle.

    Duplicate members from an incremental archive are collapsed to their last
    version.  File members are stored rather than deflated, so the copy never
    has to hold a whole member in memory or spend time recompressing it.
    """
    skipped = set(skip_members)
    seen = set()
    for name in original.namelist():
        if name in seen:
            continue
        seen.add(name)
        if name in skipped or name.endswith("/") \
                or name == MANIFEST_MEMBER \
                or name.startswith(BUNDLE_PROFILE):
            continue
        info = original.getinfo(name)
        copied = zipfile.ZipInfo(info.filename, info.date_time)
        copied.compress_type = zipfile.ZIP_STORED
        copied.external_attr = info.external_attr
        copied.internal_attr = info.internal_attr
        copied.create_system = info.create_system
        with original.open(name) as source, target.open(
                copied, "w", force_zip64=info.file_size > 2**31 - 1) as sink:
            shutil.copyfileobj(source, sink)


def _append_file_member(target, name, source):
    """Stream one existing file into an open bundle without loading it."""
    info = zipfile.ZipInfo.from_file(
        source, name, strict_timestamps=False)
    info.compress_type = zipfile.ZIP_STORED
    with open(source, "rb") as handle, target.open(
            info, "w", force_zip64=info.file_size > 2**31 - 1) as sink:
        shutil.copyfileobj(handle, sink)


def _append_extras(target, profile_path, manifest):
    """Add the optional browser profile to an open bundle."""
    if profile_path is not None:
        filename = os.path.basename(profile_path)
        _append_file_member(
            target, BUNDLE_PROFILE + filename, profile_path)
        manifest["profile"] = filename


def export_bundle(source, destination, profile=None, include_chat=True,
                  include_browser_session=True):
    """Write a zip bundle with the project and the optional profile.

    ``profile`` is an optional ``(name, token)`` pair for the browser profile
    archive.  ``include_chat`` controls whether the project's AI conversation
    is copied into the bundle.  ``include_browser_session`` controls whether
    the project's open browser tab URLs are kept in the exported project.

    A project that has no old extras is exported by cloning the archive and
    appending a new manifest, so its large asset members are never
    recompressed.  Bundles that must remove a previously included profile or
    conversation are rewritten member by member.
    """
    source = os.path.abspath(str(source or ""))
    destination = str(destination or "")
    if not destination.lower().endswith(".isy"):
        destination += ".isy"
    if not os.path.isfile(source):
        raise ValueError("The project file does not exist.")
    if not is_archive(source):
        raise ValueError("The project file is not a Isoxya archive.")
    if os.path.abspath(destination) == source:
        raise ValueError(
            "Export to a different file; a project cannot be exported over "
            "itself.")

    old = {}
    names = []
    has_chat_member = False
    with zipfile.ZipFile(source) as original:
        old = _read_json_manifest(original)
        names = original.namelist()
    project_data = read_project_json(source)
    has_chat_member = CHAT_MEMBER in names
    chat = read_project_chat(source) if include_chat else []
    has_profile_member = any(
        name.startswith(BUNDLE_PROFILE) for name in names)
    has_browser_session = (isinstance(project_data, dict)
                           and "browser_session" in project_data)
    strip_browser_session = (not include_browser_session
                             and has_browser_session)
    if strip_browser_session:
        project_data = dict(project_data)
        project_data.pop("browser_session", None)
    fast_path = (not has_profile_member
                 and (include_chat or not has_chat_member)
                 and not strip_browser_session)

    manifest = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "project": os.path.basename(source),
        "profile": None,
        "bundle": {"version": BUNDLE_VERSION},
    }
    manifest.update({
        key: value for key, value in old.items()
        if key not in ("format", "version", "profile", "bundle")
    })
    manifest["format"] = ARCHIVE_FORMAT
    manifest["version"] = ARCHIVE_VERSION
    manifest["project"] = os.path.basename(source)

    profile_path = _profile_archive(*profile) if profile else None
    temporary = destination + ".tmp-export"
    try:
        if fast_path:
            clone_file(source, temporary)
            with zipfile.ZipFile(
                    temporary, "a", zipfile.ZIP_DEFLATED) as target:
                if include_chat and not has_chat_member:
                    target.writestr(
                        CHAT_MEMBER, _json_bytes(chat),
                        compress_type=zipfile.ZIP_DEFLATED)
                _append_extras(target, profile_path, manifest)
                manifest["has_chat"] = bool(chat) if include_chat else False
                manifest["has_browser_session"] = bool(
                    include_browser_session and has_browser_session)
                with warnings.catch_warnings():
                    warnings.filterwarnings(
                        "ignore", message="Duplicate name",
                        category=UserWarning)
                    target.writestr(
                        MANIFEST_MEMBER,
                        json.dumps(manifest, indent=2).encode("utf-8"),
                        compress_type=zipfile.ZIP_DEFLATED)
        else:
            with zipfile.ZipFile(
                    temporary, "w", zipfile.ZIP_DEFLATED) as target:
                with zipfile.ZipFile(source) as original:
                    _copy_project_members(
                        original, target,
                        skip_members={PROJECT_MEMBER, CHAT_MEMBER})
                target.writestr(
                    PROJECT_MEMBER, _json_bytes(project_data),
                    compress_type=zipfile.ZIP_DEFLATED)
                if include_chat:
                    target.writestr(
                        CHAT_MEMBER, _json_bytes(chat),
                        compress_type=zipfile.ZIP_DEFLATED)
                _append_extras(target, profile_path, manifest)
                manifest["has_chat"] = bool(chat) if include_chat else False
                manifest["has_browser_session"] = bool(
                    include_browser_session and has_browser_session)
                target.writestr(
                    MANIFEST_MEMBER,
                    json.dumps(manifest, indent=2).encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED)
        os.replace(temporary, destination)
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    finally:
        if profile_path is not None:
            try:
                os.remove(profile_path)
            except OSError:
                pass
    return destination


def export_profile_bundle(name, token, destination):
    """Write one browser profile as a profile-only ``.isy`` bundle.

    The profile is snapshotted into its normal ``.wsp`` archive and stored as
    the bundle's only payload member.  Internal storage stays unchanged; this
    function only changes the exchange container.
    """
    destination = str(destination or "")
    if not destination.lower().endswith(".isy"):
        destination += ".isy"
    destination = os.path.abspath(destination)
    parent = os.path.dirname(destination)
    if not os.path.isdir(parent):
        raise ValueError(f"The folder {parent} does not exist.")

    profile_path = _profile_archive(name, token)
    filename = os.path.basename(profile_path)
    manifest = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "kind": "profile",
        "project": None,
        "profile": filename,
        "bundle": {"version": BUNDLE_VERSION},
    }
    temporary = destination + ".tmp-export"
    try:
        with zipfile.ZipFile(
                temporary, "w", zipfile.ZIP_DEFLATED) as target:
            _append_file_member(
                target, BUNDLE_PROFILE + filename, profile_path)
            target.writestr(
                MANIFEST_MEMBER,
                json.dumps(manifest, indent=2).encode("utf-8"),
                compress_type=zipfile.ZIP_DEFLATED)
        os.replace(temporary, destination)
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    finally:
        try:
            os.remove(profile_path)
        except OSError:
            pass
    return destination


def bundle_profile_members(path):
    """The profile member names in a bundle."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return []
    return [name for name in names
            if name.startswith(BUNDLE_PROFILE)
            and name.lower().endswith(".wsp")]


def _profile_member_token(path, member):
    """Read the browser token stored inside an embedded profile archive."""
    try:
        with zipfile.ZipFile(path) as archive:
            data = archive.read(member)
        with zipfile.ZipFile(io.BytesIO(data)) as profile_archive:
            manifest = json.loads(
                profile_archive.read("manifest.json").decode("utf-8"))
        token = str((manifest or {}).get("browser") or "").strip().lower()
        return token or None
    except (KeyError, OSError, ValueError, zipfile.BadZipFile):
        return None


def bundle_profile(path):
    """Metadata for the first browser profile embedded in a bundle, or None."""
    members = bundle_profile_members(path)
    if not members:
        return None
    from isoxya.browser.profiles.names import parse_wsp_filename

    member = members[0]
    name, token = parse_wsp_filename(os.path.basename(member))
    return {
        "member": member,
        "name": name or "Default",
        "token": token or _profile_member_token(path, member),
    }


def _rewrite_project(path, profile_renames=None):
    """Rewrite profile references in an imported project."""
    if not profile_renames:
        return
    from isoxya.projects.core import load_app_state, save_app_state
    from isoxya.settings.defaults import (
        DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
    )

    (actions, variables, config, locked, chat, ai_run, ai_mode,
     inputs, outputs, subflow_inputs, subflow_description,
     subflow_input_descriptions, subflow_tab_mode,
     subflow_tab_profile, subflow_resolution, local_subflows, extension,
     browser_session) = load_app_state(
        path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
        include_run=True, include_mode=True, include_project=True,
        include_subflow_inputs=True,
        include_subflow_description=True,
        include_subflow_input_descriptions=True,
        include_subflow_tab=True, include_subflow_resolution=True,
        include_local_subflows=True,
        include_extension=True, include_browser_session=True)
    changed = False
    folded_profiles = {str(key).lower(): value
                       for key, value in (profile_renames or {}).items()}
    for key in ("profile", "builtin_profile"):
        current_profile = str(config.get(key) or "")
        replacement = folded_profiles.get(current_profile.lower())
        if replacement:
            config[key] = replacement
            changed = True
    if subflow_tab_profile:
        replacement = folded_profiles.get(str(subflow_tab_profile).lower())
        if replacement:
            subflow_tab_profile = replacement
            changed = True
    for record in local_subflows or []:
        old_profile = str(record.get("subflow_tab_profile") or "")
        replacement = folded_profiles.get(old_profile.lower())
        if replacement:
            record["subflow_tab_profile"] = replacement
            changed = True
    if not changed:
        return
    save_app_state(
        path, actions, variables, config, locked=locked, chat=chat,
        ai_run=ai_run, ai_mode=ai_mode,
        project_inputs=inputs, project_outputs=outputs,
        subflow_inputs=subflow_inputs,
        subflow_description=subflow_description,
        subflow_input_descriptions=subflow_input_descriptions,
        subflow_tab_mode=subflow_tab_mode,
        subflow_tab_profile=subflow_tab_profile,
        subflow_resolution=subflow_resolution,
        local_subflows=local_subflows, extension=extension,
        browser_session=browser_session)


def install_bundle_extras(path, project_path=None, install_profile=True):
    """Import a bundle's browser profile.

    ``install_profile`` may be false when the caller asked the user to choose
    an existing profile instead of importing the embedded one.
    """
    profile_names = bundle_profile_members(path)
    installed = {"profile": None}
    if not (install_profile and profile_names):
        return installed
    profile_renamed = {}
    with tempfile.TemporaryDirectory(prefix="isoxya-bundle-") as work:
        with zipfile.ZipFile(path) as archive:
            for name in profile_names:
                destination = os.path.join(work, os.path.basename(name))
                with archive.open(name) as source, open(destination, "wb") as target:
                    shutil.copyfileobj(source, target)
                from isoxya.browser import profiles
                from isoxya.browser.profiles.names import parse_wsp_filename
                record = profiles.import_from_file(destination)
                installed["profile"] = record
                original = parse_wsp_filename(
                    os.path.basename(name))[0]
                if original and record.get("name") != original:
                    profile_renamed[original] = record.get("name")
    if profile_renamed and project_path:
        _rewrite_project(project_path, profile_renamed)
    return installed


def import_profile_bundle(path):
    """Import the browser profile embedded in a ``.isy`` bundle.

    The bundle may be a profile-only exchange file or a project bundle that
    carries a profile.
    """
    path = os.path.abspath(str(path or ""))
    if not os.path.isfile(path):
        raise ValueError("File not found.")
    profile_names = bundle_profile_members(path)
    if not profile_names:
        raise ValueError("This Isoxya file contains no browser profile.")
    installed = install_bundle_extras(path, install_profile=True)
    record = installed.get("profile")
    if not record:
        raise ValueError("The browser profile could not be imported.")
    return record


def set_project_profile(path, profile_name, replace_profile=None):
    """Rewrite a project's saved browser-profile selection.

    The built-in browser is the only backend, so the profile is always stored
    under ``builtin_profile``.  ``replace_profile`` names the bundle's
    embedded profile being replaced: a subflow call tab that referenced it
    is pointed at the chosen installed profile too, so the subflow does not
    fall back to Default when it is called.
    """
    name = str(profile_name or "").strip()
    if not name:
        raise ValueError("Choose a browser profile.")
    from isoxya.projects.core import load_app_state, save_app_state
    from isoxya.settings.defaults import (
        DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
    )

    (actions, variables, config, locked, chat, ai_run, ai_mode,
     inputs, outputs, subflow_inputs, subflow_description,
     subflow_input_descriptions, subflow_tab_mode,
     subflow_tab_profile, subflow_resolution, local_subflows, extension,
     browser_session) = load_app_state(
        path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
        include_run=True, include_mode=True, include_project=True,
        include_subflow_inputs=True,
        include_subflow_description=True,
        include_subflow_input_descriptions=True,
        include_subflow_tab=True, include_subflow_resolution=True,
        include_local_subflows=True,
        include_extension=True, include_browser_session=True)
    old_profile = str(config.get("builtin_profile") or "").strip()
    replaced = str(replace_profile or old_profile or "").strip()
    changed = False
    if old_profile != name:
        config["builtin_profile"] = name
        changed = True
    if (replaced and subflow_tab_profile
            and str(subflow_tab_profile).strip().casefold()
            == replaced.casefold()):
        subflow_tab_profile = name
        changed = True
    for record in local_subflows or []:
        old = str(record.get("subflow_tab_profile") or "").strip()
        if replaced and old.casefold() == replaced.casefold():
            record["subflow_tab_profile"] = name
            changed = True
    if not changed:
        return False
    if not save_app_state(
            path, actions, variables, config, locked=locked, chat=chat,
            ai_run=ai_run, ai_mode=ai_mode,
            project_inputs=inputs, project_outputs=outputs,
            subflow_inputs=subflow_inputs,
            subflow_description=subflow_description,
            subflow_input_descriptions=subflow_input_descriptions,
            subflow_tab_mode=subflow_tab_mode,
            subflow_tab_profile=subflow_tab_profile,
            subflow_resolution=subflow_resolution,
            local_subflows=local_subflows, extension=extension,
            browser_session=browser_session):
        raise ValueError("The project's profile selection could not be saved.")
    return True


__all__ = [
    "BUNDLE_PROFILE", "BUNDLE_VERSION",
    "bundle_profile", "bundle_profile_members", "export_bundle",
    "export_profile_bundle", "import_profile_bundle",
    "install_bundle_extras", "set_project_profile",
]
