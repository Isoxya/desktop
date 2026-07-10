# -*- coding: utf-8 -*-
"""What ``settings\\set`` does to the open project."""

import copy
import os

from webstudio import variables as variable_module
from webstudio.browser.selection import (
    browser_token_for_config, resolve_browser, resolve_profile,
)
from webstudio.command_engine.definitions import (
    PROJECT_SETTING_KEYS, PROJECT_SETTING_LABELS,
)
from webstudio.command_engine.handlers.common import arguments, guard
from webstudio.command_engine.language import CommandError
from webstudio.project.naming import (
    is_safe_project_name, strip_project_extension,
)
from webstudio.settings.encoding import canonical_selector
from webstudio.settings.defaults import DEFAULT_SELECTORS


def _browser_token(config):
    return browser_token_for_config(config)


def _library_profile_names(token):
    from webstudio.browser import profiles as browser_profiles
    return [record["name"]
            for record in browser_profiles.list_library_profiles(token)]


def _profile_key(token):
    from webstudio.browser import profiles as browser_profiles
    return ("builtin_profile" if token == browser_profiles.BUILTIN_TOKEN
            else "profile")


def _settle_profile(config, token):
    """Keep the selected profile valid when the browser changes."""
    from webstudio.browser import profiles as browser_profiles
    key = _profile_key(token)
    names = _library_profile_names(token)
    current = config.get(key)
    if current in names:
        return
    if names:
        config[key] = names[0]
    else:
        config[key] = browser_profiles.DEFAULT_PROFILE


def _set_browser(config, browser):
    """Write one browser record into a project configuration."""
    config["browser"] = str(browser.get("name", ""))
    config["browser_type"] = str(browser.get("type", ""))
    config["browser_app_id"] = str(browser.get("app_id", ""))
    config["browser_exec"] = str(browser.get("exec", ""))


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
    for key, value in settings:
        if key not in PROJECT_SETTING_KEYS:
            choices = ", ".join(PROJECT_SETTING_KEYS)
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
                                           f"{wanted}.webstudio")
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

    for key in ("verbose_logging", "run_journal"):
        if key in values:
            try:
                new_config[key] = variable_module.parse_value(
                    "boolean", values[key])
            except variable_module.VariableError as exc:
                raise CommandError(str(exc)) from exc
    if "default_selector" in values:
        selector = canonical_selector(values["default_selector"])
        if selector is None:
            raise CommandError(
                "\"" + str(values["default_selector"])
                + "\" is not a default selector. Use one of: "
                + ", ".join(DEFAULT_SELECTORS) + ".")
        new_config["default_selector"] = selector
    for key in ("max_loop_iterations", "run_timeout"):
        if key in values:
            try:
                number = int(str(values[key]).strip())
            except (TypeError, ValueError):
                raise CommandError(
                    f"\"{key}\" must be a whole number.")
            if number < 0:
                raise CommandError(
                    f"\"{key}\" cannot be negative.")
            new_config[key] = number

    if rename_to is not None:
        if target.rename_current_project(rename_to) is False:
            raise CommandError("The project could not be renamed.")

    lock_changed = False
    if requested_lock is not None:
        current_locked = _project_locked(target)
        if requested_lock != current_locked:
            target.project_locked = requested_lock
            lock_changed = True
        target.apply_project_lock()

    config_keys = [key for key in values
                   if key not in ("project_name", "lock")]
    if config_keys:
        if not _save_project_settings(target, new_config):
            raise CommandError(
                "The project settings could not be saved.")
    elif lock_changed:
        if target.save_app_state() is False:
            raise CommandError(
                "The project lock could not be saved.")

    # A Project Settings control already has the live values on screen.  It
    # syncs itself after the command, so rebuilding the page here would throw
    # away the widget the user is still interacting with.
    if not (context or {}).get("from_settings_dialog"):
        target.refresh_project_settings()
    changed_keys = [key for key in values
                    if key != "project_name"
                    and not (key == "lock" and not lock_changed)]
    changed = [PROJECT_SETTING_LABELS[key] for key in changed_keys]
    if changed_keys == ["lock"]:
        return ("Project locked. Editing is disabled." if requested_lock
                else "Project unlocked. Editing is enabled.")
    if rename_to is not None and changed:
        return (f"Renamed the project to \"{rename_to}\" and changed "
                f"{', '.join(changed)}.")
    if rename_to is not None:
        return f'Renamed the project to "{rename_to}".'
    if changed:
        return f"Changed project settings: {', '.join(changed)}."
    return "Nothing changed."


HANDLERS = {
    "settings/set": set_project_settings,
}
