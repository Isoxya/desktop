# -*- coding: utf-8 -*-
"""What ``settings\\set`` does to the open project."""

import copy
import os

from isoxya import variables as variable_module
from isoxya.browser.selection import (
    SelectionError, browser_token_for_config, profile_names, resolve_browser,
    resolve_profile,
)
from isoxya.command_engine.definitions import (
    PROJECT_SETTING_LABELS, SUBFLOW_SETTING_KEYS, SUBFLOW_SETTING_LABELS,
    setting_keys_for,
)
from isoxya.command_engine.handlers.common import arguments, guard
from isoxya.command_engine.language import CommandError
from isoxya.projects.core.naming import (
    is_safe_project_name, strip_project_extension,
)
from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_SEPARATE, normalize_subflow_input_descriptions,
    normalize_subflow_inputs, normalize_subflow_resolution,
    normalize_subflow_tab_mode, normalize_subflow_tab_profile,
)
from isoxya.settings.encoding import canonical_selector
from isoxya.settings.defaults import DEFAULT_SELECTORS
from isoxya.settings.failure import (
    MAX_FAILURE_RETRIES, MAX_FAILURE_RETRY_WINDOW, MAX_FAILURE_WAIT,
    normalize_failure_behavior, normalize_failure_max_retries,
    normalize_failure_retry_window, normalize_failure_wait,
)
from isoxya.settings.project_resolution import (
    PROJECT_RESOLUTION_ERROR, format_project_resolution,
    parse_project_resolution,
)
from isoxya.settings.success import (
    MAX_SUCCESS_RESTARTS, MAX_SUCCESS_RESTART_WINDOW,
    normalize_notify_on_failure, normalize_notify_on_success,
    normalize_success_behavior, normalize_success_max_restarts,
    normalize_success_restart_window,
)
from isoxya.settings.triggers import TriggerError, parse_triggers_json


def _browser_token(config):
    return browser_token_for_config(config)


def _library_profile_names(token):
    return profile_names(token)


def _profile_key(token):
    from isoxya.browser import profiles as browser_profiles
    return ("builtin_profile" if token == browser_profiles.BUILTIN_TOKEN
            else "profile")


def _settle_profile(config, token):
    """Keep the selected profile valid when the browser changes."""
    from isoxya.browser import profiles as browser_profiles
    key = _profile_key(token)
    names = _library_profile_names(token)
    current = config.get(key)
    if current in names:
        return
    # Incognito is listed first, but an invalid selection should fall back to
    # the durable Default profile rather than the temporary one.
    if browser_profiles.DEFAULT_PROFILE in names:
        config[key] = browser_profiles.DEFAULT_PROFILE
    elif names:
        config[key] = names[0]
    else:
        config[key] = browser_profiles.DEFAULT_PROFILE


def _set_browser(config, browser):
    """Write one browser record into a project configuration."""
    config["browser"] = str(browser.get("name", ""))
    config["browser_type"] = str(browser.get("type", ""))


def _save_project_settings(target, config):
    """Apply a whole project configuration through the existing save path."""
    return target.on_project_settings_saved(config) is not False


def _requested_lock(values):
    """The lock state a ``lock=`` setting asks for, or ``None``."""
    if "lock" not in values:
        return None
    try:
        return variable_module.parse_value("boolean", values["lock"])
    except variable_module.VariableError as exc:
        raise CommandError(str(exc)) from exc


def _project_locked(target):
    return bool(target.edits_locked())


def set_project_settings(target, tail, context=None):
    """Change this project's name, lock, browser, profile and defaults."""
    named, settings = arguments(tail)
    if named:
        raise CommandError(
            f'"{named[0]}" is not a setting: write "key=value".')
    if not settings:
        raise CommandError("Name a project setting to change.")

    values = {}
    allowed = setting_keys_for(target)
    for key, value in settings:
        if key not in allowed:
            if key in SUBFLOW_SETTING_KEYS:
                raise CommandError(
                    f'"{key}" is only available while a subflow is open.')
            if key in ("browser", "profile"):
                raise CommandError(
                    f'"{key}" is only available while a normal project is '
                    "open.")
            choices = ", ".join(allowed)
            raise CommandError(
                f"\"{key}\" is not a project setting. Use one of: {choices}.")
        values[key] = value

    requested_lock = _requested_lock(values)
    running = target.is_running
    locked = _project_locked(target)
    keys = set(values)

    # ``run`` already refuses every command while the automation is running.
    # These checks stay for direct handler callers and keep the error clear.
    if running and keys != {"lock"}:
        raise CommandError(
            "Project settings cannot be changed while the automation is running.")
    if locked and keys != {"lock"}:
        raise CommandError(
            "This project is locked. Set lock=false before changing anything "
            "else.")

    new_config = copy.deepcopy(target.webdriver_config or {})
    rename_to = None
    if "project_name" in values:
        wanted = strip_project_extension(
            str(values["project_name"]).strip())
        if not is_safe_project_name(wanted):
            raise CommandError(
                "Use a single project name without '/', '\\' or a leading dot.")
        current = target.project_name()
        if wanted == current:
            values.pop("project_name", None)
            if not values:
                return f'The project is already named "{current}".'
        else:
            path = str(target.state_file_path or "")
            if path:
                destination = os.path.join(os.path.dirname(path) or ".",
                                           f"{wanted}.isy")
                if (os.path.abspath(destination) != os.path.abspath(path)
                        and os.path.exists(destination)):
                    raise CommandError(
                        f"A project named \"{wanted}\" already exists.")
            rename_to = wanted

    keys = set(values)
    if keys == {"lock"} and requested_lock == locked:
        return ("This project is already locked." if locked
                else "This project is already unlocked.")
    if keys != {"lock"}:
        guard(target)

    if "browser" in values:
        _set_browser(new_config, resolve_browser(values["browser"]))
    if "profile" in values:
        token = _browser_token(new_config)
        profile = resolve_profile(values["profile"], token)
        new_config[_profile_key(token)] = profile
    elif "browser" in values:
        _settle_profile(new_config, _browser_token(new_config))

    if "default_selector" in values:
        selector = canonical_selector(values["default_selector"])
        if selector is None:
            raise CommandError(
                "\"" + str(values["default_selector"])
                + "\" is not a default selector. Use one of: "
                + ", ".join(DEFAULT_SELECTORS) + ".")
        new_config["default_selector"] = selector

    if "project_resolution" in values:
        resolution = parse_project_resolution(values["project_resolution"])
        if resolution is None:
            raise CommandError(PROJECT_RESOLUTION_ERROR)
        new_config["project_resolution"] = format_project_resolution(
            *resolution)

    if "triggers" in values:
        try:
            new_config["triggers"] = parse_triggers_json(values["triggers"])
        except TriggerError as exc:
            raise CommandError(str(exc)) from exc

    if "on_run_end_fail" in values:
        behavior = normalize_failure_behavior(
            values["on_run_end_fail"], None)
        if behavior is None:
            raise CommandError(
                "on_run_end_fail must be ask, end, skip, or retry.")
        new_config["on_run_end_fail"] = behavior

    if "failure_max_retries" in values:
        retries = normalize_failure_max_retries(
            values["failure_max_retries"], None)
        if retries is None:
            raise CommandError(
                "failure_max_retries must be a whole number from 0 to "
                f"{MAX_FAILURE_RETRIES}; 0 means unlimited.")
        new_config["failure_max_retries"] = retries

    if "failure_retry_window" in values:
        seconds = normalize_failure_retry_window(
            values["failure_retry_window"], None)
        if seconds is None:
            raise CommandError(
                "failure_retry_window must be a whole number of seconds from "
                f"0 to {MAX_FAILURE_RETRY_WINDOW}; 0 means no time limit.")
        new_config["failure_retry_window"] = seconds

    if "failure_wait" in values:
        seconds = normalize_failure_wait(values["failure_wait"], None)
        if seconds is None:
            raise CommandError(
                "failure_wait must be a whole number of seconds from 0 to "
                f"{MAX_FAILURE_WAIT}; 0 waits until you decide.")
        new_config["failure_wait"] = seconds

    if "on_run_end_success" in values:
        behavior = normalize_success_behavior(
            values["on_run_end_success"], None)
        if behavior is None:
            raise CommandError(
                "on_run_end_success must be end or restart.")
        new_config["on_run_end_success"] = behavior

    if "success_max_restarts" in values:
        restarts = normalize_success_max_restarts(
            values["success_max_restarts"], None)
        if restarts is None:
            raise CommandError(
                "success_max_restarts must be a whole number from 0 to "
                f"{MAX_SUCCESS_RESTARTS}; 0 means unlimited.")
        new_config["success_max_restarts"] = restarts

    if "success_restart_window" in values:
        seconds = normalize_success_restart_window(
            values["success_restart_window"], None)
        if seconds is None:
            raise CommandError(
                "success_restart_window must be a whole number of seconds "
                f"from 0 to {MAX_SUCCESS_RESTART_WINDOW}; 0 means no time "
                "limit.")
        new_config["success_restart_window"] = seconds

    if "notify_on_success" in values:
        notify = normalize_notify_on_success(values["notify_on_success"], None)
        if notify is None:
            raise CommandError("notify_on_success must be true or false.")
        new_config["notify_on_success"] = notify

    if "notify_on_failure" in values:
        notify = normalize_notify_on_failure(values["notify_on_failure"], None)
        if notify is None:
            raise CommandError("notify_on_failure must be true or false.")
        new_config["notify_on_failure"] = notify

    subflow_changes = {}
    subflow_previous = {}
    if "subflow_description" in values:
        subflow_previous["subflow_description"] = getattr(
            target, "subflow_description", "")
        subflow_changes["subflow_description"] = str(
            values["subflow_description"] or "").strip()
    if "subflow_inputs" in values:
        text = str(values["subflow_inputs"] or "").replace(",", "\n")
        selected = [piece.strip().lstrip("@")
                    for piece in text.splitlines() if piece.strip()]
        try:
            selected = normalize_subflow_inputs(selected, target.variables) or []
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        subflow_previous["subflow_inputs"] = copy.deepcopy(
            getattr(target, "subflow_inputs", None))
        subflow_changes["subflow_inputs"] = selected
    if "subflow_input_description" in values:
        name, separator, description = str(
            values["subflow_input_description"] or "").partition("=")
        name = name.strip().lstrip("@")
        if not separator or not name:
            raise CommandError(
                "Write subflow_input_description=<variable>=<description>.")
        if name not in (target.variables or {}):
            raise CommandError(
                f'The subflow has no variable called "{name}".')
        mapping = copy.deepcopy(
            getattr(target, "subflow_input_descriptions", {}) or {})
        subflow_previous["subflow_input_descriptions"] = copy.deepcopy(mapping)
        description = description.strip()
        if description:
            mapping[name] = description
        else:
            mapping.pop(name, None)
        try:
            mapping = normalize_subflow_input_descriptions(
                mapping, target.variables) or {}
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        subflow_changes["subflow_input_descriptions"] = mapping
    if "subflow_tab_mode" in values:
        try:
            mode = normalize_subflow_tab_mode(values["subflow_tab_mode"])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        if mode is None:
            raise CommandError(
                "Write subflow_tab_mode=same or subflow_tab_mode=separate.")
        subflow_previous["subflow_tab_mode"] = getattr(
            target, "subflow_tab_mode", None)
        subflow_changes["subflow_tab_mode"] = mode
    if "subflow_tab_profile" in values:
        try:
            profile = normalize_subflow_tab_profile(
                values["subflow_tab_profile"])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        if not profile:
            raise CommandError(
                "Choose the profile a separate subflow tab should use.")
        token = _browser_token(new_config)
        try:
            profile = resolve_profile(profile, token)
        except SelectionError as exc:
            raise CommandError(str(exc)) from exc
        final_mode = subflow_changes.get("subflow_tab_mode")
        if final_mode is None:
            try:
                final_mode = normalize_subflow_tab_mode(getattr(
                    target, "subflow_tab_mode", None))
            except Exception:
                final_mode = None
        if final_mode != SUBFLOW_TAB_SEPARATE:
            raise CommandError(
                "subflow_tab_profile can only be set while the subflow's "
                "tab mode is separate.")
        subflow_previous["subflow_tab_profile"] = getattr(
            target, "subflow_tab_profile", None)
        subflow_changes["subflow_tab_profile"] = profile
    if "subflow_resolution" in values:
        try:
            resolution = normalize_subflow_resolution(
                values["subflow_resolution"])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        final_mode = subflow_changes.get("subflow_tab_mode")
        if final_mode is None:
            try:
                final_mode = normalize_subflow_tab_mode(getattr(
                    target, "subflow_tab_mode", None))
            except Exception:
                final_mode = None
        if final_mode != SUBFLOW_TAB_SEPARATE:
            raise CommandError(
                "subflow_resolution can only be set while the subflow's "
                "tab mode is separate.")
        subflow_previous["subflow_resolution"] = getattr(
            target, "subflow_resolution", None)
        subflow_changes["subflow_resolution"] = resolution

    for key, value in subflow_changes.items():
        setattr(target, key, value)

    if rename_to is not None:
        if target.rename_current_project(rename_to) is False:
            for key, value in subflow_previous.items():
                setattr(target, key, value)
            raise CommandError("The project could not be renamed.")

    lock_changed = False
    if requested_lock is not None:
        current_locked = _project_locked(target)
        if requested_lock != current_locked:
            target.project_locked = requested_lock
            lock_changed = True
        target.apply_project_lock()

    config_keys = [key for key in values
                   if key not in ("project_name", "lock")
                   and key not in SUBFLOW_SETTING_KEYS]
    subflow_keys = [key for key in subflow_changes]
    saved = True
    if config_keys:
        saved = _save_project_settings(target, new_config)
    elif subflow_keys or lock_changed:
        saved = target.save_app_state() is not False
    if not saved:
        for key, value in subflow_previous.items():
            setattr(target, key, value)
        raise CommandError(
            "The project settings could not be saved.")
    if subflow_keys:
        refresh = getattr(target, "refresh_subflow_state", None)
        if callable(refresh):
            refresh()

    # A Configure control already has the live values on screen.  It syncs
    # itself after the command, so rebuilding the page here would throw away
    # the widget the user is still interacting with.
    if not (context or {}).get("from_settings_dialog"):
        target.refresh_project_settings()
    changed_keys = [key for key in values
                    if key != "project_name"
                    and not (key == "lock" and not lock_changed)]
    labels = dict(PROJECT_SETTING_LABELS)
    labels.update(SUBFLOW_SETTING_LABELS)
    changed = [labels[key] for key in changed_keys]
    if changed_keys == ["lock"]:
        return ("Project locked. Editing is disabled." if requested_lock
                else "Project unlocked. Editing is enabled.")
    if rename_to is not None and changed:
        return (f"Renamed the project to \"{rename_to}\" and changed "
                f"{', '.join(changed)}.")
    if rename_to is not None:
        return f'Renamed the project to "{rename_to}".'
    if changed:
        heading = ("Changed subflow settings"
                   if any(key in SUBFLOW_SETTING_KEYS for key in changed_keys)
                   else "Changed project settings")
        return f"{heading}: {', '.join(changed)}."
    return "Nothing changed."


HANDLERS = {
    "settings/set": set_project_settings,
}
