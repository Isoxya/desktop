# -*- coding: utf-8 -*-
import os
import re
import ast
import shutil
import subprocess
import tempfile

def find_executable(names):
    search_paths = os.environ.get("PATH", "").split(os.pathsep) + [
        "/app/bin",
        "/usr/bin",
        "/usr/local/bin",
        "/var/lib/flatpak/exports/bin",
        os.path.expanduser("~/.local/share/flatpak/exports/bin")
    ]
    for name in names:
        for path in search_paths:
            full_p = os.path.join(path, name)
            if os.path.isfile(full_p) and os.access(full_p, os.X_OK):
                return full_p
        found = shutil.which(name)
        if found:
            return found
    return None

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


def create_host_browser_wrapper(app_id, native_names):
    wrapper_dir = os.path.expanduser("~/.config/webstudio/bin")
    os.makedirs(wrapper_dir, exist_ok=True)
    wrapper_path = os.path.join(wrapper_dir, f"launch_{app_id.replace('.', '_')}.sh")

    native_checks = " ".join([f'command -v {name} 2>/dev/null' for name in native_names])

    script_content = f"""#!/bin/sh
if command -v flatpak-spawn >/dev/null 2>&1; then
    exec flatpak-spawn --host sh -c '
        if flatpak info --user {app_id} >/dev/null 2>&1; then
            exec flatpak run --user {app_id} "$@"
        elif flatpak info --system {app_id} >/dev/null 2>&1; then
            exec flatpak run --system {app_id} "$@"
        else
            NATIVE_BIN=$({native_checks} | head -n 1)
            if [ -n "$NATIVE_BIN" ]; then
                exec "$NATIVE_BIN" "$@"
            else
                exec flatpak run {app_id} "$@"
            fi
        fi
    ' -- "$@"
else
    if flatpak info --user {app_id} >/dev/null 2>&1; then
        exec flatpak run --user {app_id} "$@"
    elif flatpak info --system {app_id} >/dev/null 2>&1; then
        exec flatpak run --system {app_id} "$@"
    else
        exec {native_names[0]} "$@"
    fi
fi
"""
    with open(wrapper_path, "w", encoding="utf-8") as f:
        f.write(script_content)

    os.chmod(wrapper_path, 0o755)
    return wrapper_path


_SUBSCRIPT_RE = re.compile(r"\[([^\[\]]+)\]")

def split_var_path(expr):
    """"@data['a'][0]" -> ("data", ["a", 0]);  "@x" -> ("x", [])."""
    expr = str(expr).strip().lstrip("@")
    base = expr.split("[", 1)[0].strip()
    keys = []
    for raw in _SUBSCRIPT_RE.findall(expr[len(base):]):
        raw = raw.strip()
        try:
            keys.append(ast.literal_eval(raw))
        except (ValueError, SyntaxError):
            keys.append(raw)
    return base, keys

def walk_path(obj, keys):
    """Follow a list of dict keys / list indexes without using eval()."""
    for key in keys:
        obj = obj[key]
    return obj


_ACTION_ID_RE = re.compile(r"^a(\d+)$")


def iter_actions(actions):
    """Every action of a workflow, parents before their children."""
    for action in actions or []:
        yield action
        children = action.get("children")
        if isinstance(children, list):
            yield from iter_actions(children)


def ensure_action_ids(actions):
    """Give every action a unique id; missing or duplicate ids get a new one.

    Ids are short and typeable (``a1``, ``a2``...).  New ones count up from
    the highest id already in use, so existing ids never change.
    """
    everything = list(iter_actions(actions))
    top = 0
    for action in everything:
        match = _ACTION_ID_RE.match(str(action.get("id") or ""))
        if match:
            top = max(top, int(match.group(1)))
    seen = set()
    for action in everything:
        action_id = action.get("id")
        if not isinstance(action_id, str) or not action_id or action_id in seen:
            top += 1
            action_id = f"a{top}"
            action["id"] = action_id
        seen.add(action_id)


def strip_action_ids(action):
    """Forget the ids of an action and everything inside it (before pasting a copy)."""
    for item in iter_actions([action]):
        item.pop("id", None)
