# -*- coding: utf-8 -*-
"""Reading an extension file and turning it into actions.

Nothing here knows about GTK.  ``parse_extension`` validates a file and builds
an :class:`Extension`; :mod:`webstudio.extensions.store` installs and
registers it.
"""

import json
import re
from dataclasses import dataclass, field

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, RETRY_KEYS, save_to,
)
from webstudio.actions.tree import iter_actions
from webstudio.project.archive import read_project_json
from webstudio.project.errors import StateLoadError
from webstudio.project.local_subflows import find_local, from_storage
from webstudio.project.schema import validate_project_data
from webstudio.project.subflows import input_rows, subflow_output_names

ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
ACTION_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")
MAX_ACTIONS = 100
# What an input may not be called: the action already uses these names.
RESERVED_INPUTS = frozenset(
    ("id", "name", "children", "collapsed", "graph_pos", "save_to")
    + tuple(RETRY_KEYS))

EXTENSION_GROUP = "Extensions"

_TYPES = {
    "text": ParamType.TEXT, "integer": ParamType.INTEGER,
    "number": ParamType.NUMBER, "boolean": ParamType.BOOLEAN,
    # A list, a dictionary or a file is written as text: JSON, a path, or the
    # ``@variable`` that holds it.
    "list": ParamType.TEXT, "dictionary": ParamType.TEXT,
    "file": ParamType.TEXT, "any": ParamType.TEXT,
}


class ExtensionError(ValueError):
    """The file is not a usable extension; the message says why."""


@dataclass
class ExtensionAction:
    id: str
    key: str                  # the action's name in the registry
    title: str
    summary: str
    record: dict              # the subflow it runs
    spec: ActionSpec
    danger: bool = False


@dataclass
class Extension:
    id: str
    name: str
    version: str = ""
    author: str = ""
    description: str = ""
    path: str = ""
    actions: list = field(default_factory=list)
    enabled: bool = True


def action_key(extension_id, action_id):
    """The name an extension's action goes by everywhere in the app."""
    return f"{extension_id}__{action_id}"


def _text(value, label, required=False, limit=400):
    if value is None or value == "":
        if required:
            raise ExtensionError(f"The extension has no {label}.")
        return ""
    if not isinstance(value, str):
        raise ExtensionError(f"The {label} must be text.")
    value = " ".join(value.split()) if "\n" not in value else value.strip()
    if len(value) > limit:
        raise ExtensionError(f"The {label} is longer than {limit} characters.")
    return value


def _label(name):
    return " ".join(name.replace("_", " ").split()).capitalize()


def _param(row, override):
    """The setting that stands for one input of the subflow."""
    name = row["name"]
    if name in RESERVED_INPUTS or name.startswith("retry_"):
        raise ExtensionError(
            f'An input is called "{name}", which an action already uses for '
            "something else. Rename the input.")
    override = override if isinstance(override, dict) else {}
    options = override.get("options")
    default = row["value"]
    kind = _TYPES.get(row["type"], ParamType.TEXT)
    if isinstance(default, (dict, list)):
        default = json.dumps(default, ensure_ascii=False)
    elif default is None or row["type"] == "file":
        default = ""
    if options is not None:
        if (not isinstance(options, list) or not options
                or not all(isinstance(item, str) for item in options)):
            raise ExtensionError(
                f'The choices for "{name}" must be a list of words.')
        kind = ParamType.SELECT
        default = str(default) if str(default) in options else options[0]
    elif kind is ParamType.TEXT and override.get("multiline"):
        kind = ParamType.MULTILINE
    help_text = str(override.get("help") or row["description"] or "")
    return Param(
        name, str(override.get("label") or _label(name)), kind,
        options=tuple(options) if options is not None else None,
        required=bool(override.get("required", False)),
        default=default, help=help_text,
        placeholder=str(override.get("placeholder") or ""),
        section=str(override.get("section") or ""))


def _build_action(extension_id, extension_name, entry, record):
    action_id = entry.get("id")
    if not isinstance(action_id, str) or not ACTION_ID_RE.match(action_id):
        raise ExtensionError(
            f'"{action_id}" cannot be an action id: start with a letter and '
            "use letters, digits and underscores.")
    title = _text(entry.get("title"), f'title of "{action_id}"') \
        or _label(action_id)
    summary = _text(entry.get("summary"), f'summary of "{action_id}"') \
        or title
    overrides = entry.get("params") or {}
    if not isinstance(overrides, dict):
        raise ExtensionError(f'"params" of "{action_id}" must be an object.')
    params = [_param(row, overrides.get(row["name"]))
              for row in input_rows(record)]
    unknown = sorted(set(overrides) - {param.key for param in params})
    if unknown:
        raise ExtensionError(
            f'"{action_id}" describes inputs the subflow does not expose: '
            + ", ".join(unknown) + ".")
    returns = bool(subflow_output_names(record)) or any(
        action.get("name") == "Return"
        for action in iter_actions(record.get("actions") or []))
    default_name = action_id.lower() + "_result"
    params.append(save_to(
        "Save result into variable name" if returns
        else "Save into variable name (optional)",
        default=default_name if returns else "", section="Output"))

    from webstudio.actions.registry import get_spec
    danger = any(
        (get_spec(action.get("name")) is not None
         and get_spec(action.get("name")).danger)
        for action in iter_actions(record.get("actions") or []))
    key = action_key(extension_id, action_id)
    spec = ActionSpec(
        key, EXTENSION_GROUP, summary, tuple(params),
        catalog_summary=f"{extension_name}: {summary}", danger=danger)
    return ExtensionAction(action_id, key, title, summary, record, spec,
                           danger)


def _check_body(extension_id, record, action_id):
    """Refuse a body that cannot run on its own."""
    from webstudio.actions.registry import get_spec

    for action in iter_actions(record.get("actions") or []):
        name = str(action.get("name") or "")
        if name == "Call_Subflow":
            raise ExtensionError(
                f'"{action_id}" calls another subflow. An extension action '
                "cannot; use the other action of the extension instead.")
        if get_spec(name) is None and not name.startswith(
                extension_id + "__"):
            raise ExtensionError(
                f'"{action_id}" uses an action called "{name}" that this '
                "version of WebStudio does not have.")


def build_extension(data, path=""):
    """An :class:`Extension` from the parsed project data of a file."""
    section = data.get("extension")
    if not isinstance(section, dict):
        raise ExtensionError(
            "This is a project file, not an extension: it has no "
            "'extension' section.")
    extension_id = section.get("id")
    if not isinstance(extension_id, str) or not ID_RE.match(extension_id):
        raise ExtensionError(
            f'"{extension_id}" cannot be an extension id: use 2 to 40 '
            "lowercase letters, digits and underscores, starting with a "
            "letter.")
    name = _text(section.get("name"), "name", required=True, limit=80)
    extension = Extension(
        extension_id, name,
        _text(section.get("version"), "version", limit=40),
        _text(section.get("author"), "author", limit=120),
        _text(section.get("description"), "description", limit=2000),
        path)
    try:
        records = from_storage(data.get("local_subflows"))
    except StateLoadError as exc:
        raise ExtensionError(str(exc)) from exc
    entries = section.get("actions")
    if not isinstance(entries, list) or not entries:
        raise ExtensionError("The extension lists no actions.")
    if len(entries) > MAX_ACTIONS:
        raise ExtensionError(f"An extension may have at most {MAX_ACTIONS} "
                             "actions.")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ExtensionError("Each action must be an object.")
        subflow = str(entry.get("subflow") or "")
        record = find_local(records, subflow)
        if record is None:
            raise ExtensionError(
                f'An action uses the subflow "{subflow}", which the file '
                "does not contain.")
        action = _build_action(extension_id, name, entry, record)
        if action.id.lower() in seen:
            raise ExtensionError(f'Two actions are called "{action.id}".')
        seen.add(action.id.lower())
        _check_body(extension_id, record, action.id)
        extension.actions.append(action)
    return extension


def parse_extension(path):
    """Read and check an extension file."""
    try:
        data = validate_project_data(read_project_json(path))
    except StateLoadError as exc:
        raise ExtensionError(str(exc)) from exc
    except Exception as exc:
        raise ExtensionError(f"The file could not be read: {exc}") from exc
    return build_extension(data, str(path))
