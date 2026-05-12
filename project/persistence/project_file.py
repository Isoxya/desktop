# -*- coding: utf-8 -*-
"""Saving and loading a project file.

Project files are the user's only copy of their work, so writes are atomic and
the previous contents are kept as a ``.bak`` sibling.  A project that cannot be
decoded is reported instead of being silently replaced by an empty one.
"""

import copy
import json
import os
import time

from webstudio import variables as variable_module
from webstudio.actions.tree import ensure_action_ids
from webstudio.project.chat import _validate_ai_run, _validate_chat
from webstudio.project.errors import StateLoadError
from webstudio.project.migrations import _ensure_block_children
from webstudio.utils.files import atomic_copy_file, atomic_write_text

BACKUP_SUFFIX = ".bak"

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
                   chat=None, ai_run=None, ai_mode=None):
    """Write the project file atomically.  Returns ``True`` on success.

    Serialization happens *before* the destination is touched, so a variable
    that cannot be encoded leaves the on-disk project exactly as it was.

    ``locked`` records whether the project is protected against edits; it is
    part of the file so the protection survives a restart.

    ``chat`` is the AI conversation; it belongs to the project, so it is
    written next to the actions and the variables.  ``ai_run`` is the durable
    state of an agent run that has not finished yet; it lets a crash resume
    from the last saved step instead of treating the work as cancelled.
    ``ai_mode`` is the project's AI mode, either ``build`` or ``agent``.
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
    if isinstance(ai_run, dict) and ai_run:
        state_data["ai_run"] = ai_run
    if ai_mode in ("build", "agent"):
        state_data["ai_mode"] = ai_mode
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

def load_app_state(state_file_path, default_variables, default_webdriver_config,
                   include_run=False, include_mode=False):
    """Read a project file.

    Raises :class:`StateLoadError` when the file exists but cannot be decoded.
    Callers must *never* silently overwrite a file after this error: the data
    may still be recoverable by hand.

    With ``include_run`` the agent's saved run state is returned after the
    conversation.  With ``include_mode`` the saved AI mode follows it.  The
    default five-value return keeps older callers working.
    """
    if not state_file_path or not os.path.exists(state_file_path):
        variables = variable_module.as_variable_lists(
            copy.deepcopy(default_variables))
        result = ([], variables, copy.deepcopy(default_webdriver_config),
                  False, [])
        if include_run:
            result += (None,)
        if include_mode:
            result += ("build",)
        return result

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
    _ensure_block_children(actions)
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

    # The AI conversation and an unfinished agent run are only in newer
    # project files.  Pending tools survive only when the saved run can
    # actually be resumed; otherwise they are closed as interrupted.
    ai_run = _validate_ai_run(data.get("ai_run"))
    resumable = bool(ai_run and ai_run.get("active")
                     and not ai_run.get("cancelled"))
    chat = _validate_chat(data.get("chat", []),
                          preserve_pending=bool(include_run and resumable))
    ai_mode = "agent" if data.get("ai_mode") == "agent" else "build"

    result = (actions, variables, webdriver_config, locked, chat)
    if include_run:
        result += (ai_run,)
    if include_mode:
        result += (ai_mode,)
    return result
