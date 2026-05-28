# -*- coding: utf-8 -*-
"""Finding external browsers and importing their own profile directories."""

import json
import os
import subprocess
import tempfile
import time
import zipfile

from webstudio.browser.config import BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE
from webstudio.browser.profiles.archive import (
    _fsync_dir, _zip_tree, prepare_working_dir, read_manifest,
)
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, DEFAULT_PROFILE, browser_token, sanitize_profile_name,
    wsp_filename,
)
from webstudio.browser.profiles.paths import _SYNC_LOCK, wsp_path, working_root
from webstudio.browser.profiles.sync import mark_dirty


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
