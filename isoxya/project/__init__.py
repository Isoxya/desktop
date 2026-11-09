# -*- coding: utf-8 -*-
"""One project: its file, naming, chat and history.

Persistence lives in :mod:`isoxya.project.persistence`; the application
session that opens and closes a project lives in :mod:`isoxya.app`.
"""

from isoxya.project.chat import _validate_ai_run, _validate_chat
from isoxya.project.errors import StateLoadError
from isoxya.project.naming import is_safe_project_name, strip_project_extension
from isoxya.project.persistence import (
    BACKUP_SUFFIX, backup_state_file, load_app_state, load_project_actions,
    load_project_config, save_app_state,
)
from isoxya.project.schema import SCHEMA_VERSION, validate_project_data

__all__ = [
    "StateLoadError", "is_safe_project_name", "strip_project_extension",
    "BACKUP_SUFFIX", "backup_state_file", "load_app_state",
    "load_project_actions", "load_project_config", "save_app_state",
    "SCHEMA_VERSION", "validate_project_data",
]
