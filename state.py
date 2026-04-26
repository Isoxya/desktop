# -*- coding: utf-8 -*-
"""Project file persistence.

Project files are the user's only copy of their work, so writes are atomic and
the previous contents are kept as a ``.bak`` sibling.  A project that cannot be
decoded is reported instead of being silently replaced by an empty one.
"""
import copy
import json
import os
import time

from webstudio import variables as variable_module
from webstudio.utils.helpers import atomic_copy_file, atomic_write_text, ensure_action_ids

BACKUP_SUFFIX = ".bak"


class StateLoadError(Exception):
    """Raised when an existing project file cannot be decoded safely."""


def is_safe_project_name(name):
    """Reject names that would escape the projects directory or be ambiguous."""
    if not name or name.strip() != name or name in (".", ".."):
        return False
    if name.startswith("."):
        return False
    if os.sep in name or "/" in name or "\\" in name:
        return False
    if os.altsep and os.altsep in name:
        return False
    return True


def strip_project_extension(name):
    """The bare project name, with a trailing ``.webstudio`` removed."""
    name = str(name or "")
    if name.endswith(".webstudio"):
        return name[: -len(".webstudio")]
    return name


def _timestamp():
    return time.strftime("%Y%m%d-%H%M%S")


def _unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    counter = 1
    candidate = f"{base}-{counter}{ext}"
    while os.path.exists(candidate):
        counter += 1
        candidate = f"{base}-{counter}{ext}"
    return candidate


def backup_state_file(state_file_path, reason="backup"):
    """Keep a timestamped copy of ``state_file_path``.

    Returns the backup path, or ``None`` when there was nothing to back up.
    The backup lives next to the original (``<name>.webstudio.<reason>-<time>.bak``)
    and is never picked up by the projects list.
    """
    if not state_file_path or not os.path.exists(state_file_path):
        return None

    directory = os.path.dirname(os.path.abspath(state_file_path))
    name = os.path.basename(state_file_path)
    safe_reason = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(reason))
    candidate = _unique_path(os.path.join(directory, f"{name}.{safe_reason}-{_timestamp()}.bak"))
    atomic_copy_file(state_file_path, candidate)
    return candidate


def _rotate_backup(state_file_path):
    """Keep one ``.bak`` with the previous good contents."""
    if not state_file_path or not os.path.exists(state_file_path):
        return
    backup_path = state_file_path + BACKUP_SUFFIX
    try:
        atomic_copy_file(state_file_path, backup_path)
    except OSError as exc:
        # The save itself can still proceed; a missing backup is not fatal.
        print(f"Warning: could not refresh project backup: {exc}")


def save_app_state(state_file_path, actions, variables, webdriver_config, locked=False,
                   chat=None):
    """Write the project file atomically.  Returns ``True`` on success.

    Serialization happens *before* the destination is touched, so a variable
    that cannot be encoded leaves the on-disk project exactly as it was.

    ``locked`` records whether the project is protected against edits; it is
    part of the file so the protection survives a restart.

    ``chat`` is the AI conversation; it belongs to the project, so it is
    written next to the actions and the variables.
    """
    if not state_file_path:
        print("Error saving app state: no project file path is set")
        return False

    state_data = {
        "actions": actions,
        "variables": variables,
        "webdriver_config": webdriver_config,
        "locked": bool(locked),
        "chat": list(chat or []),
    }
    # Lists are stored as plain JSON arrays.  The original names of items
    # moved into a list live beside them, keyed by the list's path.
    remembered_names = variable_module.list_names(variables)
    if remembered_names:
        state_data["variable_names"] = remembered_names

    try:
        # Encode first: never truncate the project if this raises.
        payload = json.dumps(state_data, indent=4)
    except Exception as exc:
        print(f"Error saving app state: project data is not JSON-serialisable: {exc}")
        return False

    try:
        _rotate_backup(state_file_path)
        atomic_write_text(state_file_path, payload)
        return True
    except Exception as exc:
        print(f"Error saving app state: {exc}")
        return False


def _validate_actions(actions, path="actions"):
    if not isinstance(actions, list):
        raise StateLoadError(f"'{path}' is not a list.")
    for index, item in enumerate(actions):
        item_path = f"{path}[{index}]"
        if not isinstance(item, dict):
            raise StateLoadError(f"'{item_path}' is not an action object.")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise StateLoadError(f"'{item_path}' has no action name.")
        children = item.get("children")
        if children is not None:
            if not isinstance(children, list):
                raise StateLoadError(f"'{item_path}.children' is not a list.")
            _validate_actions(children, f"{item_path}.children")


def _validate_chat(chat):
    """The AI conversation of a project.

    The conversation is not worth refusing a project over, so anything that
    does not look like a message is dropped instead of raising.
    """
    if not isinstance(chat, list):
        return []
    messages = []
    for entry in chat:
        if not isinstance(entry, dict):
            continue
        content = entry.get("content")
        if content is None:
            content = ""
        elif not isinstance(content, str):
            content = str(content)
        if not content.strip():
            continue
        role = str(entry.get("role") or "user").strip().lower()
        message = {
            "role": "assistant" if role == "assistant" else "user",
            "content": content,
        }
        # The time a message was said is shown beside it, but a message
        # without one is still a message.
        when = entry.get("time")
        if isinstance(when, str) and when.strip():
            message["time"] = when.strip()
        messages.append(message)
    return messages



def load_app_state(state_file_path, default_variables, default_webdriver_config):
    """Read a project file.

    Raises :class:`StateLoadError` when the file exists but cannot be decoded.
    Callers must *never* silently overwrite a file after this error: the data
    may still be recoverable by hand.
    """
    if not state_file_path or not os.path.exists(state_file_path):
        variables = variable_module.as_variable_lists(
            copy.deepcopy(default_variables))
        return [], variables, copy.deepcopy(default_webdriver_config), False, []

    try:
        with open(state_file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError as exc:
        raise StateLoadError(f"The file could not be read: {exc}") from exc
    except Exception as exc:
        raise StateLoadError(f"The file is not valid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise StateLoadError("The file does not contain a project object.")

    actions = data.get("actions", [])
    if actions is None:
        actions = []
    _validate_actions(actions)
    ensure_action_ids(actions)

    variables = data.get("variables", copy.deepcopy(default_variables))
    if not isinstance(variables, dict):
        raise StateLoadError("'variables' is not a dictionary.")
    remembered_names = data.get("variable_names", {})
    if not isinstance(remembered_names, dict):
        remembered_names = {}
    variables = variable_module.as_variable_lists(variables, remembered_names)

    webdriver_config = data.get("webdriver_config", copy.deepcopy(default_webdriver_config))
    if not isinstance(webdriver_config, dict):
        raise StateLoadError("'webdriver_config' is not a dictionary.")

    locked = bool(data.get("locked"))

    # The AI conversation is only in newer project files.
    chat = _validate_chat(data.get("chat", []))

    return actions, variables, webdriver_config, locked, chat
