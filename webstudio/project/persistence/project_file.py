# -*- coding: utf-8 -*-
"""Saving and loading a project file.

Project files are the user's only copy of their work, so writes are atomic and
the previous contents are kept as a ``.bak`` sibling.  A project that cannot be
decoded is reported instead of being silently replaced by an empty one.
"""

import copy
import os
import time

from webstudio import variables as variable_module
from webstudio.actions.tree import ensure_action_ids
from webstudio.browser.config import normalize_project_config
from webstudio.project.archive import (
    read_archive, read_project_json, write_archive,
)
from webstudio.project.chat import _validate_ai_run, _validate_chat
from webstudio.project.errors import StateLoadError
from webstudio.project.schema import SCHEMA_VERSION, validate_project_data
from webstudio.secrets import (
    contains_secret, decode_secret_values, encode_secret_values,
    redact_value,
)
from webstudio.project.local_subflows import from_storage, to_storage
from webstudio.project.subflows import (
    normalize_project_inputs, normalize_project_outputs,
    normalize_subflow_description, normalize_subflow_input_descriptions,
    normalize_subflow_inputs, normalize_subflow_protected,
    normalize_subflow_tab_mode, normalize_subflow_tab_profile,
    validate_project_inputs, validate_project_outputs,
)
from webstudio.settings.execution import strip_execution_settings
from webstudio.utils.files import clone_file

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
    try:
        clone_file(state_file_path, candidate)
    except OSError:
        try:
            os.remove(candidate)
        except OSError:
            pass
        raise
    return candidate


def save_app_state(state_file_path, actions, variables, webdriver_config, locked=False,
                   chat=None, ai_run=None, ai_mode=None,
                   project_inputs=None, project_outputs=None,
                   subflow_inputs=None, subflow_protected=None,
                   subflow_description=None,
                   subflow_input_descriptions=None,
                   subflow_tab_mode=None, subflow_tab_profile=None,
                   local_subflows=None, extension=None):
    """Write the project archive atomically.  Returns ``True`` on success.

    Serialization happens *before* the destination is touched, so a variable
    that cannot be encoded leaves the on-disk project exactly as it was.

    ``locked`` records whether the project is protected against edits; it is
    part of the file so the protection survives a restart.

    ``chat`` is the AI conversation; it is written to a separate ``chat.json``
    member so it does not make every project edit rewrite the transcript.
    ``ai_run`` is the durable state of an agent run that has not finished yet;
    it lets a crash resume from the last saved step instead of treating the
    work as cancelled.  ``ai_mode`` is the project's AI mode, either ``build``
    or ``agent``.

    ``project_inputs`` and ``project_outputs`` describe how a headless run
    supplies values and what it reports back.  ``subflow_inputs`` is the
    optional list of variables a subflow exposes to ``Call_Subflow``; ``None``
    leaves it unset, which keeps the pre-selection behaviour of exposing every
    top-level variable.  ``subflow_protected`` is a reserved subflow flag;
    ``None`` leaves it unset and therefore false.  ``subflow_description`` and
    ``subflow_input_descriptions`` document a subflow for people and AI tools.
    ``subflow_tab_mode`` and ``subflow_tab_profile`` choose whether a called
    subflow runs in the caller's tab or a temporary separate tab, and which
    profile that separate tab uses.  ``local_subflows`` are the in-memory
    records of the subflows stored inside this project (see
    :mod:`webstudio.project.local_subflows`).  ``extension`` is the section
    that makes the file an extension (see :mod:`webstudio.extensions`); a
    project that is being edited as one keeps it.
    """
    if not state_file_path:
        print("Error saving app state: no project file path is set")
        return False
    if (contains_secret(actions) or contains_secret(project_inputs)
            or any(contains_secret(item.get("actions"))
                   for item in local_subflows or [])):
        # Variables are encoded as references, but an action or input
        # default is ordinary JSON.  Refuse rather than write a value.
        print(
            "Error saving app state: an action setting or input default "
            "holds a secret value. Use a secret variable reference instead.")
        return False

    state_data = {
        "schema_version": SCHEMA_VERSION,
        "actions": actions,
        "variables": encode_secret_values(variables),
        # Execution safety and recovery settings are application-wide; a
        # project must not carry a stale copy that silently disagrees with
        # Preferences on another machine.
        "webdriver_config": normalize_project_config(
            strip_execution_settings(webdriver_config)),
        "locked": bool(locked),
        # Transcripts and pending agent arguments may contain a secret a
        # tool or model copied into ordinary text.  They are redacted before
        # they reach the project archive.
        "chat": redact_value(list(chat or [])),
        "inputs": normalize_project_inputs(project_inputs or []),
        "outputs": normalize_project_outputs(project_outputs or []),
    }
    if subflow_inputs is not None:
        try:
            state_data["subflow_inputs"] = normalize_subflow_inputs(
                subflow_inputs, variables)
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if subflow_protected is not None:
        try:
            state_data["subflow_protected"] = normalize_subflow_protected(
                subflow_protected)
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if subflow_description is not None:
        try:
            state_data["subflow_description"] = normalize_subflow_description(
                subflow_description)
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if subflow_input_descriptions is not None:
        try:
            state_data["subflow_input_descriptions"] = (
                normalize_subflow_input_descriptions(
                    subflow_input_descriptions, variables))
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if subflow_tab_mode is not None:
        try:
            state_data["subflow_tab_mode"] = normalize_subflow_tab_mode(
                subflow_tab_mode)
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if subflow_tab_profile is not None:
        try:
            state_data["subflow_tab_profile"] = (
                normalize_subflow_tab_profile(subflow_tab_profile))
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if local_subflows:
        try:
            state_data["local_subflows"] = to_storage(local_subflows)
        except StateLoadError as exc:
            print(f"Error saving app state: {exc}")
            return False
    if isinstance(extension, dict) and extension:
        state_data["extension"] = copy.deepcopy(extension)
    if isinstance(ai_run, dict) and ai_run:
        state_data["ai_run"] = redact_value(ai_run)
    if ai_mode in ("build", "agent"):
        state_data["ai_mode"] = ai_mode
    # Lists are stored as plain JSON arrays.  The original names of items
    # moved into a list live beside them, keyed by the list's path.
    remembered_names = variable_module.list_names(variables)
    if remembered_names:
        state_data["variable_names"] = remembered_names

    try:
        # Serialization and the archive write happen on the temporary file
        # created by the archive layer, so an unencodable value can never
        # truncate the existing project.  There is no need to encode the whole
        # state a second time just to validate it first.
        write_archive(state_file_path, state_data)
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


def load_project_config(state_file_path, default_webdriver_config):
    """Read only the WebDriver config, without extracting project assets."""
    fallback = normalize_project_config(strip_execution_settings(
        copy.deepcopy(default_webdriver_config)))
    if not state_file_path or not os.path.exists(state_file_path):
        return fallback
    try:
        data = read_project_json(state_file_path)
    except Exception:
        return fallback
    if not isinstance(data, dict):
        return fallback
    config = data.get("webdriver_config", default_webdriver_config)
    return (normalize_project_config(strip_execution_settings(
        copy.deepcopy(config))) if isinstance(config, dict) else fallback)


def load_project_actions(state_file_path):
    """Read only the action list, without extracting project assets."""
    if not state_file_path or not os.path.exists(state_file_path):
        return []
    try:
        data = read_project_json(state_file_path)
    except Exception:
        return []
    actions = data.get("actions") if isinstance(data, dict) else None
    return actions if isinstance(actions, list) else []


def load_app_state(state_file_path, default_variables, default_webdriver_config,
                   include_run=False, include_mode=False,
                   include_project=False, include_subflow_inputs=False,
                   include_subflow_protected=False,
                   include_subflow_description=False,
                   include_subflow_input_descriptions=False,
                   include_subflow_tab=False, include_local_subflows=False,
                   include_extension=False):
    """Read a project file.

    Raises :class:`StateLoadError` when the file exists but cannot be decoded.
    Callers must *never* silently overwrite a file after this error: the data
    may still be recoverable by hand.

    With ``include_run`` the agent's saved run state is returned after the
    conversation.  With ``include_mode`` the saved AI mode follows it.  With
    ``include_project`` the project inputs and outputs are returned last.
    ``include_subflow_inputs`` appends the saved input selection, or ``None``
    when the project predates it.  ``include_subflow_protected`` appends the
    reserved protection flag, also ``None`` when it predates the flag.
    ``include_subflow_description`` and
    ``include_subflow_input_descriptions`` append the optional descriptions.
    ``include_subflow_tab`` appends the saved tab mode and separate-tab
    profile, each ``None`` when the project predates them.
    ``include_local_subflows`` appends the list of subflow records stored
    inside the project, empty when it has none.  ``include_extension``
    appends the file's ``extension`` section, or ``None``.
    """
    if not state_file_path or not os.path.exists(state_file_path):
        variables = variable_module.as_variable_lists(
            copy.deepcopy(default_variables))
        result = ([], variables, normalize_project_config(
            strip_execution_settings(
                copy.deepcopy(default_webdriver_config))), False, [])
        if include_run:
            result += (None,)
        if include_mode:
            result += ("build",)
        if include_project:
            result += ([], [])
        if include_subflow_inputs:
            result += (None,)
        if include_subflow_protected:
            result += (None,)
        if include_subflow_description:
            result += (None,)
        if include_subflow_input_descriptions:
            result += (None,)
        if include_subflow_tab:
            result += (None, None)
        if include_local_subflows:
            result += ([],)
        if include_extension:
            result += (None,)
        return result

    try:
        data, _manifest = read_archive(state_file_path)
    except OSError as exc:
        raise StateLoadError(f"The file could not be read: {exc}") from exc
    except Exception as exc:
        raise StateLoadError(f"The project file could not be decoded: {exc}") from exc

    data = validate_project_data(data)

    # Every WebStudio project stores its action list.  A JSON document that
    # merely happens to be an object is not a project; treating it as an empty
    # one would silently replace the user's file with a blank editor.
    if "actions" not in data:
        raise StateLoadError(
            "The file does not contain a project: it has no 'actions' list.")
    actions = data["actions"]
    _validate_actions(actions)
    ensure_action_ids(actions)

    variables = data.get("variables", copy.deepcopy(default_variables))
    if not isinstance(variables, dict):
        raise StateLoadError("'variables' is not a dictionary.")
    remembered_names = data.get("variable_names", {})
    if not isinstance(remembered_names, dict):
        remembered_names = {}
    variables = decode_secret_values(variables)
    variables = variable_module.as_variable_lists(variables, remembered_names)

    webdriver_config = data.get(
        "webdriver_config", copy.deepcopy(default_webdriver_config))
    if not isinstance(webdriver_config, dict):
        raise StateLoadError("'webdriver_config' is not a dictionary.")
    # Older projects stored execution limits or verbose logging here.  They
    # are ignored in favour of the application-wide values, and dropped when
    # saved again.  External browser choices are likewise reduced to the
    # built-in browser so an old project opens without a missing backend.
    webdriver_config = normalize_project_config(
        strip_execution_settings(webdriver_config))

    input_problems = validate_project_inputs(data.get("inputs", []))
    output_problems = validate_project_outputs(data.get("outputs", []))
    problems = input_problems + output_problems
    if problems:
        raise StateLoadError(" ".join(problems))
    project_inputs = normalize_project_inputs(data.get("inputs", []))
    project_outputs = normalize_project_outputs(data.get("outputs", []))
    subflow_inputs = normalize_subflow_inputs(
        data.get("subflow_inputs"), variables)
    subflow_protected = normalize_subflow_protected(
        data.get("subflow_protected"))
    subflow_description = normalize_subflow_description(
        data.get("subflow_description"))
    subflow_input_descriptions = normalize_subflow_input_descriptions(
        data.get("subflow_input_descriptions"), variables)
    subflow_tab_mode = normalize_subflow_tab_mode(
        data.get("subflow_tab_mode"))
    subflow_tab_profile = normalize_subflow_tab_profile(
        data.get("subflow_tab_profile"))

    local_subflows = (
        from_storage(data.get("local_subflows"), _validate_actions)
        if include_local_subflows else [])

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
    if include_project:
        result += (project_inputs, project_outputs)
    if include_subflow_inputs:
        result += (subflow_inputs,)
    if include_subflow_protected:
        result += (subflow_protected,)
    if include_subflow_description:
        result += (subflow_description,)
    if include_subflow_input_descriptions:
        result += (subflow_input_descriptions,)
    if include_subflow_tab:
        result += (subflow_tab_mode, subflow_tab_profile)
    if include_local_subflows:
        result += (local_subflows,)
    if include_extension:
        extension = data.get("extension")
        result += (extension if isinstance(extension, dict) else None,)
    return result
