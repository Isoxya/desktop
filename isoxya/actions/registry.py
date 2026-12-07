# -*- coding: utf-8 -*-
"""The actions that exist, in catalog order.

Each action module registers itself with :func:`action`; this module imports
the manifest once and derives every table the rest of the app uses.  There is
no second hand-maintained catalog list.
"""

import copy
import importlib
from dataclasses import dataclass

from isoxya.actions.retry import RETRY_KEYS, validate_retry
from isoxya.actions.spec import (
    DIALOG_WIDGETS, ActionSpec, Param, ParamType,
)
from isoxya.variables import type_class_label, type_label
from isoxya.variables.references import split_var_path
from isoxya.variables.tree import walk_path

SINGLE_ELEMENT_ACTIONS = [
    "Type_Text", "Press_Element", "Double_Click_Element",
    "Right_Click_Element", "Hover_Over_Element", "Select_Dropdown_Option",
    "Check_Box", "Upload_File", "Scroll_to_Element", "Get_Element_Text",
    "Get_Element_Attribute", "Get_Elements", "Wait_for_Element_Visible",
    "Wait_for_Element_Clickable", "Wait_for_Element_Invisible",
    "Wait_for_Element_Stale", "Press_Key", "Save_Element",
    "Extract_Table_Data", "Assert_Element_Exists",
]

# Category order in the action chooser.  Actions are listed in ORDER below,
# grouped by these categories so the catalog stays easy to scan.
BROWSER_HARD_ACTIONS_GROUP = "Browser - hard actions"
GROUP_ORDER = (
    "Variables & Data",
    "Files & Folders",
    "Web & Databases",
    "Scripting",
    "AI",
    "User Interaction",
    "Logic & Control Flow",
    "Subflows",
    "Organization",
    "Browser - Navigation & Tabs",
    "Browser - Cookies",
    "Browser - Page Interactions",
    BROWSER_HARD_ACTIONS_GROUP,
    "Browser - Extraction & Waits",
)

# Catalog order.  Modules may register in any order; this tuple decides what
# the editor and the command palette show.  Keep each category's actions
# together so the chooser and the flat action list share one order.
ORDER = (
    # Variables & Data
    "Set_Variable", "Delete_Variable", "Copy_Variable", "Move_Variable",
    "Parse_JSON", "Parse_CSV", "String_Operation", "List_Operation",
    "Dictionary_Operation", "Date_Time", "RegEx",
    "Math_Operation",
    # Files & Folders
    "Save_as_JSON", "Save_as_CSV", "Load_from_Disk", "Save_to_Disk",
    "Write_Text_File", "Write_Binary_File", "Append_Text_File", "File_Info",
    # Web & Databases
    "API_Call", "SQLite_Query", "SQLite_Execute",
    # Scripting
    "Run_Python_Code", "Run_Shell_Command_Script",
    # AI
    "Prompt_AI", "Extract_Fields_with_AI",
    # User Interaction
    "Ask_User",
    # Logic & Control Flow
    "Wait", "Evaluate_Expression", "Assert_Value",
    "If_Condition", "Else_If", "Else_Block", "Repeat_Loop",
    "While_Loop", "For_Each",
    "Try_Catch", "Catch_Block", "Finally_Block", "Rethrow", "Break",
    "Continue",
    # Subflows
    "Call_Subflow", "Return",
    # Organization
    "Action_Group", "Comment",
    # Browser - Navigation & Tabs
    "Open_URL", "Go_Back", "Go_Forward", "Refresh_Page", "Open_New_Tab",
    "Switch_Tab", "Close_Tab", "Close_Browser",
    "Switch_to_Frame", "Switch_to_Parent_Frame",
    # Browser - Cookies
    "Add_Cookie", "Delete_Cookie", "Delete_All_Cookies",
    # Browser - Page Interactions
    "Type_Text", "Press_Key", "Press_Element", "Double_Click_Element",
    "Right_Click_Element", "Hover_Over_Element", "Drag_and_Drop_Element",
    "Select_Dropdown_Option", "Check_Box", "Upload_File",
    "Scroll_to_Element",
    # Browser - hard actions
    "Click_Coordinates", "Hover_Coordinates", "Press_Keys",
    "Drag_and_Drop_Coordinates", "Scroll_by_Pixels",
    # Browser - Extraction & Waits
    "Get_Element_Text", "Get_Element_Attribute", "Get_Elements",
    "Save_Element", "Wait_for_Download", "Save_Download",
    "Get_Page_Title", "Get_Current_URL", "Extract_Table_Data",
    "Wait_for_Page_to_Load", "Wait_for_Network_Idle",
    "Wait_for_URL_to_Contain", "Wait_for_Page_Title",
    "Wait_for_Element_Visible", "Wait_for_Element_Clickable",
    "Wait_for_Element_Invisible", "Wait_for_Element_Stale",
    "Wait_for_Condition", "Execute_JavaScript", "Execute_Async_JavaScript",
    "Accept_Alert", "Dismiss_Alert",
    "Assert_Element_Exists", "Take_Screenshot",
)

# The modules that declare the actions above.
_MODULES = (
    "isoxya.actions.core_actions",
    "isoxya.actions.flow.try_catch",
    "isoxya.actions.flow.rethrow",
    "isoxya.actions.variables_data.save_variable",
    "isoxya.actions.variables_data.disk_bridge",
    "isoxya.actions.variables_data.file_values",
    "isoxya.actions.variables_data.data_ops",
    "isoxya.actions.scripting.run_python_code",
    "isoxya.actions.scripting.run_shell_command",
    "isoxya.actions.scripting.api_call",
    "isoxya.actions.scripting.sqlite_actions",
    "isoxya.actions.scripting.regex_match_extract",
    "isoxya.actions.scripting.user_prompt",
    "isoxya.actions.logic.evaluate_expression",
    "isoxya.actions.logic.assert_value",
    "isoxya.actions.ai.prompt_ai",
    "isoxya.actions.ai.extract_fields",
    "isoxya.actions.logic.wait",
    "isoxya.actions.subflows.call",
    "isoxya.actions.web.navigation.open_url",
    "isoxya.actions.web.navigation.go_back",
    "isoxya.actions.web.navigation.go_forward",
    "isoxya.actions.web.navigation.refresh_page",
    "isoxya.actions.web.navigation.open_new_tab",
    "isoxya.actions.web.navigation.switch_tab",
    "isoxya.actions.web.navigation.close_tab",
    "isoxya.actions.web.navigation.close_browser",
    "isoxya.actions.web.navigation.switch_to_frame",
    "isoxya.actions.web.navigation.switch_to_parent_frame",
    "isoxya.actions.web.navigation.add_cookie",
    "isoxya.actions.web.navigation.delete_cookie",
    "isoxya.actions.web.navigation.delete_all_cookies",
    "isoxya.actions.web.navigation.take_screenshot",
    "isoxya.actions.web.interactions.type_text",
    "isoxya.actions.web.interactions.press_key",
    "isoxya.actions.web.interactions.press_element",
    "isoxya.actions.web.interactions.double_click_element",
    "isoxya.actions.web.interactions.right_click_element",
    "isoxya.actions.web.interactions.hover_over_element",
    "isoxya.actions.web.interactions.drag_and_drop_element",
    "isoxya.actions.web.interactions.select_dropdown_option",
    "isoxya.actions.web.interactions.check_box",
    "isoxya.actions.web.interactions.upload_file",
    "isoxya.actions.web.interactions.scroll_to_element",
    "isoxya.actions.web.interactions.click_coordinates",
    "isoxya.actions.web.interactions.hover_coordinates",
    "isoxya.actions.web.interactions.press_keys",
    "isoxya.actions.web.interactions.drag_and_drop_coordinates",
    "isoxya.actions.web.interactions.scroll_by_pixels",
    "isoxya.actions.web.extraction.get_element_text",
    "isoxya.actions.web.extraction.get_element_attribute",
    "isoxya.actions.web.extraction.get_elements",
    "isoxya.actions.web.extraction.save_element_to_disk",
    "isoxya.actions.web.extraction.wait_for_download",
    "isoxya.actions.web.extraction.save_download",
    "isoxya.actions.web.extraction.get_page_title",
    "isoxya.actions.web.extraction.get_current_url",
    "isoxya.actions.web.extraction.extract_table_data",
    "isoxya.actions.web.extraction.wait_for_page_to_load",
    "isoxya.actions.web.extraction.wait_for_network_idle",
    "isoxya.actions.web.extraction.wait_for_url_to_contain",
    "isoxya.actions.web.extraction.wait_for_page_title",
    "isoxya.actions.web.extraction.wait_for_element_visible",
    "isoxya.actions.web.extraction.wait_for_element_clickable",
    "isoxya.actions.web.extraction.wait_for_element_invisible",
    "isoxya.actions.web.extraction.wait_for_element_stale",
    "isoxya.actions.web.extraction.wait_for_condition",
    "isoxya.actions.web.extraction.execute_javascript",
    "isoxya.actions.web.extraction.accept_alert",
    "isoxya.actions.web.extraction.dismiss_alert",
    "isoxya.actions.web.extraction.assert_element_exists",
)


@dataclass(frozen=True)
class ActionDefinition:
    """One action module's contribution to the registry."""

    spec: ActionSpec
    run: object = None
    on_create: object = None
    validate: object = None
    normalize: object = None


_REGISTERED = {}


def action(spec, run=None, on_create=None, validate=None, normalize=None):
    """Register one action.

    Called at the bottom of every action module.  The returned definition is
    also what ``ACTION`` names in that module.
    """
    definition = ActionDefinition(
        spec=spec, run=run, on_create=on_create, validate=validate,
        normalize=normalize)
    _REGISTERED[spec.name] = definition
    return definition


def get_definition(name):
    """The definition for a name, or None."""
    return _REGISTERED.get(str(name or ""))


def _load():
    missing = []
    for module_name in _MODULES:
        try:
            importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name != module_name:
                raise
            missing.append(module_name)
    if missing:
        raise RuntimeError("Action modules are missing: " + ", ".join(missing))
    absent = [name for name in ORDER if name not in _REGISTERED]
    if absent:
        raise RuntimeError("Actions with no module: " + ", ".join(absent))
    extras = [name for name in _REGISTERED if name not in ORDER]
    if extras:
        raise RuntimeError("Actions not in catalog order: " + ", ".join(extras))


_load()

# A list, changed in place when an extension adds or drops actions, so every
# module that imported it sees the change.
ACTION_SPECS = [_REGISTERED[name].spec for name in ORDER]
ACTION_SCHEMA = {spec.name: spec for spec in ACTION_SPECS}

_CATALOG_GROUPS = {}
for _spec in ACTION_SPECS:
    _CATALOG_GROUPS.setdefault(_spec.group, []).append(
        (_spec.name, _spec.catalog_summary or _spec.summary))

_unknown_groups = [group for group in _CATALOG_GROUPS
                   if group not in GROUP_ORDER]
if _unknown_groups:
    raise RuntimeError(
        "Action groups missing from GROUP_ORDER: " + ", ".join(_unknown_groups))
_empty_groups = [group for group in GROUP_ORDER
                 if group not in _CATALOG_GROUPS]
if _empty_groups:
    raise RuntimeError(
        "Action groups with no actions: " + ", ".join(_empty_groups))

ACTION_CATALOG = {
    group: _CATALOG_GROUPS[group] for group in GROUP_ORDER
}

ACTION_GROUPS = {spec.name: spec.group for spec in ACTION_SPECS}
BLOCK_ACTIONS = [spec.name for spec in ACTION_SPECS if spec.is_block]


# -- actions that an extension brings ------------------------------------------ #
# The built-in actions above are fixed.  An extension adds its own while it is
# installed and enabled; they are kept in these tables so they can go again.
EXTENSION_GROUP = "Extensions"
_EXTENSION_OF = {}
_TITLES = {}
_LISTENERS = []


def subscribe(callback):
    """Call ``callback()`` whenever extension actions come or go, so a module
    that keeps its own list of action names can refresh it."""
    if callback not in _LISTENERS:
        _LISTENERS.append(callback)


def _notify():
    for callback in list(_LISTENERS):
        try:
            callback()
        except Exception as exc:
            print(f"An action-list listener failed: {exc}")


def register_extension_action(spec, run, extension_id, title=""):
    """Add one action that an extension provides."""
    if spec.name in _REGISTERED:
        raise ValueError(f'An action called "{spec.name}" already exists.')
    _REGISTERED[spec.name] = ActionDefinition(spec=spec, run=run)
    ACTION_SCHEMA[spec.name] = spec
    ACTION_SPECS.append(spec)
    ACTION_GROUPS[spec.name] = spec.group
    ACTION_CATALOG.setdefault(spec.group, []).append(
        (spec.name, spec.catalog_summary or spec.summary))
    _EXTENSION_OF[spec.name] = str(extension_id)
    if title:
        _TITLES[spec.name] = str(title)
    _notify()


def unregister_extension(extension_id):
    """Take away every action an extension provided.  Returns their names."""
    gone = [name for name, owner in _EXTENSION_OF.items()
            if owner == str(extension_id)]
    for name in gone:
        spec = _REGISTERED.pop(name).spec
        ACTION_SCHEMA.pop(name, None)
        ACTION_GROUPS.pop(name, None)
        if spec in ACTION_SPECS:
            ACTION_SPECS.remove(spec)
        entries = ACTION_CATALOG.get(spec.group, [])
        entries[:] = [entry for entry in entries if entry[0] != name]
        if not entries and spec.group == EXTENSION_GROUP:
            ACTION_CATALOG.pop(spec.group, None)
        _EXTENSION_OF.pop(name, None)
        _TITLES.pop(name, None)
    if gone:
        _notify()
    return gone


def extension_of(name):
    """The id of the extension that provides an action, or ``""``."""
    return _EXTENSION_OF.get(str(name or ""), "")


def display_title(name):
    """The title an extension gave an action, or ``""`` for the others."""
    return _TITLES.get(str(name or ""), "")


def _param_triple(param: Param) -> tuple:
    """The (key, label, options) shape the palette already consumes."""
    options = param.options
    if callable(options):
        try:
            options = options()
        except Exception:
            options = None
    return (param.key, param.label, list(options) if options else None)


def action_parameters(name):
    """The settings an action takes, with what each one is for.

    Returns a list of tuples: (key, label, options) where options is a list of
    valid values or None if the parameter accepts free-form input.
    """
    spec = get_spec(name)
    if spec is None:
        return []
    return [_param_triple(param) for param in spec.params_with_retry]


def get_spec(name) -> ActionSpec | None:
    """Everything known about one action, or None."""
    return ACTION_SCHEMA.get(str(name or ""))


# Command-line shorthand for element actions.  The written form stays short
# while the project and the editor keep the schema's canonical keys.
LOCATOR_KEY_ALIASES = {
    "by": "locator_strategy",
    "selector": "locator_value",
}
LOCATOR_NAME_ALIASES = {
    "css": "CSS Selector",
    "css selector": "CSS Selector",
    "xpath": "XPath",
    "id": "ID",
    "class": "Class Name",
    "class name": "Class Name",
    "name": "Name",
    "tag": "Tag Name",
    "tag name": "Tag Name",
    "link text": "Link Text",
    "partial link text": "Partial Link Text",
    "shadow css": "Shadow CSS",
    "shadow text": "Shadow Text",
}


def normalize_action_settings(spec, settings):
    """Map command-line aliases to the action schema's setting keys.

    ``by`` and ``selector`` are accepted for the locator pair, and common
    selector strategy spellings such as ``css`` become ``CSS Selector``.
    Unknown keys are left alone so the caller can report them.
    """
    allowed = {param.key for param in spec.params_with_retry}
    items = settings.items() if hasattr(settings, "items") else (settings or ())
    normalized = {}
    for key, value in items:
        target = LOCATOR_KEY_ALIASES.get(key, key)
        if target not in allowed:
            target = key
        if target == "locator_strategy" and isinstance(value, str):
            value = LOCATOR_NAME_ALIASES.get(value.strip().lower(), value)
        normalized[target] = value
    return normalized


def new_action(name, parent_window=None):
    """A fresh action dictionary with every default and its create hook."""
    definition = get_definition(name)
    if definition is None:
        raise KeyError(f"Unknown action: {name}")
    spec = definition.spec
    action = {
        "name": spec.name,
        "children": [] if spec.is_block else None,
        "collapsed": False,
    }
    config = getattr(parent_window, "webdriver_config", None) or {}
    for param in spec.params:
        project_value = (config.get(param.project_default)
                         if param.project_default else None)
        action[param.key] = (
            copy.deepcopy(project_value)
            if project_value not in (None, "")
            else copy.deepcopy(param.default))
    if definition.on_create is not None:
        definition.on_create(action, parent_window)
    return action


def param_options(param: Param) -> list:
    """The list of accepted words for a setting, resolving dynamic lists."""
    options = param.options
    if callable(options):
        try:
            options = options()
        except Exception:
            options = None
    return list(options) if options else []


def normalize_action(action: dict) -> dict:
    """Fill in defaults for an action.

    Returns a new dictionary; the action passed in is not changed.
    """
    if not isinstance(action, dict):
        return action
    name = str(action.get("name") or "")
    definition = _REGISTERED.get(name)
    spec = ACTION_SCHEMA.get(name)
    if definition is None or spec is None:
        return dict(action)

    normalized = dict(action)
    for param in spec.params:
        if param.key not in normalized or normalized[param.key] in (None, ""):
            if param.default not in (None, ""):
                normalized[param.key] = (
                    list(param.default) if isinstance(param.default, list)
                    else param.default)
        value = normalized.get(param.key)
        if param.type is ParamType.VARIABLE and isinstance(value, str):
            text = value.strip()
            if text.startswith("="):
                # A dynamic path is an expression, not a variable reference.
                normalized[param.key] = text
            else:
                clean = text.lstrip("@")
                normalized[param.key] = (
                    "@" + clean
                    if clean and param.ref_prefix == "@" else clean)

    if spec.is_block and not isinstance(normalized.get("children"), list):
        normalized["children"] = []

    if definition.normalize is not None:
        normalized = definition.normalize(normalized)
    return normalized


def _blank(value) -> bool:
    """Whether a setting holds nothing, including an empty list or dict."""
    if value is None:
        return True
    if isinstance(value, (list, dict)):
        return not value
    return not str(value).strip()


def validate_action(action: dict, only=None, variables=None,
                    subflows=None) -> list:
    """What is missing or wrong with an action, as readable sentences.

    An empty list means it can run.  When ``only`` names some settings, only
    those are looked at: that is how an edit of one field is checked without
    holding an older action to rules it never knew.

    When ``variables`` is given, a picked variable is checked against the
    types the setting accepts.  A destination that does not exist yet is
    allowed: the action may be what creates it.
    """
    if not isinstance(action, dict):
        return ["An action must be a dictionary."]
    name = str(action.get("name") or "")
    definition = get_definition(name)
    if definition is None:
        return [f'There is no action called "{name}".']
    spec = definition.spec

    wanted = None if only is None else set(only)

    def wanted_key(key):
        return wanted is None or key in wanted

    problems = []
    for param in spec.params_with_retry:
        if not wanted_key(param.key):
            continue
        raw = action.get(param.key, "")
        if _blank(raw):
            if param.required:
                problems.append(f'"{param.label}" is required.')
            continue
        if isinstance(raw, list):
            if param.type is ParamType.FIELD_LIST:
                if any(not isinstance(item, dict)
                       or not str(item.get("name") or "").strip()
                       for item in raw):
                    problems.append(
                        f'"{param.label}" needs a name for every field.')
            elif param.type is ParamType.FILE_LIST:
                if any(not str(item).strip() for item in raw):
                    problems.append(
                        f'"{param.label}" has an empty attachment.')
            continue
        if isinstance(raw, dict):
            continue

        text = str(raw).strip()
        if param.type is ParamType.VARIABLE:
            if text.startswith("="):
                if not param.allow_expression:
                    problems.append(
                        f'"{param.label}" does not take an expression.')
                    continue
                from isoxya.actions.runtime.variable_paths import (
                    validate_variable_path_expression,
                )
                expression_problem = validate_variable_path_expression(text)
                if expression_problem:
                    problems.append(
                        f'"{param.label}": {expression_problem}')
                continue
            reference = text.lstrip("@")
            if not reference:
                problems.append(
                    f'"{param.label}" is not a variable name.')
                continue
            if variables is not None and param.accepts:
                base, path = split_var_path(reference)
                if base in variables:
                    try:
                        value = (walk_path(variables[base], path)
                                 if path else variables[base])
                    except (KeyError, IndexError, TypeError, OSError):
                        value = None
                    if value is not None \
                            and not isinstance(value, param.accepts):
                        wanted_types = " / ".join(
                            type_class_label(item) for item in param.accepts)
                        problems.append(
                            f'"{param.label}" needs a {wanted_types} '
                            f'variable, but "@{reference}" has type '
                            f'{type_label(value)}.')
            continue

        if text.startswith("@"):
            if not param.allows_variable and param.type in (
                    ParamType.SELECT, ParamType.KEY, ParamType.BOOLEAN):
                problems.append(
                    f'"{param.label}" does not take a variable.')
            continue
        options = param_options(param)
        if param.type in (ParamType.SELECT, ParamType.KEY) and options:
            if text not in options:
                problems.append(
                    f'"{param.label}" must be one of: '
                    + ", ".join(str(option) for option in options) + ".")
        elif param.type == ParamType.INTEGER:
            try:
                int(text)
            except ValueError:
                problems.append(f'"{param.label}" must be a whole number.')
        elif param.type == ParamType.NUMBER:
            try:
                float(text)
            except ValueError:
                problems.append(f'"{param.label}" must be a number.')

    if wanted is None or any(key in wanted for key in RETRY_KEYS):
        problems.extend(validate_retry(action))

    if definition.validate is not None:
        problems.extend(
            definition.validate(action, wanted, variables, subflows) or [])
    return problems


def check_schema() -> list:
    """The schema's own consistency, as a list of problems."""
    problems = []
    for spec in ACTION_SPECS:
        if not spec.summary:
            problems.append(f"{spec.name}: no summary.")
        if spec.kind not in ("leaf", "block"):
            problems.append(f"{spec.name}: unknown kind {spec.kind!r}.")
        if spec.is_block and not spec.block_role:
            problems.append(f"{spec.name}: a block needs a block_role.")
        if not spec.is_block and spec.block_role:
            problems.append(f"{spec.name}: a leaf cannot have a block_role.")

        seen = set()
        for param in spec.params:
            if param.key in seen:
                problems.append(f"{spec.name}: duplicate key {param.key!r}.")
            seen.add(param.key)
            if not param.label:
                problems.append(f"{spec.name}.{param.key}: no label.")
            if param.type in (ParamType.SELECT, ParamType.KEY) \
                    and param.options is None and not param.options_from:
                problems.append(
                    f"{spec.name}.{param.key}: {param.type.value} needs options.")
            options = param_options(param)
            if options and param.default not in (None, "") \
                    and str(param.default) not in [str(o) for o in options]:
                problems.append(
                    f"{spec.name}.{param.key}: default {param.default!r} "
                    "is not one of its options.")
            if param.widget and param.widget not in DIALOG_WIDGETS:
                problems.append(
                    f"{spec.name}.{param.key}: unknown dialog widget "
                    f"{param.widget!r}.")

        for param in spec.params:
            for condition in param.visible_when:
                if not isinstance(condition, (tuple, list)) \
                        or len(condition) != 2:
                    problems.append(
                        f"{spec.name}.{param.key}: visible_when needs "
                        "(key, values) pairs.")
                    continue
                key, allowed = condition
                if key not in seen:
                    problems.append(
                        f"{spec.name}.{param.key}: visible_when names "
                        f"{key!r}, which is not a setting here.")
                if isinstance(allowed, str):
                    allowed = (allowed,)
                if not allowed:
                    problems.append(
                        f"{spec.name}.{param.key}: visible_when needs at "
                        "least one value.")

    for name in SINGLE_ELEMENT_ACTIONS:
        spec = ACTION_SCHEMA.get(name)
        if spec is None:
            problems.append(f"Element action with no spec: {name}")
            continue
        if spec.param("locator_strategy") is None:
            problems.append(f"{name}: element action without locator_strategy.")

    for name in BLOCK_ACTIONS:
        if not ACTION_SCHEMA[name].is_block:
            problems.append(f"{name}: listed as a block but is not one.")
    return problems


_SCHEMA_PROBLEMS = check_schema()
if _SCHEMA_PROBLEMS:
    raise RuntimeError(
        "The action schema is inconsistent:\n  - "
        + "\n  - ".join(_SCHEMA_PROBLEMS))
