# -*- coding: utf-8 -*-
"""Portable exports: projects, subflow projects and browser profiles."""

import io
import json
import os
import shutil
import tempfile
import warnings
import zipfile

from webstudio.project.archive import (
    ARCHIVE_FORMAT, ARCHIVE_VERSION, MANIFEST_MEMBER, PROJECT_MEMBER,
    is_archive, read_project_json,
)
from webstudio.project.chat_archive import (
    CHAT_MEMBER, read_project_chat,
)
from webstudio.utils.files import clone_file

BUNDLE_SUBFLOWS = "subflows/"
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
    from webstudio.browser import profiles
    from webstudio.browser.profiles.names import wsp_filename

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


def _normalized_project(source, destination):
    """Write a legacy plain-JSON project as a current archive."""
    from webstudio.project import load_app_state, save_app_state
    from webstudio.settings.defaults import (
        DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
    )

    (actions, variables, config, locked, chat, ai_run, ai_mode,
     inputs, outputs, subflow_inputs,
     subflow_protected, subflow_description,
     subflow_input_descriptions) = load_app_state(
        source, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
        include_run=True, include_mode=True, include_project=True,
        include_subflow_inputs=True, include_subflow_protected=True,
        include_subflow_description=True,
        include_subflow_input_descriptions=True)
    if not save_app_state(
            destination, actions, variables, config, locked=locked, chat=chat,
            ai_run=ai_run, ai_mode=ai_mode,
            project_inputs=inputs, project_outputs=outputs,
            subflow_inputs=subflow_inputs,
            subflow_protected=subflow_protected,
            subflow_description=subflow_description,
            subflow_input_descriptions=subflow_input_descriptions):
        raise ValueError("The legacy project could not be converted.")
    return destination


def _copy_project_members(original, target, skip_members=()):
    """Stream a project's own members into a new bundle, skipping old extras.

    Duplicate members from an incremental archive are collapsed to their last
    version.  Assets are stored rather than deflated, so the copy never has to
    hold a whole member in memory or spend time recompressing it.
    """
    skipped = set(skip_members)
    seen = set()
    for name in original.namelist():
        if name in seen:
            continue
        seen.add(name)
        if name in skipped or name.endswith("/") \
                or name == MANIFEST_MEMBER \
                or name.startswith(BUNDLE_SUBFLOWS) \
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


def _append_extras(target, source, subflow_paths, profile_path, manifest):
    """Add selected subflow projects and the profile to an open bundle."""
    for path in subflow_paths or []:
        path = os.path.abspath(str(path or ""))
        if not os.path.isfile(path) or path == source:
            continue
        filename = os.path.basename(path)
        _append_file_member(
            target, BUNDLE_SUBFLOWS + filename, path)
        manifest["subflows"].append(filename)

    if profile_path is not None:
        filename = os.path.basename(profile_path)
        _append_file_member(
            target, BUNDLE_PROFILE + filename, profile_path)
        manifest["profile"] = filename


def export_bundle(source, destination, subflow_paths=(), profile=None,
                  include_chat=True):
    """Write a zip bundle with the project and the selected extras.

    ``subflow_paths`` are library project files; each is stored as a normal
    project file under ``subflows/``.  ``profile`` is an optional
    ``(name, token)`` pair for the browser profile archive.  ``include_chat``
    controls whether the project's AI conversation is copied into the bundle.

    A project that has no old extras is exported by cloning the archive and
    appending a new manifest, so its large asset members are never
    recompressed.  Bundles that must remove a previously included profile or
    conversation are rewritten member by member.
    """
    source = os.path.abspath(str(source or ""))
    destination = str(destination or "")
    if not destination.lower().endswith(".webstudio"):
        destination += ".webstudio"
    if not os.path.isfile(source):
        raise ValueError("The project file does not exist.")
    if os.path.abspath(destination) == source:
        raise ValueError(
            "Export to a different file; a project cannot be exported over "
            "itself.")

    archive_source = is_archive(source)
    old = {}
    names = []
    project_data = None
    has_chat_member = False
    has_legacy_chat = False
    if archive_source:
        with zipfile.ZipFile(source) as original:
            old = _read_json_manifest(original)
            names = original.namelist()
        project_data = read_project_json(source)
        has_legacy_chat = "chat" in project_data
        project_data.pop("chat", None)
        has_chat_member = CHAT_MEMBER in names
    chat = read_project_chat(source) if include_chat else []
    has_old_extras = any(
        name.startswith(BUNDLE_SUBFLOWS) or name.startswith(BUNDLE_PROFILE)
        for name in names)
    fast_path = (archive_source and not has_old_extras
                 and not has_legacy_chat
                 and (include_chat or not has_chat_member))

    manifest = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "project": os.path.basename(source),
        "subflows": [],
        "profile": None,
        "bundle": {"version": BUNDLE_VERSION},
    }
    manifest.update({
        key: value for key, value in old.items()
        if key not in ("format", "version", "subflows", "profile", "bundle")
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
                _append_extras(
                    target, source, subflow_paths, profile_path, manifest)
                manifest["has_chat"] = bool(chat) if include_chat else False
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
                if archive_source:
                    with zipfile.ZipFile(source) as original:
                        _copy_project_members(
                            original, target,
                            skip_members={PROJECT_MEMBER, CHAT_MEMBER})
                else:
                    with tempfile.TemporaryDirectory(
                            prefix="webstudio-normalize-") as work:
                        normalized = _normalized_project(
                            source, os.path.join(work, "project.webstudio"))
                        with zipfile.ZipFile(normalized) as original:
                            _copy_project_members(
                                original, target,
                                skip_members={PROJECT_MEMBER, CHAT_MEMBER})
                        project_data = read_project_json(normalized)
                        project_data.pop("chat", None)
                        if include_chat:
                            chat = read_project_chat(normalized)
                target.writestr(
                    PROJECT_MEMBER, _json_bytes(project_data),
                    compress_type=zipfile.ZIP_DEFLATED)
                if include_chat:
                    target.writestr(
                        CHAT_MEMBER, _json_bytes(chat),
                        compress_type=zipfile.ZIP_DEFLATED)
                _append_extras(
                    target, source, subflow_paths, profile_path, manifest)
                manifest["has_chat"] = bool(chat) if include_chat else False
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
    """Write one browser profile as a profile-only ``.webstudio`` bundle.

    The profile is snapshotted into its normal ``.wsp`` archive and stored as
    the bundle's only payload member.  Internal storage stays unchanged; this
    function only changes the exchange container.
    """
    destination = str(destination or "")
    if not destination.lower().endswith(".webstudio"):
        destination += ".webstudio"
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
        "subflows": [],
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


def bundle_members(path):
    """The subflow and profile member names in a bundle."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return [], []
    subflows = [name for name in names
                if name.startswith(BUNDLE_SUBFLOWS)
                and name.lower().endswith(".webstudio")]
    profiles = [name for name in names
                if name.startswith(BUNDLE_PROFILE)
                and name.lower().endswith(".wsp")]
    return subflows, profiles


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
    _subflows, members = bundle_members(path)
    if not members:
        return None
    from webstudio.browser.profiles.names import parse_wsp_filename

    member = members[0]
    name, token = parse_wsp_filename(os.path.basename(member))
    return {
        "member": member,
        "name": name or "Default",
        "token": token or _profile_member_token(path, member),
    }


def bundle_extras(path):
    """The embedded subflow members and profile metadata in a bundle."""
    subflows, profiles = bundle_members(path)
    return subflows, (bundle_profile(path) if profiles else None)


def _rewrite_calls(actions, renames):
    """Point Call_Subflow blocks at the names the import actually installed."""
    from webstudio.actions.tree import iter_actions

    changed = False
    folded = {str(key).lower(): value for key, value in renames.items()}
    for action in iter_actions(actions):
        if action.get("name") != "Call_Subflow":
            continue
        reference = str(action.get("subflow") or "")
        replacement = folded.get(reference.lower())
        if replacement and replacement != reference:
            action["subflow"] = replacement
            changed = True
    return changed


def _rewrite_project(path, renames, profile_renames=None):
    """Rewrite subflow and profile references in an imported project."""
    if not renames and not profile_renames:
        return
    from webstudio.project import load_app_state, save_app_state
    from webstudio.settings.defaults import (
        DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
    )

    (actions, variables, config, locked, chat, ai_run, ai_mode,
     inputs, outputs, subflow_inputs,
     subflow_protected, subflow_description,
     subflow_input_descriptions) = load_app_state(
        path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
        include_run=True, include_mode=True, include_project=True,
        include_subflow_inputs=True, include_subflow_protected=True,
        include_subflow_description=True,
        include_subflow_input_descriptions=True)
    changed = _rewrite_calls(actions, renames or {})
    folded_profiles = {str(key).lower(): value
                       for key, value in (profile_renames or {}).items()}
    for key in ("profile", "builtin_profile"):
        current_profile = str(config.get(key) or "")
        replacement = folded_profiles.get(current_profile.lower())
        if replacement:
            config[key] = replacement
            changed = True
    if not changed:
        return
    save_app_state(
        path, actions, variables, config, locked=locked, chat=chat,
        ai_run=ai_run, ai_mode=ai_mode,
        project_inputs=inputs, project_outputs=outputs,
        subflow_inputs=subflow_inputs,
        subflow_protected=subflow_protected,
        subflow_description=subflow_description,
        subflow_input_descriptions=subflow_input_descriptions)


def install_bundle_extras(path, subflow_directory=None, project_path=None,
                          install_subflows=True, install_profile=True,
                          reuse_existing_subflows=False):
    """Import a bundle's subflow projects and profile into the app library.

    If a subflow name is already taken, the imported copy is given a unique
    name.  ``project_path`` is then updated, and the imported subflow projects
    are updated too, so every call keeps pointing at the copy that belongs to
    this bundle instead of breaking or silently using an older flow.

    ``install_profile`` may be false when the caller asked the user to choose
    an existing profile instead of importing the embedded one.
    ``reuse_existing_subflows`` keeps an already-installed project under the
    same name instead of making a renamed copy; use it when the original
    project is opened and its calls cannot be rewritten.
    """
    subflow_names, profile_names = bundle_members(path)
    installed = {"subflows": [], "profile": None}
    if not ((install_subflows and subflow_names)
            or (install_profile and profile_names)):
        return installed
    renamed = {}
    profile_renamed = {}
    with tempfile.TemporaryDirectory(prefix="webstudio-bundle-") as work:
        with zipfile.ZipFile(path) as archive:
            if install_subflows:
                from webstudio.project.subflows import (
                    import_subflow_file, load_library,
                )
                existing = {}
                if reuse_existing_subflows:
                    existing = {
                        str(item.get("name") or "").lower(): item
                        for item in load_library(subflow_directory)
                    }
                for name in subflow_names:
                    original = os.path.splitext(os.path.basename(name))[0]
                    if (reuse_existing_subflows
                            and original.lower() in existing):
                        installed["subflows"].append(
                            existing[original.lower()])
                        continue
                    destination = os.path.join(work, os.path.basename(name))
                    with archive.open(name) as source, open(destination, "wb") as target:
                        shutil.copyfileobj(source, target)
                    record = import_subflow_file(destination, subflow_directory)
                    installed["subflows"].append(record)
                    if reuse_existing_subflows:
                        existing[str(record.get("name") or "").lower()] = record
                    if record.get("name") != original:
                        renamed[original] = record.get("name")
            if install_profile:
                for name in profile_names:
                    destination = os.path.join(work, os.path.basename(name))
                    with archive.open(name) as source, open(destination, "wb") as target:
                        shutil.copyfileobj(source, target)
                    from webstudio.browser import profiles
                    from webstudio.browser.profiles.names import parse_wsp_filename
                    record = profiles.import_from_file(destination)
                    installed["profile"] = record
                    original = parse_wsp_filename(
                        os.path.basename(name))[0]
                    if original and record.get("name") != original:
                        profile_renamed[original] = record.get("name")
    if renamed or profile_renamed:
        for record in installed["subflows"]:
            _rewrite_project(record.get("path"), renamed, profile_renamed)
        if project_path:
            _rewrite_project(project_path, renamed, profile_renamed)
    return installed


def import_profile_bundle(path):
    """Import the browser profile embedded in a ``.webstudio`` bundle.

    The bundle may be a profile-only exchange file or a project bundle that
    carries a profile.  Raw ``.wsp`` files remain accepted for profiles
    exported by older versions.
    """
    path = os.path.abspath(str(path or ""))
    if not os.path.isfile(path):
        raise ValueError("File not found.")
    if path.lower().endswith(".wsp"):
        from webstudio.browser import profiles
        return profiles.import_from_file(path)
    _subflows, profile_names = bundle_members(path)
    if not profile_names:
        raise ValueError("This WebStudio file contains no browser profile.")
    installed = install_bundle_extras(
        path, install_subflows=False, install_profile=True)
    record = installed.get("profile")
    if not record:
        raise ValueError("The browser profile could not be imported.")
    return record


def set_project_profile(path, profile_name, token=None):
    """Rewrite a project's saved browser-profile selection.

    The built-in browser is the only backend, so the profile is always stored
    under ``builtin_profile``.
    """
    name = str(profile_name or "").strip()
    if not name:
        raise ValueError("Choose a browser profile.")
    from webstudio.project import load_app_state, save_app_state
    from webstudio.settings.defaults import (
        DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
    )

    (actions, variables, config, locked, chat, ai_run, ai_mode,
     inputs, outputs, subflow_inputs,
     subflow_protected, subflow_description,
     subflow_input_descriptions) = load_app_state(
        path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
        include_run=True, include_mode=True, include_project=True,
        include_subflow_inputs=True, include_subflow_protected=True,
        include_subflow_description=True,
        include_subflow_input_descriptions=True)
    if config.get("builtin_profile") == name:
        return False
    config["builtin_profile"] = name
    if not save_app_state(
            path, actions, variables, config, locked=locked, chat=chat,
            ai_run=ai_run, ai_mode=ai_mode,
            project_inputs=inputs, project_outputs=outputs,
            subflow_inputs=subflow_inputs,
            subflow_protected=subflow_protected,
            subflow_description=subflow_description,
            subflow_input_descriptions=subflow_input_descriptions):
        raise ValueError("The project's profile selection could not be saved.")
    return True


__all__ = [
    "BUNDLE_PROFILE", "BUNDLE_SUBFLOWS", "BUNDLE_VERSION", "bundle_extras",
    "bundle_members", "bundle_profile", "export_bundle",
    "export_profile_bundle", "import_profile_bundle",
    "install_bundle_extras", "set_project_profile",
]
