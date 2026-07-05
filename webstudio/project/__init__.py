# -*- coding: utf-8 -*-
"""One project: its file, naming, migrations, chat and history.

Persistence lives in :mod:`webstudio.project.persistence`; the application
session that opens and closes a project lives in :mod:`webstudio.app`.
"""

from webstudio.project.chat import _validate_ai_run, _validate_chat
from webstudio.project.errors import StateLoadError
from webstudio.project.migrations import _ensure_block_children
from webstudio.project.naming import is_safe_project_name, strip_project_extension
from webstudio.project.persistence import (
    BACKUP_SUFFIX, backup_state_file, load_app_state, load_project_actions,
    load_project_config, save_app_state,
)
from webstudio.project.schema import SCHEMA_VERSION, migrate_project_data

__all__ = [
    "StateLoadError", "is_safe_project_name", "strip_project_extension",
    "BACKUP_SUFFIX", "backup_state_file", "load_app_state",
    "load_project_actions", "load_project_config", "save_app_state",
    "SCHEMA_VERSION", "migrate_project_data",
]
