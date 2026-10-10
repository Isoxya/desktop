# -*- coding: utf-8 -*-
"""Reusable subflows, stored as ordinary project files.

A subflow is not a special document any more.  It is a project file imported
into an application-level library; its variables are its inputs and its
``Return`` action produces the dictionary a caller receives.  The functions
here are headless so the runtime and UI share one model.
"""

import copy
import glob
import json
import os

from webstudio import variables as variable_module
from webstudio.app.paths import app_data_dir
from webstudio.project.errors import StateLoadError
from webstudio.variables import FileValue, file_from_path
from webstudio.variables.file_value import FILE_DESCRIPTOR_KEY
from webstudio.project.naming import is_safe_project_name, strip_project_extension
from webstudio.utils.files import atomic_copy_file

SUBFLOW_LIBRARY_DIR = os.path.join(app_data_dir(), "subflows")
PROJECT_EXTENSION = ".webstudio"

# How Call_Subflow places the subflow in the browser.  A separate tab is
# temporary: it is closed and the caller's tab is selected again when the
# subflow finishes, fails, or is stopped.
SUBFLOW_TAB_SAME = "same"
SUBFLOW_TAB_SEPARATE = "separate"
SUBFLOW_TAB_MODES = (SUBFLOW_TAB_SAME, SUBFLOW_TAB_SEPARATE)
SUBFLOW_TAB_MODE_LABELS = {
    SUBFLOW_TAB_SAME: "Same tab as project",
    SUBFLOW_TAB_SEPARATE: "Separate tab",
}
SUBFLOW_TAB_MODE_ALIASES = {
    "same": SUBFLOW_TAB_SAME,
    "same tab": SUBFLOW_TAB_SAME,
    "same tab as project": SUBFLOW_TAB_SAME,
    "project": SUBFLOW_TAB_SAME,
    "separate": SUBFLOW_TAB_SEPARATE,
    "separate tab": SUBFLOW_TAB_SEPARATE,
    "new tab": SUBFLOW_TAB_SEPARATE,
    "new tab then close": SUBFLOW_TAB_SEPARATE,
}

PARAM_TYPES = (
    "text", "integer", "number", "boolean", "list", "dictionary",
    "file", "any",
)
_PARAM_TYPE_ALIASES = {
    "string": "text", "str": "text", "int": "integer", "float": "number",
    "decimal": "number", "bool": "boolean", "dict": "dictionary",
    "object": "dictionary", "array": "list", "folder": "dictionary",
}

_VARIABLE_TYPES = {
    "text": "string", "integer": "integer", "number": "float",
    "boolean": "boolean", "list": "list", "dictionary": "dictionary",
    "file": "file",
}


# --------------------------------------------------------------------------- #
# The app-level subflow library
# --------------------------------------------------------------------------- #
def library_dir(directory=None):
    """The directory holding imported subflow project files."""
    path = os.path.expanduser(str(directory or SUBFLOW_LIBRARY_DIR))
    os.makedirs(path, exist_ok=True)
    return path


def is_library_path(path, directory=None):
    """Whether ``path`` is inside the imported-subflow folder.

    The project manager shows recently opened files, but a subflow opened as
    a project must not appear there as a second, confusing copy.
    """
    root = os.path.abspath(
        os.path.expanduser(str(directory or SUBFLOW_LIBRARY_DIR)))
    candidate = os.path.abspath(os.path.expanduser(str(path or "")))
    try:
        return os.path.commonpath([root, candidate]) == root
    except ValueError:
        return False


def subflow_name(path):
    """The library name of a subflow path."""
    return strip_project_extension(os.path.basename(str(path or "")))


def subflow_path(name, directory=None):
    """The full path for a library subflow name."""
    name = strip_project_extension(str(name or "").strip())
    if not is_safe_project_name(name):
        raise ValueError("Use a single subflow name without path separators.")
    return os.path.join(library_dir(directory), name + PROJECT_EXTENSION)


def _record(path, actions, variables, webdriver_config, locked, chat,
            subflow_inputs=None, subflow_protected=False,
            subflow_description=None, subflow_input_descriptions=None,
            subflow_tab_mode=None, subflow_tab_profile=None,
            loaded=True):
    name = subflow_name(path)
    return {
        "id": name,
        "name": name,
        "path": os.path.abspath(path),
        "actions": actions,
        "variables": variables,
        "webdriver_config": webdriver_config,
        "project_locked": bool(locked),
        "chat": chat,
        "subflow_inputs": subflow_inputs,
        "subflow_protected": bool(subflow_protected),
        "subflow_description": str(subflow_description or ""),
        "subflow_input_descriptions": dict(
            subflow_input_descriptions or {}),
        "subflow_tab_mode": subflow_tab_mode,
        "subflow_tab_profile": subflow_tab_profile,
        "missing": False,
        "loaded": bool(loaded),
    }


def load_subflow(path):
    """Read one subflow project file into the shape the UI and runtime use."""
    from webstudio.project.persistence import load_app_state

    (actions, variables, config, locked, chat, subflow_inputs,
     subflow_protected, subflow_description,
     subflow_input_descriptions, subflow_tab_mode,
     subflow_tab_profile) = load_app_state(
        path, {}, {}, include_subflow_inputs=True,
        include_subflow_protected=True, include_subflow_description=True,
        include_subflow_input_descriptions=True,
        include_subflow_tab=True)
    return _record(path, actions, variables, config, locked, chat,
                   subflow_inputs, subflow_protected, subflow_description,
                   subflow_input_descriptions, subflow_tab_mode,
                   subflow_tab_profile)


def load_subflow_metadata(path):
    """Read a subflow's list metadata without loading its conversation.

    The record still carries the raw action tree and variable names so lists,
    output names, and nested-call discovery keep working.  Values that need
    secret decoding or default rendering are loaded by
    :func:`ensure_subflow_loaded` only when a caller actually needs them.
    """
    from webstudio.project.archive import read_project_json
    from webstudio.project.schema import validate_project_data

    data = read_project_json(path)
    data = validate_project_data(data)

    actions = data.get("actions")
    if not isinstance(actions, list):
        actions = []
    variables = data.get("variables")
    if not isinstance(variables, dict):
        variables = {}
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
    return _record(
        path, actions, variables, {}, bool(data.get("locked")), [],
        subflow_inputs, subflow_protected, subflow_description,
        subflow_input_descriptions, subflow_tab_mode, subflow_tab_profile,
        loaded=False)


def ensure_subflow_loaded(subflow):
    """Replace a metadata record with its fully decoded project state."""
    if not isinstance(subflow, dict) or subflow.get("loaded", True):
        return subflow
    path = str(subflow.get("path") or "")
    if not path:
        return subflow
    loaded = load_subflow(path)
    subflow.clear()
    subflow.update(loaded)
    subflow["loaded"] = True
    return subflow


def load_library(directory=None):
    """Every readable subflow project in the application library."""
    result = []
    for path in sorted(glob.glob(
            os.path.join(library_dir(directory), "*" + PROJECT_EXTENSION))):
        try:
            result.append(load_subflow_metadata(path))
        except Exception as exc:
            # Older or unusual files may need the full reader's normalizers.
            try:
                result.append(load_subflow(path))
            except Exception:
                print(f"Could not read subflow {path}: {exc}")
    return result


def find_subflow(subflows, reference):
    """Find a library subflow by id, name or full path."""
    wanted = str(reference or "").strip()
    if not wanted:
        return None
    lowered = wanted.lower()
    for subflow in subflows or []:
        candidates = (
            str(subflow.get("id") or ""),
            str(subflow.get("name") or ""),
            str(subflow.get("path") or ""),
        )
        if any(candidate == wanted for candidate in candidates):
            return subflow
        if any(candidate.lower() == lowered for candidate in candidates
               if candidate):
            return subflow
    return None


def missing_subflow_references(actions, subflows):
    """Names of Call_Subflow blocks whose project file is not installed."""
    from webstudio.actions.tree import iter_actions

    missing = []
    for action in iter_actions(actions):
        if action.get("name") != "Call_Subflow":
            continue
        reference = str(action.get("subflow") or "").strip()
        if reference and find_subflow(subflows, reference) is None \
                and reference not in missing:
            missing.append(reference)
    return missing


def subflow_names(subflows):
    """The names of every subflow, for a chooser."""
    names = []
    for item in subflows or []:
        name = str(item.get("name") or "")
        # A project subflow hides a library one of the same name.
        if name.strip() and name not in names:
            names.append(name)
    return names


def unique_subflow_name(subflows, wanted):
    """A name that does not collide with an existing library entry."""
    base = str(wanted or "Subflow").strip() or "Subflow"
    names = {str(item.get("name") or "").strip().lower()
             for item in subflows or []}
    if base.lower() not in names:
        return base
    counter = 2
    while f"{base} {counter}".lower() in names:
        counter += 1
    return f"{base} {counter}"


def create_subflow(name, actions=None, variables=None, webdriver_config=None,
                   chat=None, locked=False, directory=None,
                   subflow_inputs=None, subflow_protected=None,
                   subflow_description=None,
                   subflow_input_descriptions=None,
                   subflow_tab_mode=None, subflow_tab_profile=None):
    """Create an empty project file in the app-level subflow library."""
    from webstudio.project.persistence import save_app_state

    path = subflow_path(name, directory)
    if os.path.exists(path):
        raise ValueError(f'A subflow named "{subflow_name(path)}" already exists.')
    if not save_app_state(
            path, list(actions or []), dict(variables or {}),
            dict(webdriver_config or {}), locked=locked, chat=list(chat or []),
            subflow_inputs=subflow_inputs,
            subflow_protected=subflow_protected,
            subflow_description=subflow_description,
            subflow_input_descriptions=subflow_input_descriptions,
            subflow_tab_mode=subflow_tab_mode,
            subflow_tab_profile=subflow_tab_profile):
        raise OSError(f"Could not write subflow: {path}")
    return path


def import_subflow_file(source, directory=None, name=None,
                        install_embedded_profile=True,
                        install_embedded_subflows=True, profile_name=None,
                        profile_token=None):
    """Copy a normal project file into the subflow library.

    A bundle can carry embedded subflow projects and a browser profile.
    ``install_embedded_subflows`` controls whether the nested projects are
    added to the library.  ``install_embedded_profile`` controls whether the
    profile is added to the profile library; when it is false,
    ``profile_name`` replaces the bundle's profile reference instead.
    """
    source = os.path.abspath(os.path.expanduser(str(source or "")))
    if not os.path.isfile(source):
        raise ValueError("The subflow file does not exist.")
    if not source.lower().endswith(PROJECT_EXTENSION):
        raise ValueError("Not a WebStudio project file (.webstudio).")
    wanted = str(name or subflow_name(source)).strip()
    destination = subflow_path(wanted, directory)
    if os.path.exists(destination):
        wanted = unique_subflow_name(load_library(directory), wanted)
        destination = subflow_path(wanted, directory)
    # A corrupt file may be absent from load_library but still occupy a name.
    base, counter = wanted, 2
    while os.path.exists(destination):
        wanted = f"{base} {counter}"
        counter += 1
        destination = subflow_path(wanted, directory)
    atomic_copy_file(source, destination)
    # A project used as a subflow may itself be a bundle that carries other
    # subflow projects.  Import them too, and rewrite this copy's references
    # if any of them had to be renamed.
    from webstudio.project.bundle import (
        bundle_members, bundle_profile, install_bundle_extras,
        set_project_profile,
    )
    subflows, profiles = bundle_members(source)
    if subflows or profiles:
        install_bundle_extras(
            source, subflow_directory=directory, project_path=destination,
            install_subflows=install_embedded_subflows,
            install_profile=install_embedded_profile)
        if profiles and not install_embedded_profile and profile_name:
            embedded = bundle_profile(source) or {}
            set_project_profile(
                destination, profile_name, profile_token,
                replace_profile=embedded.get("name"))
    return load_subflow(destination)


def delete_subflow(path):
    """Remove one subflow project file."""
    os.remove(path)


def export_subflow(path, destination):
    """Copy a subflow project file to an external destination."""
    destination = str(destination or "")
    if not destination.lower().endswith(PROJECT_EXTENSION):
        destination += PROJECT_EXTENSION
    atomic_copy_file(path, destination)
    return destination


# --------------------------------------------------------------------------- #
# Inputs: selected variables from the imported project file
# --------------------------------------------------------------------------- #
def normalize_subflow_inputs(value, variables):
    """Normalize a saved input selection against the project's variables.

    ``None`` means the project predates explicit input selection, so every
    top-level variable remains an input.  An empty list is a deliberate
    choice to expose nothing.  Names that no longer exist are dropped.
    """
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise StateLoadError("'subflow_inputs' is not a list.")
    selected = set()
    for item in value:
        if not isinstance(item, str):
            raise StateLoadError(
                "'subflow_inputs' must contain variable names.")
        selected.add(item)
    return [str(name) for name in (variables or {}) if str(name) in selected]


def normalize_subflow_protected(value):
    """Validate the reserved ``subflow_protected`` project flag.

    ``None`` means the file predates the flag; callers treat that as false.
    """
    if value is None:
        return None
    if not isinstance(value, bool):
        raise StateLoadError("'subflow_protected' must be true or false.")
    return value


def normalize_subflow_description(value):
    """Validate the human-readable description of a subflow."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise StateLoadError("'subflow_description' must be text.")
    return value.strip()


def normalize_subflow_tab_mode(value):
    """Validate how a called subflow uses the browser tabs.

    ``None`` means the project predates the setting, which is treated as
    ``same``.  Labels are accepted so command lines can use the same words
    the Configure page shows.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise StateLoadError("'subflow_tab_mode' must be text.")
    text = value.strip().casefold()
    mode = SUBFLOW_TAB_MODE_ALIASES.get(text)
    if mode is None:
        raise StateLoadError(
            "'subflow_tab_mode' must be 'same' or 'separate'.")
    return mode


def normalize_subflow_tab_profile(value):
    """Validate the profile a separate subflow tab should use.

    The name is kept as written.  The runtime resolves it against the current
    profile library and falls back to Default if that profile was removed.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise StateLoadError("'subflow_tab_profile' must be text.")
    return value.strip() or None


def normalize_subflow_input_descriptions(value, variables):
    """Validate per-input descriptions against the project's variables.

    Descriptions for variables that no longer exist are dropped, mirroring
    how :func:`normalize_subflow_inputs` treats removed inputs.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise StateLoadError("'subflow_input_descriptions' is not a dictionary.")
    names = {str(name) for name in (variables or {})}
    result = {}
    for name, description in value.items():
        if not isinstance(name, str) or name not in names:
            continue
        if not isinstance(description, str):
            raise StateLoadError(
                "'subflow_input_descriptions' values must be text.")
        text = description.strip()
        if text:
            result[name] = text
    return result


def input_names(subflow):
    """The top-level variable names a subflow exposes as inputs."""
    variables = (subflow or {}).get("variables") or {}
    selection = (subflow or {}).get("subflow_inputs")
    if selection is None:
        return [str(name) for name in variables]
    if not isinstance(selection, (list, tuple, set)):
        return []
    chosen = {str(name) for name in selection if isinstance(name, str)}
    return [str(name) for name in variables if str(name) in chosen]


def input_rows(subflow):
    """Readable input rows for a Call_Subflow dialog."""
    variables = (subflow or {}).get("variables") or {}
    chosen = set(input_names(subflow))
    descriptions = (subflow or {}).get("subflow_input_descriptions") or {}
    rows = []
    for name, value in variables.items():
        if str(name) not in chosen:
            continue
        if isinstance(value, bool):
            type_name = "boolean"
        elif isinstance(value, int):
            type_name = "integer"
        elif isinstance(value, float):
            type_name = "number"
        elif isinstance(value, dict) and FILE_DESCRIPTOR_KEY in value:
            type_name = "file"
        elif isinstance(value, dict):
            type_name = "dictionary"
        elif isinstance(value, list):
            type_name = "list"
        else:
            type_name = "text"
        rows.append({
            "name": str(name), "value": value, "type": type_name,
            "description": str(descriptions.get(str(name)) or ""),
        })
    return rows


def subflow_output_names(subflow):
    """Explicit variable names returned by a subflow's ``Return`` actions.

    A ``Return`` with no names returns every local variable, so those blocks
    contribute nothing to this explicit list.
    """
    from webstudio.actions.tree import iter_actions

    names = []
    for action in iter_actions((subflow or {}).get("actions") or []):
        if action.get("name") != "Return":
            continue
        for name in parse_output_names(action.get("variables")):
            if name not in names:
                names.append(name)
    return names


def subflow_call_settings(subflow):
    """The saved tab mode and profile a Call_Subflow block should use.

    A profile only applies to a separate tab; same-tab calls stay in the
    caller's page and therefore keep the caller's profile.  Invalid saved
    values are treated as the default so an older or damaged file cannot stop
    the caller from opening the subflow.
    """
    try:
        mode = (normalize_subflow_tab_mode(
            (subflow or {}).get("subflow_tab_mode")) or SUBFLOW_TAB_SAME)
    except Exception:
        mode = SUBFLOW_TAB_SAME
    profile = str((subflow or {}).get("subflow_tab_profile") or "").strip()
    return {
        "tab_mode": mode,
        "tab_profile": ((profile or None)
                        if mode == SUBFLOW_TAB_SEPARATE else None),
    }


def subflow_documentation(subflow):
    """Everything a caller or an AI agent needs to use one subflow."""
    if not isinstance(subflow, dict):
        return None
    subflow = ensure_subflow_loaded(subflow)
    inputs = input_rows(subflow)
    return {
        "id": str(subflow.get("id") or ""),
        "name": str(subflow.get("name") or ""),
        "path": str(subflow.get("path") or ""),
        "description": str(subflow.get("subflow_description") or ""),
        "protected": bool(subflow.get("subflow_protected")),
        "editable": not bool(subflow.get("subflow_protected")),
        "call": subflow_call_settings(subflow),
        "inputs": [
            {
                "name": row["name"],
                "type": row["type"],
                "default": copy.deepcopy(row["value"]),
                "description": row["description"],
            }
            for row in inputs
        ],
        "outputs": subflow_output_names(subflow),
        "action_count": sum(
            1 for _action, _parent, _depth in _walk_subflow_actions(
                subflow.get("actions") or [])),
    }


def _walk_subflow_actions(actions):
    from webstudio.actions.tree import walk_actions
    return walk_actions(actions)


def parse_argument_lines(text):
    """Read ``name=value`` lines from a Call_Subflow setting."""
    arguments = {}
    for line_number, line in enumerate(str(text or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Argument line {line_number} needs name=value.")
        name, _, value = line.partition("=")
        name = name.strip().lstrip("@")
        if not name:
            raise ValueError(f"Argument line {line_number} has no name.")
        if name in arguments:
            raise ValueError(f'Argument "{name}" is given more than once.')
        arguments[name] = value.strip()
    return arguments


def call_argument_problems(subflow, arguments):
    """What is wrong with a set of input values before running."""
    if not isinstance(subflow, dict):
        return ["The subflow does not exist."]
    subflow = ensure_subflow_loaded(subflow)
    known = set(input_names(subflow))
    problems = [f'The subflow has no variable called "{name}".'
                for name in arguments if name not in known]
    problems.extend(literal_argument_problems(subflow, arguments))
    return problems


def literal_argument_problems(subflow, arguments):
    """Literal values that cannot be read as the project variable's type."""
    subflow = ensure_subflow_loaded(subflow)
    local = (subflow or {}).get("variables") or {}
    problems = []
    for name, raw in (arguments or {}).items():
        if name not in local:
            continue
        text = str(raw).strip()
        if text.startswith("@"):
            continue
        old = local[name]
        if isinstance(old, FileValue):
            if not os.path.isfile(os.path.abspath(os.path.expanduser(text))):
                problems.append(f'"{name}": "{text}" is not a readable file.')
            continue
        if not isinstance(old, (dict, list, bool, int, float)):
            continue
        try:
            variable_module.parse_like(text, old)
        except Exception as exc:
            problems.append(f'"{name}": {exc}')
    return problems


def apply_subflow_inputs(subflow, arguments, resolver):
    """The local variable dictionary a call starts with."""
    subflow = ensure_subflow_loaded(subflow)
    local = copy.deepcopy((subflow or {}).get("variables") or {})
    problems = call_argument_problems(subflow, arguments)
    if problems:
        raise ValueError(" ".join(problems))
    for name, raw in arguments.items():
        old = local[name]
        text = str(raw).strip()
        if text.startswith("@"):
            local[name] = copy.deepcopy(resolver(text))
        elif isinstance(old, FileValue):
            local[name] = file_from_path(text)
        elif isinstance(old, (dict, list)):
            local[name] = variable_module.parse_like(text, old)
        elif isinstance(old, bool):
            local[name] = variable_module.parse_like(text, old)
        elif isinstance(old, int):
            local[name] = variable_module.parse_like(text, old)
        elif isinstance(old, float):
            local[name] = variable_module.parse_like(text, old)
        else:
            local[name] = text
    return local


def return_dictionary(scope, text):
    """Collect the variables a ``Return`` action sends to the caller."""
    local = getattr(scope, "local", scope)
    names = parse_output_names(text)
    if not names:
        names = list(local)
    missing = [name for name in names if name not in local]
    if missing:
        raise ValueError(
            "The subflow did not set its return variable"
            + ("s: " if len(missing) > 1 else ": ")
            + ", ".join(missing) + ".")
    return {name: copy.deepcopy(local[name]) for name in names}


# --------------------------------------------------------------------------- #
# Project-level inputs and outputs (still used by headless runs)
# --------------------------------------------------------------------------- #
def normalize_param_type(type_name):
    """The current spelling of a parameter type."""
    name = str(type_name or "").strip().lower()
    name = _PARAM_TYPE_ALIASES.get(name, name)
    return name if name in PARAM_TYPES else "text"


def _default_for_type(type_name):
    if type_name == "list":
        return []
    if type_name == "dictionary":
        return {}
    return ""


def normalize_param(param, index=1):
    """A parameter definition with every key and a current type spelling."""
    if isinstance(param, str):
        param = {"name": param}
    if not isinstance(param, dict):
        param = {}
    result = dict(param)
    result["name"] = str(result.get("name") or f"param_{index}").strip().lstrip("@")
    result["type"] = normalize_param_type(result.get("type"))
    result["required"] = bool(result.get("required", True))
    if "default" not in result:
        result["default"] = _default_for_type(result["type"])
    result["description"] = str(result.get("description") or "")
    return result


def normalize_output(output):
    """An output name from a string or an object."""
    if isinstance(output, dict):
        output = output.get("name")
    return str(output or "").strip().lstrip("@")


def normalize_outputs(outputs):
    """A list of unique, non-empty output names, in their saved order."""
    result = []
    for output in outputs or []:
        name = normalize_output(output)
        if name and name not in result:
            result.append(name)
    return result


def normalize_project_inputs(inputs):
    """Project-level inputs, using the same shape as parameter definitions."""
    if not isinstance(inputs, list):
        return []
    return [normalize_param(item, index + 1)
            for index, item in enumerate(inputs)]


def normalize_project_outputs(outputs):
    """Project-level output names."""
    return normalize_outputs(outputs)


def validate_project_inputs(inputs):
    """Problems with project-level input definitions."""
    if inputs is None:
        return []
    if not isinstance(inputs, list):
        return ["'inputs' must be a list."]
    problems = []
    seen = set()
    for index, param in enumerate(inputs):
        param = normalize_param(param, index + 1)
        name = param["name"]
        if not name:
            problems.append(f"Input {index + 1} has no name.")
        elif name in seen:
            problems.append(f'The input name "{name}" is used twice.')
        seen.add(name)
        if param["type"] not in PARAM_TYPES:
            problems.append(f'Input "{name}" has an unknown type.')
    return problems


def validate_project_outputs(outputs):
    """Problems with project-level output names."""
    if outputs is None:
        return []
    if not isinstance(outputs, list):
        return ["'outputs' must be a list."]
    problems = []
    seen = set()
    for index, output in enumerate(outputs):
        name = normalize_output(output)
        if not name:
            problems.append(f"Output {index + 1} has no name.")
        elif name in seen:
            problems.append(f'The output name "{name}" is used twice.')
        seen.add(name)
    return problems


def coerce_param_value(param, value):
    """Make ``value`` fit a project-input parameter's declared type."""
    type_name = normalize_param_type(param.get("type"))
    if type_name == "any":
        return copy.deepcopy(value)
    base = _VARIABLE_TYPES.get(type_name, "string")
    if type_name == "file":
        if isinstance(value, FileValue):
            return value
        if isinstance(value, str) and os.path.isfile(
                os.path.abspath(os.path.expanduser(value))):
            return file_from_path(value)
        raise variable_module.VariableError(
            f'"{param.get("name")}" needs a file value.')
    if base == "boolean" and isinstance(value, bool):
        return value
    if base == "integer" and isinstance(value, int) and not isinstance(value, bool):
        return value
    if base == "float" and isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        return float(value)
    if base == "string" and isinstance(value, str):
        return value
    if base == "list" and isinstance(value, list):
        return copy.deepcopy(value)
    if base == "dictionary" and isinstance(value, dict):
        return copy.deepcopy(value)
    return variable_module.parse_value(base, value)


def param_default_value(param):
    """The value a missing project input takes, or raise if there is none."""
    param = normalize_param(param)
    raw = param.get("default")
    has_default = raw not in (None, "")
    if not has_default and param["type"] in ("list", "dictionary"):
        has_default = True
    if not has_default:
        if param["required"]:
            raise variable_module.VariableError(
                f'"{param["name"]}" is required.')
        return _default_for_type(param["type"])
    return coerce_param_value(param, raw)


def apply_input_defaults(variables, inputs):
    """Fill missing project inputs that have a default value."""
    result = dict(variables or {})
    for param in normalize_project_inputs(inputs):
        name = param["name"]
        if not name or name in result:
            continue
        if param.get("default") not in (None, ""):
            result[name] = param_default_value(param)
    return result


def parse_output_names(text):
    """Read output names separated by commas or newlines."""
    result = []
    for piece in str(text or "").replace(",", "\n").splitlines():
        name = normalize_output(piece)
        if name and name not in result:
            result.append(name)
    return result


def params_document(params):
    """The JSON text the project-input editor shows."""
    return json.dumps(
        [normalize_param(param, index + 1)
         for index, param in enumerate(params or [])], indent=2)


def parse_params_document(text):
    """Read the parameter list the project-input editor shows."""
    raw = str(text or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise StateLoadError(f"The parameter list is not valid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise StateLoadError("The parameter list must be a JSON array.")
    return [normalize_param(item, index + 1)
            for index, item in enumerate(data)]
