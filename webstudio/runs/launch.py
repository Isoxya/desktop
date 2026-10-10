# -*- coding: utf-8 -*-
"""Building a :class:`RunSession` from a project file."""

import time

from webstudio.browser.config import normalize_project_config
from webstudio.project import load_app_state
from webstudio.projects import library as project_library
from webstudio.runs.session import RunSession
from webstudio.settings.defaults import (
    DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
)
from webstudio.settings.execution import strip_execution_settings
from webstudio.settings.storage import load_app_settings


class RunRefused(Exception):
    """A project cannot be run; the message says why, for the user."""


def run_subflows(project_path):
    """What a call can name while the project runs: its own subflows, then
    the library's."""
    from webstudio.project.local_subflows import (
        read_local_subflows, visible_subflows,
    )
    from webstudio.project.subflows import load_library

    try:
        local = read_local_subflows(project_path)
    except Exception as exc:
        print(f"Could not read the project's subflows: {exc}")
        local = []
    return visible_subflows(local, load_library())


def read_project(project_path):
    """The parts of a project a run needs, or :class:`RunRefused`."""
    try:
        actions, variables, config, _locked, chat = load_app_state(
            project_path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)
    except Exception as exc:
        raise RunRefused(f"Could not read the project: {exc}") from exc
    return actions, variables, config, chat


def build_session(project_path, loaded_state=None, headless_factory=None):
    """A session for the project at ``project_path``.

    ``loaded_state`` is what :func:`read_project` returned, when the caller
    has already read the project and would otherwise make it be read twice.
    The application's execution settings (the time budget) come from
    Preferences, not from the project.
    """
    name = project_library.project_name(project_path)
    if loaded_state is None:
        loaded_state = read_project(project_path)
    actions, variables, config, _chat = loaded_state
    if not actions:
        raise RunRefused(f"'{name}' has no actions to run.")
    config = normalize_project_config(strip_execution_settings(config))
    execution = load_app_settings()
    try:
        timeout = int(execution.get("run_timeout", 0) or 0)
    except (TypeError, ValueError):
        timeout = 0
    deadline = time.monotonic() + timeout if timeout > 0 else None
    session = RunSession(
        project_path, name, actions, variables, config,
        subflows=run_subflows(project_path), deadline=deadline,
        headless_factory=headless_factory, execution_settings=execution)
    return session
